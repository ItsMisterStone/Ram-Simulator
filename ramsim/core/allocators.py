from abc import ABC, abstractmethod
import math

from ramsim.core.defrag import DefragResult, Move, compact
from ramsim.core.memory import Block, Memory
from ramsim.core.stats import compute_stats


def _next_power_of_two(n: int) -> int:
    return 1 << (n - 1).bit_length()


def _split_range_pow2(start: int, size: int) -> list[Block]:
    """Decompose [start, start + size) into aligned power-of-2 free blocks."""
    blocks: list[Block] = []
    pos = start
    rem = size
    while rem > 0:
        max_pow = 1 << (rem.bit_length() - 1)
        if pos != 0:
            align_pow = pos & -pos
            step = min(max_pow, align_pow)
        else:
            step = max_pow
        blocks.append(Block(pos, step))
        pos += step
        rem -= step
    return blocks


def _place_at_index(mem: Memory, idx: int, pid: str, size: int) -> Block:
    """Place `pid` of `size` into `mem.blocks[idx]` in O(1) (splitting if needed)."""
    chosen = mem.blocks[idx]
    if chosen.size == size:
        chosen.pid = pid
        return chosen
    placed = Block(chosen.start, size, pid)
    chosen.start += size
    chosen.size -= size
    mem.blocks.insert(idx, placed)
    return placed


class Allocator(ABC):
    """Base class for memory allocation strategies.

    All built-in allocators maintain O(1) active-PID checks and direct
    index-based placement so benchmark timings reflect true algorithmic cost.
    """

    name: str = ""
    description: str = ""

    def __init__(self):
        self._active_pids: set[str] = set()

    def reset(self) -> None:
        """Reset any internal state before a new simulation run."""
        self._active_pids.clear()

    def init_memory(self, mem: Memory) -> None:
        """Optional hook called when Memory is initialized/reset."""

    def _begin_alloc(self, pid: str, size: int) -> None:
        if size <= 0:
            raise ValueError("size must be positive")
        if pid in self._active_pids:
            raise ValueError(f"pid {pid} already allocated")

    @abstractmethod
    def choose(self, mem: Memory, size: int) -> Block | None:
        """Pick a free block that can hold `size`, or None if no block fits."""

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        """Choose a block and place the process there. Returns None on failure."""
        block = self.choose(mem, size)
        if block is None:
            return None
        placed = mem.place(block, pid, size)
        self._active_pids.add(pid)
        return placed

    def free(self, mem: Memory, pid: str) -> tuple[int, int]:
        """Release a process's block. Subclasses can override coalescing rules."""
        self._active_pids.discard(pid)
        return mem.free(pid)

    def defrag(self, mem: Memory) -> DefragResult:
        """Compact memory. Subclasses can override alignment-preserving compaction."""
        return compact(mem)


class FirstFit(Allocator):
    name = "First Fit"
    description = "Scans from address 0 and picks the first free block that fits."

    def choose(self, mem, size):
        for b in mem.blocks:
            if b.is_free and b.size >= size:
                return b
        return None

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)
        blocks = mem.blocks
        for i, b in enumerate(blocks):
            if b.is_free and b.size >= size:
                self._active_pids.add(pid)
                return _place_at_index(mem, i, pid, size)
        return None


class BestFit(Allocator):
    name = "Best Fit"
    description = "Checks all free blocks and picks the smallest one that fits."

    def choose(self, mem, size):
        best: Block | None = None
        for b in mem.blocks:
            if b.is_free and b.size >= size:
                if best is None or b.size < best.size:
                    best = b
        return best

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)
        blocks = mem.blocks
        chosen_idx = -1
        best_size = 0
        for i, b in enumerate(blocks):
            if b.is_free and b.size >= size:
                if chosen_idx == -1 or b.size < best_size:
                    chosen_idx = i
                    best_size = b.size
        if chosen_idx == -1:
            return None
        self._active_pids.add(pid)
        return _place_at_index(mem, chosen_idx, pid, size)


