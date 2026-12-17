"""Assembly drawings for each cabinet: front view, side section and isometric."""

from __future__ import annotations

import math
from collections import Counter

from matplotlib.colors import to_rgb
from matplotlib.figure import Figure
from matplotlib.patches import Patch, Polygon

from .cabinets import Box, cabinet_geometry, shelf_positions
from .models import EPS, Cabinet, Result, Settings
from .units import fmt

COLORS = {
    "Side": "#e8c48f",
    "Bottom": "#d9ad72",
    "Top": "#d9ad72",
    "Top Stringer": "#c58b4f",
    "Back Top": "#a86f3a",
    "Back Bottom": "#8f5c2e",
    "Shelf": "#f2dcae",
    "Back": "#a7a9ad",
}
EDGE = "#3a2a18"
PAGE = (11, 8.5)
C30, S30 = math.cos(math.radians(30)), math.sin(math.radians(30))


def shelves(n: int) -> str:
    return "no shelves" if n == 0 else f"{n} shelf" if n == 1 else f"{n} shelves"


def _color(name: str, shade: float = 1.0):
    r, g, b = to_rgb(COLORS.get(name, "#cccccc"))
    return (r * shade, g * shade, b * shade)


# ---------- grain lines ----------

GRAIN_SPACING = 1.75   # inches between grain lines
GRAIN_WAVE = 0.12      # amplitude of the gentle wave, inches
GRAIN_PERIOD = 9.0     # wavelength, inches


def _bounds(b: Box, axis: str) -> tuple[float, float]:
    return {"x": (b.x0, b.x1), "y": (b.y0, b.y1), "z": (b.z0, b.z1)}[axis]


def grain_lines(b: Box, fixed: str, at: float) -> list[list[tuple[float, float, float]]]:
    """3D polylines showing the grain on the face of `b` where axis `fixed` == `at`.

    Lines run along b.grain, spaced across the face. End-grain faces (the grain runs
    into the face) and very thin edges (e.g. 1/4" back edges) get none."""
    if b.grain == fixed:
        return []
    (across,) = {"x", "y", "z"} - {fixed, b.grain}
    g0, g1 = _bounds(b, b.grain)
    a0, a1 = _bounds(b, across)
    w = a1 - a0
    if w < 0.3:
        return []
    n = max(1, int(w / GRAIN_SPACING))
    amp = min(GRAIN_WAVE, w / (4 * n))
    steps = max(2, int(g1 - g0) + 1)
    lines = []
    for i in range(n):
        a = a0 + (i + 0.5) * w / n
        phase = (a * 1.7 + g0 * 0.3) % (2 * math.pi)
        pts = []
        for k in range(steps):
            g = g0 + (g1 - g0) * k / (steps - 1)
            p = {fixed: at, b.grain: g,
                 across: a + amp * math.sin(2 * math.pi * g / GRAIN_PERIOD + phase)}
            pts.append((p["x"], p["y"], p["z"]))
        lines.append(pts)
    return lines


def _face(ax, b: Box, fixed: str, at: float, proj, shade: float = 1.0, lw: float = 0.7):
    """Draw one face of a box (fill + outline) and its grain lines."""
    (u_ax, v_ax) = [a for a in ("x", "y", "z") if a != fixed]
    (u0, u1), (v0, v1) = _bounds(b, u_ax), _bounds(b, v_ax)
    corners = []
    for cu, cv in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)):
        p = {fixed: at, u_ax: cu, v_ax: cv}
        corners.append(proj(p["x"], p["y"], p["z"]))
    # Everything on zorder 1 so faces and grain lines paint strictly in call order
    # (matplotlib otherwise draws all lines above all patches).
    ax.add_patch(Polygon(corners, closed=True, fc=_color(b.name, shade), ec="none", zorder=1))
    line_color = _color(b.name, shade * 0.74)
    for pts in grain_lines(b, fixed, at):
        uv = [proj(*p) for p in pts]
        ax.plot([q[0] for q in uv], [q[1] for q in uv], color=line_color, lw=0.4,
                solid_capstyle="butt", zorder=1)
    ax.add_patch(Polygon(corners, closed=True, fc="none", ec=EDGE, lw=lw, zorder=1))
    return corners


# ---------- orthographic views ----------


