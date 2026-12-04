from dataclasses import dataclass

from ramsim.core.memory import Memory


@dataclass(frozen=True)
class Stats:
    total: int
    used: int
    free: int
    largest_free: int
    free_block_count: int
    fragmentation_pct: float   # external fragmentation
    utilization_pct: float


def compute_stats(mem: Memory) -> Stats:
    free_blocks = mem.free_blocks()
    free = sum(b.size for b in free_blocks)
    used = mem.total_size - free
    largest = max((b.size for b in free_blocks), default=0)

    # External fragmentation: how much of the free space is NOT in the largest hole.
    # 0% = all free space is one block; closer to 100% = badly scattered.
    frag = (1 - largest / free) * 100 if free > 0 else 0.0
    util = used / mem.total_size * 100

    return Stats(
        total=mem.total_size,
        used=used,
        free=free,
        largest_free=largest,
        free_block_count=len(free_blocks),
        fragmentation_pct=frag,
        utilization_pct=util,
    )