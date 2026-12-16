import argparse
from dataclasses import dataclass

from ramsim.analysis.workload import ProcessSpec, generate_process_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import ALLOCATORS, create_allocator
from ramsim.core.simulator import Simulator


@dataclass(frozen=True)
class DefragPolicy:
    """Controls when automatic defragmentation (compaction) runs.

    mode:
      - "off": never defrag automatically
      - "every_n": defrag after every `interval` ticks
      - "threshold": defrag whenever external fragmentation >= `threshold` %
      - "on_fail": defrag + retry when an allocation fails due to fragmentation
    """

    mode: str = "off"
    interval: int = 50
    threshold: float = 50.0


@dataclass(frozen=True)
class FailedProcess:
    tick: int
    pid: str
    size: int
    lifetime: int
    reason: str


@dataclass(frozen=True)
class RunResult:
    strategy_key: str
    strategy: str
    requests: int               # total process arrivals
    completed: int              # allocated and finished full lifetime
    active: int                 # still running at end of simulation
    failures: int               # permanently failed requests
    recovered: int              # failed initially, succeeded after defrag + retry
    success_rate: float
    avg_utilization: float      # averaged over every tick
    avg_fragmentation: float    # averaged over every tick
    max_fragmentation: float
    defrags: int
    units_moved: int            # total data moved by defragmentation
    avg_alloc_us: float         # average microseconds per allocation attempt
    elapsed_ms: float           # total time spent in allocator/free/defrag


class LifecycleRunner:
    """Runs a tick-based process lifecycle simulation for one allocator."""

    def __init__(self, strategy_key: str, total_size: int = TOTAL_MEMORY,
                 policy: DefragPolicy | None = None,
                 allocator_kwargs: dict | None = None):
        self.key = strategy_key
        self.policy = policy or DefragPolicy()
        self.sim = Simulator(
            create_allocator(strategy_key, **(allocator_kwargs or {})), total_size
        )
        self.active_processes: dict[str, int] = {}   # pid -> remaining ticks
        self.failed_processes: list[FailedProcess] = []
        self.completed = 0
        self.recovered = 0
        self.util_sum = 0.0
        self.frag_sum = 0.0
        self.frag_max = 0.0
        self.ticks_done = 0

    def step_tick(self, tick_num: int, arrivals: list[ProcessSpec]) -> None:
        # 1. Advance lifetimes and free completed processes
        expired = []
        for pid in list(self.active_processes):
            self.active_processes[pid] -= 1
            if self.active_processes[pid] <= 0:
                expired.append(pid)
        for pid in expired:
            self.sim.free(pid)
            del self.active_processes[pid]
            self.completed += 1

        # 2. Handle arriving processes
        for spec in arrivals:
            block = self.sim.alloc(spec.pid, spec.size)
            if block is not None:
                self.active_processes[spec.pid] = spec.lifetime
                continue

            total_free = self.sim.stats().free
            if total_free >= spec.size:
                if self.policy.mode == "on_fail":
                    self.sim.defrag()
                    retry = self.sim.alloc(spec.pid, spec.size, count_request=False)
                    if retry is not None:
                        self.sim.failures -= 1
                        self.recovered += 1
                        self.active_processes[spec.pid] = spec.lifetime
                        continue
                reason = "External fragmentation"
            else:
                reason = "Insufficient total RAM"

            self.failed_processes.append(
                FailedProcess(
                    tick=tick_num,
                    pid=spec.pid,
                    size=spec.size,
                    lifetime=spec.lifetime,
                    reason=reason,
                )
            )

        # 3. Periodic / threshold defragmentation
        if self.policy.mode == "every_n" and self.policy.interval > 0:
            if tick_num % self.policy.interval == 0:
                self.sim.defrag()
        elif self.policy.mode == "threshold":
            if self.sim.stats().fragmentation_pct >= self.policy.threshold:
                self.sim.defrag()

        # 4. Sample tick statistics
        st = self.sim.stats()
        self.util_sum += st.utilization_pct
        self.frag_sum += st.fragmentation_pct
        self.frag_max = max(self.frag_max, st.fragmentation_pct)
        self.ticks_done += 1

    def to_result(self) -> RunResult:
        n = self.ticks_done
        return RunResult(
            strategy_key=self.key,
            strategy=self.sim.allocator.name,
            requests=self.sim.requests,
            completed=self.completed,
            active=len(self.active_processes),
            failures=self.sim.failures,
            recovered=self.recovered,
            success_rate=self.sim.success_rate,
            avg_utilization=self.util_sum / n if n else 0.0,
            avg_fragmentation=self.frag_sum / n if n else 0.0,
            max_fragmentation=self.frag_max,
            defrags=self.sim.defrag_count,
            units_moved=self.sim.units_moved,
            avg_alloc_us=self.sim.avg_alloc_us,
            elapsed_ms=self.sim.elapsed_ms,
        )


