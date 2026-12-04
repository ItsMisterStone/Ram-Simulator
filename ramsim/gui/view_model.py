"""Pure helpers for the GUI: no tkinter here, so they are easy to test."""


def bar_segments(snapshot, total, width):
    """Turn [(start, size, pid|None)] into [(x0, x1, pid|None)] pixels.

    Integer maths on block boundaries, so segments touch with no gaps
    and the last one always ends exactly at `width`.
    """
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