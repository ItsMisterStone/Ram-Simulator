"""Dedicated Large-Scale Hierarchical Hybrid Memory Allocation Lab."""
import random
import tkinter as tk
from tkinter import ttk

from ramsim.analysis.compare import DefragPolicy
from ramsim.analysis.hierarchical_runner import (
    LargeScaleRunner,
    generate_large_workload,
)
from ramsim.core.hierarchical import (
    GB_UNIT,
    KB_UNIT,
    MB_UNIT,
    format_bytes,
)

BAR_HEIGHT = 28

ALGO_OPTIONS = {
    "Hierarchical Hybrid": "hierarchical",
    "First Fit": "first",
    "Best Fit": "best",
}

DEFRAG_MODES = {
    "Off (no defrag)": "off",
    "Every N ticks": "every_n",
    "When Frag >= X%": "threshold",
    "Recover on Fail (defrag+retry)": "on_fail",
}

CATEGORY_COLORS = {
    "byte": "#58a6ff",
    "kb": "#3fb950",
    "mb": "#f0883e",
    "": "#c8c8c8",
}

SPEED_OPTIONS = {
    "Slow": (1, 100),
    "Medium": (5, 30),
    "Fast": (20, 15),
}

GUIDE_TEXT = """\
HIERARCHICAL HYBRID MEMORY ALLOCATION LAB
This page runs ONE selected algorithm (Hierarchical Hybrid, First Fit, or Best Fit) on a
large mixed Byte / KB / MB workload and reports full allocation statistics.

HIERARCHICAL POOLS (Linear Size Progression, 4 GB Default RAM)
• Byte Pool: 1 B, 2 B, 3 B, ... up to 2 KB total (63 blocks = 2,016 B).
• KB Pool:   1 KB, 2 KB, 3 KB, ... up to 2 MB total (63 blocks = 2,016 KB).
• MB Pool:   1 MB, 2 MB, 3 MB, ... up to 2 GB total (63 blocks = 2,016 MB).
• Shared General-Purpose Fallback: Remaining ~2 GB RAM accessible to all three categories,
  supporting First/Best/Worst Fit, splitting, merging, size-aware placement preferences,
  and independent compaction.

KEY CONSTRAINTS
• Dedicated blocks are NEVER split, merged, or moved during compaction.
• Unused space inside a larger dedicated block is tracked as internal fragmentation.
"""


