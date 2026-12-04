import pytest

from ramsim.core.allocators import ALLOCATORS
from ramsim.core.simulator import Simulator


def sim(total=100, strategy="first"):
    return Simulator(ALLOCATORS[strategy], total)


def test_alloc_success_logs():
    s = sim()
    b = s.alloc("P1", 30)
    assert b.start == 0
    assert str(s.log[-1]) == "ALLOC P1 30 -> 0"
    assert s.requests == 1 and s.failures == 0


def test_alloc_failure_counted_and_memory_unchanged():
    s = sim()
    s.alloc("P1", 100)
    before = s.mem.snapshot()
    assert s.alloc("P2", 10) is None
    assert s.failures == 1
    assert str(s.log[-1]) == "ALLOC P2 10 -> FAIL"
    assert s.mem.snapshot() == before


def test_free_releases_and_coalesces():
    s = sim()
    s.alloc("P1", 30)
    s.free("P1")
    assert s.mem.snapshot() == [(0, 100, None)]
    assert str(s.log[-1]) == "FREE P1"


def test_free_unknown_pid_raises_and_is_not_logged():
    s = sim()
    with pytest.raises(KeyError):
        s.free("NOPE")
    assert s.log == []


def test_duplicate_pid_raises():
    s = sim()
    s.alloc("P1", 10)
    with pytest.raises(ValueError):
        s.alloc("P1", 10)


def test_invalid_size_raises_and_is_not_counted():
    s = sim()
    with pytest.raises(ValueError):
        s.alloc("P1", 0)
    assert s.requests == 0


def test_success_rate():
    s = sim()
    assert s.success_rate == 0.0
    s.alloc("A", 60)
    s.alloc("B", 60)                      # fails
    assert s.success_rate == pytest.approx(50.0)


def test_run_ops_skips_free_of_failed_process():
    s = sim()
    s.run_ops([("ALLOC", "A", 100), ("ALLOC", "B", 10), ("FREE", "B"), ("FREE", "A")])
    assert [str(e) for e in s.log] == ["ALLOC A 100 -> 0", "ALLOC B 10 -> FAIL", "FREE A"]
    assert s.mem.snapshot() == [(0, 100, None)]


def test_reset_clears_everything():
    s = sim()
    s.run_ops([("ALLOC", "A", 30), ("ALLOC", "B", 90)])
    s.reset()
    assert s.mem.snapshot() == [(0, 100, None)]
    assert s.log == [] and s.requests == 0 and s.failures == 0


OPS = [("ALLOC", "A", 30), ("ALLOC", "B", 10), ("ALLOC", "C", 20),
       ("ALLOC", "D", 10), ("FREE", "A"), ("FREE", "C")]


@pytest.mark.parametrize("strategy,expected_start", [("first", 0), ("best", 40), ("worst", 70)])
def test_same_sequence_different_strategies(strategy, expected_start):
    s = sim(110, strategy)
    s.run_ops(OPS)                        # leaves holes: 30 @0, 20 @40, 40 @70
    assert s.alloc("E", 15).start == expected_start