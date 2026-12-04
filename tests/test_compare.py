from ramsim.analysis.compare import compare_strategies, format_table
from ramsim.analysis.workload import generate_workload

# Holes after the first 6 ops: 30 @0, 20 @40, 40 @70 (memory = 110)
HAND_OPS = [("ALLOC", "A", 30), ("ALLOC", "B", 10), ("ALLOC", "C", 20), ("ALLOC", "D", 10),
            ("FREE", "A"), ("FREE", "C"),
            ("ALLOC", "E", 15), ("ALLOC", "F", 40), ("ALLOC", "G", 20), ("ALLOC", "H", 15)]


def test_every_strategy_sees_the_same_requests():
    results = compare_strategies(generate_workload(5, 300), 1024)
    assert len({r.requests for r in results}) == 1
    assert all(r.failures <= r.requests for r in results)


def test_metrics_are_in_valid_ranges():
    for r in compare_strategies(generate_workload(9, 300), 1024):
        assert 0 <= r.success_rate <= 100
        assert 0 <= r.avg_utilization <= 100
        assert 0 <= r.avg_fragmentation <= r.max_fragmentation <= 100


def test_known_failures_differ_by_strategy():
    by_name = {r.strategy: r for r in compare_strategies(HAND_OPS, 110)}
    assert by_name["First Fit"].failures == 0
    assert by_name["Best Fit"].failures == 1      # H fails
    assert by_name["Worst Fit"].failures == 1     # F fails
    assert by_name["Best Fit"].success_rate == 87.5


def test_units_moved_counts_defrag_data():
    ops = [("ALLOC", "A", 20), ("ALLOC", "B", 20), ("FREE", "A"), ("DEFRAG",)]
    assert all(r.units_moved == 20 for r in compare_strategies(ops, 100))


def test_format_table_lists_all_strategies():
    table = format_table(compare_strategies(HAND_OPS, 110))
    for name in ("First Fit", "Best Fit", "Worst Fit"):
        assert name in table


def test_empty_workload_does_not_crash():
    for r in compare_strategies([], 100):
        assert r.requests == 0 and r.avg_utilization == 0.0