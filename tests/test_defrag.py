from ramsim.core.allocators import ALLOCATORS
from ramsim.core.defrag import Move, compact
from ramsim.core.memory import Memory
from ramsim.core.simulator import Simulator


def make_fragmented():
    """P1 @0, hole @20, P3 @40, hole @60, P5 @80 (each 20 units)."""
    m = Memory(100)
    for pid in ("P1", "P2", "P3", "P4", "P5"):
        m.place(m.free_blocks()[0], pid, 20)
    m.free("P2")
    m.free("P4")
    return m


def test_compact_layout():
    m = make_fragmented()
    compact(m)
    assert m.snapshot() == [(0, 20, "P1"), (20, 20, "P3"), (40, 20, "P5"), (60, 40, None)]


def test_compact_records_old_and_new_addresses():
    result = compact(make_fragmented())
    assert result.moves == [Move("P3", 40, 20, 20), Move("P5", 80, 40, 20)]
    assert result.processes_moved == 2
    assert result.units_moved == 40


def test_fragmentation_drops_to_zero():
    result = compact(make_fragmented())
    assert result.frag_before == 50.0
    assert result.frag_after == 0.0


def test_already_compact_moves_nothing():
    m = Memory(100)
    m.place(m.free_blocks()[0], "P1", 30)
    m.place(m.free_blocks()[0], "P2", 20)
    before = m.snapshot()
    result = compact(m)
    assert result.moves == [] and result.units_moved == 0
    assert m.snapshot() == before


def test_empty_and_full_memory():
    empty = Memory(100)
    assert compact(empty).units_moved == 0
    assert empty.snapshot() == [(0, 100, None)]

    full = Memory(100)
    full.place(full.free_blocks()[0], "P1", 100)
    assert compact(full).units_moved == 0
    assert full.snapshot() == [(0, 100, "P1")]


def test_invariants_hold_after_compaction():
    m = make_fragmented()
    compact(m)
    m.check_invariants()


def test_process_sizes_are_preserved():
    m = make_fragmented()
    sizes_before = {b.pid: b.size for b in m.used_blocks()}
    compact(m)
    assert {b.pid: b.size for b in m.used_blocks()} == sizes_before


def test_defrag_lets_a_failed_request_succeed():
    s = Simulator(ALLOCATORS["first"], 100)
    s.run_ops([("ALLOC", "P1", 20), ("ALLOC", "P2", 20), ("ALLOC", "P3", 20),
               ("ALLOC", "P4", 20), ("ALLOC", "P5", 20), ("FREE", "P2"), ("FREE", "P4")])
    assert s.alloc("X", 30) is None          # 40 free, but largest hole is only 20
    s.defrag()
    assert s.alloc("X", 30).start == 60


def test_simulator_logs_defrag():
    s = Simulator(ALLOCATORS["first"], 100)
    s.run_ops([("ALLOC", "P1", 20), ("ALLOC", "P2", 20), ("ALLOC", "P3", 20),
               ("FREE", "P1"), ("DEFRAG",)])
    assert str(s.log[-1]) == "DEFRAG -> 40 units moved"