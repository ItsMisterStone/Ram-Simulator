from dataclasses import dataclass
import time

from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import Allocator
from ramsim.core.memory import Block, Memory
from ramsim.core.stats import Stats, compute_stats
from ramsim.core.defrag import DefragResult, compact


@dataclass(frozen=True)
class LogEntry:
    op: str                  # "ALLOC", "FREE", or "DEFRAG"
    pid: str
    size: int
    start: int | None        # ALLOC: start address (None = failed); FREE: address released

    def __str__(self) -> str:
        if self.op == "ALLOC":
            result = "FAIL" if self.start is None else str(self.start)
            return f"ALLOC {self.pid} {self.size} -> {result}"
        if self.op == "DEFRAG":
            return f"DEFRAG -> {self.size} units moved"
        return f"FREE {self.pid}"


class Simulator:
    def __init__(self, allocator: Allocator, total_size: int = TOTAL_MEMORY):
        self.allocator = allocator
        self.total_size = total_size
        self.reset()

    def reset(self) -> None:
        self.mem = Memory(self.total_size)
        self.allocator.reset()
        self.allocator.init_memory(self.mem)
        self.log: list[LogEntry] = []
        self.requests = 0
        self.failures = 0
        self.defrag_count = 0
        self.units_moved = 0
        self.elapsed_ns = 0
        self.alloc_ns = 0
        self.alloc_attempts = 0

    # ---- operations ----
    def alloc(self, pid: str, size: int, *, count_request: bool = True) -> Block | None:
        """Request memory. Returns the block, or None if no free block fits.
        Bad input (size <= 0, pid already running) raises ValueError and is not counted."""
        if size <= 0:
            raise ValueError("size must be positive")
        if self.is_running(pid):
            raise ValueError(f"pid {pid} is already running")
        if count_request:
            self.requests += 1
        self.alloc_attempts += 1
        t0 = time.perf_counter_ns()
        block = self.allocator.allocate(self.mem, pid, size)
        dt = time.perf_counter_ns() - t0
        self.alloc_ns += dt
        self.elapsed_ns += dt
        if block is None and count_request:
            self.failures += 1
        self.log.append(LogEntry("ALLOC", pid, size, None if block is None else block.start))
        return block

    def free(self, pid: str) -> None:
        """Terminate a process. Raises KeyError if it isn't running."""
        t0 = time.perf_counter_ns()
        start, size = self.allocator.free(self.mem, pid)
        self.elapsed_ns += time.perf_counter_ns() - t0
        self.log.append(LogEntry("FREE", pid, size, start))

    def defrag(self) -> DefragResult:
        """Compact memory. Logged as DEFRAG with the number of units moved."""
        t0 = time.perf_counter_ns()
        result = self.allocator.defrag(self.mem)
        self.elapsed_ns += time.perf_counter_ns() - t0
        self.defrag_count += 1
        self.units_moved += result.units_moved
        self.log.append(LogEntry("DEFRAG", "-", result.units_moved, None))
        return result

    def run_ops(self, ops) -> None:
        """Run a sequence like [("ALLOC", "A", 30), ("FREE", "A"), ("DEFRAG",)].
        A FREE for a process that isn't running (e.g. its ALLOC failed) is skipped."""
        for op, *args in ops:
            if op == "ALLOC":
                self.alloc(args[0], args[1])
            elif op == "FREE":
                if self.is_running(args[0]):
                    self.free(args[0])
            elif op == "DEFRAG":
                self.defrag()
            else:
                raise ValueError(f"unknown operation {op}")

    # ---- queries ----
    def is_running(self, pid: str) -> bool:
        return self.mem.find(pid) is not None

    def running(self) -> list[str]:
        return [b.pid for b in self.mem.used_blocks()]

    def stats(self) -> Stats:
        return compute_stats(self.mem)

    @property
    def successes(self) -> int:
        return self.requests - self.failures

    @property
    def success_rate(self) -> float:
        """Percent of allocation requests that succeeded (0.0 if none were made)."""
        return self.successes / self.requests * 100 if self.requests else 0.0

    @property
    def elapsed_ms(self) -> float:
        """Total time spent in allocator, free, and defrag operations (milliseconds)."""
        return self.elapsed_ns / 1_000_000

    @property
    def avg_alloc_us(self) -> float:
        """Average time per allocation attempt (microseconds)."""
        if self.alloc_attempts == 0:
            return 0.0
        return (self.alloc_ns / self.alloc_attempts) / 1_000.0