"""Matplotlib rendering of sheet layouts to PDF / PNG (and the GUI preview)."""

from __future__ import annotations

from pathlib import Path

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

from .assembly import assembly_figures, shelves
from .instructions import full_text, panel_letter, parts_table, sheet_cuts, sheet_text
from .models import Layout, Result, Sheet
from .units import fmt

PAGE = (11, 8.5)  # landscape letter
CUT_STYLE = {
    "crosscut": dict(color="#d62728", ls="--", lw=1.6),
    "rip": dict(color="#1f5fbf", ls="-", lw=1.3),
    "track-rip": dict(color="#9a2fbf", ls="--", lw=1.6),
    "trim": dict(color="#e08a00", ls=":", lw=1.8),
}
PALETTE = ["#cfe3f7", "#f9d9b5", "#cdeccd", "#f4c9cf", "#e1d5f2", "#f2e8b3",
           "#c9ecec", "#ead2c2", "#d9d9f2", "#e6f0c4", "#f5d0ea", "#d4e4d0"]


def _cabinet_colors(result_or_layout) -> dict[str, str]:
    parts = (result_or_layout.parts if isinstance(result_or_layout, Result)
             else [p.part for p in result_or_layout.parts])
    colors: dict[str, str] = {}
    for p in parts:
        base = p.cabinet.split(" #")[0]
        if base not in colors:
            colors[base] = PALETTE[len(colors) % len(PALETTE)]
    return colors


def draw_sheet(ax, sheet: Sheet, layout: Layout, colors: dict[str, str] | None = None,
               pts_per_inch: float | None = None) -> None:
    """Draw one sheet into a matplotlib Axes. x = along grain, y = across grain."""
    colors = colors or _cabinet_colors(layout)
    L, W = sheet.length, sheet.width
    if pts_per_inch is None:
        bbox = ax.get_position()
        pts_per_inch = bbox.width * ax.figure.get_figwidth() * 72 / (L + 6)

    ax.set_aspect("equal")
    ax.set_xlim(-2, L + 2)
    ax.set_ylim(-4, W + 5)
    ax.axis("off")

    # Sheet: hatched background = waste.
    ax.add_patch(Rectangle((0, 0), L, W, fc="#eeeeee", ec="black", lw=1.5, hatch="///",
                           zorder=1))
    for i, seg in enumerate(sheet.segments):
        ax.text(seg.x + seg.length / 2, W + 1.2, f"Panel {panel_letter(i)}  ({fmt(seg.length)})",
                ha="center", va="bottom", fontsize=7.5, weight="bold", color="#8a1c1c")
        for p in seg.placements:
            col = colors.get(p.part.cabinet.split(" #")[0], "#dddddd")
            ax.add_patch(Rectangle((p.x, p.y), p.length, p.width, fc=col, ec="#333333",
                                   lw=0.8, zorder=2))
            _label(ax, p, pts_per_inch)

    for c in sheet_cuts(sheet, layout):
        x0, y0, x1, y1 = c.line
        ax.plot([x0, x1], [y0, y1], zorder=4, **CUT_STYLE[c.kind])
        if c.kind == "crosscut":
            lx, ly = x0, -2.2
        elif c.kind == "trim":
            lx, ly = x0, (y0 + y1) / 2
        else:
            lx, ly = x0 + 1.6, y0
        ax.text(lx, ly, str(c.num), ha="center", va="center", fontsize=6.5, zorder=5,
                color="white", weight="bold",
                bbox=dict(boxstyle="circle,pad=0.25", fc=CUT_STYLE[c.kind]["color"], ec="none"))
    ax.annotate("", xy=(L * 0.12, -3.6), xytext=(0, -3.6),
                arrowprops=dict(arrowstyle="->", color="#555555"))
    ax.text(L * 0.13, -3.6, "grain", fontsize=6.5, va="center", color="#555555")


def _label(ax, p, ppi: float) -> None:
    w_pt, h_pt = p.length * ppi, p.width * ppi
    dims = f"{fmt(p.length)} x {fmt(p.width)}"
    flags = ("  ⟲" if p.rotated else "") + ("  TRIM" if p.needs_trim else "")
    multi = f"{p.part.cabinet}\n{p.part.name}\n{dims}{flags}"
    single = f"{p.part.cabinet} · {p.part.name} · {dims}{flags}"
    cx, cy = p.x + p.length / 2, p.y + p.width / 2
    for text, lines in ((multi, 3), (single, 1)):
        longest = max(len(t) for t in text.split("\n"))
        size = min(8.0, h_pt / (lines * 1.6), w_pt / (longest * 0.62))
        if size >= 4.5 or lines == 1:
            ax.text(cx, cy, text, ha="center", va="center", fontsize=max(size, 3.0),
                    zorder=3, linespacing=1.15)
            return


