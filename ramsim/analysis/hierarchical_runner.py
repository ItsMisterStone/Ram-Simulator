"""Large-scale single-algorithm runner and workload generator for Hierarchical Hybrid Lab."""
from dataclasses import dataclass
import math
import random
import time

from ramsim.analysis.compare import DefragPolicy, FailedProcess
from ramsim.analysis.workload import ProcessSpec
from ramsim.core.hierarchical import (
    GB_UNIT,
    HBlock,
    HierarchicalHybridAllocator,
    KB_UNIT,
    MB_UNIT,
    build_default_pool_configs,
    classify_size,
)


class FlatInstrumentedAllocator:
    """Flat First Fit / Best Fit allocator with the same metrics interface as HierarchicalHybrid."""

    def __init__(self, total_bytes: int, strategy: str = "first"):
        if strategy not in ("first", "best"):
            raise ValueError(f"Unsupported flat strategy: {strategy!r}")
        self.total_bytes = total_bytes
        self.strategy = strategy
        self.name = "First Fit" if strategy == "first" else "Best Fit"
        self.blocks: list[HBlock] = [HBlock(0, total_bytes, region="shared")]
        self._pid_block: dict[str, HBlock] = {}
        self.used_bytes = 0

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
        chosen_idx = -1
        best_size = 0
        inspected = 0
        for i, b in enumerate(self.blocks):
            inspected += 1
            if b.is_free and b.size >= size:
                if self.strategy == "first":
                    chosen_idx = i
                    break
                if chosen_idx == -1 or b.size < best_size:
                    chosen_idx = i
                    best_size = b.size

        self.blocks_inspected += inspected
        if chosen_idx == -1:
            return None

        chosen = self.blocks[chosen_idx]
        if chosen.size == size:
            chosen.pid = pid
            chosen.req_size = size
            chosen.category = cat
            placed = chosen
        else:
            placed = HBlock(chosen.start, size, pid, req_size=size, category=cat, region="shared")
            chosen.start += size
            chosen.size -= size
            self.blocks.insert(chosen_idx, placed)
            self.splits += 1

        self.used_bytes += size
        self._pid_block[pid] = placed
        return placed

    def free(self, pid: str) -> tuple[int, int]:
        block = self._pid_block.pop(pid, None)
        if block is None:
            raise KeyError(f"pid {pid} not found")
        freed = (block.start, block.size)
        self.used_bytes -= block.size
        block.pid = None
        block.req_size = 0
        block.category = ""

        merged: list[HBlock] = []
        for b in self.blocks:
            if merged and merged[-1].is_free and b.is_free:
                merged[-1].size += b.size
                self.merges += 1
            else:
                merged.append(b)
        self.blocks = merged
        return freed

    def defrag(self) -> int:
        used = [b for b in self.blocks if not b.is_free]
        moved = 0
        pos = 0
        for b in used:
            if b.start != pos:
                moved += b.size
                b.start = pos
            pos += b.size
        new_blocks = list(used)
        if pos < self.total_bytes:
            new_blocks.append(HBlock(pos, self.total_bytes - pos, region="shared"))
        self.blocks = new_blocks
        self.compactions += 1
        self.bytes_moved += moved
        return moved

    def total_used_bytes(self) -> int:
        return self.used_bytes

    def total_free_bytes(self) -> int:
        return self.total_bytes - self.used_bytes

    def internal_frag_bytes(self) -> int:
        return 0

    def external_frag_pct(self) -> float:
        free_sizes = [b.size for b in self.blocks if b.is_free]
        total_free = sum(free_sizes)
        if total_free == 0:
            return 0.0
        return (1.0 - max(free_sizes) / total_free) * 100.0

    def utilization_pct(self) -> float:
        return (self.used_bytes / self.total_bytes * 100.0) if self.total_bytes > 0 else 0.0

    def region_summary(self) -> dict[str, dict[str, float]]:
        return {
            "shared": {
                "capacity": self.total_bytes,
                "used": self.used_bytes,
                "free": self.total_free_bytes(),
                "util_pct": self.utilization_pct(),
                "ext_frag_pct": self.external_frag_pct(),
                "blocks": len(self.blocks),
            }
        }


@dataclass(frozen=True)
class LargeScaleStats:
    algorithm: str
    total_bytes: int
    requests: int
    completed: int
    active: int
    failures: int
    recovered: int
    success_rate: float
    failure_rate: float
    total_util_pct: float
    byte_pool_util_pct: float | None
    kb_pool_util_pct: float | None
    mb_pool_util_pct: float | None
    shared_util_pct: float | None
    internal_frag_bytes: int
    internal_frag_pct: float
    external_frag_pct: float
    avg_alloc_us: float
    avg_blocks_inspected: float
    fallback_allocs: int
    splits: int
    merges: int
    compactions: int
    bytes_moved: int


