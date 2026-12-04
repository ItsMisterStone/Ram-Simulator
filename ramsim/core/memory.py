from dataclasses import dataclass

from ramsim.config import TOTAL_MEMORY


@dataclass
class Block:
    """A contiguous region of memory. pid is None when the block is free."""
    start: int
    size: int
    pid: str | None = None

    @property
    def end(self) -> int:
        return self.start + self.size

    @property
    def is_free(self) -> bool:
        return self.pid is None


@dataclass(frozen=True)
class Process:
    """An allocation request."""
    pid: str
    size: int


class Memory:
    """Physical memory as an ordered list of contiguous blocks."""

    def __init__(self, total_size: int = TOTAL_MEMORY):
        if total_size <= 0:
            raise ValueError("total_size must be positive")
        self.total_size = total_size
        self.blocks: list[Block] = [Block(0, total_size)]

    # ---- queries ----
    def free_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.is_free]

    def used_blocks(self) -> list[Block]:
        return [b for b in self.blocks if not b.is_free]

    def find(self, pid: str) -> Block | None:
        for b in self.blocks:
            if b.pid == pid:
                return b
        return None

    def snapshot(self) -> list[tuple[int, int, str | None]]:
        """Plain tuples (start, size, pid): handy for tests, GUI, and vectors."""
        return [(b.start, b.size, b.pid) for b in self.blocks]

    # ---- operations ----
    def place(self, free_block: Block, pid: str, size: int) -> Block:
        """Put a process into a chosen free block, splitting off the remainder.
        Allocators decide WHICH block; this method only performs the placement."""
        idx = self._index_of(free_block)
        if not free_block.is_free:
            raise ValueError("block is not free")
        if size <= 0:
            raise ValueError("size must be positive")
        if size > free_block.size:
            raise ValueError("size larger than block")
        if self.find(pid) is not None:
            raise ValueError(f"pid {pid} already allocated")

        if size == free_block.size:
            free_block.pid = pid
            return free_block

        allocated = Block(free_block.start, size, pid)
        free_block.start += size
        free_block.size -= size
        self.blocks.insert(idx, allocated)
        return allocated

    def free(self, pid: str) -> tuple[int, int]:
        """Release a process's block and merge adjacent free blocks.
        Returns the (start, size) that was freed."""
        block = self.find(pid)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        freed = (block.start, block.size)
        block.pid = None
        self._coalesce()
        return freed

    # ---- internals ----
    def _index_of(self, block: Block) -> int:
        for i, b in enumerate(self.blocks):
            if b is block:
                return i
        raise ValueError("block does not belong to this memory")

    def _coalesce(self) -> None:
        merged: list[Block] = []
        for b in self.blocks:
            if merged and merged[-1].is_free and b.is_free:
                merged[-1].size += b.size
            else:
                merged.append(b)
        self.blocks = merged

    def check_invariants(self) -> None:
        """Blocks must be contiguous, cover all memory, and have no adjacent free pair."""
        pos = 0
        for i, b in enumerate(self.blocks):
            assert b.start == pos, "gap or overlap"
            assert b.size > 0, "empty block"
            if i > 0:
                assert not (b.is_free and self.blocks[i - 1].is_free), "uncoalesced"
            pos = b.end
        assert pos == self.total_size, "memory not fully covered"