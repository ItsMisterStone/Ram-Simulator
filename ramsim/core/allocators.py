from abc import ABC, abstractmethod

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
        # Largest power of 2 that fits in `rem` AND aligns with `pos`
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


class Allocator(ABC):
    """Base class for memory allocation strategies.

    Subclass this to implement custom or hybrid algorithms (e.g., switching
    strategies after N operations) and register them in `ALLOCATORS`.
    """

    name: str = ""
    description: str = ""

    def reset(self) -> None:
        """Reset any internal state before a new simulation run."""

    def init_memory(self, mem: Memory) -> None:
        """Optional hook called when Memory is initialized/reset."""

    @abstractmethod
    def choose(self, mem: Memory, size: int) -> Block | None:
        """Pick a free block that can hold `size`, or None if no block fits."""

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        """Choose a block and place the process there. Returns None on failure."""
        block = self.choose(mem, size)
        if block is None:
            return None
        return mem.place(block, pid, size)

    def free(self, mem: Memory, pid: str) -> tuple[int, int]:
        """Release a process's block. Subclasses can override coalescing rules."""
        return mem.free(pid)

    def defrag(self, mem: Memory) -> DefragResult:
        """Compact memory. Subclasses can override alignment-preserving compaction."""
        return compact(mem)


class FirstFit(Allocator):
    name = "First Fit"
    description = "Scans from address 0 and picks the first free block that fits."

    def choose(self, mem, size):
        for b in mem.free_blocks():          # lowest address first
            if b.size >= size:
                return b
        return None


class BestFit(Allocator):
    name = "Best Fit"
    description = "Checks all free blocks and picks the smallest one that fits."

    def choose(self, mem, size):
        fits = [b for b in mem.free_blocks() if b.size >= size]
        # min() returns the first minimum, so ties go to the lowest address
        return min(fits, key=lambda b: b.size, default=None)


class WorstFit(Allocator):
    name = "Worst Fit"
    description = "Checks all free blocks and picks the largest one available."

    def choose(self, mem, size):
        fits = [b for b in mem.free_blocks() if b.size >= size]
        # max() returns the first maximum, so ties go to the lowest address
        return max(fits, key=lambda b: b.size, default=None)


class NextFit(Allocator):
    name = "Next Fit"
    description = "Like First Fit, but resumes searching from the last allocated address."

    def __init__(self):
        self._cursor = 0

    def reset(self) -> None:
        self._cursor = 0

    def choose(self, mem, size):
        free = mem.free_blocks()
        for b in free:
            if b.start >= self._cursor and b.size >= size:
                return b
        for b in free:
            if b.start < self._cursor and b.size >= size:
                return b
        return None

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        block = self.choose(mem, size)
        if block is None:
            return None
        placed = mem.place(block, pid, size)
        self._cursor = placed.end if placed.end < mem.total_size else 0
        return placed


class BuddyAllocator(Allocator):
    name = "Buddy System"
    description = "Allocates power-of-2 blocks by splitting and coalescing aligned buddies."

    def init_memory(self, mem: Memory) -> None:
        mem.blocks = _split_range_pow2(0, mem.total_size)

    def choose(self, mem: Memory, size: int) -> Block | None:
        req = _next_power_of_two(size)
        fits = [b for b in mem.free_blocks() if b.size >= req]
        return min(fits, key=lambda b: (b.size, b.start), default=None)

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        if size <= 0:
            raise ValueError("size must be positive")
        if mem.find(pid) is not None:
            raise ValueError(f"pid {pid} already allocated")

        req = _next_power_of_two(size)
        block = self.choose(mem, size)
        if block is None:
            return None

        idx = mem._index_of(block)
        while block.size > req:
            half = block.size // 2
            right = Block(block.start + half, half)
            block.size = half
            mem.blocks.insert(idx + 1, right)

        block.pid = pid
        return block

    def free(self, mem: Memory, pid: str) -> tuple[int, int]:
        block = mem.find(pid)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        freed = (block.start, block.size)
        block.pid = None

        # Coalesce only with the aligned buddy of equal size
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


ALLOCATORS: dict[str, Allocator] = {
    "first": FirstFit(),
    "best": BestFit(),
    "worst": WorstFit(),
    "next": NextFit(),
    "buddy": BuddyAllocator(),
}


def create_allocator(key: str) -> Allocator:
    """Return a fresh Allocator instance for the given strategy key."""
    proto = ALLOCATORS[key]
    return type(proto)()
