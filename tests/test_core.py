import pytest

from ramsim.core.allocators import (
    BestFit,
    BuddyAllocator,
    FirstFit,
    HybridFitAllocator,
    NextFit,
    WorstFit,
    create_allocator,
)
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
    assert sim.avg_alloc_us >= 0.0


def test_next_fit_advances_and_wraps():
    sim = Simulator(NextFit(), 100)
    b1 = sim.alloc("P1", 20)   # [0..20), cursor -> 20
    b2 = sim.alloc("P2", 30)   # [20..50), cursor -> 50
    assert (b1.start, b2.start) == (0, 20)

    sim.free("P1")             # [Free:20 @ 0][P2:30 @ 20][Free:50 @ 50]
    b3 = sim.alloc("P3", 15)   # NextFit resumes at 50 instead of taking [0..20)
    assert b3.start == 50      # cursor -> 65

    b4 = sim.alloc("P4", 30)   # Fits in [65..100), cursor -> 95
    assert b4.start == 65
    b5 = sim.alloc("P5", 15)   # [95..100) is only 5, so NextFit wraps to [0..20) -> 0!
    assert b5.start == 0


def test_buddy_system_split_coalesce_and_defrag():
    sim = Simulator(BuddyAllocator(), 128)
    b1 = sim.alloc("P1", 20)   # Rounds up to 32 @ 0
    b2 = sim.alloc("P2", 20)   # Rounds up to 32 @ 32
    b3 = sim.alloc("P3", 20)   # Rounds up to 32 @ 64
    assert (b1.start, b1.size) == (0, 32)
    assert (b2.start, b2.size) == (32, 32)
    assert (b3.start, b3.size) == (64, 32)

    # Freeing P1 (0..32) and P3 (64..96) leaves non-buddy free blocks unmerged with P2 in between,
    # and freeing P1+P2 merges buddies 0+32 -> 64, while 64..96 and 96..128 are buddies!
    sim.free("P1")             # [Free:32 @ 0][P2:32 @ 32][P3:32 @ 64][Free:32 @ 96]
    assert sim.mem.snapshot() == [
        (0, 32, None),
        (32, 32, "P2"),
        (64, 32, "P3"),
        (96, 32, None),
    ]

    sim.free("P2")             # Merges 0..32 and 32..64 -> [Free:64 @ 0]
    assert sim.mem.snapshot()[0] == (0, 64, None)

    # Defragmenting keeps power-of-2 alignment
    sim.alloc("P4", 10)        # 16 @ 0
    res = sim.defrag()
    assert res.frag_after == 0.0 or all(
        b.size & (b.size - 1) == 0 and b.start % b.size == 0
        for b in sim.mem.blocks
    )
    sim.free("P3")
    sim.free("P4")
    assert sim.mem.snapshot() == [(0, 128, None)]


def test_hybrid_fit_partition_exact_fallback_gp_free_and_defrag():
    # 30-unit memory with dedicated 1..5 (sum=15) and GP=15 (>= 25% of 30 = 8)
    alloc = HybridFitAllocator(min_block=1, max_block=5, increment=1, gp_strategy="first")
    sim = Simulator(alloc, 30)
    assert alloc._dedicated_end == 15
    assert sim.mem.snapshot() == [
        (0, 1, None),
        (1, 2, None),
        (3, 3, None),
        (6, 4, None),
        (10, 5, None),
        (15, 15, None),
    ]

    # Step 1: Exact Fit in dedicated
    b1 = sim.alloc("P1", 3)
    assert (b1.start, b1.size) == (3, 3)

    # Step 2: Dedicated Best-Fit fallback (size 3 again -> smallest free dedicated >= 3 is size 4)
    b2 = sim.alloc("P2", 3)
    assert (b2.start, b2.size) == (6, 4)  # not split!

    # Step 3: GP allocation (size 6 -> no dedicated >= 6, goes to GP @ 15)
    b3 = sim.alloc("P3", 6)
    b4 = sim.alloc("P4", 6)
    assert (b3.start, b3.size) == (15, 6)
    assert (b4.start, b4.size) == (21, 6)

    # Deallocating P3 leaves hole in GP [15..21), while dedicated blocks remain untouched
    sim.free("P3")
    res = sim.defrag()
    # Defrag compacts only GP: P4 slides from 21 to 15, P1 & P2 stay at 3 and 6
    assert res.units_moved == 6
    assert sim.mem.find("P1").start == 3
    assert sim.mem.find("P2").start == 6
    assert sim.mem.find("P4").start == 15

    # Dedicated blocks never merge on free
    sim.free("P1")
    sim.free("P2")
    assert sim.mem.snapshot()[:5] == [
        (0, 1, None),
        (1, 2, None),
        (3, 3, None),
        (6, 4, None),
        (10, 5, None),
    ]


def test_hybrid_fit_enforces_25_percent_gp_reserve():
    # 100-unit memory -> at least 25 units reserved for GP (max 75 for dedicated)
    alloc = HybridFitAllocator(min_block=10, max_block=100, increment=10)
    sim = Simulator(alloc, 100)
    # 10 + 20 + 30 = 60 <= 75 (adding 40 would be 100 > 75), so GP = 40 >= 25
    assert alloc._dedicated_end == 60
    assert 100 - alloc._dedicated_end >= 25
