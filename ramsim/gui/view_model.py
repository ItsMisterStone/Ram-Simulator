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


def table_rows(snapshot):
    """Rows for the block table: (start, size, owner)."""
    return [
        (start, size, "Free" if pid is None else str(pid))
        for start, size, pid in snapshot
    ]


def format_stats(stats):
    """Label/value text pairs for the stats panel, in display order."""
    return [
        ("Total memory", str(stats.total)),
        ("Used", str(stats.used)),
        ("Free", str(stats.free)),
        ("Largest free block", str(stats.largest_free)),
        ("Free blocks", str(stats.free_block_count)),
        ("Fragmentation", f"{stats.fragmentation_pct:.1f}%"),
        ("Utilization", f"{stats.utilization_pct:.1f}%"),
    ]


def format_counters(requests, failures):
    """Request counters for the stats panel."""
    rate = 100.0 if requests == 0 else 100.0 * (requests - failures) / requests
    return [
        ("Requests", str(requests)),
        ("Failures", str(failures)),
        ("Success rate", f"{rate:.1f}%"),
    ]


def comparison_row(result):
    """Format a RunResult into a tuple for the comparison Treeview."""
    return (
        result.strategy,
        f"{result.success_rate:.1f}%",
        str(result.failures),
        f"{result.avg_utilization:.1f}%",
        f"{result.avg_fragmentation:.1f}%",
        f"{result.max_fragmentation:.1f}%",
        str(result.defrags),
        str(result.units_moved),
        f"{result.elapsed_ms:.2f}",
    )


def format_live_header(sim):
    """Short one-line live summary shown next to each algorithm's memory bar."""
    st = sim.stats()
    return (
        f"Used: {st.used}/{st.total} ({st.utilization_pct:.1f}%)  |  "
        f"Frag: {st.fragmentation_pct:.1f}%  |  "
        f"Success: {sim.success_rate:.1f}% ({sim.failures} failed)  |  "
        f"Defrags: {sim.defrag_count}  |  "
        f"Time: {sim.elapsed_ms:.2f} ms"
    )
