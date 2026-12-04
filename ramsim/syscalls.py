"""Simulated syscall-style memory API (thin wrapper over Simulator).

No real system calls are made: everything works on the simulated memory.
Addresses returned by sim_malloc change after sim_compact(), because
compaction moves processes; use sim_blocks() to see the current ones.
"""
# Reuse the two helpers from the GUI so any fix you made there applies here.
from ramsim.gui.app import get_snapshot, make_simulator

_sim = None
_next_pid = 1


def sim_init(strategy="first"):
    """Start a fresh simulated memory with the given strategy."""
    global _sim, _next_pid
    _sim = make_simulator(strategy)
    _next_pid = 1


def _get():
    if _sim is None:
        sim_init()
    return _sim


def sim_malloc(size):
    """Allocate `size` units. Returns the address, or None if it doesn't fit.

    Raises ValueError for an invalid size (for example 0 or negative).
    """
    global _next_pid
    sim = _get()
    pid = f"P{_next_pid}"
    _next_pid += 1
    return sim.alloc(pid, size)


def sim_free(addr):
    """Free the block that starts at `addr`. True if freed, False if none."""
    sim = _get()
    for start, _size, pid in get_snapshot(sim):
        if start == addr and pid is not None:
            sim.free(pid)
            return True
    return False


def sim_compact():
    """Compact memory. Returns how many units were moved."""
    sim = _get()

    def owners():
        return {pid: (start, size)
                for start, size, pid in get_snapshot(sim) if pid is not None}

    before = owners()
    sim.defrag()
    after = owners()
    return sum(size for pid, (start, size) in after.items()
               if before[pid][0] != start)


def sim_meminfo():
    """Current memory statistics as a dictionary."""
    sim = _get()
    st = sim.stats()
    return {
        "total": st.total,
        "used": st.used,
        "free": st.free,
        "largest_free": st.largest_free,
        "free_blocks": st.free_block_count,
        "fragmentation_pct": st.fragmentation_pct,
        "utilization_pct": st.utilization_pct,
        "requests": sim.requests,
        "failures": sim.failures,
    }


def sim_blocks():
    """List of (address, size, owner or None) in address order."""
    return get_snapshot(_get())


def _demo():
    sim_init("first")
    a = sim_malloc(300)
    b = sim_malloc(150)
    c = sim_malloc(200)
    print("malloc 300/150/200 ->", a, b, c)
    print("free(", b, ") ->", sim_free(b))
    print("free(999) ->", sim_free(999))
    print("malloc 100 ->", sim_malloc(100))
    print("blocks:", sim_blocks())
    print("compact moved", sim_compact(), "units")
    print("blocks:", sim_blocks())
    print("meminfo:", sim_meminfo())


if __name__ == "__main__":
    _demo()