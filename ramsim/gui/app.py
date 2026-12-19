"""Task-Manager-style RAM Allocation & Process Lifecycle Comparison Simulator."""
import random
import tkinter as tk
from tkinter import ttk

from ramsim.analysis.compare import (
    DefragPolicy,
    LifecycleRunner,
    summarize_comparison,
)
from ramsim.analysis.workload import ProcessSpec, generate_process_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import ALLOCATORS, create_allocator
from ramsim.core.simulator import Simulator
from ramsim.gui.view_model import (
    bar_segments,
    comparison_row,
    failed_rows,
    format_live_header,
    table_rows,
)

BAR_HEIGHT = 28
MIN_LABEL_WIDTH = 24

MIN_MEMORY_SIZE = 64
MAX_MEMORY_SIZE = 1_048_576
MAX_TICKS = 9_999
MAX_LIFETIME = 10_000
MAX_INPUT_DIGITS = 7

DEFRAG_MODES = {
    "Off (no defrag)": "off",
    "Every N ticks": "every_n",
    "When Frag >= X%": "threshold",
    "Recover on Fail (defrag+retry)": "on_fail",
}

SPEED_OPTIONS = {
    "Slow": (1, 120),      # (ticks per frame, delay ms)
    "Medium": (3, 35),
    "Fast": (10, 15),
}

GUIDE_TEXT = """\
WHAT THIS SIMULATOR DOES
This tool simulates realistic process lifecycles across multiple RAM allocation algorithms
at the same time. At each simulation tick:
  1. Active processes count down their remaining lifetime; when a process finishes, it
     completes and releases its memory.
  2. New processes arrive with a memory size and lifetime, and request RAM.
  3. If allocation fails, the process is recorded in the Failed Processes tab—or recovered
     via defragmentation + retry if "Recover on Fail" is enabled.

ALGORITHMS
• First Fit: Scans memory from address 0 and picks the first free hole large enough.
• Best Fit: Checks all free holes and picks the smallest one that fits.
• Worst Fit: Checks all free holes and picks the largest one available.
• Next Fit: Like First Fit, but resumes scanning from the last allocated address (wrapping
  around), spreading allocations more evenly across memory.
• Buddy System: Rounds requests up to powers of 2 and splits/coalesces aligned "buddy"
  blocks. Fast coalescing, with internal fragmentation inside rounded-up blocks.
• Hybrid Fit (Perfect & Quick): Splits RAM into a Dedicated Region (blocks from min to max
  process size, keeping >=25% RAM as General-Purpose reserve) and a General-Purpose Region.
  Tries Exact Fit -> Best Fit in Dedicated -> configurable First/Best/Worst Fit in GP.

KEY METRICS
• Arrivals / Done / Active / Failed / Recovered: Tracks the full process lifecycle from
  arrival to completion, permanent failure, or recovery after defragmentation.
• Success %: Percentage of arriving processes that were successfully allocated.
• Avg Util % & Avg Frag %: Average RAM utilization and external fragmentation over all ticks.
• Avg Alloc (µs): Average CPU time spent per allocation attempt (measures algorithm speed).
"""


def make_simulator(name="first", total_size=TOTAL_MEMORY):
    """Build a Simulator for the given strategy key and memory size."""
    return Simulator(create_allocator(name), total_size)


def get_snapshot(sim):
    """Return the memory block snapshot [(start, size, pid|None)]."""
    mem = sim.memory if hasattr(sim, "memory") else sim.mem
    return mem.snapshot()


def get_log(sim):
    log = sim.log
    return log() if callable(log) else log


def entry_text(entry):
    for attr in ("text", "message"):
        if hasattr(entry, attr):
            return str(getattr(entry, attr))
    return str(entry)


