"""Core data structures."""

from __future__ import annotations

from dataclasses import dataclass, field

EPS = 1e-6


@dataclass
class Settings:
    # Saw / sheet
    kerf: float = 0.125
    max_rip: float = 48.0          # table-saw fence capacity (right of blade)
    sheet_length: float = 96.0     # along the grain
    sheet_width: float = 48.0      # across the grain
    edge_trim: float = 0.0         # trimmed off every sheet edge (0 = use factory edges)
    respect_grain: bool = True     # False lets parts rotate 90 degrees
    group_by_cabinet: bool = False # cut cabinets in CSV order; panels hold one cabinet each
    use_offcuts: bool = True       # grouped mode: fill offcuts with other cabinets' parts
                                   # when that saves a whole sheet
    edge_banding: bool = False     # report banding & show it on assembly drawings
    band_allowance: float = 1.0    # extra banding per edge for trimming the overhang
    band_waste_pct: float = 10.0   # extra % on top of the total
    band_roll_ft: float = 50.0     # roll length for the "rolls to buy" count; 0 = skip
    grain_style: str = "vertical"  # vertical: sides & back run up/down; horizontal: all parts

    # Construction (frameless box, applied back)
    carcass_thickness: float = 0.75
    back_thickness: float = 0.25
    top_stringer_width: float = 4.0   # base cabinets get 2 top stringers instead of a top
    back_top_width: float = 8.0      # Back Top rail, every cabinet; 0 = none
    back_bottom_width: float = 4.0   # Back Bottom rail, every cabinet; 0 = none
    shelf_setback: float = 0.125   # face-to-shelf: front of the box to the shelf's front edge
    shelf_clearance: float = 1 / 16  # shelves narrower than the interior width

    @property
    def carcass_material(self) -> str:
        return f"{_thk(self.carcass_thickness)} Plywood"

    @property
    def back_material(self) -> str:
        return f"{_thk(self.back_thickness)} Plywood"


def _thk(t: float) -> str:
    from .units import fmt
    return fmt(t)


@dataclass
class Cabinet:
    name: str
    type: str          # base | wall | tall
    width: float
    height: float      # box height (exclude toe kick)
    depth: float       # box depth including the back
    qty: int = 1
    shelves: int = 0


@dataclass
class Part:
    cabinet: str
    name: str
    length: float      # dimension along the grain
    width: float       # dimension across the grain
    material: str
    grain_locked: bool = True
    uid: int = 0

    @property
    def label(self) -> str:
        return f"{self.cabinet} – {self.name}"

    @property
    def area(self) -> float:
        return self.length * self.width


@dataclass
class Placement:
    part: Part
    length: float      # as placed, along the grain
    width: float       # as placed, across the grain
    rotated: bool
    x: float = 0.0     # position on sheet (along grain)
    y: float = 0.0     # position on sheet (across grain)
    needs_trim: bool = False   # shorter than its panel -> crosscut to length after ripping
    track_rip: bool = False    # wider than max rip -> rip with the track saw
    offcut: bool = False       # grouped mode: cut from another cabinet's offcut


@dataclass
class Segment:
    """A panel produced by one track-saw crosscut; ripped into parts on the table saw."""
    length: float
    placements: list[Placement] = field(default_factory=list)
    x: float = 0.0
    cabinet: str = ""   # set when cuts are grouped by cabinet: the cabinet this panel is for
    offcut: bool = False  # grouped mode: panel cut from a sheet's leftover end for other cabinets

    def used_width(self, kerf: float) -> float:
        if not self.placements:
            return 0.0
        return sum(p.width for p in self.placements) + kerf * (len(self.placements) - 1)


@dataclass
class Sheet:
    material: str
    length: float
    width: float
    segments: list[Segment] = field(default_factory=list)
    index: int = 0
    @property
    def cabinets(self) -> list[str]:
        """Cabinets on this sheet in cutting order (only when grouped by cabinet)."""
        return list(dict.fromkeys(g.cabinet for g in self.segments
                                  if g.cabinet and not g.offcut))

    @property
    def offcut_cabinets(self) -> list[str]:
        """Cabinets with parts cut from this sheet's offcuts (grouped mode)."""
        return list(dict.fromkeys(p.part.cabinet for g in self.segments
                                  for p in g.placements if p.offcut))

    @property
    def title(self) -> str:
        cabs = self.cabinets
        return f"Sheet {self.index}" + (f" — {', '.join(cabs)}" if cabs else "")

    def used_length(self, kerf: float) -> float:
        if not self.segments:
            return 0.0
        return sum(s.length for s in self.segments) + kerf * (len(self.segments) - 1)

    @property
    def part_area(self) -> float:
        return sum(p.length * p.width for s in self.segments for p in s.placements)

    @property
    def waste_pct(self) -> float:
        return 100.0 * (1 - self.part_area / (self.length * self.width))


@dataclass
class Layout:
    material: str
    sheets: list[Sheet]
    settings: Settings

    @property
    def parts(self) -> list[Placement]:
        return [p for sh in self.sheets for s in sh.segments for p in s.placements]


@dataclass
class Result:
    cabinets: list[Cabinet]
    parts: list[Part]
    layouts: list[Layout]
    settings: Settings
    warnings: list[str] = field(default_factory=list)
