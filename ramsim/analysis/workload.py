import random


def generate_workload(seed: int, num_ops: int = 300, max_size: int = 100,
                      alloc_prob: float = 0.6, defrag_every: int = 0) -> list[tuple]:
    """Random sequence of ("ALLOC", pid, size) / ("FREE", pid) operations.

    Same seed -> same sequence. A FREE only targets a process that was requested
    earlier and not yet freed (its ALLOC may have failed; Simulator.run_ops skips it).
    defrag_every > 0 inserts a ("DEFRAG",) after every that many operations.
    """
    rng = random.Random(seed)
    ops: list[tuple] = []
    pending: list[str] = []           # requested but not yet freed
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