def _dim(ax, a, b, offset: float, text: str, vertical: bool) -> None:
    """Dimension line from a to b (scalars along the measured axis) at `offset`."""
    kw = dict(arrowprops=dict(arrowstyle="<->", color="#333333", lw=0.8,
                              shrinkA=0, shrinkB=0))
    if vertical:
        ax.annotate("", xy=(offset, a), xytext=(offset, b), **kw)
        ax.text(offset, (a + b) / 2, text, rotation=90, ha="center", va="center", fontsize=8,
                bbox=dict(fc="white", ec="none", pad=1))
    else:
        ax.annotate("", xy=(a, offset), xytext=(b, offset), **kw)
        ax.text((a + b) / 2, offset, text, ha="center", va="center", fontsize=8,
                bbox=dict(fc="white", ec="none", pad=1))


def _frame(ax, umin, umax, vmin, vmax, title: str) -> None:
    pad = 0.12 * max(umax - umin, vmax - vmin)
    ax.set_xlim(umin - pad, umax + pad)
    ax.set_ylim(vmin - pad, vmax + pad)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(title, fontsize=10, weight="bold")


def draw_front(ax, boxes: list[Box], cab: Cabinet) -> None:
    """Looking at the open front (no doors). Nearest faces are drawn last."""
    for b in sorted(boxes, key=lambda b: -b.y0):
        _face(ax, b, "y", b.y0, lambda x, y, z: (x, z))
    pad = 0.06 * max(cab.width, cab.height)
    _dim(ax, 0, cab.width, -pad, fmt(cab.width), vertical=False)
    _dim(ax, 0, cab.height, -pad, fmt(cab.height), vertical=True)
    # Clear openings between the bottom, shelves and top (the shelf spacing).
    shelves_ = sorted((b for b in boxes if b.name == "Shelf"), key=lambda b: b.z0)
    if shelves_:
        floor = max(b.z1 for b in boxes if b.name == "Bottom")
        ceiling = min(b.z0 for b in boxes if b.name in ("Top", "Top Stringer"))
        edges = [floor] + [z for b in shelves_ for z in (b.z0, b.z1)] + [ceiling]
        for lo, hi in zip(edges[::2], edges[1::2]):
            _dim(ax, lo, hi, cab.width + pad * 0.7, fmt(hi - lo), vertical=True)
    _frame(ax, 0, cab.width, 0, cab.height, "Front")


def draw_side_section(ax, boxes: list[Box], cab: Cabinet) -> None:
    """Seen from the right with the right side panel removed; front is on the left."""
    near_side = max(b.x0 for b in boxes if b.name == "Side")
    keep = [b for b in boxes if not (b.name == "Side" and abs(b.x0 - near_side) < EPS)]
    for b in sorted(keep, key=lambda b: (b.x1, b.x0)):
        _face(ax, b, "x", b.x1, lambda x, y, z: (y, z))
    pad = 0.06 * max(cab.depth, cab.height)
    _dim(ax, 0, cab.depth, -pad, fmt(cab.depth), vertical=False)
    _dim(ax, 0, cab.height, cab.depth + pad, fmt(cab.height), vertical=True)
    ax.text(0, cab.height + pad * 0.6, "front", fontsize=7, color="#666666", ha="left")
    ax.text(cab.depth, cab.height + pad * 0.6, "back", fontsize=7, color="#666666",
            ha="right")
    _frame(ax, 0, cab.depth, 0, cab.height, "Side section (right side removed)")


# ---------- isometric ----------

def _iso(x, y, z):
    return ((x + y) * C30, z + (y - x) * S30)


def _behind(a: Box, b: Box) -> bool | None:
    """True if a is behind b for a viewer at front-right-top, False if in front,
    None if the boxes give no consistent answer (then they don't overlap on screen)."""
    votes = set()
    if a.x1 <= b.x0 + EPS: votes.add(True)    # b is further right  -> nearer
    if b.x1 <= a.x0 + EPS: votes.add(False)
    if a.y0 >= b.y1 - EPS: votes.add(True)    # a is further back
    if b.y0 >= a.y1 - EPS: votes.add(False)
    if a.z1 <= b.z0 + EPS: votes.add(True)    # b is higher -> nearer
    if b.z1 <= a.z0 + EPS: votes.add(False)
    return votes.pop() if len(votes) == 1 else None


