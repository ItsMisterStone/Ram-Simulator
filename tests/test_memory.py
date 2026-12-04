import pytest

from ramsim.core.memory import Memory


def test_initial_state():
    m = Memory(100)
    assert m.snapshot() == [(0, 100, None)]


def test_place_splits_block():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 30)
    assert m.snapshot() == [(0, 30, "P1"), (30, 70, None)]
    m.check_invariants()


def test_exact_fit_does_not_split():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 100)
    assert m.snapshot() == [(0, 100, "P1")]


def test_free_coalesces_both_sides():
    m = Memory(100)
    for pid in ("P1", "P2", "P3"):
        m.place(m.free_blocks()[0], pid, 20)
    m.free("P1")
    m.free("P3")
    m.free("P2")
    assert m.snapshot() == [(0, 100, None)]
    m.check_invariants()


def test_free_leaves_hole():
    m = Memory(100)
    for pid in ("P1", "P2", "P3"):
        m.place(m.free_blocks()[0], pid, 20)
    m.free("P2")
    assert (20, 20, None) in m.snapshot()


def test_duplicate_pid_rejected():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 10)
    with pytest.raises(ValueError):
        m.place(m.free_blocks()[0], "P1", 10)


def test_oversize_rejected():
    m = Memory(100)
    with pytest.raises(ValueError):
        m.place(m.free_blocks()[0], "P1", 101)


def test_free_unknown_pid():
    m = Memory(100)
    with pytest.raises(KeyError):
        m.free("NOPE")