class HierarchicalLabFrame(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=10)
        self.schedule = []
        self.tick_index = 0
        self.runner: LargeScaleRunner | None = None
        self._after_id = None
        self._running = False

        # Controls
        self.algo_var = tk.StringVar(value="Hierarchical Hybrid")
        self.mem_mb_var = tk.StringVar(value="4096")
        self.ticks_var = tk.StringVar(value="500")
        self.arrivals_var = tk.StringVar(value="4")
        self.min_life_var = tk.StringVar(value="1")
        self.max_life_var = tk.StringVar(value="200")
        self.min_size_var = tk.StringVar(value="1")
        self.min_unit_var = tk.StringVar(value="B")
        self.max_size_var = tk.StringVar(value="100")
        self.max_unit_var = tk.StringVar(value="MB")
        self.dist_var = tk.StringVar(value="Realistic OS (70/25/5%)")
        self.life_mode_var = tk.StringVar(value="Realistic OS")
        self.seed_var = tk.StringVar(value="1")

        self.ded_ratio_var = tk.StringVar(value="100")
        self.shared_strat_var = tk.StringVar(value="First Fit")
        self.size_aware_var = tk.BooleanVar(value=True)
        self.defrag_mode_var = tk.StringVar(value="Recover on Fail (defrag+retry)")
        self.defrag_param_var = tk.StringVar(value="50")
        self.speed_var = tk.StringVar(value="Medium")

        self.status_var = tk.StringVar(value="Ready.")
        self.progress_var = tk.StringVar(value="Tick: 0/0")
        self._stat_vars: dict[str, tk.StringVar] = {}
        self._region_bars: dict[str, tuple[tk.Canvas, tk.StringVar]] = {}

        self._vcmd_int = (self.register(self._validate_int), "%P")

        self._build_ui()
        self._reset_simulation()

    def _validate_int(self, proposed: str) -> bool:
        return proposed == "" or (proposed.isdigit() and len(proposed) <= 6)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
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

        # Header + Algorithm selection
        top = ttk.Frame(self.content)
        top.pack(fill="x", pady=(0, 8))
        self._build_workload_panel(top)
        self._build_pool_panel(top)
        self._build_run_panel(top)

        # Live Memory Regions
        self.regions_frame = ttk.LabelFrame(
            self.content, text="Live Memory Pools & Regions", padding=8
        )
        self.regions_frame.pack(fill="x", pady=(0, 8))

        # Full Statistics Dashboard
        stats_frame = ttk.LabelFrame(
            self.content, text="Full Performance Statistics", padding=8
        )
        stats_frame.pack(fill="x", pady=(0, 8))
        self._build_stats_dashboard(stats_frame)

        # Inspector Tabs (distinct buttons)
        insp = ttk.LabelFrame(self.content, text="Details & Summary", padding=8)
        insp.pack(fill="both", expand=True)
        self._build_tabs(insp)

        # Pinned status bar
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        ttk.Label(bar, textvariable=self.progress_var).pack(side="right")

    def _on_mousewheel(self, event):
        if not self.winfo_ismapped():
            return
        if event.widget.winfo_toplevel() is not self.winfo_toplevel():
            return
        widget = event.widget
        if widget in (
            getattr(self, "failed_table", None),
            getattr(self, "pool_table", None),
            getattr(self, "guide_text", None),
        ):
            return
        try:
            if self._scroll_canvas.winfo_exists():
                self._scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except tk.TclError:
            pass

    def _build_workload_panel(self, parent):
        f = ttk.LabelFrame(parent, text="1. Algorithm & Large-Scale Workload", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Algorithm:").grid(row=0, column=0, sticky="w", pady=2)
        cb = ttk.Combobox(
            f, textvariable=self.algo_var, values=list(ALGO_OPTIONS.keys()),
            state="readonly", width=18,
        )
        cb.grid(row=0, column=1, columnspan=3, sticky="w", padx=(4, 0))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._on_param_change())

        ttk.Label(f, text="Memory (MB):").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Combobox(
            f, textvariable=self.mem_mb_var,
            values=["1024", "2048", "4096", "8192"], width=7,
            validate="key", validatecommand=self._vcmd_int,
        ).grid(row=1, column=1, sticky="w", padx=(4, 10))

        ttk.Label(f, text="Ticks:").grid(row=1, column=2, sticky="w")
        ttk.Entry(
            f, textvariable=self.ticks_var, width=7,
            validate="key", validatecommand=self._vcmd_int,
        ).grid(row=1, column=3, sticky="w", padx=(4, 0))

        ttk.Label(f, text="Arrivals/tick:").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(
            f, textvariable=self.arrivals_var, width=7,
            validate="key", validatecommand=self._vcmd_int,
        ).grid(row=2, column=1, sticky="w", padx=(4, 10))

        ttk.Label(f, text="Life (min/max):").grid(row=2, column=2, sticky="w")
        lb = ttk.Frame(f)
        lb.grid(row=2, column=3, sticky="w", padx=(4, 0))
        ttk.Entry(lb, textvariable=self.min_life_var, width=3,
                  validate="key", validatecommand=self._vcmd_int).pack(side="left")
        ttk.Label(lb, text="-").pack(side="left", padx=2)
        ttk.Entry(lb, textvariable=self.max_life_var, width=3,
                  validate="key", validatecommand=self._vcmd_int).pack(side="left")

        ttk.Label(f, text="Min Size:").grid(row=3, column=0, sticky="w", pady=2)
        min_b = ttk.Frame(f)
        min_b.grid(row=3, column=1, sticky="w", padx=(4, 10))
        ttk.Entry(min_b, textvariable=self.min_size_var, width=5,
                  validate="key", validatecommand=self._vcmd_int).pack(side="left")
        ttk.Combobox(min_b, textvariable=self.min_unit_var,
                     values=["B", "KB", "MB"], state="readonly", width=4).pack(side="left", padx=(2, 0))

        ttk.Label(f, text="Max Size:").grid(row=3, column=2, sticky="w")
        max_b = ttk.Frame(f)
        max_b.grid(row=3, column=3, sticky="w", padx=(4, 0))
        ttk.Entry(max_b, textvariable=self.max_size_var, width=5,
                  validate="key", validatecommand=self._vcmd_int).pack(side="left")
        ttk.Combobox(max_b, textvariable=self.max_unit_var,
                     values=["B", "KB", "MB"], state="readonly", width=4).pack(side="left", padx=(2, 0))

        ttk.Label(f, text="Distribution:").grid(row=4, column=0, sticky="w", pady=2)
        ttk.Combobox(
            f, textvariable=self.dist_var,
            values=[
                "Realistic OS (70/25/5%)",
                "Log-Uniform (balanced)",
                "Uniform (linear)",
            ],
            state="readonly", width=19,
        ).grid(row=4, column=1, sticky="w", padx=(4, 10))

        ttk.Label(f, text="Seed:").grid(row=4, column=2, sticky="w")
        sb = ttk.Frame(f)
        sb.grid(row=4, column=3, sticky="w", padx=(4, 0))
        ttk.Entry(sb, textvariable=self.seed_var, width=5,
                  validate="key", validatecommand=self._vcmd_int).pack(side="left")
        ttk.Button(sb, text="New", width=4, command=self._randomize_seed).pack(
            side="left", padx=(3, 0)
        )

        ttk.Label(f, text="Life Mode:").grid(row=5, column=0, sticky="w", pady=2)
        ttk.Combobox(
            f, textvariable=self.life_mode_var,
            values=["Realistic OS", "Uniform"],
            state="readonly", width=19,
        ).grid(row=5, column=1, sticky="w", padx=(4, 10))

    def _build_pool_panel(self, parent):
        f = ttk.LabelFrame(parent, text="2. Pool & Defrag Settings", padding=8)
        f.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(f, text="Dedicated %:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(
            f, textvariable=self.ded_ratio_var, width=6,
            validate="key", validatecommand=self._vcmd_int,
        ).grid(row=0, column=1, sticky="w", padx=(4, 0))

        ttk.Label(f, text="Shared Policy:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Combobox(
            f, textvariable=self.shared_strat_var,
            values=["First Fit", "Best Fit", "Worst Fit"],
            state="readonly", width=14,
        ).grid(row=1, column=1, sticky="w", padx=(4, 0))

        ttk.Checkbutton(
            f, text="Size-Aware Shared Placement", variable=self.size_aware_var
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=2)

        ttk.Label(f, text="Defrag Policy:").grid(row=3, column=0, sticky="w", pady=2)
        dcb = ttk.Combobox(
            f, textvariable=self.defrag_mode_var,
            values=list(DEFRAG_MODES.keys()), state="readonly", width=24,
        )
        dcb.grid(row=3, column=1, sticky="w", padx=(4, 0))
        dcb.bind("<<ComboboxSelected>>", lambda _e: self._update_defrag_label())

        self.defrag_param_lbl = ttk.Label(f, text="Parameter:")
        self.defrag_param_lbl.grid(row=4, column=0, sticky="w", pady=2)
        self.defrag_param_entry = ttk.Entry(
            f, textvariable=self.defrag_param_var, width=6,
            validate="key", validatecommand=self._vcmd_int,
        )
        self.defrag_param_entry.grid(row=4, column=1, sticky="w", padx=(4, 0))
        self._update_defrag_label()

    def _build_run_panel(self, parent):
        f = ttk.LabelFrame(parent, text="3. Run", padding=8)
        f.pack(side="left", fill="both", expand=True)

        r1 = ttk.Frame(f)
        r1.pack(fill="x", pady=(0, 4))
        self.run_anim_btn = ttk.Button(r1, text="Run Animated", command=self.run_animated)
        self.run_anim_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.run_inst_btn = ttk.Button(r1, text="Run Instant", command=self.run_instant)
        self.run_inst_btn.pack(side="left", fill="x", expand=True)

        r2 = ttk.Frame(f)
        r2.pack(fill="x", pady=(0, 4))
        self.pause_btn = ttk.Button(r2, text="Pause", command=self.pause, state="disabled")
        self.pause_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.step_btn = ttk.Button(r2, text="Step Tick", command=self.step_once)
        self.step_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(r2, text="Reset", command=self.reset_all).pack(
            side="left", fill="x", expand=True
        )

        r3 = ttk.Frame(f)
        r3.pack(fill="x", pady=(2, 0))
        ttk.Label(r3, text="Speed:").pack(side="left")
        ttk.Combobox(
            r3, textvariable=self.speed_var, values=list(SPEED_OPTIONS.keys()),
            state="readonly", width=9,
        ).pack(side="left", padx=(6, 0))

        legend = ttk.Frame(f)
        legend.pack(fill="x", pady=(8, 0))
        ttk.Label(legend, text="Legend:").pack(side="left", padx=(0, 4))
        for label, color in (("Byte", "#58a6ff"), ("KB", "#3fb950"), ("MB", "#f0883e"), ("Free", "white")):
            sw = tk.Label(legend, text="  ", bg=color, relief="solid", bd=1)
            sw.pack(side="left", padx=(2, 1))
            ttk.Label(legend, text=label).pack(side="left", padx=(0, 6))

    def _build_stats_dashboard(self, parent):
        groups = [
            ("Utilization", [
                ("Total Utilization", "total_util"),
                ("Byte Pool Util", "byte_util"),
                ("KB Pool Util", "kb_util"),
                ("MB Pool Util", "mb_util"),
                ("Shared Fallback Util", "shared_util"),
            ]),
            ("Fragmentation & Speed", [
                ("Internal Frag", "int_frag"),
                ("External Frag", "ext_frag"),
                ("Avg Alloc Time", "avg_alloc"),
                ("Blocks / Alloc", "avg_inspected"),
                ("Fallback Allocs", "fallbacks"),
            ]),
            ("Lifecycle & Compaction", [
                ("Requests / Done", "req_done"),
                ("Success / Fail Rate", "succ_fail"),
                ("Recovered (Defrag)", "recovered"),
                ("Splits / Merges", "splits_merges"),
                ("Compactions / Moved", "comp_moved"),
            ]),
        ]
        for title, items in groups:
            lf = ttk.LabelFrame(parent, text=title, padding=6)
            lf.pack(side="left", fill="both", expand=True, padx=(0, 6))
            for i, (label, key) in enumerate(items):
                ttk.Label(lf, text=label + ":").grid(row=i, column=0, sticky="w", pady=1)
                var = tk.StringVar(value="-")
                ttk.Label(lf, textvariable=var, font=("TkDefaultFont", 9, "bold")).grid(
                    row=i, column=1, sticky="e", padx=(10, 0), pady=1
                )
                self._stat_vars[key] = var
            lf.columnconfigure(1, weight=1)

    def _build_tabs(self, parent):
        btn_bar = ttk.Frame(parent)
        btn_bar.pack(fill="x", pady=(0, 8))

        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_frames: dict[str, ttk.Frame] = {}
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True)

        for name in ("Pool Summary", "Failed Requests", "How It Works"):
            btn = tk.Button(
                btn_bar, text=name, padx=12, pady=4, bd=1,
                command=lambda n=name: self._select_tab(n),
            )
            btn.pack(side="left", padx=(0, 6))
            self._tab_buttons[name] = btn
            self._tab_frames[name] = ttk.Frame(container)

        # Tab 1: Pool Summary
        pt = self._tab_frames["Pool Summary"]
        self.pool_table = ttk.Treeview(
            pt,
            columns=("region", "capacity", "used", "free", "util", "blocks", "extra"),
            show="headings",
            height=5,
        )
        for col, title, w, anc in (
            ("region", "Region", 130, "w"),
            ("capacity", "Capacity", 100, "e"),
            ("used", "Used", 100, "e"),
            ("free", "Free", 100, "e"),
            ("util", "Util %", 75, "e"),
            ("blocks", "Blocks", 70, "e"),
            ("extra", "Internal Frag / Ext Frag", 180, "w"),
        ):
            self.pool_table.heading(col, text=title)
            self.pool_table.column(col, width=w, anchor=anc)
        self.pool_table.pack(fill="both", expand=True)

        # Tab 2: Failed Requests
        ft = self._tab_frames["Failed Requests"]
        fw = ttk.Frame(ft)
        fw.pack(fill="both", expand=True)
        self.failed_table = ttk.Treeview(
            fw, columns=("tick", "pid", "size", "life", "reason"), show="headings", height=6
        )
        for col, title, w, anc in (
            ("tick", "Tick", 70, "e"),
            ("pid", "PID", 80, "w"),
            ("size", "Size", 100, "e"),
            ("life", "Lifetime", 90, "e"),
            ("reason", "Reason", 220, "w"),
        ):
            self.failed_table.heading(col, text=title)
            self.failed_table.column(col, width=w, anchor=anc)
        fsc = ttk.Scrollbar(fw, orient="vertical", command=self.failed_table.yview)
        self.failed_table.configure(yscrollcommand=fsc.set)
        self.failed_table.pack(side="left", fill="both", expand=True)
        fsc.pack(side="right", fill="y")

        # Tab 3: Guide
        gt = self._tab_frames["How It Works"]
        self.guide_text = tk.Text(gt, wrap="word", height=8, relief="flat")
        self.guide_text.insert("1.0", GUIDE_TEXT)
        self.guide_text.configure(state="disabled")
        gsc = ttk.Scrollbar(gt, orient="vertical", command=self.guide_text.yview)
        self.guide_text.configure(yscrollcommand=gsc.set)
        self.guide_text.pack(side="left", fill="both", expand=True)
        gsc.pack(side="right", fill="y")

        self._select_tab("Pool Summary")

    def _select_tab(self, active_name: str):
        for name, frame in self._tab_frames.items():
            if name == active_name:
                frame.pack(fill="both", expand=True)
                self._tab_buttons[name].configure(
                    relief="sunken", bg="#d9e4f1", font=("TkDefaultFont", 9, "bold")
                )
            else:
                frame.pack_forget()
                self._tab_buttons[name].configure(
                    relief="raised", bg="#f0f0f0", font=("TkDefaultFont", 9, "normal")
                )

    # ------------------------------------------------------------------
    # Config & Setup
    # ------------------------------------------------------------------
    def _update_defrag_label(self):
        mode = DEFRAG_MODES[self.defrag_mode_var.get()]
        if mode == "every_n":
            self.defrag_param_lbl.configure(text="Every N ticks:")
            self.defrag_param_entry.configure(state="normal")
        elif mode == "threshold":
            self.defrag_param_lbl.configure(text="Threshold %:")
            self.defrag_param_entry.configure(state="normal")
        else:
            self.defrag_param_lbl.configure(text="Parameter:")
            self.defrag_param_entry.configure(state="disabled")

    def _randomize_seed(self):
        self.seed_var.set(str(random.randint(1, 99999)))
        self.reset_all()

    def _on_param_change(self):
        if not self._running:
            self._reset_simulation()

    def _read_config(self):
        unit_mult = {"B": 1, "KB": KB_UNIT, "MB": MB_UNIT}
        try:
            mem_mb = int(self.mem_mb_var.get())
            ticks = int(self.ticks_var.get())
            arrivals = int(self.arrivals_var.get())
            min_life = int(self.min_life_var.get())
            max_life = int(self.max_life_var.get())
            min_size_val = int(self.min_size_var.get())
            max_size_val = int(self.max_size_var.get())
            seed = int(self.seed_var.get())
            ded_pct = int(self.ded_ratio_var.get())
            dparam = int(self.defrag_param_var.get())
        except ValueError as err:
            raise ValueError("All numeric fields must contain whole numbers.") from err

        min_size_bytes = min_size_val * unit_mult[self.min_unit_var.get()]
        max_size_bytes = max_size_val * unit_mult[self.max_unit_var.get()]
        total_bytes = mem_mb * MB_UNIT

        if not (512 <= mem_mb <= 16384):
            raise ValueError("Memory (MB) must be between 512 and 16384 (0.5–16 GB).")
        if not (1 <= ticks <= 9999):
            raise ValueError("Ticks must be between 1 and 9999.")
        if not (1 <= arrivals <= 20):
            raise ValueError("Arrivals/tick must be between 1 and 20.")
        if min_life <= 0 or max_life < min_life or max_life > 5000:
            raise ValueError("Lifetime must satisfy 1 <= min <= max <= 5000.")
        if min_size_bytes <= 0 or max_size_bytes < min_size_bytes or max_size_bytes > total_bytes:
            raise ValueError("Size range must satisfy 1 B <= Min <= Max <= Total RAM.")
        if not (10 <= ded_pct <= 100):
            raise ValueError("Dedicated % must be between 10 and 100.")

        strat_map = {"First Fit": "first", "Best Fit": "best", "Worst Fit": "worst"}
        dist_label = self.dist_var.get()
        if "Realistic" in dist_label:
            dist = "realistic"
        elif "Log" in dist_label:
            dist = "log_uniform"
        else:
            dist = "uniform"
        policy = DefragPolicy(
            mode=DEFRAG_MODES[self.defrag_mode_var.get()],
            interval=max(1, dparam),
            threshold=float(max(1, min(99, dparam))),
        )
        return (
            ALGO_OPTIONS[self.algo_var.get()],
            total_bytes,
            ticks,
            arrivals,
            min_life,
            max_life,
            min_size_bytes,
            max_size_bytes,
            dist,
            seed,
            ded_pct / 100.0,
            strat_map[self.shared_strat_var.get()],
            self.size_aware_var.get(),
            policy,
        )

    def _rebuild_region_bars(self):
        for child in self.regions_frame.winfo_children():
            child.destroy()
        self._region_bars.clear()

        if self.runner is None:
            return
        if self.runner.algorithm_key == "hierarchical":
            names = [
                ("byte", "Byte Pool (Dedicated)"),
                ("kb", "KB Pool (Dedicated)"),
                ("mb", "MB Pool (Dedicated)"),
                ("shared", "Shared General-Purpose Fallback"),
            ]
        else:
            names = [("shared", f"{self.runner.allocator.name} (Unified RAM)")]

        for key, label in names:
            row = ttk.Frame(self.regions_frame)
            row.pack(fill="x", pady=(0, 5))
            hdr = ttk.Frame(row)
            hdr.pack(fill="x")
            ttk.Label(hdr, text=label, font=("TkDefaultFont", 9, "bold")).pack(side="left")
            info_var = tk.StringVar(value="")
            ttk.Label(hdr, textvariable=info_var).pack(side="right")
            canvas = tk.Canvas(
                row, height=BAR_HEIGHT, bg="white",
                highlightthickness=1, highlightbackground="black",
            )
            canvas.pack(fill="x", pady=(2, 0))
            canvas.bind("<Configure>", lambda _e, k=key: self._draw_region(k))
            self._region_bars[key] = (canvas, info_var)

    def _reset_simulation(self) -> bool:
        self._cancel_animation()
        try:
            (
                algo_key, total_bytes, ticks, arrivals, min_life, max_life,
                min_size_bytes, max_size_bytes, dist,
                seed, ded_ratio, shared_strat, size_aware, policy,
            ) = self._read_config()
        except ValueError as err:
            self.status_var.set(str(err))
            return False

        life_mode = "realistic" if "Realistic" in self.life_mode_var.get() else "uniform"
        self.schedule = generate_large_workload(
            seed=seed,
            num_ticks=ticks,
            arrivals_per_tick=arrivals,
            min_lifetime=min_life,
            max_lifetime=max_life,
            min_size_bytes=min_size_bytes,
            max_size_bytes=max_size_bytes,
            distribution=dist,
            lifetime_mode=life_mode,
        )
        self.tick_index = 0
        self.runner = LargeScaleRunner(
            algorithm=algo_key,
            total_bytes=total_bytes,
            policy=policy,
            shared_strategy=shared_strat,
            size_aware=size_aware,
            dedicated_ratio=ded_ratio,
        )
        self._rebuild_region_bars()
        self._refresh_all()
        self.status_var.set(
            f"Ready: {self.runner.allocator.name} | {format_bytes(total_bytes)} RAM | "
            f"{ticks} ticks ({ticks * arrivals} requests)."
        )
        return True

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _draw_region(self, key: str):
        if self.runner is None or key not in self._region_bars:
            return
        canvas, info_var = self._region_bars[key]
        canvas.delete("all")
        width = canvas.winfo_width()
        if width <= 1:
            return

        alloc = self.runner.allocator
        if key == "shared":
            if hasattr(alloc, "shared_blocks"):
                blocks = alloc.shared_blocks
                start_offset = alloc.shared_start
                total = alloc.shared_total
            else:
                blocks = alloc.blocks
                start_offset = 0
                total = alloc.total_bytes
        else:
            pool = alloc.pools[key]
            blocks = pool.blocks
            start_offset = pool.start_addr
            total = pool.total_bytes

        if total <= 0:
            info_var.set("0 B")
            return

        used = sum(b.size for b in blocks if not b.is_free)
        info_var.set(
            f"{format_bytes(used)} / {format_bytes(total)} ({used / total * 100:.1f}%)  "
            f"|  {len(blocks)} blocks"
        )

        # Fast pixel-span rendering so large block lists never lag the UI
        pixels: list[str | None] = [None] * width
        for b in blocks:
            if b.is_free:
                continue
            x0 = (b.start - start_offset) * width // total
            x1 = (b.end - start_offset) * width // total
            if x1 <= x0:
                x1 = x0 + 1
            if x0 < 0:
                x0 = 0
            if x1 > width:
                x1 = width
            color = CATEGORY_COLORS.get(b.category, "#c8c8c8")
            for px in range(x0, x1):
                pixels[px] = color

        run_start = 0
        run_color = pixels[0]
        for px in range(1, width):
            c = pixels[px]
            if c != run_color:
                if run_color is not None:
                    canvas.create_rectangle(
                        run_start, 0, px, BAR_HEIGHT, fill=run_color, outline=""
                    )
                run_start = px
                run_color = c
        if run_color is not None:
            canvas.create_rectangle(
                run_start, 0, width, BAR_HEIGHT, fill=run_color, outline=""
            )

    def _refresh_all(self):
        if self.runner is None:
            return
        for key in self._region_bars:
            self._draw_region(key)

        st = self.runner.get_stats()
        self._stat_vars["total_util"].set(f"{st.total_util_pct:.1f}%")
        self._stat_vars["byte_util"].set(
            "-" if st.byte_pool_util_pct is None else f"{st.byte_pool_util_pct:.1f}%"
        )
        self._stat_vars["kb_util"].set(
            "-" if st.kb_pool_util_pct is None else f"{st.kb_pool_util_pct:.1f}%"
        )
        self._stat_vars["mb_util"].set(
            "-" if st.mb_pool_util_pct is None else f"{st.mb_pool_util_pct:.1f}%"
        )
        self._stat_vars["shared_util"].set(
            "-" if st.shared_util_pct is None else f"{st.shared_util_pct:.1f}%"
        )
        self._stat_vars["int_frag"].set(
            f"{format_bytes(st.internal_frag_bytes)} ({st.internal_frag_pct:.1f}%)"
        )
        self._stat_vars["ext_frag"].set(f"{st.external_frag_pct:.1f}%")
        self._stat_vars["avg_alloc"].set(f"{st.avg_alloc_us:.2f} µs")
        self._stat_vars["avg_inspected"].set(f"{st.avg_blocks_inspected:.2f}")
        self._stat_vars["fallbacks"].set(str(st.fallback_allocs))
        self._stat_vars["req_done"].set(f"{st.requests} / {st.completed} ({st.active} active)")
        self._stat_vars["succ_fail"].set(f"{st.success_rate:.1f}% / {st.failure_rate:.1f}%")
        self._stat_vars["recovered"].set(str(st.recovered))
        self._stat_vars["splits_merges"].set(f"{st.splits} / {st.merges}")
        self._stat_vars["comp_moved"].set(f"{st.compactions} ({format_bytes(st.bytes_moved)})")

        # Pool table
        self.pool_table.delete(*self.pool_table.get_children())
        summary = self.runner.allocator.region_summary()
        for rname, data in summary.items():
            label = {
                "byte": "Byte Dedicated",
                "kb": "KB Dedicated",
                "mb": "MB Dedicated",
                "shared": "Shared Fallback" if self.runner.algorithm_key == "hierarchical" else "Unified RAM",
            }.get(rname, rname)
            extra = (
                f"Internal: {format_bytes(data['internal_frag'])}"
                if "internal_frag" in data
                else f"External: {data['ext_frag_pct']:.1f}%"
            )
            self.pool_table.insert("", "end", values=(
                label,
                format_bytes(data["capacity"]),
                format_bytes(data["used"]),
                format_bytes(data["free"]),
                f"{data['util_pct']:.1f}%",
                str(int(data["blocks"])),
                extra,
            ))

        # Failed requests table
        self.failed_table.delete(*self.failed_table.get_children())
        for fp in self.runner.failed_processes[-300:]:
            self.failed_table.insert("", "end", values=(
                fp.tick, fp.pid, format_bytes(fp.size), f"{fp.lifetime} ticks", fp.reason
            ))

        self.progress_var.set(f"Tick: {self.tick_index}/{len(self.schedule)}")

    # ------------------------------------------------------------------
    # Execution Controls
    # ------------------------------------------------------------------
    def reset_all(self):
        self._reset_simulation()

    def step_once(self):
        if self._running or self.runner is None:
            return
        if self.tick_index >= len(self.schedule):
            if not self._reset_simulation():
                return
        arrivals = self.schedule[self.tick_index]
        self.runner.step_tick(self.tick_index + 1, arrivals)
        self.tick_index += 1
        self._refresh_all()
        self.status_var.set(f"Tick {self.tick_index}/{len(self.schedule)} completed.")

    def run_instant(self):
        if not self._reset_simulation():
            return
        assert self.runner is not None
        while self.tick_index < len(self.schedule):
            self.runner.step_tick(self.tick_index + 1, self.schedule[self.tick_index])
            self.tick_index += 1
        self._refresh_all()
        st = self.runner.get_stats()
        self.status_var.set(
            f"Done: {st.algorithm} | {st.success_rate:.1f}% success | "
            f"{st.avg_alloc_us:.2f} µs/alloc | {st.avg_blocks_inspected:.2f} blocks/alloc"
        )

    def run_animated(self):
        if self._running:
            return
        if self.tick_index == 0 or self.tick_index >= len(self.schedule):
            if not self._reset_simulation():
                return
        self._running = True
        self._set_running(True)
        self.status_var.set("Simulation running...")
        self._animate_tick()

    def pause(self):
        self._cancel_animation()
        self.status_var.set(f"Paused at tick {self.tick_index}/{len(self.schedule)}.")

    def _animate_tick(self):
        if not self._running or self.runner is None:
            return
        batch, delay = SPEED_OPTIONS[self.speed_var.get()]
        end = min(self.tick_index + batch, len(self.schedule))
        while self.tick_index < end:
            self.runner.step_tick(self.tick_index + 1, self.schedule[self.tick_index])
            self.tick_index += 1
        self._refresh_all()
        if self.tick_index >= len(self.schedule):
            self._cancel_animation()
            st = self.runner.get_stats()
            self.status_var.set(
                f"Done: {st.algorithm} | {st.success_rate:.1f}% success | "
                f"{st.avg_alloc_us:.2f} µs/alloc | {st.avg_blocks_inspected:.2f} blocks/alloc"
            )
        else:
            self._after_id = self.after(delay, self._animate_tick)

    def _cancel_animation(self):
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        self._running = False
        self._set_running(False)

    def _set_running(self, running: bool):
        self.run_anim_btn.configure(state="disabled" if running else "normal")
        self.run_inst_btn.configure(state="disabled" if running else "normal")
        self.step_btn.configure(state="disabled" if running else "normal")
        self.pause_btn.configure(state="normal" if running else "disabled")


def open_hierarchical_window(parent=None):
    """Open the Hierarchical Hybrid Lab in a separate window."""
    if parent is None:
        win = tk.Tk()
    else:
        win = tk.Toplevel(parent)
    win.title("Hierarchical Hybrid Memory Allocation Lab (Large Scale)")
    win.geometry("1120x820")
    win.minsize(960, 680)
    HierarchicalLabFrame(win).pack(fill="both", expand=True)
    return win


def main():
    win = open_hierarchical_window(None)
    win.mainloop()


if __name__ == "__main__":
    main()