class WorstFit(Allocator):
    name = "Worst Fit"
    description = "Checks all free blocks and picks the largest one available."

    def choose(self, mem, size):
        worst: Block | None = None
        for b in mem.blocks:
            if b.is_free and b.size >= size:
                if worst is None or b.size > worst.size:
                    worst = b
        return worst

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)
        blocks = mem.blocks
        chosen_idx = -1
        worst_size = 0
        for i, b in enumerate(blocks):
            if b.is_free and b.size >= size:
                if chosen_idx == -1 or b.size > worst_size:
                    chosen_idx = i
                    worst_size = b.size
        if chosen_idx == -1:
            return None
        self._active_pids.add(pid)
        return _place_at_index(mem, chosen_idx, pid, size)


class NextFit(Allocator):
    name = "Next Fit"
    description = "Like First Fit, but resumes searching from the last allocated address."

    def __init__(self):
        super().__init__()
        self._cursor = 0

    def reset(self) -> None:
        super().reset()
        self._cursor = 0

    def choose(self, mem, size):
        blocks = mem.blocks
        cursor = self._cursor
        for b in blocks:
            if b.start >= cursor and b.is_free and b.size >= size:
                return b
        for b in blocks:
            if b.start < cursor and b.is_free and b.size >= size:
                return b
        return None

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)
        blocks = mem.blocks
        cursor = self._cursor
        chosen_idx = -1
        for i, b in enumerate(blocks):
            if b.start >= cursor and b.is_free and b.size >= size:
                chosen_idx = i
                break
        if chosen_idx == -1:
            for i, b in enumerate(blocks):
                if b.start >= cursor:
                    break
                if b.is_free and b.size >= size:
                    chosen_idx = i
                    break
        if chosen_idx == -1:
            return None

        placed = _place_at_index(mem, chosen_idx, pid, size)
        self._active_pids.add(pid)
        self._cursor = placed.end if placed.end < mem.total_size else 0
        return placed


class BuddyAllocator(Allocator):
    name = "Buddy System"
    description = "Allocates power-of-2 blocks by splitting and coalescing aligned buddies."

    def init_memory(self, mem: Memory) -> None:
        mem.blocks = _split_range_pow2(0, mem.total_size)

    def choose(self, mem: Memory, size: int) -> Block | None:
        req = _next_power_of_two(size)
        best: Block | None = None
        for b in mem.blocks:
            if b.is_free and b.size >= req:
                if best is None or b.size < best.size:
                    best = b
        return best

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)
        req = _next_power_of_two(size)
        blocks = mem.blocks
        chosen_idx = -1
        best_size = 0
        for i, b in enumerate(blocks):
            if b.is_free and b.size >= req:
                if chosen_idx == -1 or b.size < best_size:
                    chosen_idx = i
                    best_size = b.size
                    if best_size == req:
                        break
        if chosen_idx == -1:
            return None

        block = blocks[chosen_idx]
        while block.size > req:
            half = block.size // 2
            right = Block(block.start + half, half)
            block.size = half
            blocks.insert(chosen_idx + 1, right)

        block.pid = pid
        self._active_pids.add(pid)
        return block

    def free(self, mem: Memory, pid: str) -> tuple[int, int]:
        self._active_pids.discard(pid)
        block = mem.find(pid)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        freed = (block.start, block.size)
        block.pid = None

        while True:
            idx = mem._index_of(block)
            buddy_start = block.start ^ block.size
            merged = False
            for neighbor_idx in (idx - 1, idx + 1):
                if 0 <= neighbor_idx < len(mem.blocks):
                    nb = mem.blocks[neighbor_idx]
                    if nb.is_free and nb.size == block.size and nb.start == buddy_start:
                        low_idx = min(idx, neighbor_idx)
                        high_idx = max(idx, neighbor_idx)
                        low = mem.blocks[low_idx]
                        low.size *= 2
                        mem.blocks.pop(high_idx)
                        block = low
                        merged = True
                        break
            if not merged:
                break

        return freed

    def defrag(self, mem: Memory) -> DefragResult:
        """Pack used power-of-2 blocks descending so every block stays aligned."""
        frag_before = compute_stats(mem).fragmentation_pct
        used = sorted(mem.used_blocks(), key=lambda b: (-b.size, b.start))
        moves: list[Move] = []
        pos = 0
        for b in used:
            if b.start != pos:
                moves.append(Move(b.pid, b.start, pos, b.size))
                b.start = pos
            pos += b.size

        blocks = list(used)
        if pos < mem.total_size:
            blocks.extend(_split_range_pow2(pos, mem.total_size - pos))
        mem.blocks = blocks

        frag_after = compute_stats(mem).fragmentation_pct
        return DefragResult(moves, frag_before, frag_after)


