"""Hierarchical Hybrid Memory Allocation Algorithm.

Organizes physical memory into:
  - Three independent dedicated pools (Byte, KB, MB) with linear size progressions
    (1, 2, 3, ... units of each pool's base unit/step), never split or merged.
  - One shared general-purpose fallback region accessible to all three categories,
    supporting First/Best/Worst Fit, size-aware placement preferences, splitting,
    adjacent-free merging, and independent compaction.
"""
from dataclasses import dataclass
import math

BYTE_UNIT = 1
KB_UNIT = 1024
MB_UNIT = 1024 * 1024
GB_UNIT = 1024 * 1024 * 1024


def format_bytes(num_bytes: float) -> str:
    """Format a byte count into a human-readable B / KB / MB / GB string."""
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(val) < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(round(val))} B"
            return f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{val:.2f} GB"


def classify_size(size_bytes: int) -> str:
    """Classify a requested size into 'byte', 'kb', or 'mb'."""
    if size_bytes < KB_UNIT:
        return "byte"
    if size_bytes < MB_UNIT:
        return "kb"
    return "mb"


@dataclass
class HBlock:
    """A contiguous block within a dedicated pool or the shared fallback region."""
    start: int
    size: int
    pid: str | None = None
    req_size: int = 0        # actual requested bytes (for internal fragmentation)
    category: str = ""       # 'byte', 'kb', or 'mb'
    region: str = "shared"   # 'byte', 'kb', 'mb', or 'shared'

    @property
    def end(self) -> int:
        return self.start + self.size

    @property
    def is_free(self) -> bool:
        return self.pid is None


@dataclass(frozen=True)
class PoolConfig:
    """Configuration for a single dedicated pool."""
    name: str              # 'byte', 'kb', or 'mb'
    unit_bytes: int        # 1, 1024, or 1048576
    capacity_bytes: int    # total memory budgeted to this pool (dedicated + its GP contribution)
    step_units: int = 1    # linear increment in units (e.g. 1 B, 1 KB, 1 MB)
    max_block_units: int = 512
    dedicated_ratio: float = 0.75
    max_blocks: int = 2048


class _DedicatedPool:
    """Independent dedicated pool with linear block sizes and O(1) exact lookup."""

    def __init__(self, cfg: PoolConfig, start_addr: int):
        self.name = cfg.name
        self.unit_bytes = cfg.unit_bytes
        self.start_addr = start_addr
        self.dedicated_budget = int(cfg.capacity_bytes * cfg.dedicated_ratio)
        self.blocks: list[HBlock] = []
        self.idx_by_size: dict[int, int] = {}
        self.max_block_size = 0
        self.total_bytes = 0
        self.used_bytes = 0          # sum of occupied block capacities
        self.requested_bytes = 0     # sum of actual requested sizes (for internal frag)

        pos = start_addr
        step_bytes = max(1, cfg.step_units) * cfg.unit_bytes
        max_bytes = max(step_bytes, cfg.max_block_units * cfg.unit_bytes)
        cur = step_bytes
        while (
            cur <= max_bytes
            and len(self.blocks) < cfg.max_blocks
            and self.total_bytes + cur <= self.dedicated_budget
        ):
            b = HBlock(start=pos, size=cur, region=cfg.name, category=cfg.name)
            self.idx_by_size[cur] = len(self.blocks)
            self.blocks.append(b)
            self.max_block_size = cur
            self.total_bytes += cur
            pos += cur
            cur += step_bytes

        self.end_addr = pos

    def allocate(self, pid: str, size: int) -> tuple[HBlock | None, int]:
        """Try Exact Fit O(1), then linear Best Fit fallback. Returns (block, inspected)."""
        if not self.blocks or size > self.max_block_size:
            return None, 0

        inspected = 0
        exact_idx = self.idx_by_size.get(size)
        if exact_idx is not None:
            inspected += 1
            b = self.blocks[exact_idx]
            if b.is_free:
                b.pid = pid
                b.req_size = size
                b.category = self.name
                self.used_bytes += b.size
                self.requested_bytes += size
                return b, inspected
            start_idx = exact_idx + 1
        else:
            # Find first index whose block size >= size (blocks are strictly increasing)
            start_idx = self._first_index_ge(size)

        for i in range(start_idx, len(self.blocks)):
            inspected += 1
            b = self.blocks[i]
            if b.is_free and b.size >= size:
                b.pid = pid
                b.req_size = size
                b.category = self.name
                self.used_bytes += b.size
                self.requested_bytes += size
                return b, inspected

        return None, inspected

    def _first_index_ge(self, size: int) -> int:
        lo, hi = 0, len(self.blocks)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.blocks[mid].size < size:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def free(self, block: HBlock) -> None:
        self.used_bytes -= block.size
        self.requested_bytes -= block.req_size
        block.pid = None
        block.req_size = 0

    @property
    def internal_frag_bytes(self) -> int:
        return self.used_bytes - self.requested_bytes

    @property
    def utilization_pct(self) -> float:
        return (self.used_bytes / self.total_bytes * 100.0) if self.total_bytes > 0 else 0.0


