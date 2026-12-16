from ramsim.analysis.compare import (
    DefragPolicy,
    LifecycleRunner,
    compare_strategies,
    format_table,
    run_workload,
    summarize_comparison,
)
from ramsim.analysis.workload import ProcessSpec, generate_process_workload
from ramsim.gui.view_model import (
    bar_segments,
    comparison_row,
    failed_rows,
    table_rows,
)


def test_lifecycle_completion_and_active_tracking():
    # P1 arrives at tick 1 (size 60, lifetime 3), P2 arrives at tick 2 (size 60, lifetime 2)
    schedule = [
        [ProcessSpec(1, "P1", 60, 3)],
        [ProcessSpec(2, "P2", 60, 2)],  # fails: only 40 free
        [],
        [ProcessSpec(4, "P3", 60, 2)],  # P1 expired at tick 4 (after 3 ticks), so P3 fits!
    ]
    runner = LifecycleRunner("first", total_size=100, policy=DefragPolicy("off"))
    for tick, arrivals in enumerate(schedule, start=1):
        runner.step_tick(tick, arrivals)

    res = runner.to_result()
    assert res.requests == 3
    assert res.completed == 1          # P1 finished
    assert res.active == 1             # P3 still running
    assert res.failures == 1           # P2 failed
    assert len(runner.failed_processes) == 1
    assert runner.failed_processes[0].pid == "P2"
    assert runner.failed_processes[0].reason == "Insufficient total RAM"


def test_failed_allocation_recovery_via_defrag():
    # Create fragmentation: [P1:30][P2:20][P3:30][Free:20], then P1 finishes -> 50 total free (30 + 20)
    schedule = [
        [ProcessSpec(1, "P1", 30, 3)],
        [ProcessSpec(2, "P2", 20, 10)],
        [ProcessSpec(3, "P3", 30, 10)],
        [ProcessSpec(4, "P4", 45, 5)],  # P1 expires at tick 4 -> 30+20=50 free, fragmented!
    ]
    # Without recovery, P4 fails due to external fragmentation
    r_off = LifecycleRunner("first", total_size=100, policy=DefragPolicy("off"))
    for tick, arrivals in enumerate(schedule, start=1):
        r_off.step_tick(tick, arrivals)
    assert r_off.to_result().failures == 1
    assert r_off.failed_processes[0].reason == "External fragmentation"

    # With on_fail recovery, defrag + retry succeeds!
    r_rec = LifecycleRunner("first", total_size=100, policy=DefragPolicy("on_fail"))
    for tick, arrivals in enumerate(schedule, start=1):
        r_rec.step_tick(tick, arrivals)
    res = r_rec.to_result()
    assert res.failures == 0
    assert res.recovered == 1
    assert res.defrags == 1
    assert res.success_rate == 100.0


def test_compare_strategies_and_defrag_policies():
    schedule = generate_process_workload(
        seed=1, num_ticks=120, max_size=100, arrival_prob=0.65, min_lifetime=5, max_lifetime=20
    )
    res_off = compare_strategies(schedule, total_size=512, policy=DefragPolicy("off"))
    res_every = compare_strategies(
        schedule, total_size=512, policy=DefragPolicy("every_n", interval=20)
    )
    res_rec = compare_strategies(
        schedule, total_size=512, policy=DefragPolicy("on_fail")
    )

    assert len(res_off) == 6
    assert all(r.defrags == 0 for r in res_off)
    assert all(r.defrags > 0 for r in res_every)
    assert all(r.completed + r.active + r.failures == r.requests for r in res_off)
    assert all(r.completed + r.active + r.failures == r.requests for r in res_rec)

    table = format_table(res_off)
    for name in ("First Fit", "Best Fit", "Worst Fit", "Next Fit", "Buddy System", "Hybrid Fit"):
        assert name in table

    summary = summarize_comparison(res_every)
    assert len(summary) >= 4


def test_view_model_helpers():
    snap = [(0, 256, "P1"), (256, 768, None)]
    segs = bar_segments(snap, 1024, 400)
    assert segs == [(0, 100, "P1"), (100, 400, None)]
    assert table_rows(snap, {"P1": 4}) == [(0, 256, "P1 (4 ticks left)"), (256, 768, "Free")]

    r = run_workload("best", [[ProcessSpec(1, "P1", 100, 5)]], total_size=512)
    row = comparison_row(r)
    assert row[0] == "Best Fit"
    assert row[6] == "100.0%"

    runner = LifecycleRunner("first", total_size=50, policy=DefragPolicy("off"))
    runner.step_tick(1, [ProcessSpec(1, "P1", 60, 4)])
    f_rows = failed_rows(runner.failed_processes)
    assert f_rows == [(1, "P1", 60, "4 ticks", "Insufficient total RAM")]


def test_workload_min_max_size_range():
    schedule = generate_process_workload(
        seed=42, num_ticks=100, min_size=25, max_size=50, arrival_prob=1.0
    )
    sizes = [spec.size for tick in schedule for spec in tick]
    assert len(sizes) == 100
    assert all(25 <= s <= 50 for s in sizes)
