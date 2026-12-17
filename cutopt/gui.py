"""Simple Tkinter GUI: pick a cabinet CSV, tweak settings, preview sheets, export."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from .assembly import assembly_figure
from .cabinets import GRAIN_STYLES, load_cabinets
from .edgebanding import banding_report
from .instructions import fence_summary, sheet_text
from .models import Settings
from .optimizer import optimize
from .render import _cabinet_colors, draw_sheet, export_pdf, export_pngs, export_text
from .units import fmt, parse_length

FIELDS = [  # (attribute, label)
    ("kerf", "Blade kerf"),
    ("max_rip", "Max rip width (fence)"),
    ("sheet_length", "Sheet length (grain)"),
    ("sheet_width", "Sheet width"),
    ("edge_trim", "Edge trim"),
    ("carcass_thickness", "Carcass thickness"),
    ("back_thickness", "Back thickness"),
    ("top_stringer_width", "Top stringer width"),
    ("back_top_width", "Back Top width"),
    ("back_bottom_width", "Back Bottom width"),
    ("shelf_setback", "Face-to-shelf depth"),
    ("band_allowance", "Banding allowance / edge"),
    ("band_waste_pct", "Banding waste %"),
    ("band_roll_ft", "Banding roll (ft)"),
]


class App(ttk.Frame):
    def __init__(self, master: tk.Tk, csv_path: str | None = None):
        super().__init__(master, padding=8)
        self.master = master
        master.title("Plywood Cut Optimizer")
        master.geometry("1250x820")
        self.grid(sticky="nsew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(0, weight=1)

        self.result = None
        self.pages: list[tuple] = []  # (layout, sheet)
        self.colors = {}

        self.csv_var = tk.StringVar(value=csv_path or "")
        self.vars = {}
        self.grain_var = tk.BooleanVar(value=True)
        self.grain_style_var = tk.StringVar(value="vertical")
        self.group_var = tk.BooleanVar(value=False)
        self.offcut_var = tk.BooleanVar(value=True)
        self.band_var = tk.BooleanVar(value=False)
        self._build()
        if csv_path:
            self.after(100, self.run)

    # ---------- layout ----------
    def _build(self):
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Cabinet CSV:").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(top, textvariable=self.csv_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(top, text="Browse…", command=self.browse).grid(row=0, column=2, padx=4)
        ttk.Button(top, text="Optimize", command=self.run).grid(row=0, column=3)

        left = ttk.Frame(self)
        left.grid(row=1, column=0, sticky="nsw", padx=(0, 8))
        box = ttk.LabelFrame(left, text="Settings (inches; fractions OK)", padding=6)
        box.grid(row=0, column=0, sticky="ew")
        d = Settings()
        for i, (attr, label) in enumerate(FIELDS):
            ttk.Label(box, text=label).grid(row=i, column=0, sticky="w", pady=1)
            v = tk.StringVar(value=fmt(getattr(d, attr), unit=False))
            ttk.Entry(box, textvariable=v, width=9).grid(row=i, column=1, pady=1)
            self.vars[attr] = v
        ttk.Label(box, text="Grain style").grid(row=len(FIELDS), column=0, sticky="w", pady=1)
        ttk.Combobox(box, textvariable=self.grain_style_var, values=GRAIN_STYLES,
                     state="readonly", width=10).grid(row=len(FIELDS), column=1, pady=1)
        ttk.Checkbutton(box, text="Respect grain direction", variable=self.grain_var).grid(
            row=len(FIELDS) + 1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Checkbutton(box, text="Group cuts by cabinet", variable=self.group_var).grid(
            row=len(FIELDS) + 2, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(box, text="   Use offcuts across cabinets", variable=self.offcut_var).grid(
            row=len(FIELDS) + 3, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(box, text="Edge banding (front edges)", variable=self.band_var).grid(
            row=len(FIELDS) + 4, column=0, columnspan=2, sticky="w")

        exp = ttk.LabelFrame(left, text="Export", padding=6)
        exp.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Button(exp, text="PDF (all sheets)…", command=self.save_pdf).grid(sticky="ew")
        ttk.Button(exp, text="PNG per sheet…", command=self.save_pngs).grid(sticky="ew", pady=2)
        ttk.Button(exp, text="Cut list (.txt)…", command=self.save_text).grid(sticky="ew")

        sumf = ttk.LabelFrame(left, text="Summary", padding=6)
        sumf.grid(row=2, column=0, sticky="nsew")
        left.rowconfigure(2, weight=1)
        self.summary = tk.Text(sumf, width=34, height=14, wrap="word", font=("Menlo", 10),
                               relief="flat", background=self.master.cget("background"))
        self.summary.pack(fill="both", expand=True)

        tabs = ttk.Notebook(self)
        tabs.grid(row=1, column=1, sticky="nsew")
        right = ttk.Frame(tabs, padding=4)
        asm = ttk.Frame(tabs, padding=4)
        tabs.add(right, text="Cut sheets")
        tabs.add(asm, text="Assembly")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=3)
        right.rowconfigure(2, weight=2)

        nav = ttk.Frame(right)
        nav.grid(row=0, column=0, sticky="ew")
        ttk.Button(nav, text="◀ Prev", command=lambda: self.step(-1)).pack(side="left")
        self.page_var = tk.StringVar()
        self.page_box = ttk.Combobox(nav, textvariable=self.page_var, state="readonly",
                                     width=40)
        self.page_box.pack(side="left", padx=6)
        self.page_box.bind("<<ComboboxSelected>>", lambda e: self.show(self.page_box.current()))
        ttk.Button(nav, text="Next ▶", command=lambda: self.step(1)).pack(side="left")

        self.fig = Figure(figsize=(9, 5))
        self.canvas = FigureCanvasTkAgg(self.fig, master=right)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")
        self.canvas.get_tk_widget().bind("<Configure>", lambda e: self.after_idle(self.redraw))

        self.steps = tk.Text(right, height=12, font=("Menlo", 10), wrap="none")
        self.steps.grid(row=2, column=0, sticky="nsew", pady=(6, 0))
        self.current = 0

        asm.columnconfigure(0, weight=1)
        asm.rowconfigure(1, weight=1)
        anav = ttk.Frame(asm)
        anav.grid(row=0, column=0, sticky="ew")
        ttk.Button(anav, text="◀ Prev", command=lambda: self.step_cab(-1)).pack(side="left")
        self.cab_box = ttk.Combobox(anav, state="readonly", width=40)
        self.cab_box.pack(side="left", padx=6)
        self.cab_box.bind("<<ComboboxSelected>>", lambda e: self.show_cab(self.cab_box.current()))
        ttk.Button(anav, text="Next ▶", command=lambda: self.step_cab(1)).pack(side="left")
        self.asm_fig = Figure(figsize=(11, 8.5))
        self.asm_canvas = FigureCanvasTkAgg(self.asm_fig, master=asm)
        self.asm_canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")
        self.cab_current = 0

    # ---------- actions ----------
    def browse(self):
        f = filedialog.askopenfilename(filetypes=[("CSV / text", "*.csv *.txt"), ("All", "*")])
        if f:
            self.csv_var.set(f)
            self.run()

    def settings(self) -> Settings:
        kw = {}
        for attr, label in FIELDS:
            try:
                kw[attr] = parse_length(self.vars[attr].get())
            except ValueError:
                raise ValueError(f"{label}: can't read {self.vars[attr].get()!r}") from None
        if kw["sheet_width"] > kw["sheet_length"]:
            kw["sheet_width"], kw["sheet_length"] = kw["sheet_length"], kw["sheet_width"]
        return Settings(respect_grain=self.grain_var.get(),
                        grain_style=self.grain_style_var.get(),
                        group_by_cabinet=self.group_var.get(),
                        use_offcuts=self.offcut_var.get(),
                        edge_banding=self.band_var.get(), **kw)

    def run(self):
        path = self.csv_var.get().strip()
        if not path:
            self.browse()
            return
        try:
            self.result = optimize(load_cabinets(path), self.settings())
        except (OSError, ValueError) as e:
            messagebox.showerror("Can't optimize", str(e))
            return
        r = self.result
        self.colors = _cabinet_colors(r)
        self.pages = [(lay, sh) for lay in r.layouts for sh in lay.sheets]
        self.page_box["values"] = [f"{lay.material} — {sh.title} ({sh.index}/{len(lay.sheets)})"
                                   for lay, sh in self.pages]
        lines = [f"{len(r.cabinets)} cabinet rows, {len(r.parts)} parts", ""]
        for lay in r.layouts:
            lines.append(f"{lay.material}: {len(lay.sheets)} sheet(s)")
            fs = fence_summary(lay)
            if fs:
                lines.append("  fence: " + ", ".join(f"{fmt(w)}×{k}" for w, k in fs))
        if r.settings.edge_banding:
            b = banding_report(r.cabinets, r.settings)
            lines += ["", f"Edge banding: {b.edges} edges, {b.net / 12:.1f} ft",
                      f"  buy {b.gross / 12:.1f} ft"
                      + (f" ({b.rolls} x {r.settings.band_roll_ft:g} ft rolls)"
                         if r.settings.band_roll_ft > 0 else "")]
        for w in r.warnings:
            lines += ["", "⚠ " + w]
        self.summary.delete("1.0", "end")
        self.summary.insert("1.0", "\n".join(lines))
        self.show(0)
        self.cab_box["values"] = [f"{c.name}  ({c.type}, x{c.qty})" for c in r.cabinets]
        self.show_cab(0)

    def step_cab(self, delta: int):
        if self.result and self.result.cabinets:
            self.show_cab((self.cab_current + delta) % len(self.result.cabinets))

    def show_cab(self, i: int):
        if not (self.result and self.result.cabinets):
            return
        self.cab_current = i
        self.cab_box.current(i)
        self.asm_fig.clear()
        assembly_figure(self.result.cabinets[i], self.result.settings, self.asm_fig)
        self.asm_canvas.draw_idle()

    def step(self, delta: int):
        if self.pages:
            self.show((self.current + delta) % len(self.pages))

    def show(self, i: int):
        if not self.pages:
            return
        self.current = i
        self.page_box.current(i)
        lay, sh = self.pages[i]
        self.steps.delete("1.0", "end")
        self.steps.insert("1.0", "\n".join(sheet_text(sh, lay, len(lay.sheets))))
        self.redraw()

    def redraw(self):
        if not self.pages:
            return
        lay, sh = self.pages[self.current]
        self.fig.clear()
        ax = self.fig.add_axes([0.01, 0.01, 0.98, 0.98])
        draw_sheet(ax, sh, lay, self.colors)
        self.canvas.draw_idle()

    def _need_result(self) -> bool:
        if self.result is None:
            messagebox.showinfo("Nothing yet", "Load a CSV and click Optimize first.")
            return False
        return True

    def _default_name(self, suffix: str) -> str:
        return Path(self.csv_var.get() or "cutplan").stem + suffix

    def save_pdf(self):
        if self._need_result():
            f = filedialog.asksaveasfilename(defaultextension=".pdf",
                                             initialfile=self._default_name("_cutplan.pdf"))
            if f:
                export_pdf(self.result, f)
                messagebox.showinfo("Saved", f"Wrote {f}")

    def save_pngs(self):
        if self._need_result():
            d = filedialog.askdirectory()
            if d:
                n = len(export_pngs(self.result, d))
                messagebox.showinfo("Saved", f"Wrote {n} PNG file(s) to {d}")

    def save_text(self):
        if self._need_result():
            f = filedialog.asksaveasfilename(defaultextension=".txt",
                                             initialfile=self._default_name("_cutlist.txt"))
            if f:
                export_text(self.result, f)
                messagebox.showinfo("Saved", f"Wrote {f}")


def main(argv: list[str] | None = None) -> None:
    import sys
    args = sys.argv[1:] if argv is None else argv
    root = tk.Tk()
    App(root, args[0] if args else None)
    root.mainloop()


if __name__ == "__main__":
    main()