def sheet_figure(sheet: Sheet, layout: Layout, total: int,
                 colors: dict[str, str] | None = None) -> Figure:
    fig = Figure(figsize=PAGE)
    ax = fig.add_axes([0.03, 0.35, 0.94, 0.58])
    draw_sheet(ax, sheet, layout, colors)
    fig.text(0.03, 0.95, f"{layout.material} — Sheet {sheet.index} of {total}", fontsize=14,
             weight="bold")
    fig.text(0.97, 0.95, f"waste {sheet.waste_pct:.0f}%   kerf {fmt(layout.settings.kerf)}   "
             f"max rip {fmt(layout.settings.max_rip)}", fontsize=9, ha="right")
    legend = ("Cut order: red dashed = track-saw crosscut  ·  blue = table-saw rip  ·  "
              "purple dashed = track-saw rip  ·  orange dotted = trim to length  ·  "
              "hatched = waste/offcut")
    fig.text(0.03, 0.335, legend, fontsize=7, color="#444444")
    lines = sheet_text(sheet, layout, total)[1:]
    _text_columns(fig, lines, top=0.31, bottom=0.03)
    return fig


def _text_columns(fig: Figure, lines: list[str], top: float, bottom: float,
                  ncols: int = 2, size: float = 7.5) -> None:
    height_pt = (top - bottom) * fig.get_figheight() * 72
    while True:
        per_col = max(1, int(height_pt / (size * 1.3)))
        if per_col * ncols >= len(lines) or size <= 5:
            break
        size -= 0.5
    width = 0.94 / ncols
    for c in range(ncols):
        chunk = lines[c * per_col:(c + 1) * per_col]
        if chunk:
            fig.text(0.03 + c * width, top, "\n".join(chunk), va="top", fontsize=size,
                     family="monospace", linespacing=1.3)


def summary_lines(result: Result) -> list[str]:
    s = result.settings
    lines = ["SETTINGS",
             f"  sheet {fmt(s.sheet_length)} x {fmt(s.sheet_width)}   kerf {fmt(s.kerf)}   "
             f"max rip {fmt(s.max_rip)}   edge trim {fmt(s.edge_trim)}   "
             f"grain {s.grain_style + (' (respected)' if s.respect_grain else ' (ignored)')}",
             f"  carcass {fmt(s.carcass_thickness)}   back {fmt(s.back_thickness)} (applied)   "
             f"top stringers {fmt(s.top_stringer_width)}   "
             f"back top {fmt(s.back_top_width) if s.back_top_width > 0 else 'none'}   "
             f"back bottom {fmt(s.back_bottom_width) if s.back_bottom_width > 0 else 'none'}",
             "",
             "MATERIALS"]
    for lay in result.layouts:
        area = sum(sh.part_area for sh in lay.sheets)
        total = sum(sh.length * sh.width for sh in lay.sheets)
        lines.append(f"  {lay.material:<16} {len(lay.sheets)} sheet(s)   "
                     f"yield {100 * area / total:.0f}%")
    if result.warnings:
        lines += ["", "WARNINGS"] + [f"  ! {w}" for w in result.warnings]
    lines += ["", "CABINETS"]
    for c in result.cabinets:
        lines.append(f"  {c.qty} x {c.name:<22} {c.type:<5} {fmt(c.width)} W x {fmt(c.height)} H"
                     f" x {fmt(c.depth)} D, {shelves(c.shelves)}")
    lines += ["", "PARTS  (length is along the grain)",
              f"  {'cabinet':<22}{'part':<15}{'qty':>3}  {'length':>9} x {'width':<9} material"]
    for cab, name, qty, ln, wd, mat in parts_table(result):
        lines.append(f"  {cab[:21]:<22}{name:<15}{qty:>3}  {fmt(ln):>9} x {fmt(wd):<9} {mat}")
    return lines


def summary_figures(result: Result) -> list[Figure]:
    lines = summary_lines(result)
    per_page = 2 * 58
    figs = []
    for i in range(0, len(lines), per_page):
        fig = Figure(figsize=PAGE)
        fig.text(0.03, 0.95, "Cut Plan Summary" + (" (cont.)" if i else ""), fontsize=14,
                 weight="bold")
        _text_columns(fig, lines[i:i + per_page], top=0.91, bottom=0.03, size=7)
        figs.append(fig)
    return figs


def all_figures(result: Result, assembly: bool = True) -> list[Figure]:
    colors = _cabinet_colors(result)
    figs = summary_figures(result)
    for lay in result.layouts:
        for sh in lay.sheets:
            figs.append(sheet_figure(sh, lay, len(lay.sheets), colors))
    if assembly:
        figs += assembly_figures(result)
    return figs


def export_pdf(result: Result, path: str | Path, assembly: bool = True) -> Path:
    path = Path(path)
    with PdfPages(path) as pdf:
        for fig in all_figures(result, assembly):
            pdf.savefig(fig)
    return path


def export_pngs(result: Result, directory: str | Path, assembly: bool = True) -> list[Path]:
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    colors = _cabinet_colors(result)
    out = []
    for lay in result.layouts:
        slug = lay.material.replace('"', "in").replace(" ", "_").replace("/", "-")
        for sh in lay.sheets:
            p = d / f"{slug}_sheet{sh.index:02d}.png"
            sheet_figure(sh, lay, len(lay.sheets), colors).savefig(p, dpi=150)
            out.append(p)
    if assembly:
        for cab, fig in zip(result.cabinets, assembly_figures(result)):
            slug = "".join(ch if ch.isalnum() else "_" for ch in cab.name).strip("_")
            p = d / f"assembly_{slug}.png"
            fig.savefig(p, dpi=150)
            out.append(p)
    return out


def export_text(result: Result, path: str | Path) -> Path:
    path = Path(path)
    path.write_text("\n".join(summary_lines(result)) + "\n\n" + full_text(result))
    return path
