"""Read a cabinet CSV and break each cabinet into parts.

Construction rules (frameless box, applied back):
  * Sides run full height and sit between nothing; depth = box depth - back.
  * Bottom (and Top for wall/tall) fit between the sides.
  * Base cabinets get two top stringers (front & back) instead of a full top.
  * Every cabinet gets a Back Top and a Back Bottom rail that fit between the
    sides, flush with their back edges; the back is stapled to them.
  * Shelves are adjustable: slightly narrower than the interior and set back from
    the front; drawings space them evenly between the Back Top and Back Bottom.
  * The back is nailed/screwed onto the rear of the box: full width x full height.
Part "length" is always the dimension that runs with the grain.  Grain style
"vertical" runs the sides and back up/down; "horizontal" runs every part
horizontally (sides front-to-back, back left-to-right).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .models import EPS, Cabinet, Part, Settings
from .units import parse_length

TYPES = {"base", "wall", "tall"}
GRAIN_STYLES = ("vertical", "horizontal")

_ALIASES = {
    "name": "name", "cabinet": "name", "label": "name",
    "type": "type", "kind": "type",
    "width": "width", "w": "width",
    "height": "height", "h": "height",
    "depth": "depth", "d": "depth",
    "qty": "qty", "quantity": "qty", "count": "qty",
    "shelves": "shelves", "shelf": "shelves",
}


def load_cabinets(path: str | Path) -> list[Cabinet]:
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise ValueError(f"{path}: no cabinets found")
    reader = csv.DictReader(lines)
    if reader.fieldnames is None:
        raise ValueError(f"{path}: missing header row")
    cols = {}
    for f in reader.fieldnames:
        key = _ALIASES.get(f.strip().lower())
        if key:
            cols[key] = f
    for req in ("name", "width", "height", "depth"):
        if req not in cols:
            raise ValueError(f"{path}: missing required column '{req}' "
                             f"(columns: name,type,width,height,depth,qty,shelves)")

    cabinets = []
    for lineno, row in enumerate(reader, start=2):
        def get(k, default=None):
            v = row.get(cols[k]) if k in cols else None
            return default if v is None or str(v).strip() == "" else str(v).strip()
        try:
            ctype = (get("type", "base")).lower()
            if ctype not in TYPES:
                raise ValueError(f"type must be one of {sorted(TYPES)}, got {ctype!r}")
            cab = Cabinet(
                name=get("name"),
                type=ctype,
                width=parse_length(get("width")),
                height=parse_length(get("height")),
                depth=parse_length(get("depth")),
                qty=int(get("qty", "1")),
                shelves=int(get("shelves", "0")),
            )
        except (ValueError, TypeError) as e:
            raise ValueError(f"{path}, row {lineno}: {e}") from None
        if cab.qty < 1 or min(cab.width, cab.height, cab.depth) <= 0:
            raise ValueError(f"{path}, row {lineno}: dimensions and qty must be positive")
        cabinets.append(cab)
    return cabinets


@dataclass
class Box:
    """A part positioned in the assembled cabinet.

    Axes: x = left->right (width), y = front->back (depth), z = floor->up (height).
    The front of the box is at y = 0.  `grain` is the axis the grain runs along and
    `thick` the axis of the plywood thickness.
    """
    name: str
    material: str
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    grain: str
    thick: str

    def extent(self, axis: str) -> float:
        return {"x": self.x1 - self.x0, "y": self.y1 - self.y0, "z": self.z1 - self.z0}[axis]

    @property
    def length(self) -> float:
        return self.extent(self.grain)

    @property
    def width(self) -> float:
        (other,) = {"x", "y", "z"} - {self.grain, self.thick}
        return self.extent(other)

    @property
    def thickness(self) -> float:
        return self.extent(self.thick)


def _even(lo: float, hi: float, n: int, t: float) -> list[float]:
    """Bottoms of n shelves (thickness t) leaving n + 1 equal openings in [lo, hi]."""
    gap = (hi - lo - n * t) / (n + 1)
    return [lo + gap * (i + 1) + t * i for i in range(n)]


def shelf_positions(cab: Cabinet, s: Settings) -> tuple[list[float], bool]:
    """Heights of the shelf bottoms, and whether they are evenly spaced in the full
    opening (top of the bottom panel to the underside of the top / top stringers).

    Shelves run all the way to the back, so one that would land beside the Back Top
    or Back Bottom rail is impossible; then the shelves are spaced evenly in the
    clear space between the rails instead (returned flag is False)."""
    n, t, H = cab.shelves, s.carcass_thickness, cab.height
    if n == 0:
        return [], True
    lo, hi = t, H - t
    rail_lo, rail_hi = t + s.back_bottom_width, H - t - s.back_top_width
    zs = _even(lo, hi, n, t)
    if all(z >= rail_lo - EPS and z + t <= rail_hi + EPS for z in zs):
        return zs, True
    if (rail_hi - rail_lo - n * t) / (n + 1) <= 0:
        raise ValueError(f"cabinet {cab.name!r}: {n} shelves don't fit between the "
                         f"Back Bottom and Back Top")
    return _even(rail_lo, rail_hi, n, t), False


def cabinet_geometry(cab: Cabinet, s: Settings) -> list[Box]:
    """Every part of ONE cabinet, positioned in 3D.  This is the single source of truth
    for part sizes: cabinet_parts() reads the cut sizes off these boxes."""
    t, b = s.carcass_thickness, s.back_thickness
    W, H, D = cab.width, cab.height, cab.depth
    bd = D - b                      # box depth: front edge to the back panel
    if W - 2 * t <= 0 or bd <= 0 or H - 2 * t <= 0:
        raise ValueError(f"cabinet {cab.name!r} is too small for {t}\" material")
    cm, bm = s.carcass_material, s.back_material
    xi0, xi1 = t, W - t             # interior, between the sides
    if s.grain_style not in GRAIN_STYLES:
        raise ValueError(f"grain style must be one of {GRAIN_STYLES}, got {s.grain_style!r}")
    # Everything else always runs horizontally (left to right).
    side_grain, back_grain = ("z", "z") if s.grain_style == "vertical" else ("y", "x")

    boxes = [
        Box("Side", cm, 0, t, 0, bd, 0, H, side_grain, "x"),
        Box("Side", cm, W - t, W, 0, bd, 0, H, side_grain, "x"),
        Box("Bottom", cm, xi0, xi1, 0, bd, 0, t, "x", "z"),
    ]
    if cab.type == "base":
        st = s.top_stringer_width
        boxes += [Box("Top Stringer", cm, xi0, xi1, 0, st, H - t, H, "x", "z"),
                  Box("Top Stringer", cm, xi0, xi1, bd - st, bd, H - t, H, "x", "z")]
    else:
        boxes.append(Box("Top", cm, xi0, xi1, 0, bd, H - t, H, "x", "z"))
    # On edge, flush with the back of the box: Back Top tucked under the top (stringers),
    # Back Bottom sitting on the bottom.
    nt, nb = s.back_top_width, s.back_bottom_width
    if nt + nb > H - 2 * t + EPS:
        raise ValueError(f"cabinet {cab.name!r}: Back Top + Back Bottom ({nt:g} + {nb:g}) "
                         f"are taller than the inside of the box")
    if nt > 0:
        boxes.append(Box("Back Top", cm, xi0, xi1, bd - t, bd, H - t - nt, H - t, "x", "y"))
    if nb > 0:
        boxes.append(Box("Back Bottom", cm, xi0, xi1, bd - t, bd, t, t + nb, "x", "y"))
    c = s.shelf_clearance / 2
    if cab.shelves and not 0 <= s.shelf_setback < bd - EPS:
        raise ValueError(f"cabinet {cab.name!r}: shelf setback {s.shelf_setback:g}\" must be "
                         f"at least 0 and less than the box depth ({bd:g}\")")
    for z in shelf_positions(cab, s)[0]:
        boxes.append(Box("Shelf", cm, xi0 + c, xi1 - c, s.shelf_setback, bd, z, z + t,
                         "x", "z"))
    boxes.append(Box("Back", bm, 0, W, bd, D, 0, H, back_grain, "y"))
    return boxes


def cabinet_parts(cab: Cabinet, s: Settings) -> list[Part]:
    """Parts for ONE cabinet (qty handled by expand_parts)."""
    return [Part(cab.name, bx.name, bx.length, bx.width, bx.material,
                 grain_locked=s.respect_grain)
            for bx in cabinet_geometry(cab, s)]


def expand_parts(cabinets: list[Cabinet], s: Settings) -> list[Part]:
    parts: list[Part] = []
    for cab in cabinets:
        for i in range(cab.qty):
            for p in cabinet_parts(cab, s):
                if cab.qty > 1:
                    p.cabinet = f"{cab.name} #{i + 1}"
                parts.append(p)
    for uid, p in enumerate(parts, start=1):
        p.uid = uid
    return parts
