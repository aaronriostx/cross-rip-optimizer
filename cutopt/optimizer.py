"""Two-stage guillotine optimizer: crosscut panels first, then rip panels into parts.

Sheet orientation: x runs along the grain (sheet length, e.g. 96"), y across it
(sheet width, e.g. 48").

Stage 1 (track saw): crosscuts perpendicular to the grain split the sheet into
panels.  Each panel is as long (along the grain) as its longest part.
Stage 2 (table saw): rips along the grain split each panel into parts.  A part
shorter than its panel gets a final trim crosscut.

The optimizer builds panels greedily (several strategies plus seeded random
restarts), bin-packs panels into sheets, and keeps the best plan: fewest
sheets, then fewest trim cuts, then fewest panels.
"""

from __future__ import annotations

import copy
import math
import random

from .cabinets import expand_parts
from .models import EPS, Cabinet, Layout, Part, Placement, Result, Segment, Settings, Sheet

Orientation = tuple[float, float, bool]  # (length along grain, width across, rotated)


def usable(s: Settings) -> tuple[float, float]:
    return s.sheet_length - 2 * s.edge_trim, s.sheet_width - 2 * s.edge_trim


def _orientations(p: Part, ul: float, uw: float) -> list[Orientation]:
    opts = [(p.length, p.width, False)]
    if not p.grain_locked and abs(p.length - p.width) > EPS:
        opts.append((p.width, p.length, True))
    return [o for o in opts if o[0] <= ul + EPS and o[1] <= uw + EPS]


def _prepare(parts: list[Part], s: Settings, warnings: list[str]) -> dict[int, list[Orientation]]:
    """Orientation options per part; rotate grain-locked parts only if they can't fit otherwise."""
    ul, uw = usable(s)
    opts: dict[int, list[Orientation]] = {}
    for p in parts:
        o = _orientations(p, ul, uw)
        if not o and p.grain_locked and p.width <= ul + EPS and p.length <= uw + EPS:
            o = [(p.width, p.length, True)]
            warnings.append(f"{p.label} ({p.length:g} x {p.width:g}) only fits the sheet "
                            f"turned 90° — its grain will run the short way.")
        if not o:
            raise ValueError(f"{p.label} ({p.length:g} x {p.width:g}) does not fit on a "
                             f"{s.sheet_length:g} x {s.sheet_width:g} sheet")
        opts[p.uid] = o
    return opts


def _fits(seg: Segment, w: float, s: Settings, uw: float) -> bool:
    if w > s.max_rip + EPS and any(pl.width > s.max_rip + EPS for pl in seg.placements):
        return False  # at most one over-wide (track-saw) rip per panel
    need = w if not seg.placements else seg.used_width(s.kerf) + s.kerf + w
    return need <= uw + EPS


def _build_segments(parts: list[Part], opts, s: Settings, tol: float,
                    seed_key, rng: random.Random | None) -> list[Segment]:
    _, uw = usable(s)
    remaining = sorted(parts, key=seed_key, reverse=True)
    segments: list[Segment] = []
    while remaining:
        seed = remaining.pop(0)
        L, W, rot = max(opts[seed.uid], key=lambda o: (o[1] <= s.max_rip + EPS, o[0]))
        seg = Segment(length=L, placements=[Placement(seed, L, W, rot)])
        while True:
            best, best_score = None, None
            for i, p in enumerate(remaining):
                for pl, pw, r in opts[p.uid]:
                    if pl > L + EPS or L - pl > tol + EPS or not _fits(seg, pw, s, uw):
                        continue
                    exact = abs(L - pl) <= EPS
                    jitter = rng.random() * 0.15 * pw if rng else 0.0
                    score = (exact, pw <= s.max_rip + EPS, pl * pw + jitter)
                    if best_score is None or score > best_score:
                        best, best_score = (i, pl, pw, r), score
            if best is None:
                break
            i, pl, pw, r = best
            seg.placements.append(Placement(remaining.pop(i), pl, pw, r))
        segments.append(seg)
    return segments


def _pack_sheets(segments: list[Segment], material: str, s: Settings) -> list[Sheet]:
    """Best-fit decreasing bin packing of panels along the sheet length."""
    ul, _ = usable(s)
    sheets: list[Sheet] = []
    for seg in sorted(segments, key=lambda g: g.length, reverse=True):
        best, best_left = None, None
        for sh in sheets:
            need = sh.used_length(s.kerf) + s.kerf + seg.length
            if need <= ul + EPS:
                left = ul - need
                if best_left is None or left < best_left:
                    best, best_left = sh, left
        if best is None:
            best = Sheet(material, s.sheet_length, s.sheet_width)
            sheets.append(best)
        best.segments.append(seg)
    return sheets


