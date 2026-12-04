from ramsim.analysis.workload import generate_workload


def test_same_seed_same_sequence():
    assert generate_workload(42) == generate_workload(42)


def test_different_seed_different_sequence():
    assert generate_workload(1) != generate_workload(2)


def test_free_only_after_alloc_and_never_twice():
    allocated, freed = set(), set()
    for op, *args in generate_workload(7, num_ops=500):
        if op == "ALLOC":
            assert args[0] not in allocated
            allocated.add(args[0])
        elif op == "FREE":
            assert args[0] in allocated and args[0] not in freed
            freed.add(args[0])


def test_num_ops_and_size_bounds():
    ops = generate_workload(3, num_ops=200, max_size=50)
    assert len(ops) == 200
    assert all(1 <= op[2] <= 50 for op in ops if op[0] == "ALLOC")


def test_defrag_every_inserts_defrag_ops():
    ops = generate_workload(3, num_ops=100, defrag_every=25)
    assert sum(1 for op in ops if op[0] == "DEFRAG") == 4
    assert sum(1 for op in ops if op[0] != "DEFRAG") == 100