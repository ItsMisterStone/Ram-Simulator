"""Minimal Task-Manager-style simulator window."""
import tkinter as tk
from tkinter import ttk

from ramsim.analysis.workload import generate_workload
from ramsim.config import TOTAL_MEMORY
from ramsim.core.allocators import ALLOCATORS
from ramsim.core.simulator import Simulator
from ramsim.gui.view_model import (bar_segments, format_counters,
                                   format_stats, table_rows)

BAR_HEIGHT = 50
MIN_LABEL_WIDTH = 24  # only write the pid inside a segment if it fits
STRATEGIES = ["first", "best", "worst"]


def make_simulator(name="first"):
    """The ONE place that builds a Simulator. Adjust here if your
    constructor differs (e.g. it takes the strategy name directly)."""
    alloc = ALLOCATORS[name]
    if isinstance(alloc, type):
        alloc = alloc()
    return Simulator(alloc, TOTAL_MEMORY)


def get_snapshot(sim):
    """The ONE place that reaches the Memory object. Adjust the
    attribute name here if yours is not `memory` / `mem`."""
    mem = sim.memory if hasattr(sim, "memory") else sim.mem
    return mem.snapshot()


def get_log(sim):
    log = sim.log
    return log() if callable(log) else log


def entry_text(entry):
    """Text of one LogEntry (adjust if your LogEntry uses another field)."""
    for attr in ("text", "message"):
        if hasattr(entry, attr):
            return str(getattr(entry, attr))
    return str(entry)


def normalize_pid(text):
    text = text.strip()
    return "P" + text if text.isdigit() else text