def _score(sheets: list[Sheet], s: Settings):
    ul, _ = usable(s)
    n_trims = sum(1 for sh in sheets for g in sh.segments for p in g.placements
                  if p.length < g.length - EPS)
    n_segs = sum(len(sh.segments) for sh in sheets)
    least_used = min(sh.used_length(s.kerf) for sh in sheets)
    return (len(sheets), n_trims, n_segs, least_used)


def _finalize(sheets: list[Sheet], s: Settings, reorder: bool = True) -> None:
    """Order panels/parts and assign coordinates + flags.  With reorder=False the
    sheet and panel order is kept (grouped-by-cabinet cutting order)."""
    _, uw = usable(s)
    t = s.edge_trim
    if reorder:  # fuller sheets first; within a sheet, longest panel first
        sheets.sort(key=lambda sh: sh.part_area, reverse=True)
    for n, sh in enumerate(sheets, start=1):
        sh.index = n
        if reorder:
            sh.segments.sort(key=lambda g: g.length, reverse=True)
        x = t
        for seg in sh.segments:
            seg.x = x
            x += seg.length + s.kerf
            # Rip order: same widths together (fewer fence moves), widest first,
            # any over-capacity part last so it's what's left on the outfeed side.
            seg.placements.sort(key=lambda p: (p.width > s.max_rip + EPS, -p.width, p.part.uid))
            y = t
            for p in seg.placements:
                p.x, p.y = seg.x, y
                p.needs_trim = p.length < seg.length - EPS
                reaches_edge = y + p.width >= t + uw - 1 / 32
                p.track_rip = p.width > s.max_rip + EPS and not reaches_edge
                y += p.width + s.kerf


def optimize_material(parts: list[Part], material: str, s: Settings,
                      warnings: list[str], restarts: int = 60,
                      objective: str = "sheets") -> Layout:
    """objective "sheets": fewest sheets (then trims, panels).  objective "length":
    shortest total panel length (then trims), for when the parts share sheets with
    other cabinets and every inch of sheet length left over is used by the next one."""
    opts = _prepare(parts, s, warnings)
    for p in parts:
        if all(o[1] > s.max_rip + EPS for o in opts[p.uid]):
            warnings.append(f"{p.label} is {min(o[1] for o in opts[p.uid]):g}\" wide — over the "
                            f"{s.max_rip:g}\" max rip; it will be ripped with the track saw.")

    def longest(p):
        return max(o[0] for o in opts[p.uid])

    seed_keys = [
        lambda p: (longest(p), p.width),
        lambda p: (p.area, longest(p)),
        lambda p: (min(o[1] for o in opts[p.uid]), longest(p)),
    ]
    tols = [0.0, 0.5, 2.0, 6.0, 12.0, math.inf]

    best, best_score = None, None

    def consider(segs):
        nonlocal best, best_score
        sheets = _pack_sheets(segs, material, s)
        if objective == "length":
            trims = sum(p.length < g.length - EPS for g in segs for p in g.placements)
            sc = (sum(g.length for g in segs) + s.kerf * len(segs), trims)
        else:
            sc = _score(sheets, s)
        if best_score is None or sc < best_score:
            best, best_score = sheets, sc

    for key in seed_keys:
        for tol in tols:
            consider(_build_segments(parts, opts, s, tol, key, None))

    rng = random.Random(1234)  # deterministic: same input -> same plan
    for _ in range(restarts):
        tol = rng.choice(tols)
        noise = {p.uid: 1 + rng.uniform(-0.15, 0.15) for p in parts}
        key = (lambda nz: (lambda p: longest(p) * nz[p.uid]))(noise)
        consider(_build_segments(parts, opts, s, tol, key, rng))

    _finalize(best, s)
    return Layout(material, best, s)


def optimize(cabinets: list[Cabinet], s: Settings) -> Result:
    if s.kerf < 0 or s.max_rip <= 0 or s.edge_trim < 0:
        raise ValueError("kerf/edge trim must be >= 0 and max rip > 0")
    parts = expand_parts(cabinets, s)
    warnings: list[str] = []
    layouts = []
    for material in (s.carcass_material, s.back_material):
        mat_parts = [p for p in parts if p.material == material]
        if not mat_parts:
            continue
        # Backs are one part per cabinet, so grouping them would waste a sheet each.
        if s.group_by_cabinet and material == s.carcass_material:
            layouts.append(_optimize_grouped(mat_parts, material, s, warnings))
        else:
            layouts.append(optimize_material(mat_parts, material, s, warnings))
    return Result(cabinets, parts, layouts, s, warnings)