def run_workload(
    strategy: str,
    schedule: list[list[ProcessSpec]],
    total_size: int = TOTAL_MEMORY,
    policy: DefragPolicy | None = None,
    allocator_kwargs: dict | None = None,
) -> RunResult:
    runner = LifecycleRunner(strategy, total_size, policy, allocator_kwargs)
    for tick_num, arrivals in enumerate(schedule, start=1):
        runner.step_tick(tick_num, arrivals)
    return runner.to_result()


def compare_strategies(
    schedule: list[list[ProcessSpec]],
    total_size: int = TOTAL_MEMORY,
    strategies: tuple[str, ...] | list[str] | None = None,
    policy: DefragPolicy | None = None,
    hybrid_kwargs: dict | None = None,
) -> list[RunResult]:
    """Replay the SAME process arrival schedule under each strategy."""
    if strategies is None:
        strategies = tuple(ALLOCATORS.keys())
    return [
        run_workload(
            s,
            schedule,
            total_size,
            policy,
            allocator_kwargs=hybrid_kwargs if s == "hybrid" else None,
        )
        for s in strategies
    ]


def summarize_comparison(results: list[RunResult]) -> list[str]:
    """Generate plain-English takeaways comparing the tested algorithms."""
    if not results:
        return ["Select at least one algorithm and run a simulation to see results."]
    if len(results) == 1:
        r = results[0]
        return [
            f"{r.strategy}: {r.completed}/{r.requests} processes completed "
            f"({r.success_rate:.1f}% alloc success, {r.failures} failed, "
            f"{r.recovered} recovered), avg utilization {r.avg_utilization:.1f}%, "
            f"avg alloc {r.avg_alloc_us:.2f} µs."
        ]

    best_success = max(results, key=lambda r: (r.success_rate, r.completed, r.avg_utilization))
    best_util = max(results, key=lambda r: r.avg_utilization)
    lowest_frag = min(results, key=lambda r: r.avg_fragmentation)
    fastest = min(results, key=lambda r: r.avg_alloc_us)

    lines = [
        f"Most reliable: {best_success.strategy} "
        f"({best_success.success_rate:.1f}% success, {best_success.completed} completed, "
        f"{best_success.failures} failed).",
        f"Best space usage (avg utilization): {best_util.strategy} "
        f"({best_util.avg_utilization:.1f}%).",
        f"Least fragmented (avg fragmentation): {lowest_frag.strategy} "
        f"({lowest_frag.avg_fragmentation:.1f}%).",
        f"Fastest per-allocation speed: {fastest.strategy} ({fastest.avg_alloc_us:.2f} µs/alloc).",
    ]
    total_defrags = sum(r.defrags for r in results)
    total_recovered = sum(r.recovered for r in results)
    if total_defrags > 0:
        least_moved = min(results, key=lambda r: r.units_moved)
        extra = f", recovering {total_recovered} failed request(s)" if total_recovered else ""
        lines.append(
            f"Defragmentation ran {total_defrags} times total{extra}; "
            f"{least_moved.strategy} moved the least data ({least_moved.units_moved} units)."
        )
    return lines


def format_table(results: list[RunResult]) -> str:
    header = (
        f"{'Strategy':<11}{'Arrivals':>9}{'Done':>7}{'Active':>7}{'Fail':>6}"
        f"{'Recov':>7}{'Success%':>10}{'AvgUtil%':>10}{'AvgFrag%':>10}"
        f"{'Defrags':>8}{'Alloc(us)':>11}"
    )
    lines = [header, "-" * len(header)]
    for r in results:
        lines.append(
            f"{r.strategy:<11}{r.requests:>9}{r.completed:>7}{r.active:>7}"
            f"{r.failures:>6}{r.recovered:>7}{r.success_rate:>10.1f}"
            f"{r.avg_utilization:>10.1f}{r.avg_fragmentation:>10.1f}"
            f"{r.defrags:>8}{r.avg_alloc_us:>11.2f}"
        )
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Compare allocation strategies on one lifecycle workload.")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--ticks", type=int, default=300)
    p.add_argument("--max-size", type=int, default=120)
    p.add_argument("--defrag-every", type=int, default=0)
    p.add_argument("--recover-on-fail", action="store_true")
    p.add_argument("--memory", type=int, default=TOTAL_MEMORY)
    a = p.parse_args()
    schedule = generate_process_workload(a.seed, a.ticks, a.max_size)
    if a.recover_on_fail:
        policy = DefragPolicy(mode="on_fail")
    elif a.defrag_every > 0:
        policy = DefragPolicy(mode="every_n", interval=a.defrag_every)
    else:
        policy = DefragPolicy()
    print(format_table(compare_strategies(schedule, a.memory, policy=policy)))


if __name__ == "__main__":
    main()