class MemoryMonitor(ttk.Frame):
    def __init__(self, master, sim):
        super().__init__(master, padding=8)
        self.sim = sim
        self._stat_vars = {}
        self.ops = []
        self.op_index = 0

        self.strategy_var = tk.StringVar(value="first")
        self.pid_var = tk.StringVar()
        self.size_var = tk.StringVar()
        self.seed_var = tk.StringVar(value="1")
        self.ops_var = tk.StringVar(value="300")
        self.defrag_var = tk.StringVar(value="0")
        self.status_var = tk.StringVar(value="Ready")
        self.progress_var = tk.StringVar(value="Workload: none")

        # --- memory bar -------------------------------------------------
        ttk.Label(self, text="Physical memory").pack(anchor="w")
        self.canvas = tk.Canvas(self, height=BAR_HEIGHT, bg="white",
                                highlightthickness=1,
                                highlightbackground="black")
        self.canvas.pack(fill="x", pady=(2, 0))
        self.canvas.bind("<Configure>", lambda e: self.draw_bar())
        axis = ttk.Frame(self)
        axis.pack(fill="x")
        ttk.Label(axis, text="0").pack(side="left")
        ttk.Label(axis, text=f"{TOTAL_MEMORY} units").pack(side="right")

        # --- controls + statistics side by side ------------------------
        middle = ttk.Frame(self)
        middle.pack(fill="x", pady=8)
        self._build_controls(middle)
        self.stats_frame = ttk.LabelFrame(middle, text="Statistics", padding=6)
        self.stats_frame.pack(side="left", fill="both", expand=True, padx=(8, 0))

        # --- tabs: blocks table / log ----------------------------------
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)
        self._build_table_tab(notebook)
        self._build_log_tab(notebook)

        self.refresh()

    # ------------------------------------------------------------------
    # building widgets
    # ------------------------------------------------------------------
    def _build_controls(self, parent):
        c = ttk.LabelFrame(parent, text="Controls", padding=6)
        c.pack(side="left", fill="y")

        ttk.Label(c, text="Strategy").grid(row=0, column=0, sticky="w")
        combo = ttk.Combobox(c, values=STRATEGIES, textvariable=self.strategy_var,
                             state="readonly", width=8)
        combo.grid(row=0, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", self.on_strategy)

        ttk.Label(c, text="PID").grid(row=1, column=0, sticky="w")
        ttk.Entry(c, textvariable=self.pid_var, width=8).grid(row=1, column=1)
        ttk.Label(c, text="Size").grid(row=1, column=2, sticky="w", padx=(8, 0))
        ttk.Entry(c, textvariable=self.size_var, width=8).grid(row=1, column=3)

        ttk.Button(c, text="Alloc", command=self.do_alloc).grid(row=2, column=0, pady=4)
        ttk.Button(c, text="Free", command=self.do_free).grid(row=2, column=1)
        ttk.Button(c, text="Defrag", command=self.do_defrag).grid(row=2, column=2)
        ttk.Button(c, text="Reset", command=self.do_reset).grid(row=2, column=3)

        ttk.Separator(c).grid(row=3, column=0, columnspan=4, sticky="ew", pady=4)

        ttk.Label(c, text="Seed").grid(row=4, column=0, sticky="w")
        ttk.Entry(c, textvariable=self.seed_var, width=8).grid(row=4, column=1)
        ttk.Label(c, text="Ops").grid(row=4, column=2, sticky="w", padx=(8, 0))
        ttk.Entry(c, textvariable=self.ops_var, width=8).grid(row=4, column=3)

        ttk.Label(c, text="Defrag every").grid(row=5, column=0, sticky="w")
        ttk.Entry(c, textvariable=self.defrag_var, width=8).grid(row=5, column=1)
        ttk.Label(c, textvariable=self.progress_var).grid(row=5, column=2, columnspan=2, sticky="w", padx=(8, 0))

        ttk.Button(c, text="Load workload", command=self.load_workload).grid(row=6, column=0, columnspan=2, pady=4)
        ttk.Button(c, text="Step", command=self.step).grid(row=6, column=2)
        ttk.Button(c, text="Run all", command=self.run_all).grid(row=6, column=3)

        ttk.Label(c, textvariable=self.status_var, wraplength=300).grid(
            row=7, column=0, columnspan=4, sticky="w")

    def _build_table_tab(self, notebook):
        frame = ttk.Frame(notebook)
        notebook.add(frame, text="Blocks")
        self.table = ttk.Treeview(frame, columns=("start", "size", "owner"),
                                  show="headings", height=8)
        for col, title in (("start", "Start"), ("size", "Size"), ("owner", "Owner")):
            self.table.heading(col, text=title)
            self.table.column(col, width=100, anchor="w" if col == "owner" else "e")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _build_log_tab(self, notebook):
        frame = ttk.Frame(notebook)
        notebook.add(frame, text="Log")
        self.log_list = tk.Listbox(frame, height=8)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_list.yview)
        self.log_list.configure(yscrollcommand=scroll.set)
        self.log_list.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    # ------------------------------------------------------------------
    # drawing / refreshing
    # ------------------------------------------------------------------
    def draw_bar(self):
        self.canvas.delete("all")
        width = self.canvas.winfo_width()
        if width <= 1:  # window not laid out yet
            return
        for x0, x1, pid in bar_segments(get_snapshot(self.sim), TOTAL_MEMORY, width):
            fill = "white" if pid is None else "#c8c8c8"
            self.canvas.create_rectangle(x0, 0, x1, BAR_HEIGHT, fill=fill, outline="black")
            if pid is not None and x1 - x0 >= MIN_LABEL_WIDTH:
                self.canvas.create_text((x0 + x1) // 2, BAR_HEIGHT // 2, text=str(pid))

    def fill_table(self):
        self.table.delete(*self.table.get_children())
        for row in table_rows(get_snapshot(self.sim)):
            self.table.insert("", "end", values=row)

    def fill_log(self):
        self.log_list.delete(0, "end")
        for entry in get_log(self.sim):
            self.log_list.insert("end", entry_text(entry))
        self.log_list.see("end")

    def update_stats(self):
        rows = format_stats(self.sim.stats()) + format_counters(
            self.sim.requests, self.sim.failures)
        for row, (label, value) in enumerate(rows):
            if label not in self._stat_vars:
                var = tk.StringVar()
                ttk.Label(self.stats_frame, text=label + ":").grid(row=row, column=0, sticky="w")
                ttk.Label(self.stats_frame, textvariable=var).grid(row=row, column=1, sticky="w", padx=12)
                self._stat_vars[label] = var
            self._stat_vars[label].set(value)

    def refresh(self):
        self.draw_bar()
        self.fill_table()
        self.fill_log()
        self.update_stats()
        if self.ops:
            self.progress_var.set(f"Workload: {self.op_index}/{len(self.ops)}")
        else:
            self.progress_var.set("Workload: none")

    def say(self, text):
        self.status_var.set(text)
        self.refresh()

    # ------------------------------------------------------------------
    # manual controls
    # ------------------------------------------------------------------
    def _last_log_text(self):
        log = get_log(self.sim)
        return entry_text(log[-1]) if log else ""

    def do_alloc(self):
        pid = normalize_pid(self.pid_var.get())
        try:
            size = int(self.size_var.get())
        except ValueError:
            self.status_var.set("Size must be a whole number")
            return
        try:
            self.sim.alloc(pid, size)
        except ValueError as err:
            self.status_var.set(f"Cannot allocate: {err}")
            return
        self.say(self._last_log_text())

    def do_free(self):
        pid = normalize_pid(self.pid_var.get())
        try:
            self.sim.free(pid)
        except KeyError:
            self.status_var.set(f"No running process '{pid}'")
            return
        self.say(self._last_log_text())

    def do_defrag(self):
        self.sim.defrag()
        self.say(self._last_log_text())

    def do_reset(self):
        self.sim.reset()
        self.op_index = 0
        self.say("Memory reset")

    def on_strategy(self, _event=None):
        name = self.strategy_var.get()
        self.sim = make_simulator(name)
        self.ops, self.op_index = [], 0
        self.say(f"Strategy: {name} (memory reset)")

    # ------------------------------------------------------------------
    # automated sequence
    # ------------------------------------------------------------------
    def load_workload(self):
        try:
            seed = int(self.seed_var.get())
            count = int(self.ops_var.get())
            every = int(self.defrag_var.get())
        except ValueError:
            self.status_var.set("Seed, Ops and Defrag every must be whole numbers")
            return
        self.ops = generate_workload(seed, num_ops=count, defrag_every=every)
        self.op_index = 0
        self.sim.reset()
        self.say(f"Loaded {len(self.ops)} operations (seed {seed}), memory reset")

    def step(self):
        if self.op_index >= len(self.ops):
            self.status_var.set("No operations left (use Load workload)")
            return
        op = self.ops[self.op_index]
        self.sim.run_ops([op])
        self.op_index += 1
        self.say(f"Step {self.op_index}/{len(self.ops)}: " + " ".join(str(x) for x in op))

    def run_all(self):
        if self.op_index >= len(self.ops):
            self.status_var.set("No operations left (use Load workload)")
            return
        remaining = self.ops[self.op_index:]
        self.sim.run_ops(remaining)
        self.op_index = len(self.ops)
        self.say(f"Ran {len(remaining)} operations")


def main():
    root = tk.Tk()
    root.title("RAM Fragmentation Simulator")
    root.geometry("820x680")
    MemoryMonitor(root, make_simulator("first")).pack(fill="both", expand=True)
    root.mainloop()


if __name__ == "__main__":
    main()