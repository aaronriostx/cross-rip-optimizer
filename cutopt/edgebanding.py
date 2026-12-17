"""Edge banding: which edges get banded and how much banding a job needs.

Banded edges are the front-facing edges of 3/4" parts: the face of a part at its
front (y0) when that face is an edge (the plywood thickness isn't front-to-back) and
the part is at the front of the box (within the shelf setback, so set-back shelves
count but the rear top stringer doesn't).  Banding thickness is ignored: cut sizes
are not reduced.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .cabinets import Box, cabinet_geometry
from .models import EPS, Cabinet, Settings
from .units import fmt


def is_banded(b: Box, s: Settings) -> bool:
    return (b.material == s.carcass_material and b.thick != "y"
            and b.y0 <= s.shelf_setback + EPS)


def band_length(b: Box) -> float:
    """Length of the front edge: the extent that isn't depth or thickness."""
    (axis,) = {"x", "y", "z"} - {"y", b.thick}
    return b.extent(axis)


@dataclass
class CabinetBanding:
    cabinet: Cabinet
    edges: list[tuple[str, float]]     # (part name, edge length) for ONE cabinet

    @property
    def per_cabinet(self) -> float:
        return sum(length for _, length in self.edges)

    @property
    def total(self) -> float:          # all `qty` of this cabinet, before allowances
        return self.per_cabinet * self.cabinet.qty

    @property
    def edge_count(self) -> int:
        return len(self.edges) * self.cabinet.qty


@dataclass
class BandingReport:
    rows: list[CabinetBanding]
    settings: Settings

    @property
    def net(self) -> float:            # inches of edge actually covered
        return sum(r.total for r in self.rows)

    @property
    def edges(self) -> int:
        return sum(r.edge_count for r in self.rows)

    @property
    def gross(self) -> float:          # inches to buy: + allowance per edge, + waste %
        s = self.settings
        return (self.net + s.band_allowance * self.edges) * (1 + s.band_waste_pct / 100)

    @property
    def rolls(self) -> int:
        roll = self.settings.band_roll_ft * 12
        return math.ceil(self.gross / roll) if roll > 0 else 0


def cabinet_banding(cab: Cabinet, s: Settings) -> CabinetBanding:
    return CabinetBanding(cab, [(b.name, band_length(b)) for b in cabinet_geometry(cab, s)
                                if is_banded(b, s)])


def banding_report(cabinets: list[Cabinet], s: Settings) -> BandingReport:
    return BandingReport([cabinet_banding(c, s) for c in cabinets], s)


def ft(inches: float) -> str:
    return f"{inches / 12:.1f} ft"


def banding_lines(cabinets: list[Cabinet], s: Settings) -> list[str]:
    r = banding_report(cabinets, s)
    lines = [f"EDGE BANDING  (front edges of {fmt(s.carcass_thickness)} parts; "
             "banding thickness not deducted from cut sizes)",
             f"  {'cabinet':<22}{'qty':>3}  {'edges':>5}  {'each':>9}  {'total':>9}"]
    for row in r.rows:
        lines.append(f"  {row.cabinet.name[:21]:<22}{row.cabinet.qty:>3}  {row.edge_count:>5}  "
                     f"{ft(row.per_cabinet):>9}  {ft(row.total):>9}")
    lines += [f"  {'edges covered':<34}{r.edges:>5} edges   {ft(r.net):>9}",
              f"  + {fmt(s.band_allowance)} per edge for trimming, + {s.band_waste_pct:g}% waste"
              f"  =  {ft(r.gross)} to buy"]
    if s.band_roll_ft > 0:
        lines.append(f"  = {r.rolls} roll(s) of {s.band_roll_ft:g} ft")
    return lines