def _paint_order(boxes: list[Box]) -> list[Box]:
    n = len(boxes)
    after = {i: set() for i in range(n)}
    indeg = [0] * n
    for i in range(n):
        for j in range(i + 1, n):
            r = _behind(boxes[i], boxes[j])
            if r is True:
                after[i].add(j)
            elif r is False:
                after[j].add(i)
    for i in range(n):
        for j in after[i]:
            indeg[j] += 1

    def near(i):
        b = boxes[i]
        return (b.x0 + b.x1) - (b.y0 + b.y1) + (b.z0 + b.z1)

    ready = sorted((i for i in range(n) if indeg[i] == 0), key=near)
    out = []
    while ready:
        i = ready.pop(0)
        out.append(i)
        for j in after[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
        ready.sort(key=near)
    if len(out) < n:  # cycle: fall back to a depth sort for the rest
        out += sorted((i for i in range(n) if i not in out), key=near)
    return [boxes[i] for i in out]


def draw_iso(ax, boxes: list[Box]) -> None:
    us, vs = [], []
    for b in _paint_order(boxes):
        for fixed, at, shade in (("z", b.z1, 1.0), ("y", b.y0, 0.92), ("x", b.x1, 0.8)):
            xy = _face(ax, b, fixed, at, _iso, shade, lw=0.5)
            us += [p[0] for p in xy]
            vs += [p[1] for p in xy]
    _frame(ax, min(us), max(us), min(vs), max(vs), "Isometric")


# ---------- pages ----------

def part_lines(boxes: list[Box]) -> list[str]:
    c: Counter = Counter()
    order = []
    for b in boxes:
        key = (b.name, round(b.length, 4), round(b.width, 4), round(b.thickness, 4))
        if key not in c:
            order.append(key)
        c[key] += 1
    lines = [f"{'qty':>3}  {'part':<14}{'length (grain)':>15} x {'width':<9} x thk"]
    for k in order:
        lines.append(f"{c[k]:>3}  {k[0]:<14}{fmt(k[1]):>15} x {fmt(k[2]):<9} x {fmt(k[3])}")
    return lines


def assembly_figure(cab: Cabinet, s: Settings, fig: Figure | None = None) -> Figure:
    """Draw the assembly page for one cabinet (into `fig` if given, e.g. the GUI's)."""
    boxes = cabinet_geometry(cab, s)
    fig = fig or Figure(figsize=PAGE)
    fig.text(0.03, 0.95, f"{cab.name}", fontsize=15, weight="bold")
    fig.text(0.03, 0.915, f"{cab.type} cabinet  ·  {fmt(cab.width)} W x {fmt(cab.height)} H x "
             f"{fmt(cab.depth)} D  ·  {shelves(cab.shelves)}  ·  build {cab.qty}",
             fontsize=10, color="#444444")

    draw_front(fig.add_axes([0.02, 0.33, 0.30, 0.55]), boxes, cab)
    draw_side_section(fig.add_axes([0.35, 0.33, 0.30, 0.55]), boxes, cab)
    draw_iso(fig.add_axes([0.68, 0.33, 0.30, 0.55]), boxes)

    fig.text(0.03, 0.28, "Parts (one cabinet)", fontsize=10, weight="bold")
    fig.text(0.03, 0.255, "\n".join(part_lines(boxes)), va="top", fontsize=8,
             family="monospace", linespacing=1.35)

    names = list(dict.fromkeys(b.name for b in boxes))
    handles = [Patch(fc=_color(n), ec=EDGE, label=n) for n in names]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.60, 0.29), ncol=2,
               fontsize=8, frameon=False, title="Parts", title_fontsize=9)
    notes = ["Fine lines on each part show its grain direction.",
             f"Back ({fmt(s.back_thickness)}) is stapled to the sides, Back Top and Back Bottom."]
    if cab.type == "base":
        notes.append(f"Top stringers ({fmt(s.top_stringer_width)}) at front and back "
                     "instead of a full top.")
    if cab.shelves:
        zs, even = shelf_positions(cab, s)
        if even:
            notes.append("Shelves are adjustable; drawn with equal openings.")
        else:
            notes.append("Shelves are adjustable. Equal openings would put a shelf beside\n"
                         "the Back Top or Back Bottom, so they're spaced evenly between them.")
    fig.text(0.60, 0.11, "\n".join(notes), va="top", fontsize=8, color="#444444",
             linespacing=1.4)
    return fig


def assembly_figures(result: Result) -> list[Figure]:
    return [assembly_figure(c, result.settings) for c in result.cabinets]
