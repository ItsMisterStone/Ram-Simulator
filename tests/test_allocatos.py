import pytest

from ramsim.core.allocators import ALLOCATORS
from ramsim.core.memory import Memory


def make_holes():
    """190 units with three holes: 50 @0, 20 @60, 100 @90 (A and B stay allocated)."""
    m = Memory(190)
    for pid, size in (("X1", 50), ("A", 10), ("X2", 20), ("B", 10), ("X3", 100)):
        m.place(m.free_blocks()[0], pid, size)
    for pid in ("X1", "X2", "X3"):
        m.free(pid)
    return m


def start_of(mem, allocator, size):
    return allocator.allocate(mem, "NEW", size).start


def test_first_fit_picks_first_hole():
    assert start_of(make_holes(), ALLOCATORS["first"], 15) == 0


def test_best_fit_picks_tightest_hole():
    assert start_of(make_holes(), ALLOCATORS["best"], 15) == 60


def test_worst_fit_picks_largest_hole():
    assert start_of(make_holes(), ALLOCATORS["worst"], 15) == 90


@pytest.mark.parametrize("name", ["first", "best", "worst"])
def test_only_one_hole_fits_large_request(name):
    assert start_of(make_holes(), ALLOCATORS[name], 60) == 90


@pytest.mark.parametrize("name", ["first", "best", "worst"])
def test_failure_returns_none_and_changes_nothing(name):
    m = make_holes()
    before = m.snapshot()
    assert ALLOCATORS[name].allocate(m, "NEW", 200) is None
    assert m.snapshot() == before


def test_best_fit_exact_fit_leaves_no_leftover():
    m = make_holes()
    ALLOCATORS["best"].allocate(m, "NEW", 20)
    assert (60, 20, "NEW") in m.snapshot()
    m.check_invariants()


@pytest.mark.parametrize("name", ["best", "worst"])
def test_ties_pick_lowest_address(name):
    m = Memory(70)
    for pid, size in (("X1", 30), ("A", 10), ("X2", 30)):
        m.place(m.free_blocks()[0], pid, size)
    m.free("X1")
    m.free("X2")                              # two equal 30-unit holes @0 and @40
    assert start_of(m, ALLOCATORS[name], 10) == 0