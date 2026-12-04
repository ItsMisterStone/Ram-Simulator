import argparse
from dataclasses import dataclass

from ramsim.analysis.workload import generate_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import ALLOCATORS
from ramsim.core.simulator import Simulator


@dataclass(frozen=True)
class RunResult:
    strategy: str
    requests: int
    failures: int
    success_rate: float
    avg_utilization: float      # averaged over every operation
    avg_fragmentation: float    # averaged over every operation
    max_fragmentation: float
    units_moved: int            # total data moved by defragmentation


def run_workload(strategy: str, ops, total_size: int = TOTAL_MEMORY) -> RunResult:
    allocator = ALLOCATORS[strategy]
    sim = Simulator(allocator, total_size)
    util_sum = frag_sum = frag_max = 0.0
    for op in ops:
        sim.run_ops([op])
        s = sim.stats()
        util_sum += s.utilization_pct
        frag_sum += s.fragmentation_pct
        frag_max = max(frag_max, s.fragmentation_pct)
    n = len(ops)
    return RunResult(
        strategy=allocator.name,
        requests=sim.requests,
        failures=sim.failures,
        success_rate=sim.success_rate,
        avg_utilization=util_sum / n if n else 0.0,
        avg_fragmentation=frag_sum / n if n else 0.0,
        max_fragmentation=frag_max,
        units_moved=sum(e.size for e in sim.log if e.op == "DEFRAG"),
    )


def compare_strategies(ops, total_size: int = TOTAL_MEMORY,
                       strategies=("first", "best", "worst")) -> list[RunResult]:
    """Replay the SAME operation list under each strategy."""
    return [run_workload(s, ops, total_size) for s in strategies]


def format_table(results: list[RunResult]) -> str:
    header = (f"{'Strategy':<11}{'Requests':>9}{'Failed':>8}{'Success%':>10}"
              f"{'AvgUtil%':>10}{'AvgFrag%':>10}{'MaxFrag%':>10}{'Moved':>8}")
    lines = [header, "-" * len(header)]
    for r in results:
        lines.append(f"{r.strategy:<11}{r.requests:>9}{r.failures:>8}{r.success_rate:>10.1f}"
                     f"{r.avg_utilization:>10.1f}{r.avg_fragmentation:>10.1f}"
                     f"{r.max_fragmentation:>10.1f}{r.units_moved:>8}")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Compare allocation strategies on one workload.")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--ops", type=int, default=300)
    p.add_argument("--max-size", type=int, default=100)
    p.add_argument("--defrag-every", type=int, default=0)
    p.add_argument("--memory", type=int, default=TOTAL_MEMORY)
    a = p.parse_args()
    ops = generate_workload(a.seed, a.ops, a.max_size, defrag_every=a.defrag_every)
    print(format_table(compare_strategies(ops, a.memory)))


if __name__ == "__main__":
    main()