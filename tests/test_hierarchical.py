from ramsim.analysis.compare import DefragPolicy
from ramsim.analysis.hierarchical_runner import (
    LargeScaleRunner,
    generate_large_workload,
)
from ramsim.core.hierarchical import (
    BYTE_UNIT,
    GB_UNIT,
    HierarchicalHybridAllocator,
    KB_UNIT,
    MB_UNIT,
    PoolConfig,
)


def test_linear_progression_and_budget_accounting():
    total = 4 * GB_UNIT
    alloc = HierarchicalHybridAllocator(total_bytes=total)

    # Exact 2 KB / 2 MB / 2 GB pools: 1..63 of each unit (sum = 63*64/2 = 2016)
    for name, unit in (("byte", BYTE_UNIT), ("kb", KB_UNIT), ("mb", MB_UNIT)):
        pool = alloc.pools[name]
        sizes = [b.size for b in pool.blocks]
        assert sizes == [i * unit for i in range(1, 64)]
        assert pool.total_bytes == 2016 * unit
        assert pool.total_bytes <= pool.dedicated_budget

    # Remaining ~2 GB goes into shared general-purpose space
    assert alloc.shared_total == total - (2016 * BYTE_UNIT + 2016 * KB_UNIT + 2016 * MB_UNIT)
    assert alloc.shared_total > 2 * GB_UNIT


def test_exact_fallback_shared_free_and_compaction():
    configs = [
        PoolConfig("byte", BYTE_UNIT, 20, step_units=1, max_block_units=5, dedicated_ratio=0.75),
        PoolConfig("kb", KB_UNIT, 20 * KB_UNIT, step_units=1, max_block_units=5, dedicated_ratio=0.75),
        PoolConfig("mb", MB_UNIT, 20 * MB_UNIT, step_units=1, max_block_units=5, dedicated_ratio=0.75),
    ]
    total = 20 + 20 * KB_UNIT + 20 * MB_UNIT
    alloc = HierarchicalHybridAllocator(total_bytes=total, pool_configs=configs)

    # Byte pool dedicated budget = 15 -> blocks 1, 2, 3, 4, 5
    b1 = alloc.allocate("B1", 3)
    assert b1.region == "byte" and b1.size == 3 and b1.req_size == 3

    # Exact 3 is occupied -> Best Fit fallback picks 4 (1 byte internal frag)
    b2 = alloc.allocate("B2", 3)
    assert b2.region == "byte" and b2.size == 4 and b2.req_size == 3
    assert alloc.internal_frag_bytes() == 1

    # Request > max dedicated block in byte pool -> goes to shared fallback
    b3 = alloc.allocate("B3", 10)
    b4 = alloc.allocate("B4", 10)
    assert b3.region == "shared" and b4.region == "shared"
    assert alloc.fallback_allocs == 2
    assert alloc.splits >= 2

    # Free B3 and compact shared region -> B4 moves, B1/B2 dedicated stay untouched
    b1_start = b1.start
    b2_start = b2.start
    alloc.free("B3")
    moved = alloc.defrag()
    assert moved == b4.size
    assert b1.start == b1_start
    assert b2.start == b2_start
    assert b4.start == alloc.shared_start

    # Free dedicated returns internal frag to 0
    alloc.free("B1")
    alloc.free("B2")
    assert alloc.internal_frag_bytes() == 0


def test_large_scale_runner_supports_hierarchical_first_and_best():
    schedule = generate_large_workload(
        seed=7, num_ticks=60, arrivals_per_tick=2, min_lifetime=5, max_lifetime=15
    )
    total = 4 * GB_UNIT
    for algo in ("hierarchical", "first", "best"):
        runner = LargeScaleRunner(algo, total_bytes=total, policy=DefragPolicy("on_fail"))
        for t, arrivals in enumerate(schedule, start=1):
            runner.step_tick(t, arrivals)
        st = runner.get_stats()
        assert st.requests == 120
        assert st.completed + st.active + st.failures == st.requests
        assert st.avg_alloc_us >= 0.0
        assert st.avg_blocks_inspected > 0.0
        if algo == "hierarchical":
            assert st.byte_pool_util_pct is not None
            assert st.kb_pool_util_pct is not None
            assert st.mb_pool_util_pct is not None
            assert st.shared_util_pct is not None
