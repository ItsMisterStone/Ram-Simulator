import pytest

from ramsim.core.allocators import BestFit, FirstFit, WorstFit, create_allocator
from ramsim.core.defrag import compact
from ramsim.core.memory import Memory
from ramsim.core.simulator import Simulator
from ramsim.core.stats import compute_stats


def test_memory_place_free_and_coalesce():
    mem = Memory(100)
    b1 = FirstFit().allocate(mem, "P1", 30)
    b2 = FirstFit().allocate(mem, "P2", 40)
    assert (b1.start, b1.size) == (0, 30)
    assert (b2.start, b2.size) == (30, 40)
    mem.check_invariants()

    mem.free("P1")
    mem.free("P2")
    assert mem.snapshot() == [(0, 100, None)]
    mem.check_invariants()


def test_allocator_strategies_differ():
    # Setup memory with holes of size 30 (at 0) and 50 (at 40)
    def setup():
        m = Memory(100)
        FirstFit().allocate(m, "H1", 30)
        FirstFit().allocate(m, "A", 10)
        FirstFit().allocate(m, "H2", 50)
        FirstFit().allocate(m, "B", 10)
        m.free("H1")
        m.free("H2")
        return m

    m_first = setup()
    assert FirstFit().allocate(m_first, "X", 20).start == 0

    m_best = setup()
    assert BestFit().allocate(m_best, "X", 20).start == 0

    m_worst = setup()
    assert WorstFit().allocate(m_worst, "X", 20).start == 40


def test_compact_eliminates_external_fragmentation():
    mem = Memory(100)
    FirstFit().allocate(mem, "P1", 20)
    FirstFit().allocate(mem, "P2", 20)
    FirstFit().allocate(mem, "P3", 20)
    mem.free("P1")

    assert compute_stats(mem).fragmentation_pct > 0.0
    res = compact(mem)
    assert res.processes_moved == 2
    assert res.units_moved == 40
    assert res.frag_after == 0.0
    assert mem.snapshot() == [(0, 20, "P2"), (20, 20, "P3"), (40, 60, None)]


def test_simulator_tracks_counters_and_time():
    sim = Simulator(create_allocator("first"), 50)
    assert sim.alloc("P1", 30) is not None
    assert sim.alloc("P2", 30) is None
    assert sim.requests == 2
    assert sim.failures == 1
    assert sim.success_rate == pytest.approx(50.0)
    assert sim.elapsed_ms >= 0.0
