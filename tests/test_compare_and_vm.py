from ramsim.analysis.compare import (
    DefragPolicy,
    compare_strategies,
    format_table,
    run_workload,
    summarize_comparison,
)
from ramsim.analysis.workload import generate_workload
from ramsim.gui.view_model import bar_segments, comparison_row, table_rows


def test_compare_strategies_and_defrag_policies():
    ops = generate_workload(seed=1, num_ops=120, max_size=100)
    res_off = compare_strategies(ops, total_size=512, policy=DefragPolicy("off"))
    res_every = compare_strategies(
        ops, total_size=512, policy=DefragPolicy("every_n", interval=20)
    )
    res_thresh = compare_strategies(
        ops, total_size=512, policy=DefragPolicy("threshold", threshold=40.0)
    )
    res_fail = compare_strategies(
        ops, total_size=512, policy=DefragPolicy("on_fail")
    )

    assert len(res_off) == 3
    assert all(r.defrags == 0 for r in res_off)
    assert all(r.defrags > 0 for r in res_every)
    assert any(r.defrags >= 0 for r in res_thresh)
    assert any(r.defrags >= 0 for r in res_fail)

    table = format_table(res_off)
    assert "First Fit" in table
    assert "Best Fit" in table
    assert "Worst Fit" in table

    summary = summarize_comparison(res_every)
    assert len(summary) >= 4


def test_view_model_helpers():
    snap = [(0, 256, "P1"), (256, 768, None)]
    segs = bar_segments(snap, 1024, 400)
    assert segs == [(0, 100, "P1"), (100, 400, None)]
    assert table_rows(snap) == [(0, 256, "P1"), (256, 768, "Free")]

    r = run_workload("best", [("ALLOC", "P1", 100)], total_size=512)
    row = comparison_row(r)
    assert row[0] == "Best Fit"
    assert row[1] == "100.0%"
