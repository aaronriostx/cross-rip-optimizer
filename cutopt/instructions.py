"""Turn a sheet layout into an ordered, numbered cut sequence."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .models import EPS, Layout, Result, Sheet
from .optimizer import usable
from .units import fmt

TRACK, TABLE, TRIM = "track saw", "table saw", "miter/track saw"


@dataclass
class Cut:
    num: int
    kind: str      # crosscut | rip | track-rip | trim
    tool: str
    text: str
    setting: float
    line: tuple[float, float, float, float]  # x0, y0, x1, y1 on the sheet drawing


def panel_letter(i: int) -> str:
    return chr(ord("A") + i) if i < 26 else f"P{i + 1}"


def sheet_cuts(sheet: Sheet, layout: Layout) -> list[Cut]:
    s = layout.settings
    ul, uw = usable(s)
    t = s.edge_trim
    cuts: list[Cut] = []
    n = 0

    # Stage 1: crosscuts with the track saw, each measured from the freshly cut end.
    for i, seg in enumerate(sheet.segments):
        end = seg.x + seg.length
        if end >= t + ul - 1 / 32:
            continue  # panel runs to the factory end: no cut needed
        n += 1
        cuts.append(Cut(n, "crosscut", TRACK,
                        f"Crosscut {fmt(seg.length)} from the end -> Panel {panel_letter(i)} "
                        f"({fmt(seg.length)} long)"
                        + (f" [{'offcut: ' if seg.offcut else ''}{seg.cabinet}]" if seg.cabinet else ""),
                        seg.length,
                        (end + s.kerf / 2, 0, end + s.kerf / 2, sheet.width)))

    # Stage 2: rips on the table saw, panel by panel.
    for i, seg in enumerate(sheet.segments):
        letter = panel_letter(i)
        for p in seg.placements:
            edge = p.y + p.width
            if edge >= t + uw - 1 / 32:
                continue  # part is what's left of the panel: no cut needed
            n += 1
            ln = (seg.x, edge + s.kerf / 2, seg.x + seg.length, edge + s.kerf / 2)
            if p.track_rip:
                cuts.append(Cut(n, "track-rip", TRACK,
                                f"Panel {letter}: TRACK SAW rip {fmt(p.width)} wide "
                                f"(over max rip) -> {p.part.label}{' (offcut)' if p.offcut else ''}", p.width, ln))
            else:
                cuts.append(Cut(n, "rip", TABLE,
                                f"Panel {letter}: rip, fence at {fmt(p.width)} -> {p.part.label}"
                                f"{' (offcut)' if p.offcut else ''}",
                                p.width, ln))

    # Stage 3: trim parts that are shorter than their panel.
    for i, seg in enumerate(sheet.segments):
        for p in seg.placements:
            if p.needs_trim:
                n += 1
                end = p.x + p.length
                cuts.append(Cut(n, "trim", TRIM,
                                f"Trim {p.part.label} to {fmt(p.length)} long", p.length,
                                (end + s.kerf / 2, p.y, end + s.kerf / 2, p.y + p.width)))
    return cuts


def sheet_text(sheet: Sheet, layout: Layout, total: int) -> list[str]:
    s = layout.settings
    lines = [f"{sheet.title} ({sheet.index} of {total}) — {layout.material} "
             f"({fmt(sheet.length)} x {fmt(sheet.width)}), waste {sheet.waste_pct:.0f}%"]
    if s.edge_trim > EPS:
        lines.append(f"  First trim {fmt(s.edge_trim)} off all four edges.")
    for c in sheet_cuts(sheet, layout):
        lines.append(f"  {c.num:>2}. [{c.tool}] {c.text}")
    for i, seg in enumerate(sheet.segments):
        for p in seg.placements:
            if p.rotated:
                lines.append(f"      note: {p.part.label} is turned 90° (grain runs across)")
    return lines


def fence_summary(layout: Layout) -> list[tuple[float, int]]:
    """Distinct table-saw fence settings and how many rips use each."""
    c: Counter[float] = Counter()
    for sh in layout.sheets:
        for cut in sheet_cuts(sh, layout):
            if cut.kind == "rip":
                c[round(cut.setting * 16) / 16] += 1
    return sorted(c.items(), reverse=True)


def parts_table(result: Result) -> list[tuple[str, str, int, float, float, str]]:
    """(cabinet, part, qty, length, width, material) with identical rows merged."""
    c: Counter = Counter()
    order = []
    for p in result.parts:
        key = (p.cabinet, p.name, round(p.length, 4), round(p.width, 4), p.material)
        if key not in c:
            order.append(key)
        c[key] += 1
    return [(k[0], k[1], c[k], k[2], k[3], k[4]) for k in order]


def full_text(result: Result) -> str:
    out = []
    for w in result.warnings:
        out.append(f"WARNING: {w}")
    if result.warnings:
        out.append("")
    for layout in result.layouts:
        out.append(f"=== {layout.material}: {len(layout.sheets)} sheet(s) ===")
        for sh in layout.sheets:
            out.extend(sheet_text(sh, layout, len(layout.sheets)))
            out.append("")
        fs = fence_summary(layout)
        if fs:
            out.append("  Fence settings (do all rips at one setting together):")
            for w, k in fs:
                out.append(f"    {fmt(w):>10}  x{k}")
        out.append("")
    return "\n".join(out)