class MemoryMonitor(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=10)
        self.schedule: list[list[ProcessSpec]] = []
        self.tick_index = 0
        self.runners: dict[str, LifecycleRunner] = {}
        self._after_id = None
        self._running = False

        # Configuration variables
        self.mem_size_var = tk.StringVar(value=str(TOTAL_MEMORY))
        self.ticks_var = tk.StringVar(value="300")
        self.min_size_var = tk.StringVar(value="10")
        self.max_size_var = tk.StringVar(value="120")
        self.arrival_pct_var = tk.StringVar(value="65")
        self.min_life_var = tk.StringVar(value="5")
        self.max_life_var = tk.StringVar(value="25")
        self.seed_var = tk.StringVar(value="1")

        self._vcmd_int = (self.register(self._validate_int_input), "%P")
        self._vcmd_ticks = (self.register(self._validate_ticks_input), "%P")
        self._vcmd_pct = (self.register(self._validate_pct_input), "%P")

        self.algo_vars: dict[str, tk.BooleanVar] = {
            key: tk.BooleanVar(value=True) for key in ALLOCATORS
        }

        self.defrag_mode_var = tk.StringVar(value="Off (no defrag)")
        self.defrag_param_var = tk.StringVar(value="50")
        self.hybrid_gp_var = tk.StringVar(value="First Fit")
        self.speed_var = tk.StringVar(value="Medium")
        self.inspect_algo_var = tk.StringVar(value=ALLOCATORS["first"].name)

        self.progress_var = tk.StringVar(value="Tick: 0/0")
        self.status_var = tk.StringVar(
            value="Configure memory & process lifecycles, then click Run Animated or Run Instant."
        )

        self._bar_widgets: dict[str, tuple[tk.Canvas, tk.StringVar]] = {}

        self._build_ui()
        self._reset_simulation()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        # Scrollable main container so all sections are reachable at any window size
        scroll_wrap = ttk.Frame(self)
        scroll_wrap.pack(fill="both", expand=True)

        self._scroll_canvas = tk.Canvas(scroll_wrap, highlightthickness=0)
        v_scroll = ttk.Scrollbar(
            scroll_wrap, orient="vertical", command=self._scroll_canvas.yview
        )
        self._scroll_canvas.configure(yscrollcommand=v_scroll.set)
        self._scroll_canvas.pack(side="left", fill="both", expand=True)
        v_scroll.pack(side="right", fill="y")

        self.content = ttk.Frame(self._scroll_canvas, padding=4)
        self._canvas_window = self._scroll_canvas.create_window(
            (0, 0), window=self.content, anchor="nw"
        )

        self.content.bind(
            "<Configure>",
            lambda _e: self._scroll_canvas.configure(
                scrollregion=self._scroll_canvas.bbox("all")
            ),
        )
        self._scroll_canvas.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.itemconfigure(
                self._canvas_window, width=e.width
            ),
        )
        self._scroll_canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

        # Top: Configuration & Run Controls
        top = ttk.Frame(self.content)
        top.pack(fill="x", pady=(0, 8))
        self._build_config_panel(top)
        self._build_algo_defrag_panel(top)
        self._build_run_panel(top)

        self.bars_frame = ttk.LabelFrame(
            self.content, text="Live Physical Memory Comparison", padding=8
        )
        self.bars_frame.pack(fill="x", pady=(0, 8))

        comp_frame = ttk.LabelFrame(
            self.content, text="Performance & Process Lifecycle Comparison", padding=8
        )
        comp_frame.pack(fill="x", pady=(0, 8))
        self._build_comparison_panel(comp_frame)

        inspector_frame = ttk.LabelFrame(
            self.content, text="Detailed Inspector", padding=8
        )
        inspector_frame.pack(fill="both", expand=True)
        self._build_inspector_tabs(inspector_frame)

        # Pinned status bar at the bottom
        status_bar = ttk.Frame(self)
        status_bar.pack(fill="x", pady=(6, 0))
        ttk.Label(status_bar, textvariable=self.status_var).pack(side="left")
        ttk.Label(status_bar, textvariable=self.progress_var).pack(side="right")

    def _validate_int_input(self, proposed: str) -> bool:
        """Allow empty string while editing, or digits up to MAX_INPUT_DIGITS."""
        if proposed == "":
            return True
        return proposed.isdigit() and len(proposed) <= MAX_INPUT_DIGITS

    def _validate_ticks_input(self, proposed: str) -> bool:
        """Allow empty string while editing, or up to 4 digits (max 9999)."""
        if proposed == "":
            return True
        return proposed.isdigit() and len(proposed) <= 4

    def _validate_pct_input(self, proposed: str) -> bool:
        """Allow empty string while editing, or integer percentage 0..100."""
        if proposed == "":
            return True
        return proposed.isdigit() and len(proposed) <= 3 and int(proposed) <= 100

    def _on_mousewheel(self, event):
        if not self.winfo_ismapped():
            return
        # Only scroll this window when the event originated inside it
        if event.widget.winfo_toplevel() is not self.winfo_toplevel():
            return
        # Only inner inspector widgets with their own scrollbars intercept mousewheel
        widget = event.widget
        if widget in (
            getattr(self, "blocks_table", None),
            getattr(self, "failed_table", None),
            getattr(self, "log_list", None),
            getattr(self, "guide_text", None),
        ):
            return
        self._scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _build_config_panel(self, parent):
        f = ttk.LabelFrame(parent, text="1. Memory & Process Workload", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Memory Size:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Combobox(
            f,
            textvariable=self.mem_size_var,
            values=["512", "1024", "2048", "4096"],
            width=7,
            validate="key",
            validatecommand=self._vcmd_int,
        ).grid(row=0, column=1, sticky="w", padx=(4, 10))

        ttk.Label(f, text="Ticks:").grid(row=0, column=2, sticky="w")
        ttk.Entry(
            f,
            textvariable=self.ticks_var,
            width=7,
            validate="key",
            validatecommand=self._vcmd_ticks,
        ).grid(row=0, column=3, sticky="w", padx=(4, 0))

        ttk.Label(f, text="Size (min/max):").grid(row=1, column=0, sticky="w", pady=2)
        size_box = ttk.Frame(f)
        size_box.grid(row=1, column=1, sticky="w", padx=(4, 10))
        ttk.Entry(
            size_box,
            textvariable=self.min_size_var,
            width=4,
            validate="key",
            validatecommand=self._vcmd_int,
        ).pack(side="left")
        ttk.Label(size_box, text="-").pack(side="left", padx=2)
        ttk.Entry(
            size_box,
            textvariable=self.max_size_var,
            width=4,
            validate="key",
            validatecommand=self._vcmd_int,
        ).pack(side="left")

        ttk.Label(f, text="Arrival %:").grid(row=1, column=2, sticky="w")
        ttk.Entry(
            f,
            textvariable=self.arrival_pct_var,
            width=7,
            validate="key",
            validatecommand=self._vcmd_pct,
        ).grid(row=1, column=3, sticky="w", padx=(4, 0))

        ttk.Label(f, text="Lifetime (min/max):").grid(row=2, column=0, sticky="w", pady=2)
        life_box = ttk.Frame(f)
        life_box.grid(row=2, column=1, sticky="w", padx=(4, 10))
        ttk.Entry(
            life_box,
            textvariable=self.min_life_var,
            width=4,
            validate="key",
            validatecommand=self._vcmd_int,
        ).pack(side="left")
        ttk.Label(life_box, text="-").pack(side="left", padx=2)
        ttk.Entry(
            life_box,
            textvariable=self.max_life_var,
            width=4,
            validate="key",
            validatecommand=self._vcmd_int,
        ).pack(side="left")

        ttk.Label(f, text="Seed:").grid(row=2, column=2, sticky="w")
        seed_box = ttk.Frame(f)
        seed_box.grid(row=2, column=3, sticky="w", padx=(4, 0))
        ttk.Entry(
            seed_box,
            textvariable=self.seed_var,
            width=5,
            validate="key",
            validatecommand=self._vcmd_int,
        ).pack(side="left")
        ttk.Button(seed_box, text="New", command=self._randomize_seed, width=4).pack(
            side="left", padx=(3, 0)
        )

    def _build_algo_defrag_panel(self, parent):
        f = ttk.LabelFrame(parent, text="2. Algorithms & Defragmentation", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Compare:").grid(row=0, column=0, sticky="nw")
        algo_box = ttk.Frame(f)
        algo_box.grid(row=0, column=1, columnspan=2, sticky="w", padx=(4, 0))
        for i, (key, alloc) in enumerate(ALLOCATORS.items()):
            ttk.Checkbutton(
                algo_box,
                text=alloc.name,
                variable=self.algo_vars[key],
                command=self._on_algo_toggle,
            ).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 8))

        ttk.Label(f, text="Defrag Policy:").grid(row=1, column=0, sticky="w", pady=(6, 2))
        defrag_cb = ttk.Combobox(
            f,
            textvariable=self.defrag_mode_var,
            values=list(DEFRAG_MODES.keys()),
            state="readonly",
            width=25,
        )
        defrag_cb.grid(row=1, column=1, sticky="w", padx=(4, 4), pady=(6, 2))
        defrag_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_defrag_label())

        self.defrag_param_label = ttk.Label(f, text="Parameter:")
        self.defrag_param_label.grid(row=2, column=0, sticky="w", pady=2)
        self.defrag_param_entry = ttk.Entry(
            f,
            textvariable=self.defrag_param_var,
            width=8,
            validate="key",
            validatecommand=self._vcmd_int,
        )
        self.defrag_param_entry.grid(row=2, column=1, sticky="w", padx=(4, 0), pady=2)
        self._update_defrag_label()

        ttk.Label(f, text="Hybrid GP:").grid(row=3, column=0, sticky="w", pady=2)
        gp_cb = ttk.Combobox(
            f,
            textvariable=self.hybrid_gp_var,
            values=["First Fit", "Best Fit", "Worst Fit"],
            state="readonly",
            width=12,
        )
        gp_cb.grid(row=3, column=1, sticky="w", padx=(4, 0), pady=2)
        gp_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_algo_toggle())

    def _build_run_panel(self, parent):
        f = ttk.LabelFrame(parent, text="3. Run Simulation", padding=8)
        f.pack(side="left", fill="both", expand=True)

        btn_row1 = ttk.Frame(f)
        btn_row1.pack(fill="x", pady=(0, 4))
        self.run_anim_btn = ttk.Button(
            btn_row1, text="Run Animated", command=self.run_animated
        )
        self.run_anim_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.run_inst_btn = ttk.Button(
            btn_row1, text="Run Instant", command=self.run_instant
        )
        self.run_inst_btn.pack(side="left", fill="x", expand=True)

        btn_row2 = ttk.Frame(f)
        btn_row2.pack(fill="x", pady=(0, 4))
        self.pause_btn = ttk.Button(
            btn_row2, text="Pause", command=self.pause, state="disabled"
        )
        self.pause_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.step_btn = ttk.Button(btn_row2, text="Step Tick", command=self.step_once)
        self.step_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(btn_row2, text="Reset", command=self.reset_all).pack(
            side="left", fill="x", expand=True
        )

        spd_row = ttk.Frame(f)
        spd_row.pack(fill="x")
        ttk.Label(spd_row, text="Animation Speed:").pack(side="left")
        ttk.Combobox(
            spd_row,
            textvariable=self.speed_var,
            values=list(SPEED_OPTIONS.keys()),
            state="readonly",
            width=10,
        ).pack(side="left", padx=(6, 0))

    def _build_comparison_panel(self, parent):
        cols = (
            "algo",
            "arrivals",
            "completed",
            "active",
            "failed",
            "recovered",
            "success",
            "avg_util",
            "avg_frag",
            "defrags",
            "avg_alloc",
        )
        headers = {
            "algo": ("Algorithm", 95, "w"),
            "arrivals": ("Arrivals", 65, "e"),
            "completed": ("Done", 60, "e"),
            "active": ("Active", 60, "e"),
            "failed": ("Failed", 60, "e"),
            "recovered": ("Recovered", 75, "e"),
            "success": ("Success %", 75, "e"),
            "avg_util": ("Avg Util %", 75, "e"),
            "avg_frag": ("Avg Frag %", 75, "e"),
            "defrags": ("Defrags", 65, "e"),
            "avg_alloc": ("Avg Alloc (µs)", 95, "e"),
        }
        self.comp_table = ttk.Treeview(
            parent, columns=cols, show="headings", height=5
        )
        for col, (title, width, anchor) in headers.items():
            self.comp_table.heading(col, text=title)
            self.comp_table.column(col, width=width, anchor=anchor)
        self.comp_table.pack(fill="x", pady=(0, 6))

        self.summary_label = ttk.Label(
            parent,
            text="Run a simulation to compare algorithms.",
            justify="left",
            wraplength=980,
        )
        self.summary_label.pack(fill="x", anchor="w")

    def _build_inspector_tabs(self, parent):
        # Distinct, clearly separated tab buttons
        btn_bar = ttk.Frame(parent)
        btn_bar.pack(fill="x", pady=(0, 8))

        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_frames: dict[str, ttk.Frame] = {}
        self._tab_container = ttk.Frame(parent)
        self._tab_container.pack(fill="both", expand=True)

        tab_names = [
            "Memory Blocks",
            "Failed Processes",
            "Event Log",
            "How It Works (Guide)",
        ]
        for name in tab_names:
            btn = tk.Button(
                btn_bar,
                text=name,
                padx=12,
                pady=4,
                bd=1,
                command=lambda n=name: self._select_tab(n),
            )
            btn.pack(side="left", padx=(0, 6))
            self._tab_buttons[name] = btn

            frame = ttk.Frame(self._tab_container)
            self._tab_frames[name] = frame

        # Tab 1: Memory Blocks (with remaining lifetime)
        blocks_tab = self._tab_frames["Memory Blocks"]

        top_bar = ttk.Frame(blocks_tab)
        top_bar.pack(fill="x", pady=(0, 4))
        ttk.Label(top_bar, text="Inspect Algorithm:").pack(side="left")
        self.inspect_combo1 = ttk.Combobox(
            top_bar, textvariable=self.inspect_algo_var, state="readonly", width=16
        )
        self.inspect_combo1.pack(side="left", padx=(6, 0))
        self.inspect_combo1.bind("<<ComboboxSelected>>", lambda _e: self._refresh_inspector())

        table_wrap = ttk.Frame(blocks_tab)
        table_wrap.pack(fill="both", expand=True)
        self.blocks_table = ttk.Treeview(
            table_wrap, columns=("start", "size", "owner"), show="headings", height=7
        )
        for col, title in (("start", "Start"), ("size", "Size"), ("owner", "Owner / Remaining")):
            self.blocks_table.heading(col, text=title)
            self.blocks_table.column(col, width=160 if col == "owner" else 100,
                                     anchor="w" if col == "owner" else "e")
        bscroll = ttk.Scrollbar(table_wrap, orient="vertical", command=self.blocks_table.yview)
        self.blocks_table.configure(yscrollcommand=bscroll.set)
        self.blocks_table.pack(side="left", fill="both", expand=True)
        bscroll.pack(side="right", fill="y")

        # Tab 2: Failed Processes
        failed_tab = self._tab_frames["Failed Processes"]

        f_top = ttk.Frame(failed_tab)
        f_top.pack(fill="x", pady=(0, 4))
        ttk.Label(f_top, text="Inspect Algorithm:").pack(side="left")
        self.inspect_combo3 = ttk.Combobox(
            f_top, textvariable=self.inspect_algo_var, state="readonly", width=16
        )
        self.inspect_combo3.pack(side="left", padx=(6, 0))
        self.inspect_combo3.bind("<<ComboboxSelected>>", lambda _e: self._refresh_inspector())

        f_wrap = ttk.Frame(failed_tab)
        f_wrap.pack(fill="both", expand=True)
        self.failed_table = ttk.Treeview(
            f_wrap,
            columns=("tick", "pid", "size", "lifetime", "reason"),
            show="headings",
            height=7,
        )
        for col, title, w, anc in (
            ("tick", "Tick", 70, "e"),
            ("pid", "PID", 80, "w"),
            ("size", "Size", 80, "e"),
            ("lifetime", "Lifetime", 95, "e"),
            ("reason", "Failure Reason", 240, "w"),
        ):
            self.failed_table.heading(col, text=title)
            self.failed_table.column(col, width=w, anchor=anc)
        fscroll = ttk.Scrollbar(f_wrap, orient="vertical", command=self.failed_table.yview)
        self.failed_table.configure(yscrollcommand=fscroll.set)
        self.failed_table.pack(side="left", fill="both", expand=True)
        fscroll.pack(side="right", fill="y")

        # Tab 3: Event Log
        log_tab = self._tab_frames["Event Log"]

        log_top = ttk.Frame(log_tab)
        log_top.pack(fill="x", pady=(0, 4))
        ttk.Label(log_top, text="Inspect Algorithm:").pack(side="left")
        self.inspect_combo2 = ttk.Combobox(
            log_top, textvariable=self.inspect_algo_var, state="readonly", width=16
        )
        self.inspect_combo2.pack(side="left", padx=(6, 0))
        self.inspect_combo2.bind("<<ComboboxSelected>>", lambda _e: self._refresh_inspector())

        log_wrap = ttk.Frame(log_tab)
        log_wrap.pack(fill="both", expand=True)
        self.log_list = tk.Listbox(log_wrap, height=7)
        lscroll = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_list.yview)
        self.log_list.configure(yscrollcommand=lscroll.set)
        self.log_list.pack(side="left", fill="both", expand=True)
        lscroll.pack(side="right", fill="y")

        # Tab 4: Guide
        guide_tab = self._tab_frames["How It Works (Guide)"]
        self.guide_text = tk.Text(guide_tab, wrap="word", height=9, relief="flat")
        self.guide_text.insert("1.0", GUIDE_TEXT)
        self.guide_text.configure(state="disabled")
        gscroll = ttk.Scrollbar(guide_tab, orient="vertical", command=self.guide_text.yview)
        self.guide_text.configure(yscrollcommand=gscroll.set)
        self.guide_text.pack(side="left", fill="both", expand=True)
        gscroll.pack(side="right", fill="y")

        self._select_tab("Memory Blocks")

    def _select_tab(self, active_name: str):
        for name, frame in self._tab_frames.items():
            if name == active_name:
                frame.pack(fill="both", expand=True)
                self._tab_buttons[name].configure(
                    relief="sunken",
                    bg="#d9e4f1",
                    font=("TkDefaultFont", 9, "bold"),
                )
            else:
                frame.pack_forget()
                self._tab_buttons[name].configure(
                    relief="raised",
                    bg="#f0f0f0",
                    font=("TkDefaultFont", 9, "normal"),
                )

    # ------------------------------------------------------------------
    # Configuration & State Helpers
    # ------------------------------------------------------------------
    def _selected_keys(self) -> list[str]:
        return [k for k, var in self.algo_vars.items() if var.get()]

    def _read_config(self):
        try:
            mem_size = int(self.mem_size_var.get())
            num_ticks = int(self.ticks_var.get())
            min_size = int(self.min_size_var.get())
            max_size = int(self.max_size_var.get())
            arrival_pct = int(self.arrival_pct_var.get())
            min_life = int(self.min_life_var.get())
            max_life = int(self.max_life_var.get())
            seed = int(self.seed_var.get())
            defrag_param = int(self.defrag_param_var.get())
        except ValueError as err:
            raise ValueError("All numeric fields must contain valid whole numbers.") from err

        if not (MIN_MEMORY_SIZE <= mem_size <= MAX_MEMORY_SIZE):
            raise ValueError(
                f"Memory Size must be between {MIN_MEMORY_SIZE} and {MAX_MEMORY_SIZE}."
            )
        if not (1 <= num_ticks <= MAX_TICKS):
            raise ValueError(f"Ticks must be between 1 and {MAX_TICKS}.")
        if min_size <= 0 or max_size < min_size or max_size > mem_size:
            raise ValueError(
                f"Process Size must satisfy 1 <= min <= max <= Memory Size ({mem_size})."
            )
        if not (5 <= arrival_pct <= 100):
            raise ValueError("Arrival % must be between 5 and 100.")
        if min_life <= 0 or max_life < min_life or max_life > MAX_LIFETIME:
            raise ValueError(
                f"Lifetime must satisfy 1 <= min <= max <= {MAX_LIFETIME}."
            )

        keys = self._selected_keys()
        if not keys:
            raise ValueError("Select at least one algorithm to compare.")

        mode = DEFRAG_MODES[self.defrag_mode_var.get()]
        if mode == "every_n" and not (1 <= defrag_param <= MAX_TICKS):
            raise ValueError(f"Defrag interval must be between 1 and {MAX_TICKS}.")
        if mode == "threshold" and not (1 <= defrag_param <= 99):
            raise ValueError("Defrag threshold % must be between 1 and 99.")

        policy = DefragPolicy(
            mode=mode,
            interval=max(1, min(MAX_TICKS, defrag_param)),
            threshold=float(max(1, min(99, defrag_param))),
        )
        return (
            mem_size,
            num_ticks,
            min_size,
            max_size,
            arrival_pct / 100.0,
            min_life,
            max_life,
            seed,
            keys,
            policy,
        )

    def _update_defrag_label(self):
        mode = DEFRAG_MODES[self.defrag_mode_var.get()]
        if mode == "every_n":
            self.defrag_param_label.configure(text="Every N ticks:")
            self.defrag_param_entry.configure(state="normal")
        elif mode == "threshold":
            self.defrag_param_label.configure(text="Threshold %:")
            self.defrag_param_entry.configure(state="normal")
        else:
            self.defrag_param_label.configure(text="Parameter:")
            self.defrag_param_entry.configure(state="disabled")

    def _randomize_seed(self):
        self.seed_var.set(str(random.randint(1, 99999)))
        self.reset_all()

    def _on_algo_toggle(self):
        if not self._running:
            self._reset_simulation()

    def _rebuild_bar_widgets(self, keys: list[str], mem_size: int):
        for child in self.bars_frame.winfo_children():
            child.destroy()
        self._bar_widgets.clear()

        for key in keys:
            row = ttk.Frame(self.bars_frame)
            row.pack(fill="x", pady=(0, 6))

            hdr = ttk.Frame(row)
            hdr.pack(fill="x")
            ttk.Label(
                hdr,
                text=ALLOCATORS[key].name,
                font=("TkDefaultFont", 9, "bold"),
            ).pack(side="left")
            info_var = tk.StringVar(value="")
            ttk.Label(hdr, textvariable=info_var).pack(side="right")

            canvas = tk.Canvas(
                row,
                height=BAR_HEIGHT,
                bg="white",
                highlightthickness=1,
                highlightbackground="black",
            )
            canvas.pack(fill="x", pady=(2, 0))
            canvas.bind("<Configure>", lambda _e, k=key: self._draw_single_bar(k))
            self._bar_widgets[key] = (canvas, info_var)

        axis = ttk.Frame(self.bars_frame)
        axis.pack(fill="x")
        ttk.Label(axis, text="0").pack(side="left")
        ttk.Label(axis, text=f"{mem_size} units").pack(side="right")

        names = [ALLOCATORS[k].name for k in keys]
        for cb in (self.inspect_combo1, self.inspect_combo2, self.inspect_combo3):
            cb.configure(values=names)
        if self.inspect_algo_var.get() not in names and names:
            self.inspect_algo_var.set(names[0])

    def _reset_simulation(self) -> bool:
        self._cancel_animation()
        try:
            (
                mem_size,
                num_ticks,
                min_size,
                max_size,
                arrival_prob,
                min_life,
                max_life,
                seed,
                keys,
                policy,
            ) = self._read_config()
        except ValueError as err:
            self.status_var.set(str(err))
            return False

        self.schedule = generate_process_workload(
            seed=seed,
            num_ticks=num_ticks,
            min_size=min_size,
            max_size=max_size,
            arrival_prob=arrival_prob,
            min_lifetime=min_life,
            max_lifetime=max_life,
        )
        gp_map = {"First Fit": "first", "Best Fit": "best", "Worst Fit": "worst"}
        hybrid_kwargs = {
            "min_block": min_size,
            "max_block": max_size,
            "increment": 1,
            "gp_strategy": gp_map[self.hybrid_gp_var.get()],
        }
        self.tick_index = 0
        self.runners = {
            k: LifecycleRunner(
                k,
                mem_size,
                policy,
                allocator_kwargs=hybrid_kwargs if k == "hybrid" else None,
            )
            for k in keys
        }

        self._rebuild_bar_widgets(keys, mem_size)
        self._refresh_all()
        total_arrivals = sum(len(a) for a in self.schedule)
        self.status_var.set(
            f"Ready: {num_ticks} ticks, {total_arrivals} process arrivals "
            f"(seed {seed}, memory {mem_size})."
        )
        return True

    # ------------------------------------------------------------------
    # Refreshing Visuals
    # ------------------------------------------------------------------
    def _draw_single_bar(self, key: str):
        if key not in self._bar_widgets or key not in self.runners:
            return
        canvas, _ = self._bar_widgets[key]
        sim = self.runners[key].sim
        canvas.delete("all")
        width = canvas.winfo_width()
        if width <= 1:
            return
        for x0, x1, pid in bar_segments(get_snapshot(sim), sim.total_size, width):
            fill = "white" if pid is None else "#c8c8c8"
            canvas.create_rectangle(x0, 0, x1, BAR_HEIGHT, fill=fill, outline="black")
            if pid is not None and x1 - x0 >= MIN_LABEL_WIDTH:
                canvas.create_text((x0 + x1) // 2, BAR_HEIGHT // 2, text=str(pid))
        ded_end = getattr(sim.allocator, "_dedicated_end", 0)
        if ded_end > 0 and sim.total_size > 0:
            x_div = ded_end * width // sim.total_size
            canvas.create_line(x_div, 0, x_div, BAR_HEIGHT, fill="#1f6feb", width=2)

    def _refresh_bars(self):
        for key, runner in self.runners.items():
            if key in self._bar_widgets:
                _, info_var = self._bar_widgets[key]
                info_var.set(format_live_header(runner))
                self._draw_single_bar(key)

    def _refresh_comparison(self):
        self.comp_table.delete(*self.comp_table.get_children())
        results = [r.to_result() for r in self.runners.values()]
        self.comp_table.configure(height=max(1, len(results)))
        for res in results:
            self.comp_table.insert("", "end", values=comparison_row(res))
        if self.tick_index > 0:
            self.summary_label.configure(text="\n".join(summarize_comparison(results)))
        else:
            self.summary_label.configure(
                text="Run a simulation to compare algorithms."
            )

    def _refresh_inspector(self):
        selected_name = self.inspect_algo_var.get()
        runner = next(
            (r for r in self.runners.values() if r.sim.allocator.name == selected_name),
            next(iter(self.runners.values()), None),
        )
        self.blocks_table.delete(*self.blocks_table.get_children())
        self.failed_table.delete(*self.failed_table.get_children())
        self.log_list.delete(0, "end")
        if runner is None:
            return

        for row in table_rows(get_snapshot(runner.sim), runner.active_processes):
            self.blocks_table.insert("", "end", values=row)

        for row in failed_rows(runner.failed_processes):
            self.failed_table.insert("", "end", values=row)

        log = get_log(runner.sim)
        for entry in log[-300:]:
            self.log_list.insert("end", entry_text(entry))
        self.log_list.see("end")

    def _refresh_all(self):
        self._refresh_bars()
        self._refresh_comparison()
        self._refresh_inspector()
        self.progress_var.set(f"Tick: {self.tick_index}/{len(self.schedule)}")

    # ------------------------------------------------------------------
    # Execution Controls
    # ------------------------------------------------------------------
    def reset_all(self):
        self._reset_simulation()

    def step_once(self):
        if self._running:
            return
        if not self.schedule or self.tick_index >= len(self.schedule):
            if not self._reset_simulation():
                return
        if self.tick_index < len(self.schedule):
            arrivals = self.schedule[self.tick_index]
            tick_num = self.tick_index + 1
            for runner in self.runners.values():
                runner.step_tick(tick_num, arrivals)
            self.tick_index += 1
            self._refresh_all()
            if arrivals:
                p = arrivals[0]
                self.status_var.set(
                    f"Tick {tick_num}/{len(self.schedule)}: "
                    f"{p.pid} arrived (size {p.size}, lifetime {p.lifetime} ticks)"
                )
            else:
                self.status_var.set(f"Tick {tick_num}/{len(self.schedule)}: no new arrivals")

    def run_instant(self):
        if not self._reset_simulation():
            return
        while self.tick_index < len(self.schedule):
            arrivals = self.schedule[self.tick_index]
            tick_num = self.tick_index + 1
            for runner in self.runners.values():
                runner.step_tick(tick_num, arrivals)
            self.tick_index += 1
        self._refresh_all()
        self.status_var.set(
            f"Completed {len(self.schedule)} ticks across {len(self.runners)} algorithm(s)."
        )

    def run_animated(self):
        if self._running:
            return
        if self.tick_index == 0 or self.tick_index >= len(self.schedule):
            if not self._reset_simulation():
                return
        self._running = True
        self._set_running_buttons(True)
        self.status_var.set("Simulation running...")
        self._animate_tick()

    def pause(self):
        self._cancel_animation()
        self.status_var.set(f"Paused at tick {self.tick_index}/{len(self.schedule)}.")

    def _animate_tick(self):
        if not self._running:
            return
        batch_size, delay_ms = SPEED_OPTIONS[self.speed_var.get()]
        end_idx = min(self.tick_index + batch_size, len(self.schedule))
        while self.tick_index < end_idx:
            arrivals = self.schedule[self.tick_index]
            tick_num = self.tick_index + 1
            for runner in self.runners.values():
                runner.step_tick(tick_num, arrivals)
            self.tick_index += 1

        self._refresh_all()

        if self.tick_index >= len(self.schedule):
            self._cancel_animation()
            self.status_var.set(
                f"Completed {len(self.schedule)} ticks across {len(self.runners)} algorithm(s)."
            )
        else:
            self._after_id = self.after(delay_ms, self._animate_tick)

    def _cancel_animation(self):
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        self._running = False
        self._set_running_buttons(False)

    def _set_running_buttons(self, running: bool):
        self.run_anim_btn.configure(state="disabled" if running else "normal")
        self.run_inst_btn.configure(state="disabled" if running else "normal")
        self.step_btn.configure(state="disabled" if running else "normal")
        self.pause_btn.configure(state="normal" if running else "disabled")


class AppShell(ttk.Frame):
    """Single-window container that switches between Comparison Simulator and Hierarchical Lab."""

    def __init__(self, master):
        super().__init__(master)
        from ramsim.gui.hierarchical_app import HierarchicalLabFrame

        self._active_page = "compare"

        nav = ttk.Frame(self, padding=(10, 6, 10, 0))
        nav.pack(fill="x")

        self.page_title_var = tk.StringVar(value="Algorithm Comparison Simulator")
        ttk.Label(
            nav, textvariable=self.page_title_var, font=("TkDefaultFont", 10, "bold")
        ).pack(side="left")

        self.switch_btn = ttk.Button(
            nav,
            text="Switch to Hierarchical Lab (4 GB)",
            command=self.toggle_page,
        )
        self.switch_btn.pack(side="right")

        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=(6, 0))

        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)

        self.compare_page = MemoryMonitor(self.container)
        self.lab_page = HierarchicalLabFrame(self.container)
        self.compare_page.pack(fill="both", expand=True)

    def toggle_page(self):
        if self._active_page == "compare":
            self.compare_page.pack_forget()
            self.lab_page.pack(fill="both", expand=True)
            self._active_page = "lab"
            self.page_title_var.set("Hierarchical Hybrid Lab (4 GB Scale)")
            self.switch_btn.configure(text="← Back to Comparison Simulator")
        else:
            self.lab_page.pack_forget()
            self.compare_page.pack(fill="both", expand=True)
            self._active_page = "compare"
            self.page_title_var.set("Algorithm Comparison Simulator")
            self.switch_btn.configure(text="Switch to Hierarchical Lab (4 GB)")


def main():
    root = tk.Tk()
    root.title("RAM Allocation & Process Lifecycle Simulator")
    root.geometry("1120x860")
    root.minsize(960, 720)
    AppShell(root).pack(fill="both", expand=True)
    root.mainloop()


if __name__ == "__main__":
    main()