class HybridFitAllocator(Allocator):
    """Perfect and Quick Hybrid Fit.

    Partitions memory into:
      1. Dedicated Region: predefined blocks from `min_block` to `max_block`
         stepping by `increment`, while keeping at least `min_gp_ratio` (25%)
         of total memory reserved for the General-Purpose Region.
      2. General-Purpose Region: remaining memory managed with First/Best/Worst Fit,
         supporting splitting, coalescing, and independent compaction.
    """

    name = "Hybrid Fit"
    description = (
        "Exact/Best Fit in dedicated blocks, with configurable First/Best/Worst Fit "
        "in a reserved general-purpose region."
    )

    def __init__(
        self,
        min_block: int = 10,
        max_block: int = 120,
        increment: int = 1,
        gp_strategy: str = "first",
        min_gp_ratio: float = 0.25,
    ):
        super().__init__()
        if min_block <= 0 or max_block < min_block or increment <= 0:
            raise ValueError("Invalid dedicated block range or increment")
        if gp_strategy not in ("first", "best", "worst"):
            raise ValueError(f"Unsupported general-purpose strategy: {gp_strategy!r}")
        self.min_block = min_block
        self.max_block = max_block
        self.increment = increment
        self.gp_strategy = gp_strategy
        self.min_gp_ratio = min_gp_ratio
        self._dedicated_end = 0
        self._gp_start_idx = 0
        self._max_ded_size = 0
        self._dedicated_blocks: list[Block] = []
        self._dedicated_idx_by_size: dict[int, int] = {}
        self._pid_region: dict[str, str] = {}
        self._pid_block: dict[str, Block] = {}

    def reset(self) -> None:
        super().reset()
        self._dedicated_end = 0
        self._gp_start_idx = 0
        self._max_ded_size = 0
        self._dedicated_blocks.clear()
        self._dedicated_idx_by_size.clear()
        self._pid_region.clear()
        self._pid_block.clear()

    def init_memory(self, mem: Memory) -> None:
        self.reset()
        min_gp = math.ceil(mem.total_size * self.min_gp_ratio)
        max_dedicated = max(0, mem.total_size - min_gp)

        blocks: list[Block] = []
        pos = 0
        size = self.min_block
        while size <= self.max_block and pos + size <= max_dedicated:
            b = Block(pos, size)
            idx = len(blocks)
            blocks.append(b)
            self._dedicated_blocks.append(b)
            self._dedicated_idx_by_size[size] = idx
            self._max_ded_size = size
            pos += size
            size += self.increment

        self._dedicated_end = pos
        self._gp_start_idx = len(blocks)
        if pos < mem.total_size:
            blocks.append(Block(pos, mem.total_size - pos))
        mem.blocks = blocks

    def choose(self, mem: Memory, size: int) -> Block | None:
        if size <= self._max_ded_size:
            exact_idx = self._dedicated_idx_by_size.get(size)
            if exact_idx is not None:
                b = self._dedicated_blocks[exact_idx]
                if b.is_free:
                    return b
                start_idx = exact_idx + 1
            else:
                start_idx = 0
            for b in self._dedicated_blocks[start_idx:]:
                if b.is_free and b.size >= size:
                    return b

        blocks = mem.blocks
        n = len(blocks)
        if self.gp_strategy == "first":
            for i in range(self._gp_start_idx, n):
                b = blocks[i]
                if b.is_free and b.size >= size:
                    return b
            return None

        best: Block | None = None
        if self.gp_strategy == "best":
            for i in range(self._gp_start_idx, n):
                b = blocks[i]
                if b.is_free and b.size >= size:
                    if best is None or b.size < best.size:
                        best = b
            return best

        for i in range(self._gp_start_idx, n):
            b = blocks[i]
            if b.is_free and b.size >= size:
                if best is None or b.size > best.size:
                    best = b
        return best

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        self._begin_alloc(pid, size)

        # Step 1 & 2: Dedicated region (O(1) exact fit -> O(2), O(3)... next fit/best fit)
        if size <= self._max_ded_size:
            ded = self._dedicated_blocks
            exact_idx = self._dedicated_idx_by_size.get(size)
            if exact_idx is not None:
                b = ded[exact_idx]
                if b.is_free:
                    b.pid = pid
                    self._active_pids.add(pid)
                    self._pid_region[pid] = "dedicated"
                    self._pid_block[pid] = b
                    return b
                start_idx = exact_idx + 1
            else:
                start_idx = 0

            for i in range(start_idx, len(ded)):
                b = ded[i]
                if b.is_free and b.size >= size:
                    b.pid = pid
                    self._active_pids.add(pid)
                    self._pid_region[pid] = "dedicated"
                    self._pid_block[pid] = b
                    return b

        # Step 3: General-Purpose region (direct index scan from _gp_start_idx)
        blocks = mem.blocks
        n = len(blocks)
        chosen_idx = -1
        if self.gp_strategy == "first":
            for i in range(self._gp_start_idx, n):
                b = blocks[i]
                if b.is_free and b.size >= size:
                    chosen_idx = i
                    break
        elif self.gp_strategy == "best":
            best_size = 0
            for i in range(self._gp_start_idx, n):
                b = blocks[i]
                if b.is_free and b.size >= size:
                    if chosen_idx == -1 or b.size < best_size:
                        chosen_idx = i
                        best_size = b.size
        else:
            worst_size = 0
            for i in range(self._gp_start_idx, n):
                b = blocks[i]
                if b.is_free and b.size >= size:
                    if chosen_idx == -1 or b.size > worst_size:
                        chosen_idx = i
                        worst_size = b.size

        if chosen_idx == -1:
            return None

        placed = _place_at_index(mem, chosen_idx, pid, size)
        self._active_pids.add(pid)
        self._pid_region[pid] = "gp"
        self._pid_block[pid] = placed
        return placed

    def free(self, mem: Memory, pid: str) -> tuple[int, int]:
        self._active_pids.discard(pid)
        block = self._pid_block.pop(pid, None)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        region = self._pid_region.pop(pid)
        freed = (block.start, block.size)
        block.pid = None

        if region == "gp":
            gp_start = self._gp_start_idx
            blocks = mem.blocks
            merged = blocks[:gp_start]
            for i in range(gp_start, len(blocks)):
                b = blocks[i]
                if len(merged) > gp_start and merged[-1].is_free and b.is_free:
                    merged[-1].size += b.size
                else:
                    merged.append(b)
            mem.blocks = merged

        return freed

    def defrag(self, mem: Memory) -> DefragResult:
        """Compact only the General-Purpose region; dedicated blocks stay in place."""
        frag_before = compute_stats(mem).fragmentation_pct
        gp_start = self._gp_start_idx
        blocks = mem.blocks
        ded_blocks = blocks[:gp_start]
        gp_used = [b for b in blocks[gp_start:] if not b.is_free]

        moves: list[Move] = []
        pos = self._dedicated_end
        for b in gp_used:
            if b.start != pos:
                moves.append(Move(b.pid, b.start, pos, b.size))
                b.start = pos
            pos += b.size

        new_blocks = ded_blocks + gp_used
        if pos < mem.total_size:
            new_blocks.append(Block(pos, mem.total_size - pos))
        mem.blocks = new_blocks

        frag_after = compute_stats(mem).fragmentation_pct
        return DefragResult(moves, frag_before, frag_after)


ALLOCATORS: dict[str, Allocator] = {
    "first": FirstFit(),
    "best": BestFit(),
    "worst": WorstFit(),
    "next": NextFit(),
    "buddy": BuddyAllocator(),
    "hybrid": HybridFitAllocator(),
}


def create_allocator(key: str, **kwargs) -> Allocator:
    """Return a fresh Allocator instance for the given strategy key."""
    proto = ALLOCATORS[key]
    if key == "hybrid" and kwargs:
        return HybridFitAllocator(**kwargs)
    return type(proto)()
