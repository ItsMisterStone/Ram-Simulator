import argparse
from dataclasses import dataclass

from ramsim.analysis.workload import generate_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import create_allocator
from ramsim.core.simulator import Simulator


@dataclass(frozen=True)
class DefragPolicy:
    """Controls when automatic defragmentation (compaction) runs.

    mode:
      - "off": never defrag automatically
      - "every_n": defrag after every `interval` operations
      - "threshold": defrag whenever external fragmentation >= `threshold` %
      - "on_fail": defrag when an allocation fails despite enough total free space
    """

    mode: str = "off"
    interval: int = 50
    threshold: float = 50.0


@dataclass(frozen=True)
class RunResult:
    strategy_key: str
    strategy: str
    requests: int
    failures: int
    success_rate: float
    avg_utilization: float      # averaged over every operation
    avg_fragmentation: float    # averaged over every operation
    max_fragmentation: float
    defrags: int
    units_moved: int            # total data moved by defragmentation
    elapsed_ms: float           # time spent in allocator/free/defrag


def step_operation(
    sim: Simulator,
    op: tuple,
    step_num: int,
    policy: DefragPolicy | None = None,
) -> None:
    """Execute one workload operation on `sim` and apply `policy` if needed."""
    sim.run_ops([op])
    if policy is None or policy.mode == "off":
        return

    if policy.mode == "every_n" and policy.interval > 0:
        if step_num % policy.interval == 0:
            sim.defrag()
    elif policy.mode == "threshold":
        if sim.stats().fragmentation_pct >= policy.threshold:
            sim.defrag()
    elif policy.mode == "on_fail" and op[0] == "ALLOC":
        last = sim.log[-1] if sim.log else None
        if last is not None and last.op == "ALLOC" and last.start is None:
            if sim.stats().free >= op[2]:
                sim.defrag()


def run_workload(
    strategy: str,
    ops: list[tuple],
    total_size: int = TOTAL_MEMORY,
    policy: DefragPolicy | None = None,
) -> RunResult:
    allocator = create_allocator(strategy)
    sim = Simulator(allocator, total_size)
    util_sum = frag_sum = frag_max = 0.0
    for idx, op in enumerate(ops, start=1):
        step_operation(sim, op, idx, policy)
        s = sim.stats()
        util_sum += s.utilization_pct
        frag_sum += s.fragmentation_pct
        frag_max = max(frag_max, s.fragmentation_pct)
    n = len(ops)
    return RunResult(
        strategy_key=strategy,
        strategy=allocator.name,
        requests=sim.requests,
        failures=sim.failures,
        success_rate=sim.success_rate,
        avg_utilization=util_sum / n if n else 0.0,
        avg_fragmentation=frag_sum / n if n else 0.0,
        max_fragmentation=frag_max,
        defrags=sim.defrag_count,
        units_moved=sim.units_moved,
        elapsed_ms=sim.elapsed_ms,
    )


def compare_strategies(
    ops: list[tuple],
    total_size: int = TOTAL_MEMORY,
    strategies: tuple[str, ...] | list[str] = ("first", "best", "worst"),
    policy: DefragPolicy | None = None,
) -> list[RunResult]:
    """Replay the SAME operation list under each strategy."""
    return [run_workload(s, ops, total_size, policy) for s in strategies]


def summarize_comparison(results: list[RunResult]) -> list[str]:
    """Generate plain-English takeaways comparing the tested algorithms."""
    if not results:
        return ["Select at least one algorithm and run a simulation to see results."]
    if len(results) == 1:
        r = results[0]
        return [
            f"{r.strategy}: {r.success_rate:.1f}% requests succeeded "
            f"({r.failures} failed), avg utilization {r.avg_utilization:.1f}%, "
            f"avg fragmentation {r.avg_fragmentation:.1f}%, "
            f"ran in {r.elapsed_ms:.2f} ms."
        ]

    best_success = max(results, key=lambda r: (r.success_rate, r.avg_utilization))
    best_util = max(results, key=lambda r: r.avg_utilization)
    lowest_frag = min(results, key=lambda r: r.avg_fragmentation)
    fastest = min(results, key=lambda r: r.elapsed_ms)

    lines = [
        f"Most reliable (highest success rate): {best_success.strategy} "
        f"({best_success.success_rate:.1f}%, {best_success.failures} failed).",
        f"Best space usage (avg utilization): {best_util.strategy} "
        f"({best_util.avg_utilization:.1f}%).",
        f"Least fragmented (avg fragmentation): {lowest_frag.strategy} "
        f"({lowest_frag.avg_fragmentation:.1f}%).",
        f"Fastest execution: {fastest.strategy} ({fastest.elapsed_ms:.2f} ms).",
    ]
    total_defrags = sum(r.defrags for r in results)
    if total_defrags > 0:
        least_moved = min(results, key=lambda r: r.units_moved)
        lines.append(
            f"Defragmentation ran {total_defrags} times total; "
            f"{least_moved.strategy} moved the least data ({least_moved.units_moved} units)."
        )
    return lines


def format_table(results: list[RunResult]) -> str:
    header = (
        f"{'Strategy':<11}{'Requests':>9}{'Failed':>8}{'Success%':>10}"
        f"{'AvgUtil%':>10}{'AvgFrag%':>10}{'MaxFrag%':>10}"
        f"{'Defrags':>9}{'Moved':>8}{'Time(ms)':>10}"
    )
    lines = [header, "-" * len(header)]
    for r in results:
        lines.append(
            f"{r.strategy:<11}{r.requests:>9}{r.failures:>8}{r.success_rate:>10.1f}"
            f"{r.avg_utilization:>10.1f}{r.avg_fragmentation:>10.1f}"
            f"{r.max_fragmentation:>10.1f}{r.defrags:>9}{r.units_moved:>8}"
            f"{r.elapsed_ms:>10.2f}"
        )
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Compare allocation strategies on one workload.")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--ops", type=int, default=300)
    p.add_argument("--max-size", type=int, default=100)
    p.add_argument("--defrag-every", type=int, default=0)
    p.add_argument("--memory", type=int, default=TOTAL_MEMORY)
    a = p.parse_args()
    ops = generate_workload(a.seed, a.ops, a.max_size)
    policy = DefragPolicy(mode="every_n", interval=a.defrag_every) if a.defrag_every > 0 else DefragPolicy()
    print(format_table(compare_strategies(ops, a.memory, policy=policy)))


if __name__ == "__main__":
    main()
