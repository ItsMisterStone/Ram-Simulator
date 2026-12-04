from dataclasses import dataclass

from ramsim.core.memory import Block, Memory
from ramsim.core.stats import compute_stats


@dataclass(frozen=True)
class Move:
    pid: str
    old_start: int
    new_start: int
    size: int


@dataclass(frozen=True)
class DefragResult:
    moves: list[Move]
    frag_before: float
    frag_after: float

    @property
    def processes_moved(self) -> int:
        return len(self.moves)

    @property
    def units_moved(self) -> int:
        return sum(m.size for m in self.moves)


def compact(mem: Memory) -> DefragResult:
    """Slide all processes toward address 0, merging free space into one block at the end."""
    frag_before = compute_stats(mem).fragmentation_pct

    moves: list[Move] = []
    used = mem.used_blocks()                 # already in address order
    pos = 0
    for b in used:
        if b.start != pos:                   # only count processes that actually move
            moves.append(Move(b.pid, b.start, pos, b.size))
            b.start = pos
        pos += b.size

    blocks = list(used)
    if pos < mem.total_size:
        blocks.append(Block(pos, mem.total_size - pos))
    mem.blocks = blocks

    frag_after = compute_stats(mem).fragmentation_pct
    return DefragResult(moves, frag_before, frag_after)