def generate_large_workload(
    seed: int,
    num_ticks: int = 500,
    arrivals_per_tick: int = 4,
    min_lifetime: int = 1,
    max_lifetime: int = 200,
    min_size_bytes: int = 1,
    max_size_bytes: int = 100 * MB_UNIT,
    distribution: str = "realistic",
    lifetime_mode: str = "realistic",
) -> list[list[ProcessSpec]]:
    """Generate a random workload between `min_size_bytes` and `max_size_bytes`.

    distribution:
      - 'realistic': heavy-tailed OS mix (~70% Byte, ~25% KB, ~5% MB), log-skewed per tier
      - 'log_uniform': spreads requests evenly across orders of magnitude (B, KB, MB)
      - 'uniform': flat linear sampling (heavily favors the largest unit)
    lifetime_mode:
      - 'realistic': short-lived small objects, medium KB buffers, longer-lived MB objects
        plus occasional long-lived pinned allocations
      - 'uniform': flat randint(min_lifetime, max_lifetime)
    """
    if min_size_bytes <= 0 or max_size_bytes < min_size_bytes:
        raise ValueError("Invalid byte size range")
    rng = random.Random(seed)
    log_min = math.log(min_size_bytes)
    log_max = math.log(max_size_bytes)

    # Precompute active tiers for 'realistic' distribution respecting [min, max]
    tiers: list[tuple[float, float, float, int, int]] = []
    if distribution == "realistic":
        raw_tiers = [
            (0.70, min_size_bytes, min(max_size_bytes, KB_UNIT - 1)),
            (0.25, max(min_size_bytes, KB_UNIT), min(max_size_bytes, MB_UNIT - 1)),
            (0.05, max(min_size_bytes, MB_UNIT), max_size_bytes),
        ]
        active = [(w, lo, hi) for w, lo, hi in raw_tiers if lo <= hi]
        total_w = sum(w for w, _, _ in active)
        cum = 0.0
        for w, lo, hi in active:
            cum += w / total_w
            tiers.append((cum, math.log(lo), math.log(hi), lo, hi))

    schedule: list[list[ProcessSpec]] = []
    next_id = 1
    for tick in range(1, num_ticks + 1):
        tick_arrivals: list[ProcessSpec] = []
        for _ in range(arrivals_per_tick):
            if distribution == "realistic" and tiers:
                r = rng.random()
                for cum, llo, lhi, lo, hi in tiers:
                    if r <= cum or cum >= 1.0 - 1e-12:
                        if hi > lo:
                            size = max(lo, min(hi, int(round(math.exp(rng.uniform(llo, lhi))))))
                        else:
                            size = lo
                        break
            elif distribution == "log_uniform" and max_size_bytes > min_size_bytes:
                raw = math.exp(rng.uniform(log_min, log_max))
                size = max(min_size_bytes, min(max_size_bytes, int(round(raw))))
            else:
                size = rng.randint(min_size_bytes, max_size_bytes)
            if lifetime_mode == "realistic" and max_lifetime > min_lifetime:
                span = max_lifetime - min_lifetime
                cat = classify_size(size)
                if cat == "byte":
                    if rng.random() < 0.05:  # occasional long-lived struct
                        frac = 0.70 + 0.30 * rng.random()
                    else:
                        frac = 0.40 * (rng.random() ** 2.5)
                elif cat == "kb":
                    if rng.random() < 0.08:  # occasional cache/buffer
                        frac = 0.70 + 0.30 * rng.random()
                    else:
                        frac = 0.75 * (rng.random() ** 1.5)
                else:  # mb: longer-lived heaps/tabs/assets
                    frac = 0.35 + 0.65 * rng.random()
                life = max(min_lifetime, min(max_lifetime, min_lifetime + int(round(frac * span))))
            else:
                life = rng.randint(min_lifetime, max_lifetime)
            tick_arrivals.append(ProcessSpec(tick, f"P{next_id}", size, life))
            next_id += 1
        schedule.append(tick_arrivals)
    return schedule