def _optimize_grouped(parts: list[Part], material: str, s: Settings,
                      warnings: list[str]) -> Layout:
    """Cut cabinets in CSV order.  Each cabinet's parts are optimized into panels of
    their own; panels then fill the current sheet, and whatever doesn't fit carries over
    to the next sheet(s).  The next cabinet starts in the space left on the last one."""
    ul, _ = usable(s)

    def fits(sh: Sheet, seg: Segment) -> bool:
        need = seg.length if not sh.segments else sh.used_length(s.kerf) + s.kerf + seg.length
        return need <= ul + EPS

    by_cab: dict[str, list[Part]] = {}
    for p in parts:
        by_cab.setdefault(p.cabinet, []).append(p)
    sheets: list[Sheet] = []
    for cab, cab_parts in by_cab.items():
        segs = [g for sh in optimize_material(cab_parts, material, s, warnings,
                                              objective="length").sheets
                for g in sh.segments]
        for g in segs:
            g.cabinet = cab
        segs.sort(key=lambda g: g.length, reverse=True)
        rest = segs
        if sheets:  # use up the end of the current sheet first
            cur, rest = sheets[-1], []
            for g in segs:
                if fits(cur, g):
                    cur.segments.append(g)
                else:
                    rest.append(g)
        if rest:
            new = _pack_sheets(rest, material, s)
            # Fullest first, so the sheet with the most room left is the one the next
            # cabinet continues on.
            new.sort(key=lambda sh: sh.used_length(s.kerf), reverse=True)
            for sh in new:
                sh.segments.sort(key=lambda g: g.length, reverse=True)
            sheets += new
    if s.use_offcuts:
        sheets = _reuse_offcuts(sheets, material, s)
    _finalize(sheets, s, reorder=False)
    return Layout(material, sheets, s)


def _reuse_offcuts(sheets: list[Sheet], material: str, s: Settings) -> list[Sheet]:
    """Eliminate whole sheets by cutting their parts from offcuts on the other sheets.

    Tries the emptiest sheets first and keeps a move only if every part of the sheet
    finds a home, so grouping is given up only where it saves a sheet of plywood."""
    changed = True
    while changed and len(sheets) > 1:
        changed = False
        for victim in sorted(range(len(sheets)), key=lambda i: sheets[i].part_area):
            trial = copy.deepcopy(sheets)
            parts = [p.part for g in trial[victim].segments for p in g.placements]
            others = trial[:victim] + trial[victim + 1:]
            if _place_in_offcuts(parts, others, material, s):
                sheets, changed = others, True
                break
    return sheets


def _place_in_offcuts(parts: list[Part], sheets: list[Sheet], material: str,
                      s: Settings) -> bool:
    """Place `parts` into offcuts of `sheets` (mutated).  True if all were placed."""
    ul, uw = usable(s)
    opts = _prepare(parts, s, [])

    # 1. Leftover width beside existing panels: rip the part from the strip.
    #    Prefer no trim cut, then the tightest fit.
    remaining = []
    for p in sorted(parts, key=lambda p: p.area, reverse=True):
        best, best_score = None, None
        for sh in sheets:
            for g in sh.segments:
                for pl, pw, rot in opts[p.uid]:
                    if pl > g.length + EPS or not _fits(g, pw, s, uw):
                        continue
                    left = uw - (g.used_width(s.kerf) + s.kerf + pw)
                    score = (pl < g.length - EPS, left)
                    if best_score is None or score < best_score:
                        best, best_score = (g, pl, pw, rot), score
        if best is None:
            remaining.append(p)
            continue
        g, pl, pw, rot = best
        g.placements.append(Placement(p, pl, pw, rot, offcut=True))

    # 2. Leftover length at sheet ends: new panels for the rest.
    if remaining:
        segs = [g for sh in optimize_material(remaining, material, s, [], restarts=20,
                                              objective="length").sheets
                for g in sh.segments]
        for g in sorted(segs, key=lambda g: g.length, reverse=True):
            g.offcut = True
            g.cabinet = ", ".join(dict.fromkeys(p.part.cabinet for p in g.placements))
            for p in g.placements:
                p.offcut = True
            best, best_left = None, None
            for sh in sheets:
                left = ul - (sh.used_length(s.kerf) + s.kerf + g.length)
                if left >= -EPS and (best_left is None or left < best_left):
                    best, best_left = sh, left
            if best is None:
                return False
            best.segments.append(g)
    return True
