"""Pure helpers for the GUI: no tkinter here, so they are easy to test."""


def bar_segments(snapshot, total, width):
    """Turn [(start, size, pid|None)] into [(x0, x1, pid|None)] pixels.

    Integer maths on block boundaries, so segments touch with no gaps
    and the last one always ends exactly at `width`.
    """
    if total <= 0 or width <= 0:
        return []
    segments = []
    for start, size, pid in snapshot:
        x0 = start * width // total
        x1 = (start + size) * width // total
        segments.append((x0, x1, pid))
    return segments


def table_rows(snapshot, active_processes=None):
    """Rows for the block table: (start, size, owner)."""
    rows = []
    for start, size, pid in snapshot:
        if pid is None:
            owner = "Free"
        elif active_processes and pid in active_processes:
            rem = active_processes[pid]
            unit = "tick" if rem == 1 else "ticks"
            owner = f"{pid} ({rem} {unit} left)"
        else:
            owner = str(pid)
        rows.append((start, size, owner))
    return rows


def failed_rows(failed_processes):
    """Rows for the failed processes table: (tick, pid, size, lifetime, reason)."""
    return [
        (f.tick, f.pid, f.size, f"{f.lifetime} ticks", f.reason)
        for f in failed_processes
    ]


def comparison_row(result):
    """Format a RunResult into a tuple for the comparison Treeview."""
    return (
        result.strategy,
        str(result.requests),
        str(result.completed),
        str(result.active),
        str(result.failures),
        str(result.recovered),
        f"{result.success_rate:.1f}%",
        f"{result.avg_utilization:.1f}%",
        f"{result.avg_fragmentation:.1f}%",
        str(result.defrags),
        f"{result.avg_alloc_us:.2f}",
    )


def format_live_header(runner):
    """Short one-line live summary shown next to each algorithm's memory bar."""
    sim = runner.sim
    st = sim.stats()
    return (
        f"Used: {st.used}/{st.total} ({st.utilization_pct:.1f}%)  |  "
        f"Frag: {st.fragmentation_pct:.1f}%  |  "
        f"Active: {len(runner.active_processes)}  Done: {runner.completed}  "
        f"Fail: {sim.failures}  |  "
        f"Success: {sim.success_rate:.1f}%  |  "
        f"Avg Alloc: {sim.avg_alloc_us:.2f} µs"
    )
