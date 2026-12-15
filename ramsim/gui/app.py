"""Task-Manager-style RAM Allocation & Fragmentation Comparison Simulator."""
import random
import tkinter as tk
from tkinter import ttk

from ramsim.analysis.compare import (
    DefragPolicy,
    RunResult,
    step_operation,
    summarize_comparison,
)
from ramsim.analysis.workload import generate_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import ALLOCATORS, create_allocator
from ramsim.core.simulator import Simulator
from ramsim.gui.view_model import (
    bar_segments,
    comparison_row,
    format_live_header,
    table_rows,
)

BAR_HEIGHT = 36
MIN_LABEL_WIDTH = 24

DEFRAG_MODES = {
    "Off (no defrag)": "off",
    "Every N ops": "every_n",
    "When Frag >= X%": "threshold",
    "On Alloc Fail": "on_fail",
}

SPEED_OPTIONS = {
    "Slow": (1, 120),      # (ops per tick, delay ms)
    "Medium": (3, 35),
    "Fast": (10, 15),
}

GUIDE_TEXT = """\
WHAT THIS SIMULATOR DOES
This tool lets you compare how different RAM allocation algorithms manage memory over time.
Instead of manually typing commands, you configure a simulated workload of programs starting
(ALLOC) and finishing (FREE), then watch how each algorithm handles the same workload.

ALGORITHMS
• First Fit: Scans memory from address 0 and picks the first free hole large enough.
  Usually fast because it stops as soon as it finds a match.
• Best Fit: Checks every free hole and picks the smallest one that fits.
  Tries to save larger holes for bigger programs, but can leave tiny unusable slivers.
• Worst Fit: Checks every free hole and picks the largest one available.
  Tries to leave big, reusable leftover holes, though it breaks up large free regions.

KEY METRICS
• Utilization %: How much of total RAM is currently occupied by active programs.
• Fragmentation %: How scattered the free space is. 0% means all free space is in one
  contiguous block; closer to 100% means free space is broken into many small holes.
• Success % / Failed: How many allocation requests succeeded vs. failed because no single
  contiguous free hole was large enough (even if total free RAM was enough).
• Defrags & Units Moved: How many times memory compaction slid active programs together to
  eliminate holes, and how much data had to be copied to do so.
• Time (ms): Actual CPU time spent by the algorithm on allocation, freeing, and defragging.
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


class _SimTracker:
    """Tracks a single algorithm's Simulator and running averages during a workload."""

    def __init__(self, key: str, total_size: int):
        self.key = key
        self.sim = make_simulator(key, total_size)
        self.util_sum = 0.0
        self.frag_sum = 0.0
        self.frag_max = 0.0
        self.steps_done = 0

    def step(self, op: tuple, step_num: int, policy: DefragPolicy) -> None:
        step_operation(self.sim, op, step_num, policy)
        st = self.sim.stats()
        self.util_sum += st.utilization_pct
        self.frag_sum += st.fragmentation_pct
        self.frag_max = max(self.frag_max, st.fragmentation_pct)
        self.steps_done += 1

    def to_result(self) -> RunResult:
        n = self.steps_done
        return RunResult(
            strategy_key=self.key,
            strategy=self.sim.allocator.name,
            requests=self.sim.requests,
            failures=self.sim.failures,
            success_rate=self.sim.success_rate,
            avg_utilization=self.util_sum / n if n else 0.0,
            avg_fragmentation=self.frag_sum / n if n else 0.0,
            max_fragmentation=self.frag_max,
            defrags=self.sim.defrag_count,
            units_moved=self.sim.units_moved,
            elapsed_ms=self.sim.elapsed_ms,
        )