def build_default_pool_configs(
    total_bytes: int,
    dedicated_ratio: float = 1.0,
    byte_budget: int = 2 * KB_UNIT,
    kb_budget: int = 2 * MB_UNIT,
    mb_budget: int = 2 * GB_UNIT,
    byte_step: int = 1,
    kb_step: int = 1,
    mb_step: int = 1,
) -> list[PoolConfig]:
    """Build linear PoolConfigs targeting 2 KB (Byte), 2 MB (KB), and 2 GB (MB).

    For 4 GB RAM:
      - Byte pool: 1 B, 2 B, 3 B, ... up to 2 KB (63 blocks = 2,016 B)
      - KB pool:   1 KB, 2 KB, 3 KB, ... up to 2 MB (63 blocks = 2,016 KB)
      - MB pool:   1 MB, 2 MB, 3 MB, ... up to 2 GB (63 blocks = 2,016 MB)
      - Shared:    remaining ~2 GB
    """
    # Ensure dedicated pools never starve the shared fallback region on smaller RAM sizes
    max_total_ded = int(total_bytes * 0.75)
    raw_sum = byte_budget + kb_budget + mb_budget
    if raw_sum > max_total_ded and raw_sum > 0:
        scale = max_total_ded / raw_sum
        byte_budget = max(BYTE_UNIT, int(byte_budget * scale))
        kb_budget = max(KB_UNIT, int(kb_budget * scale))
        mb_budget = max(MB_UNIT, int(mb_budget * scale))

    return [
        PoolConfig("byte", BYTE_UNIT, byte_budget, byte_step, 1023, dedicated_ratio),
        PoolConfig("kb", KB_UNIT, kb_budget, kb_step, 1023, dedicated_ratio),
        PoolConfig("mb", MB_UNIT, mb_budget, mb_step, 1023, dedicated_ratio),
    ]


