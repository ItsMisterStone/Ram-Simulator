from dataclasses import dataclass
import random


@dataclass(frozen=True)
class ProcessSpec:
    """A process arrival in a tick-based lifecycle workload."""

    tick: int
    pid: str
    size: int
    lifetime: int


def generate_process_workload(
    seed: int,
    num_ticks: int = 300,
    max_size: int = 120,
    arrival_prob: float = 0.65,
    min_lifetime: int = 5,
    max_lifetime: int = 25,
    min_size: int = 1,
) -> list[list[ProcessSpec]]:
    """Generate per-tick process arrivals with deterministic sizes and lifetimes.

    Returns a list of length `num_ticks`, where each element is the list of
    `ProcessSpec` arrivals at that tick (0 or 1 arrival per tick).
    """
    if min_size <= 0 or max_size < min_size:
        raise ValueError("Invalid size range")
    if min_lifetime <= 0 or max_lifetime < min_lifetime:
        raise ValueError("Invalid lifetime range")

    rng = random.Random(seed)
    schedule: list[list[ProcessSpec]] = []
    next_id = 1
    for tick in range(1, num_ticks + 1):
        if rng.random() < arrival_prob:
            pid = f"P{next_id}"
            next_id += 1
            size = rng.randint(min_size, max_size)
            lifetime = rng.randint(min_lifetime, max_lifetime)
            schedule.append([ProcessSpec(tick, pid, size, lifetime)])
        else:
            schedule.append([])
    return schedule


def generate_workload(seed: int, num_ops: int = 300, max_size: int = 100,
                      alloc_prob: float = 0.6, defrag_every: int = 0) -> list[tuple]:
    """Legacy flat operation generator kept for vector compatibility."""
    rng = random.Random(seed)
    ops: list[tuple] = []
    pending: list[str] = []
    next_id = 1
    for i in range(1, num_ops + 1):
        if pending and rng.random() >= alloc_prob:
            pid = pending.pop(rng.randrange(len(pending)))
            ops.append(("FREE", pid))
        else:
            pid = f"P{next_id}"
            next_id += 1
            pending.append(pid)
            ops.append(("ALLOC", pid, rng.randint(1, max_size)))
        if defrag_every and i % defrag_every == 0:
            ops.append(("DEFRAG",))
    return ops