class MemoryMonitor(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=10)
        self.ops: list[tuple] = []
        self.op_index = 0
        self.trackers: dict[str, _SimTracker] = {}
        self._after_id = None
        self._running = False

        # Configuration variables
        self.mem_size_var = tk.StringVar(value=str(TOTAL_MEMORY))
        self.ops_var = tk.StringVar(value="300")
        self.max_size_var = tk.StringVar(value="120")
        self.alloc_pct_var = tk.StringVar(value="60")
        self.seed_var = tk.StringVar(value="1")

        self.algo_vars: dict[str, tk.BooleanVar] = {
            key: tk.BooleanVar(value=True) for key in ALLOCATORS
        }

        self.defrag_mode_var = tk.StringVar(value="Off (no defrag)")
        self.defrag_param_var = tk.StringVar(value="50")
        self.speed_var = tk.StringVar(value="Medium")
        self.inspect_algo_var = tk.StringVar(value="first")

        self.progress_var = tk.StringVar(value="Ready (0/0 ops)")
        self.status_var = tk.StringVar(
            value="Configure your memory & workload, then click Run Animated or Run Instant."
        )

        # UI containers populated dynamically per selected algorithm
        self._bar_widgets: dict[str, tuple[tk.Canvas, tk.StringVar, ttk.Label]] = {}

        self._build_ui()
        self._reset_simulation()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        # Top: Configuration & Run Controls
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 8))
        self._build_config_panel(top)
        self._build_algo_defrag_panel(top)
        self._build_run_panel(top)

        # Middle: Live Physical Memory Bars (one per selected algorithm)
        self.bars_frame = ttk.LabelFrame(
            self, text="Live Physical Memory Comparison", padding=8
        )
        self.bars_frame.pack(fill="x", pady=(0, 8))

        # Comparison Table + Takeaways
        comp_frame = ttk.LabelFrame(
            self, text="Performance Comparison & Takeaways", padding=8
        )
        comp_frame.pack(fill="x", pady=(0, 8))
        self._build_comparison_panel(comp_frame)

        # Bottom: Detailed Inspection Tabs
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)
        self._build_inspector_tabs(notebook)

        # Status bar
        status_bar = ttk.Frame(self)
        status_bar.pack(fill="x", pady=(6, 0))
        ttk.Label(status_bar, textvariable=self.status_var).pack(side="left")
        ttk.Label(status_bar, textvariable=self.progress_var).pack(side="right")

    def _build_config_panel(self, parent):
        f = ttk.LabelFrame(parent, text="1. Memory & Workload", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Memory Size:").grid(row=0, column=0, sticky="w", pady=2)
        mem_cb = ttk.Combobox(
            f,
            textvariable=self.mem_size_var,
            values=["512", "1024", "2048", "4096"],
            width=8,
        )
        mem_cb.grid(row=0, column=1, sticky="w", padx=(4, 10))

        ttk.Label(f, text="Operations:").grid(row=0, column=2, sticky="w")
        ttk.Entry(f, textvariable=self.ops_var, width=8).grid(
            row=0, column=3, sticky="w", padx=(4, 0)
        )

        ttk.Label(f, text="Max Process Size:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(f, textvariable=self.max_size_var, width=10).grid(
            row=1, column=1, sticky="w", padx=(4, 10)
        )

        ttk.Label(f, text="Alloc Chance %:").grid(row=1, column=2, sticky="w")
        ttk.Entry(f, textvariable=self.alloc_pct_var, width=8).grid(
            row=1, column=3, sticky="w", padx=(4, 0)
        )

        ttk.Label(f, text="Random Seed:").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(f, textvariable=self.seed_var, width=10).grid(
            row=2, column=1, sticky="w", padx=(4, 10)
        )
        ttk.Button(f, text="New Seed", command=self._randomize_seed, width=10).grid(
            row=2, column=2, columnspan=2, sticky="w"
        )

    def _build_algo_defrag_panel(self, parent):
        f = ttk.LabelFrame(parent, text="2. Algorithms & Defragmentation", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Compare:").grid(row=0, column=0, sticky="w")
        algo_box = ttk.Frame(f)
        algo_box.grid(row=0, column=1, columnspan=2, sticky="w", padx=(4, 0))
        for key, alloc in ALLOCATORS.items():
            ttk.Checkbutton(
                algo_box,
                text=alloc.name,
                variable=self.algo_vars[key],
                command=self._on_algo_toggle,
            ).pack(side="left", padx=(0, 8))

        ttk.Label(f, text="Defrag Policy:").grid(row=1, column=0, sticky="w", pady=(6, 2))
        defrag_cb = ttk.Combobox(
            f,
            textvariable=self.defrag_mode_var,
            values=list(DEFRAG_MODES.keys()),
            state="readonly",
            width=18,
        )
        defrag_cb.grid(row=1, column=1, sticky="w", padx=(4, 8), pady=(6, 2))
        defrag_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_defrag_label())

        self.defrag_param_label = ttk.Label(f, text="N / X%:")
        self.defrag_param_label.grid(row=2, column=0, sticky="w", pady=2)
        self.defrag_param_entry = ttk.Entry(f, textvariable=self.defrag_param_var, width=8)
        self.defrag_param_entry.grid(row=2, column=1, sticky="w", padx=(4, 0), pady=2)
        self._update_defrag_label()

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
        self.step_btn = ttk.Button(btn_row2, text="Step", command=self.step_once)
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
            "success",
            "failed",
            "avg_util",
            "avg_frag",
            "max_frag",
            "defrags",
            "moved",
            "time_ms",
        )
        headers = {
            "algo": ("Algorithm", 110, "w"),
            "success": ("Success %", 85, "e"),
            "failed": ("Failed", 65, "e"),
            "avg_util": ("Avg Util %", 85, "e"),
            "avg_frag": ("Avg Frag %", 85, "e"),
            "max_frag": ("Max Frag %", 85, "e"),
            "defrags": ("Defrags", 70, "e"),
            "moved": ("Units Moved", 95, "e"),
            "time_ms": ("Time (ms)", 85, "e"),
        }
        self.comp_table = ttk.Treeview(
            parent, columns=cols, show="headings", height=3
        )
        for col, (title, width, anchor) in headers.items():
            self.comp_table.heading(col, text=title)
            self.comp_table.column(col, width=width, anchor=anchor)
        self.comp_table.pack(fill="x", pady=(0, 6))

        self.summary_label = ttk.Label(
            parent,
            text="Run a simulation to compare algorithms.",
            justify="left",
            wraplength=950,
        )
        self.summary_label.pack(fill="x", anchor="w")

    def _build_inspector_tabs(self, notebook):
        # Tab 1: Memory Blocks
        blocks_tab = ttk.Frame(notebook, padding=6)
        notebook.add(blocks_tab, text="Memory Blocks")

        top_bar = ttk.Frame(blocks_tab)
        top_bar.pack(fill="x", pady=(0, 4))
        ttk.Label(top_bar, text="Inspect Algorithm:").pack(side="left")
        self.inspect_combo1 = ttk.Combobox(
            top_bar,
            textvariable=self.inspect_algo_var,
            state="readonly",
            width=16,
        )
        self.inspect_combo1.pack(side="left", padx=(6, 0))
        self.inspect_combo1.bind("<<ComboboxSelected>>", lambda _e: self._refresh_inspector())

        table_wrap = ttk.Frame(blocks_tab)
        table_wrap.pack(fill="both", expand=True)
        self.blocks_table = ttk.Treeview(
            table_wrap, columns=("start", "size", "owner"), show="headings", height=6
        )
        for col, title in (("start", "Start"), ("size", "Size"), ("owner", "Owner")):
            self.blocks_table.heading(col, text=title)
            self.blocks_table.column(col, width=120, anchor="w" if col == "owner" else "e")
        bscroll = ttk.Scrollbar(table_wrap, orient="vertical", command=self.blocks_table.yview)
        self.blocks_table.configure(yscrollcommand=bscroll.set)
        self.blocks_table.pack(side="left", fill="both", expand=True)
        bscroll.pack(side="right", fill="y")

        # Tab 2: Event Log
        log_tab = ttk.Frame(notebook, padding=6)
        notebook.add(log_tab, text="Event Log")

        log_top = ttk.Frame(log_tab)
        log_top.pack(fill="x", pady=(0, 4))
        ttk.Label(log_top, text="Inspect Algorithm:").pack(side="left")
        self.inspect_combo2 = ttk.Combobox(
            log_top,
            textvariable=self.inspect_algo_var,
            state="readonly",
            width=16,
        )
        self.inspect_combo2.pack(side="left", padx=(6, 0))
        self.inspect_combo2.bind("<<ComboboxSelected>>", lambda _e: self._refresh_inspector())

        log_wrap = ttk.Frame(log_tab)
        log_wrap.pack(fill="both", expand=True)
        self.log_list = tk.Listbox(log_wrap, height=6)
        lscroll = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_list.yview)
        self.log_list.configure(yscrollcommand=lscroll.set)
        self.log_list.pack(side="left", fill="both", expand=True)
        lscroll.pack(side="right", fill="y")

        # Tab 3: Guide
        guide_tab = ttk.Frame(notebook, padding=8)
        notebook.add(guide_tab, text="How It Works (Guide)")
        guide_text = tk.Text(guide_tab, wrap="word", height=8, relief="flat")
        guide_text.insert("1.0", GUIDE_TEXT)
        guide_text.configure(state="disabled")
        gscroll = ttk.Scrollbar(guide_tab, orient="vertical", command=guide_text.yview)
        guide_text.configure(yscrollcommand=gscroll.set)
        guide_text.pack(side="left", fill="both", expand=True)
        gscroll.pack(side="right", fill="y")

    # ------------------------------------------------------------------
    # Configuration & State Helpers
    # ------------------------------------------------------------------
    def _selected_keys(self) -> list[str]:
        return [k for k, var in self.algo_vars.items() if var.get()]

    def _read_config(self):
        try:
            mem_size = int(self.mem_size_var.get())
            num_ops = int(self.ops_var.get())
            max_size = int(self.max_size_var.get())
            alloc_pct = float(self.alloc_pct_var.get())
            seed = int(self.seed_var.get())
            defrag_param = float(self.defrag_param_var.get())
        except ValueError as err:
            raise ValueError("All numeric fields must contain valid numbers.") from err

        if mem_size <= 0:
            raise ValueError("Memory Size must be positive.")
        if num_ops <= 0:
            raise ValueError("Operations must be positive.")
        if max_size <= 0 or max_size > mem_size:
            raise ValueError("Max Process Size must be between 1 and Memory Size.")
        if not (10 <= alloc_pct <= 95):
            raise ValueError("Alloc Chance % should be between 10 and 95.")

        keys = self._selected_keys()
        if not keys:
            raise ValueError("Select at least one algorithm to compare.")

        mode = DEFRAG_MODES[self.defrag_mode_var.get()]
        policy = DefragPolicy(
            mode=mode,
            interval=max(1, int(defrag_param)),
            threshold=max(1.0, min(99.0, defrag_param)),
        )
        return mem_size, num_ops, max_size, alloc_pct / 100.0, seed, keys, policy

    def _update_defrag_label(self):
        mode = DEFRAG_MODES[self.defrag_mode_var.get()]
        if mode == "every_n":
            self.defrag_param_label.configure(text="Every N ops:")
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
            info_lbl = ttk.Label(hdr, textvariable=info_var)
            info_lbl.pack(side="right")

            canvas = tk.Canvas(
                row,
                height=BAR_HEIGHT,
                bg="white",
                highlightthickness=1,
                highlightbackground="black",
            )
            canvas.pack(fill="x", pady=(2, 0))
            canvas.bind("<Configure>", lambda _e, k=key: self._draw_single_bar(k))
            self._bar_widgets[key] = (canvas, info_var, info_lbl)

        axis = ttk.Frame(self.bars_frame)
        axis.pack(fill="x")
        ttk.Label(axis, text="0").pack(side="left")
        ttk.Label(axis, text=f"{mem_size} units").pack(side="right")

        # Update inspector dropdowns
        names = [ALLOCATORS[k].name for k in keys]
        self.inspect_combo1.configure(values=names)
        self.inspect_combo2.configure(values=names)
        if self.inspect_algo_var.get() not in names and names:
            self.inspect_algo_var.set(names[0])

    def _reset_simulation(self) -> bool:
        self._cancel_animation()
        try:
            mem_size, num_ops, max_size, alloc_prob, seed, keys, policy = self._read_config()
        except ValueError as err:
            self.status_var.set(str(err))
            return False

        self._active_policy = policy
        self._active_mem_size = mem_size
        self.ops = generate_workload(
            seed=seed, num_ops=num_ops, max_size=max_size, alloc_prob=alloc_prob
        )
        self.op_index = 0
        self.trackers = {k: _SimTracker(k, mem_size) for k in keys}

        self._rebuild_bar_widgets(keys, mem_size)
        self._refresh_all()
        self.status_var.set(
            f"Loaded {len(self.ops)} operations (seed {seed}, memory {mem_size}). Ready."
        )
        return True

    # ------------------------------------------------------------------
    # Refreshing Visuals
    # ------------------------------------------------------------------
    def _draw_single_bar(self, key: str):
        if key not in self._bar_widgets or key not in self.trackers:
            return
        canvas, _, _ = self._bar_widgets[key]
        sim = self.trackers[key].sim
        canvas.delete("all")
        width = canvas.winfo_width()
        if width <= 1:
            return
        for x0, x1, pid in bar_segments(get_snapshot(sim), sim.total_size, width):
            fill = "white" if pid is None else "#c8c8c8"
            canvas.create_rectangle(x0, 0, x1, BAR_HEIGHT, fill=fill, outline="black")
            if pid is not None and x1 - x0 >= MIN_LABEL_WIDTH:
                canvas.create_text((x0 + x1) // 2, BAR_HEIGHT // 2, text=str(pid))

    def _refresh_bars(self):
        for key, tracker in self.trackers.items():
            if key in self._bar_widgets:
                _, info_var, _ = self._bar_widgets[key]
                info_var.set(format_live_header(tracker.sim))
                self._draw_single_bar(key)

    def _refresh_comparison(self):
        self.comp_table.delete(*self.comp_table.get_children())
        results = [t.to_result() for t in self.trackers.values()]
        for res in results:
            self.comp_table.insert("", "end", values=comparison_row(res))
        if self.op_index > 0:
            self.summary_label.configure(text="\n".join(summarize_comparison(results)))
        else:
            self.summary_label.configure(
                text="Run a simulation to compare algorithms."
            )

    def _refresh_inspector(self):
        selected_name = self.inspect_algo_var.get()
        tracker = next(
            (t for t in self.trackers.values() if t.sim.allocator.name == selected_name),
            next(iter(self.trackers.values()), None),
        )
        self.blocks_table.delete(*self.blocks_table.get_children())
        self.log_list.delete(0, "end")
        if tracker is None:
            return

        for row in table_rows(get_snapshot(tracker.sim)):
            self.blocks_table.insert("", "end", values=row)

        log = get_log(tracker.sim)
        # Keep the listbox snappy by showing the most recent 300 entries
        for entry in log[-300:]:
            self.log_list.insert("end", entry_text(entry))
        self.log_list.see("end")

    def _refresh_all(self):
        self._refresh_bars()
        self._refresh_comparison()
        self._refresh_inspector()
        self.progress_var.set(f"Progress: {self.op_index}/{len(self.ops)} ops")

    # ------------------------------------------------------------------
    # Execution Controls
    # ------------------------------------------------------------------
    def reset_all(self):
        self._reset_simulation()

    def step_once(self):
        if self._running:
            return
        if not self.ops or self.op_index >= len(self.ops):
            if not self._reset_simulation():
                return
        if self.op_index < len(self.ops):
            op = self.ops[self.op_index]
            step_num = self.op_index + 1
            for tracker in self.trackers.values():
                tracker.step(op, step_num, self._active_policy)
            self.op_index += 1
            self._refresh_all()
            self.status_var.set(
                f"Step {self.op_index}/{len(self.ops)}: "
                + " ".join(str(x) for x in op)
            )

    def run_instant(self):
        if not self._reset_simulation():
            return
        while self.op_index < len(self.ops):
            op = self.ops[self.op_index]
            step_num = self.op_index + 1
            for tracker in self.trackers.values():
                tracker.step(op, step_num, self._active_policy)
            self.op_index += 1
        self._refresh_all()
        self.status_var.set(
            f"Completed {len(self.ops)} operations across {len(self.trackers)} algorithm(s)."
        )

    def run_animated(self):
        if self._running:
            return
        if self.op_index == 0 or self.op_index >= len(self.ops):
            if not self._reset_simulation():
                return
        self._running = True
        self._set_running_buttons(True)
        self.status_var.set("Simulation running...")
        self._animate_tick()

    def pause(self):
        self._cancel_animation()
        self.status_var.set(f"Paused at {self.op_index}/{len(self.ops)} operations.")

    def _animate_tick(self):
        if not self._running:
            return
        batch_size, delay_ms = SPEED_OPTIONS[self.speed_var.get()]
        end_idx = min(self.op_index + batch_size, len(self.ops))
        while self.op_index < end_idx:
            op = self.ops[self.op_index]
            step_num = self.op_index + 1
            for tracker in self.trackers.values():
                tracker.step(op, step_num, self._active_policy)
            self.op_index += 1

        self._refresh_all()

        if self.op_index >= len(self.ops):
            self._cancel_animation()
            self.status_var.set(
                f"Completed {len(self.ops)} operations across {len(self.trackers)} algorithm(s)."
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


def main():
    root = tk.Tk()
    root.title("RAM Allocation & Fragmentation Simulator")
    root.geometry("1040x780")
    root.minsize(900, 660)
    MemoryMonitor(root).pack(fill="both", expand=True)
    root.mainloop()


if __name__ == "__main__":
    main()
