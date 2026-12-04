"""Compare ModelSim results (hw_results.txt) with the Python model."""
import argparse
import os
import sys


def read_pairs(path):
    """Read lines 'ok addr' into [(ok, addr)]."""
    pairs = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if parts:
                pairs.append((int(parts[0]), int(parts[1])))
    return pairs


def find_mismatches(expected, actual):
    """Return [(index, expected_pair, actual_pair)] where decisions differ.

    The address only matters when the request succeeded.
    """
    bad = []
    for i, (e, a) in enumerate(zip(expected, actual)):
        same_ok = e[0] == a[0]
        same_addr = e[0] == 0 or e[1] == a[1]
        if not (same_ok and same_addr):
            bad.append((i, e, a))
    return bad


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare SW and HW results.")
    parser.add_argument("--dir", default="hdl")
    args = parser.parse_args(argv)

    in_path = os.path.join(args.dir, "vectors_in.txt")
    exp_path = os.path.join(args.dir, "vectors_expected.txt")
    hw_path = os.path.join(args.dir, "hw_results.txt")
    txt_path = os.path.join(args.dir, "vectors_readable.txt")

    if not os.path.exists(hw_path):
        print("hw_results.txt not found. Run run_vectors.do in ModelSim first.")
        return 2
    if os.path.getmtime(hw_path) < os.path.getmtime(in_path):
        print("hw_results.txt is older than the vectors. Re-run run_vectors.do in ModelSim.")
        return 2

    expected = read_pairs(exp_path)
    actual = read_pairs(hw_path)
    if len(expected) != len(actual):
        print(f"Length differs: Python has {len(expected)} results, "
              f"hardware produced {len(actual)}.")
        return 1

    with open(txt_path) as f:
        readable = [line.strip() for line in f if line.strip()]

    bad = find_mismatches(expected, actual)
    print(f"{len(expected)} vectors compared, {len(bad)} mismatches")
    for i, _e, a in bad[:10]:
        text = readable[i] if i < len(readable) else "?"
        print(f"  #{i + 1}: {text}   | hardware: ok={a[0]} addr={a[1]}")
    if bad:
        return 1
    print("SW and HW agree on every decision.")
    return 0


if __name__ == "__main__":
    sys.exit(main())