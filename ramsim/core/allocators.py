from abc import ABC, abstractmethod

from ramsim.core.memory import Block, Memory


class Allocator(ABC):
    name: str = ""

    @abstractmethod
    def choose(self, mem: Memory, size: int) -> Block | None:
        """Pick a free block that can hold `size`, or None if no block fits."""

    def allocate(self, mem: Memory, pid: str, size: int) -> Block | None:
        """Choose a block and place the process there. Returns None on failure."""
        block = self.choose(mem, size)
        if block is None:
            return None
        return mem.place(block, pid, size)


class FirstFit(Allocator):
    name = "First Fit"

    def choose(self, mem, size):
        for b in mem.free_blocks():          # lowest address first
            if b.size >= size:
                return b
        return None


class BestFit(Allocator):
    name = "Best Fit"

    def choose(self, mem, size):
        fits = [b for b in mem.free_blocks() if b.size >= size]
        # min() returns the first minimum, so ties go to the lowest address
        return min(fits, key=lambda b: b.size, default=None)


class WorstFit(Allocator):
    name = "Worst Fit"

    def choose(self, mem, size):
        fits = [b for b in mem.free_blocks() if b.size >= size]
        # max() returns the first maximum, so ties go to the lowest address
        return max(fits, key=lambda b: b.size, default=None)


ALLOCATORS: dict[str, Allocator] = {
    "first": FirstFit(),
    "best": BestFit(),
    "worst": WorstFit(),
}