class HierarchicalHybridAllocator:
    """Three-pool (Byte / KB / MB) dedicated linear allocator + shared fallback."""

    name = "Hierarchical Hybrid"

    def __init__(
        self,
        total_bytes: int,
        pool_configs: list[PoolConfig] | None = None,
        shared_strategy: str = "first",
        size_aware: bool = True,
        dedicated_ratio: float = 1.0,
    ):
        if shared_strategy not in ("first", "best", "worst"):
            raise ValueError(f"Unsupported shared strategy: {shared_strategy!r}")
        self.total_bytes = total_bytes
        self.shared_strategy = shared_strategy
        self.size_aware = size_aware
        self.pool_configs = pool_configs or build_default_pool_configs(
            total_bytes, dedicated_ratio=dedicated_ratio
        )

        # Build the three independent dedicated pools sequentially
        pos = 0
        self.pools: dict[str, _DedicatedPool] = {}
        for cfg in self.pool_configs:
            pool = _DedicatedPool(cfg, pos)
            self.pools[cfg.name] = pool
            pos = pool.end_addr

        # All remaining memory forms ONE shared general-purpose region
        self.shared_start = pos
        self.shared_total = max(0, total_bytes - pos)
        self.shared_blocks: list[HBlock] = (
            [HBlock(self.shared_start, self.shared_total, region="shared")]
            if self.shared_total > 0
            else []
        )
        self.shared_used_bytes = 0

        # Active allocation bookkeeping
        self._pid_block: dict[str, HBlock] = {}

        # Instrumentation counters
        self.blocks_inspected = 0
        self.fallback_allocs = 0
        self.splits = 0
        self.merges = 0
        self.compactions = 0
        self.bytes_moved = 0

    def allocate(self, pid: str, size: int) -> HBlock | None:
        if size <= 0:
            raise ValueError("size must be positive")
        if pid in self._pid_block:
            raise ValueError(f"pid {pid} already allocated")

        cat = classify_size(size)
        pool = self.pools[cat]

        # Step 1 & 2: Dedicated pool (exact fit -> linear best fit)
        block, inspected = pool.allocate(pid, size)
        self.blocks_inspected += inspected
        if block is not None:
            self._pid_block[pid] = block
            return block

        # Step 3: Shared general-purpose fallback region
        chosen_idx, shared_inspected = self._choose_shared(size, cat)
        self.blocks_inspected += shared_inspected
        if chosen_idx == -1:
            return None

        chosen = self.shared_blocks[chosen_idx]
        if chosen.size == size:
            chosen.pid = pid
            chosen.req_size = size
            chosen.category = cat
            placed = chosen
        else:
            placed = HBlock(
                start=chosen.start,
                size=size,
                pid=pid,
                req_size=size,
                category=cat,
                region="shared",
            )
            chosen.start += size
            chosen.size -= size
            self.shared_blocks.insert(chosen_idx, placed)
            self.splits += 1

        self.shared_used_bytes += size
        self.fallback_allocs += 1
        self._pid_block[pid] = placed
        return placed

    def _choose_shared(self, size: int, cat: str) -> tuple[int, int]:
        blocks = self.shared_blocks
        n = len(blocks)
        if n == 0:
            return -1, 0

        inspected = 0

        # Size-aware scan direction / adjacency preference (never hard-reserves memory)
        if self.shared_strategy == "first":
            if self.size_aware and cat == "mb":
                indices = range(n - 1, -1, -1)
            elif self.size_aware and cat == "kb":
                mid = n // 2
                indices = list(range(mid, n)) + list(range(mid - 1, -1, -1))
            else:
                indices = range(n)

            first_fit_idx = -1
            for i in indices:
                inspected += 1
                b = blocks[i]
                if b.is_free and b.size >= size:
                    if first_fit_idx == -1:
                        first_fit_idx = i
                    if not self.size_aware or self._adjacent_same_category(i, cat):
                        return i, inspected
                    # Keep checking briefly for a same-category neighbor on small scans
                    if inspected >= 12:
                        return first_fit_idx, inspected
            return first_fit_idx, inspected

        chosen_idx = -1
        chosen_size = 0
        chosen_pref = False
        for i, b in enumerate(blocks):
            inspected += 1
            if not (b.is_free and b.size >= size):
                continue
            pref = self.size_aware and self._adjacent_same_category(i, cat)
            if chosen_idx == -1:
                chosen_idx = i
                chosen_size = b.size
                chosen_pref = pref
            elif self.shared_strategy == "best":
                if (b.size < chosen_size) or (b.size == chosen_size and pref and not chosen_pref):
                    chosen_idx = i
                    chosen_size = b.size
                    chosen_pref = pref
            else:  # worst
                if (b.size > chosen_size) or (b.size == chosen_size and pref and not chosen_pref):
                    chosen_idx = i
                    chosen_size = b.size
                    chosen_pref = pref

        return chosen_idx, inspected

    def _adjacent_same_category(self, idx: int, cat: str) -> bool:
        blocks = self.shared_blocks
        if idx > 0 and not blocks[idx - 1].is_free and blocks[idx - 1].category == cat:
            return True
        if idx + 1 < len(blocks) and not blocks[idx + 1].is_free and blocks[idx + 1].category == cat:
            return True
        return False

    def free(self, pid: str) -> tuple[int, int]:
        block = self._pid_block.pop(pid, None)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        freed = (block.start, block.size)

        if block.region in self.pools:
            self.pools[block.region].free(block)
            return freed

        # Shared general-purpose region: free and coalesce adjacent free blocks
        self.shared_used_bytes -= block.size
        block.pid = None
        block.req_size = 0
        block.category = ""

        merged: list[HBlock] = []
        for b in self.shared_blocks:
            if merged and merged[-1].is_free and b.is_free:
                merged[-1].size += b.size
                self.merges += 1
            else:
                merged.append(b)
        self.shared_blocks = merged
        return freed

    def defrag(self) -> int:
        """Compact ONLY the shared general-purpose region. Dedicated pools never move."""
        used = [b for b in self.shared_blocks if not b.is_free]
        moved = 0
        pos = self.shared_start
        for b in used:
            if b.start != pos:
                moved += b.size
                b.start = pos
            pos += b.size

        new_blocks = list(used)
        if pos < self.total_bytes:
            new_blocks.append(
                HBlock(start=pos, size=self.total_bytes - pos, region="shared")
            )
        self.shared_blocks = new_blocks
        self.compactions += 1
        self.bytes_moved += moved
        return moved

    # ---- Metrics / Queries ----
    def total_used_bytes(self) -> int:
        return sum(p.used_bytes for p in self.pools.values()) + self.shared_used_bytes

    def total_free_bytes(self) -> int:
        return self.total_bytes - self.total_used_bytes()

    def internal_frag_bytes(self) -> int:
        return sum(p.internal_frag_bytes for p in self.pools.values())

    def external_frag_pct(self) -> float:
        """External fragmentation measured across all free blocks (or shared region)."""
        free_sizes = [
            b.size for p in self.pools.values() for b in p.blocks if b.is_free
        ] + [b.size for b in self.shared_blocks if b.is_free]
        total_free = sum(free_sizes)
        if total_free == 0:
            return 0.0
        largest = max(free_sizes)
        return (1.0 - largest / total_free) * 100.0

    def shared_external_frag_pct(self) -> float:
        free_sizes = [b.size for b in self.shared_blocks if b.is_free]
        total_free = sum(free_sizes)
        if total_free == 0:
            return 0.0
        return (1.0 - max(free_sizes) / total_free) * 100.0

    def utilization_pct(self) -> float:
        return (self.total_used_bytes() / self.total_bytes * 100.0) if self.total_bytes > 0 else 0.0

    def shared_utilization_pct(self) -> float:
        return (self.shared_used_bytes / self.shared_total * 100.0) if self.shared_total > 0 else 0.0

    def region_summary(self) -> dict[str, dict[str, float]]:
        out = {}
        for name, p in self.pools.items():
            out[name] = {
                "capacity": p.total_bytes,
                "used": p.used_bytes,
                "free": p.total_bytes - p.used_bytes,
                "util_pct": p.utilization_pct,
                "internal_frag": p.internal_frag_bytes,
                "blocks": len(p.blocks),
                "max_block": p.max_block_size,
            }
        out["shared"] = {
            "capacity": self.shared_total,
            "used": self.shared_used_bytes,
            "free": self.shared_total - self.shared_used_bytes,
            "util_pct": self.shared_utilization_pct(),
            "ext_frag_pct": self.shared_external_frag_pct(),
            "blocks": len(self.shared_blocks),
        }
        return out
