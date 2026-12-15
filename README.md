# RAM Allocation & Fragmentation Simulator

An interactive desktop simulator for comparing contiguous RAM allocation algorithms side-by-side under configurable workloads and defragmentation policies.

## Launch the App

```bash
python -m ramsim
```

*(You can also run `python -m ramsim.gui.app`.)*

## What You Can Do in the GUI

1. **Configure Memory & Workload**: Set total memory size, number of operations, maximum process size, allocation probability, and random seed.
2. **Choose Algorithms & Defragmentation**: Toggle **First Fit**, **Best Fit**, and **Worst Fit** to compare them on the exact same workload, and choose when defragmentation (compaction) runs:
   - **Off (no defrag)**
   - **Every N ops**
   - **When Frag >= X%**
   - **On Alloc Fail** (compact when an allocation fails despite enough total free RAM)
3. **Watch Live & Compare**: Run animated (Slow / Medium / Fast), instant, or step-by-step to watch each algorithm's physical memory bar evolve in real time, then review the side-by-side performance table and plain-English takeaways (reliability, space utilization, fragmentation, defrag cost, and execution speed).

## Adding Custom or Hybrid Algorithms

Subclass `Allocator` in `ramsim/core/allocators.py`, implement `choose(self, mem, size)` (and optionally `reset(self)` for stateful/hybrid strategies), and register an instance in `ALLOCATORS`. It will automatically appear in the GUI and CLI comparison tools.

## CLI Comparison

You can also run a quick terminal comparison:

```bash
python -m ramsim.analysis.compare --seed 1 --ops 300 --memory 1024 --defrag-every 50
```

## Running Tests

```bash
pytest
```