class LargeScaleRunner:
    """Runs one algorithm ('hierarchical', 'first', or 'best') on a large-scale workload."""

    def __init__(
        self,
        algorithm: str,
        total_bytes: int,
        policy: DefragPolicy | None = None,
        shared_strategy: str = "first",
        size_aware: bool = True,
        dedicated_ratio: float = 1.0,
        byte_budget: int = 2 * KB_UNIT,
        kb_budget: int = 2 * MB_UNIT,
        mb_budget: int = 2 * GB_UNIT,
    ):
        self.algorithm_key = algorithm
        self.total_bytes = total_bytes
        self.policy = policy or DefragPolicy()

        if algorithm == "hierarchical":
            configs = build_default_pool_configs(
                total_bytes,
                dedicated_ratio=dedicated_ratio,
                byte_budget=byte_budget,
                kb_budget=kb_budget,
                mb_budget=mb_budget,
            )
            self.allocator: HierarchicalHybridAllocator | FlatInstrumentedAllocator = (
                HierarchicalHybridAllocator(
                    total_bytes=total_bytes,
                    pool_configs=configs,
                    shared_strategy=shared_strategy,
                    size_aware=size_aware,
                    dedicated_ratio=dedicated_ratio,
                )
            )
        elif algorithm in ("first", "best"):
            self.allocator = FlatInstrumentedAllocator(total_bytes, strategy=algorithm)
        else:
            raise ValueError(f"Unsupported algorithm: {algorithm!r}")

        self.active_processes: dict[str, int] = {}
        self.failed_processes: list[FailedProcess] = []
        self.requests = 0
        self.alloc_attempts = 0
        self.alloc_ns = 0
        self.completed = 0
        self.failures = 0
        self.recovered = 0
        self.ticks_done = 0

    def _timed_alloc(self, pid: str, size: int) -> HBlock | None:
        self.alloc_attempts += 1
        t0 = time.perf_counter_ns()
        block = self.allocator.allocate(pid, size)
        self.alloc_ns += time.perf_counter_ns() - t0
        return block

    def step_tick(self, tick_num: int, arrivals: list[ProcessSpec]) -> None:
        # 1. Free completed processes
        expired = []
        for pid in list(self.active_processes):
            self.active_processes[pid] -= 1
            if self.active_processes[pid] <= 0:
                expired.append(pid)
        for pid in expired:
            self.allocator.free(pid)
            del self.active_processes[pid]
            self.completed += 1

        # 2. Allocate arriving processes
        for spec in arrivals:
            self.requests += 1
            block = self._timed_alloc(spec.pid, spec.size)
            if block is not None:
                self.active_processes[spec.pid] = spec.lifetime
                continue

            if self.allocator.total_free_bytes() >= spec.size:
                if self.policy.mode == "on_fail":
                    self.allocator.defrag()
                    retry = self._timed_alloc(spec.pid, spec.size)
                    if retry is not None:
                        self.recovered += 1
                        self.active_processes[spec.pid] = spec.lifetime
                        continue
                reason = "External fragmentation"
            else:
                reason = "Insufficient total RAM"

            self.failures += 1
            self.failed_processes.append(
                FailedProcess(tick_num, spec.pid, spec.size, spec.lifetime, reason)
            )

        # 3. Periodic / threshold defragmentation
        if self.policy.mode == "every_n" and self.policy.interval > 0:
            if tick_num % self.policy.interval == 0:
                self.allocator.defrag()
        elif self.policy.mode == "threshold":
            if self.allocator.external_frag_pct() >= self.policy.threshold:
                self.allocator.defrag()

        self.ticks_done += 1

    def get_stats(self) -> LargeScaleStats:
        alloc = self.allocator
        regions = alloc.region_summary()
        total_used = alloc.total_used_bytes()
        int_frag = alloc.internal_frag_bytes()
        int_frag_pct = (int_frag / total_used * 100.0) if total_used > 0 else 0.0
        succ_rate = ((self.requests - self.failures) / self.requests * 100.0) if self.requests else 0.0
        fail_rate = (self.failures / self.requests * 100.0) if self.requests else 0.0
        avg_alloc_us = (self.alloc_ns / self.alloc_attempts / 1000.0) if self.alloc_attempts else 0.0
        avg_inspected = (alloc.blocks_inspected / self.alloc_attempts) if self.alloc_attempts else 0.0

        return LargeScaleStats(
            algorithm=alloc.name,
            total_bytes=self.total_bytes,
            requests=self.requests,
            completed=self.completed,
            active=len(self.active_processes),
            failures=self.failures,
            recovered=self.recovered,
            success_rate=succ_rate,
            failure_rate=fail_rate,
            total_util_pct=alloc.utilization_pct(),
            byte_pool_util_pct=regions["byte"]["util_pct"] if "byte" in regions else None,
            kb_pool_util_pct=regions["kb"]["util_pct"] if "kb" in regions else None,
            mb_pool_util_pct=regions["mb"]["util_pct"] if "mb" in regions else None,
            shared_util_pct=regions["shared"]["util_pct"] if "shared" in regions else None,
            internal_frag_bytes=int_frag,
            internal_frag_pct=int_frag_pct,
            external_frag_pct=alloc.external_frag_pct(),
            avg_alloc_us=avg_alloc_us,
            avg_blocks_inspected=avg_inspected,
            fallback_allocs=alloc.fallback_allocs,
            splits=alloc.splits,
            merges=alloc.merges,
            compactions=alloc.compactions,
            bytes_moved=alloc.bytes_moved,
        )
