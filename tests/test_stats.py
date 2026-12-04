import pytest

from ramsim.core.memory import Memory
from ramsim.core.stats import compute_stats


def make_fragmented():
    """100 units: 5 processes of 20, then free P2 and P4 -> two separate 20-unit holes."""
    m = Memory(100)
    for pid in ("P1", "P2", "P3", "P4", "P5"):
        m.place(m.free_blocks()[0], pid, 20)
    m.free("P2")
    m.free("P4")
    return m


def test_empty_memory():
    s = compute_stats(Memory(100))
    assert (s.used, s.free, s.largest_free) == (0, 100, 100)
    assert s.fragmentation_pct == 0
    assert s.utilization_pct == 0


def test_full_memory():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 100)
    s = compute_stats(m)
    assert (s.used, s.free, s.largest_free) == (100, 0, 0)
    assert s.fragmentation_pct == 0
    assert s.utilization_pct == 100


def test_single_hole_is_not_fragmented():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 40)
    s = compute_stats(m)
    assert s.free == 60 and s.largest_free == 60
    assert s.fragmentation_pct == 0


def test_scattered_holes_are_fragmented():
    s = compute_stats(make_fragmented())
    assert s.free == 40
    assert s.largest_free == 20
    assert s.free_block_count == 2
    assert s.fragmentation_pct == pytest.approx(50.0)
    assert s.utilization_pct == pytest.approx(60.0)