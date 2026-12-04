"""Generate test vectors for the Verilog controller from the Python model.

Only First Fit, and no DEFRAG, because the hardware controller has neither
other strategies nor compaction.
"""
import argparse
import os

from ramsim.analysis.workload import generate_workload
# Reuse the two helpers from the GUI so any fix you made there applies here.
from ramsim.gui.app import get_snapshot, make_simulator

TABLE_SLOTS = 64  # must match parameter N in hdl/alloc_ctrl.v


def pid_number(pid):
    """'P12' -> 12. Hardware pids must be >= 1 (0 means 'free block')."""
    digits = "".join(ch for ch in str(pid) if ch.isdigit())
    if not digits or int(digits) == 0:
        raise ValueError(f"pid {pid!r} has no usable number (need >= 1)")
    return int(digits)


def build_vectors(seed, num_ops=300, max_size=100, alloc_prob=0.6):
    """Return (vectors, max_blocks).

    Each vector is (kind, pid_number, size, ok, addr). For FREE, size is 0
    and addr is the start of the freed block. On failure ok=0 and addr=0.
    """
    sim = make_simulator("first")
    ops = generate_workload(seed, num_ops=num_ops, max_size=max_size,
                            alloc_prob=alloc_prob, defrag_every=0)
    vectors = []
    max_blocks = 0
    for op in ops:
        kind = op[0]
        if kind == "ALLOC":
            _, pid, size = op
            addr = sim.alloc(pid, size)
            if addr is None:
                vectors.append(("ALLOC", pid_number(pid), size, 0, 0))
            else:
                vectors.append(("ALLOC", pid_number(pid), size, 1, addr))
        elif kind == "FREE":
            pid = op[1]
            start = next((s for s, _size, p in get_snapshot(sim) if p == pid), None)
            if start is None:
                continue  # not running: Python skips it, so skip it here too
            sim.free(pid)
            vectors.append(("FREE", pid_number(pid), 0, 1, start))
        # anything else (DEFRAG) is not sent to the hardware
        max_blocks = max(max_blocks, len(get_snapshot(sim)))
    return vectors, max_blocks


def write_vectors(vectors, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    paths = {
        "in": os.path.join(out_dir, "vectors_in.txt"),
        "expected": os.path.join(out_dir, "vectors_expected.txt"),
        "readable": os.path.join(out_dir, "vectors_readable.txt"),
    }
    # newline="\n" keeps Windows from adding \r, which Verilog's $fscanf may not like
    with open(paths["in"], "w", newline="\n") as f_in, \
         open(paths["expected"], "w", newline="\n") as f_exp, \
         open(paths["readable"], "w", newline="\n") as f_txt:
        for kind, pid, size, ok, addr in vectors:
            f_in.write(f"{0 if kind == 'ALLOC' else 1} {pid} {size}\n")
            f_exp.write(f"{ok} {addr}\n")
            result = str(addr) if ok else "FAIL"
            if kind == "ALLOC":
                f_txt.write(f"ALLOC {pid} {size} -> {result}\n")
            else:
                f_txt.write(f"FREE {pid} -> {result}\n")
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate hardware test vectors.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--ops", type=int, default=300)
    parser.add_argument("--out-dir", default="hdl")
    args = parser.parse_args(argv)

    vectors, max_blocks = build_vectors(args.seed, num_ops=args.ops)
    write_vectors(vectors, args.out_dir)
    print(f"Wrote {len(vectors)} vectors to {args.out_dir}/ "
          f"(max {max_blocks} blocks at once, hardware table has {TABLE_SLOTS} slots)")
    if max_blocks > TABLE_SLOTS:
        print("WARNING: workload needs more blocks than the hardware table holds; "
              "increase N in alloc_ctrl.v before comparing.")


if __name__ == "__main__":
    main()