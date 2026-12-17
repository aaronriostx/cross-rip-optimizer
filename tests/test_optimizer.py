import math
from pathlib import Path

import pytest

from cutopt.cabinets import cabinet_parts, load_cabinets
from cutopt.instructions import sheet_cuts
from cutopt.models import EPS, Cabinet, Settings
from cutopt.optimizer import optimize
from cutopt.render import export_pdf
from cutopt.units import fmt, parse_length

EXAMPLE = Path(__file__).parent.parent / "examples" / "kitchen.csv"


def test_units():
    assert parse_length("34 1/2") == 34.5
    assert parse_length("34-1/2") == 34.5
    assert parse_length('23 1/4"') == 23.25
    assert parse_length("1/8") == 0.125
    assert fmt(23.25) == '23 1/4"'
    assert fmt(0.0625) == '1/16"'
    assert fmt(30) == '30"'


def test_base_cabinet_parts():
    s = Settings()
    parts = cabinet_parts(Cabinet("B", "base", 36, 30, 24, 1, 1), s)
    names = sorted(p.name for p in parts)
    assert names == ["Back", "Back Bottom", "Back Top", "Bottom", "Shelf", "Side", "Side",
                     "Top Stringer", "Top Stringer"]
    back_top = next(p for p in parts if p.name == "Back Top")
    back_bottom = next(p for p in parts if p.name == "Back Bottom")
    assert (back_top.length, back_top.width) == (34.5, 8)
    assert (back_bottom.length, back_bottom.width) == (34.5, 4)
    side = next(p for p in parts if p.name == "Side")
    assert (side.length, side.width) == (30, 23.75)
    bottom = next(p for p in parts if p.name == "Bottom")
    assert (bottom.length, bottom.width) == (34.5, 23.75)
    back = next(p for p in parts if p.name == "Back")
    assert back.material == s.back_material and (back.length, back.width) == (30, 36)


def test_wall_cabinet_has_top():
    parts = cabinet_parts(Cabinet("W", "wall", 30, 30, 12, 1, 0), Settings())
    assert any(p.name == "Top" for p in parts)
    assert not any(p.name == "Top Stringer" for p in parts)
    assert sum(p.name in ("Back Top", "Back Bottom") for p in parts) == 2


def test_back_rails_are_adjustable_and_can_be_disabled():
    cab = Cabinet("W", "wall", 30, 30, 12, 1, 0)
    parts = cabinet_parts(cab, Settings(back_top_width=6, back_bottom_width=0))
    assert [p.width for p in parts if p.name == "Back Top"] == [6]
    assert not any(p.name == "Back Bottom" for p in parts)
    with pytest.raises(ValueError, match="taller than the inside"):
        cabinet_parts(cab, Settings(back_top_width=20, back_bottom_width=10))


def _check_layout(result):
    s = result.settings
    placed = []
    for lay in result.layouts:
        for sh in lay.sheets:
            assert sh.used_length(s.kerf) <= s.sheet_length - 2 * s.edge_trim + EPS
            for seg in sh.segments:
                assert seg.used_width(s.kerf) <= s.sheet_width - 2 * s.edge_trim + EPS
                for p in seg.placements:
                    assert p.length <= seg.length + EPS
                    assert p.part.material == lay.material
                    if p.part.grain_locked and p.rotated:
                        # only allowed when it can't fit the sheet with the grain
                        assert p.part.width > s.sheet_width - 2 * s.edge_trim + EPS
                    placed.append(p)
            # no overlapping parts
            ps = [p for seg in sh.segments for p in seg.placements]
            for i, a in enumerate(ps):
                for b in ps[i + 1:]:
                    assert (a.x + a.length <= b.x + EPS or b.x + b.length <= a.x + EPS or
                            a.y + a.width <= b.y + EPS or b.y + b.width <= a.y + EPS)
    assert sorted(p.part.uid for p in placed) == sorted(p.uid for p in result.parts)


def test_example_layout_valid_and_efficient():
    r = optimize(load_cabinets(EXAMPLE), Settings())
    _check_layout(r)
    for lay in r.layouts:
        area = sum(p.length * p.width for p in lay.parts)
        lower_bound = math.ceil(area / (96 * 48))
        assert len(lay.sheets) <= lower_bound + 1


def test_backs_on_separate_material():
    r = optimize(load_cabinets(EXAMPLE), Settings())
    mats = {lay.material for lay in r.layouts}
    assert mats == {'3/4" Plywood', '1/4" Plywood'}


def test_max_rip_flags_track_saw():
    # 30" deep sides on a saw with a 24" rip capacity
    r = optimize([Cabinet("Deep", "base", 24, 30, 30.25, 1, 0)], Settings(max_rip=24))
    _check_layout(r)
    sides = [p for p in r.layouts[0].parts if p.part.name == "Side"]
    assert all(p.width == 30 for p in sides)
    assert any("max rip" in w for w in r.warnings)
    kinds = {c.kind for lay in r.layouts for sh in lay.sheets for c in sheet_cuts(sh, lay)}
    assert "track-rip" in kinds
    # at most one over-wide part per panel
    for sh in r.layouts[0].sheets:
        for seg in sh.segments:
            assert sum(p.width > 24 for p in seg.placements) <= 1


def test_no_grain_allows_rotation_and_edge_trim():
    s = Settings(respect_grain=False, edge_trim=0.25)
    r = optimize(load_cabinets(EXAMPLE), s)
    _check_layout(r)


def test_part_too_big_raises():
    with pytest.raises(ValueError):
        optimize([Cabinet("Huge", "tall", 24, 100, 24, 1, 0)], Settings())


def test_csv_errors(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("name,width,height\nA,1,2\n")
    with pytest.raises(ValueError, match="depth"):
        load_cabinets(f)
    f.write_text("name,type,width,height,depth\nA,island,1,2,3\n")
    with pytest.raises(ValueError, match="row 2"):
        load_cabinets(f)


def test_pdf_export(tmp_path):
    r = optimize(load_cabinets(EXAMPLE), Settings())
    out = export_pdf(r, tmp_path / "plan.pdf")
    assert out.stat().st_size > 10_000


def _overlap(a, b):
    return (a.x0 < b.x1 - EPS and b.x0 < a.x1 - EPS and a.y0 < b.y1 - EPS and
            b.y0 < a.y1 - EPS and a.z0 < b.z1 - EPS and b.z0 < a.z1 - EPS)


def test_geometry_parts_do_not_collide_and_fit_the_box():
    from cutopt.cabinets import cabinet_geometry
    s = Settings()
    for cab in load_cabinets(EXAMPLE):
        boxes = cabinet_geometry(cab, s)
        for i, a in enumerate(boxes):
            assert a.x0 >= -EPS and a.x1 <= cab.width + EPS
            assert a.y0 >= -EPS and a.y1 <= cab.depth + EPS
            assert a.z0 >= -EPS and a.z1 <= cab.height + EPS
            for b in boxes[i + 1:]:
                assert not _overlap(a, b), (cab.name, a.name, b.name)


def test_assembly_pages_in_pdf(tmp_path):
    from cutopt.render import all_figures
    r = optimize(load_cabinets(EXAMPLE), Settings())
    with_asm = len(all_figures(r))
    assert with_asm - len(all_figures(r, assembly=False)) == len(r.cabinets)


def _openings(cab, s):
    from cutopt.cabinets import cabinet_geometry
    boxes = cabinet_geometry(cab, s)
    t = s.carcass_thickness
    edges = [t] + [z for b in sorted((b for b in boxes if b.name == "Shelf"),
                                     key=lambda b: b.z0) for z in (b.z0, b.z1)] + [cab.height - t]
    return [hi - lo for lo, hi in zip(edges[::2], edges[1::2])]


@pytest.mark.parametrize("cab", [
    Cabinet("Wall 30", "wall", 30, 30, 12, 1, 2),
    Cabinet("Base", "base", 24, 30, 24, 1, 1),
    Cabinet("Pantry", "tall", 24, 84, 24, 1, 4),
    Cabinet("Wall 42", "wall", 30, 42, 12, 1, 3),
])
def test_shelves_leave_equal_openings(cab):
    from cutopt.cabinets import shelf_positions
    s = Settings()
    assert shelf_positions(cab, s)[1]
    gaps = _openings(cab, s)
    assert len(gaps) == cab.shelves + 1
    assert max(gaps) - min(gaps) < 1e-6


def test_shelves_fall_back_to_between_rails_when_they_would_hit_one():
    from cutopt.cabinets import cabinet_geometry, shelf_positions
    s = Settings()
    cab = Cabinet("Crowded", "wall", 30, 30, 12, 1, 4)   # equal openings ~5": top shelf hits Back Top
    zs, even = shelf_positions(cab, s)
    assert not even
    assert zs[0] >= s.carcass_thickness + s.back_bottom_width - EPS
    assert zs[-1] + s.carcass_thickness <= 30 - s.carcass_thickness - s.back_top_width + EPS
    boxes = cabinet_geometry(cab, s)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _overlap(a, b)
    with pytest.raises(ValueError, match="shelves don't fit"):
        shelf_positions(Cabinet("Full", "wall", 30, 30, 12, 1, 30), s)


def test_horizontal_grain_style_runs_sides_and_back_horizontally():
    cab = Cabinet("B", "base", 36, 30, 24, 1, 1)
    parts = {p.name: p for p in cabinet_parts(cab, Settings(grain_style="horizontal"))}
    assert (parts["Side"].length, parts["Side"].width) == (23.75, 30)    # front-to-back
    assert (parts["Back"].length, parts["Back"].width) == (36, 30)       # left-to-right
    assert (parts["Bottom"].length, parts["Bottom"].width) == (34.5, 23.75)  # unchanged
    r = optimize(load_cabinets(EXAMPLE), Settings(grain_style="horizontal"))
    _check_layout(r)
    # Pantry sides (84" across the grain) can't fit a 48" sheet: turned with a warning.
    assert any("Pantry" in w and "turned 90" in w for w in r.warnings)


def test_bad_grain_style():
    with pytest.raises(ValueError, match="grain style"):
        cabinet_parts(Cabinet("B", "base", 36, 30, 24, 1, 0), Settings(grain_style="diagonal"))


def test_group_by_cabinet_cuts_cabinets_in_order():
    s = Settings(group_by_cabinet=True, use_offcuts=False)
    r = optimize(load_cabinets(EXAMPLE), s)
    _check_layout(r)
    carcass = next(l for l in r.layouts if l.material == s.carcass_material)
    expected = list(dict.fromkeys(p.cabinet for p in r.parts if p.material == s.carcass_material))
    assert _cabinet_sequence(carcass) == expected
    assert [sh.index for sh in carcass.sheets] == list(range(1, len(carcass.sheets) + 1))
    # sharing sheets between cabinets beats giving each cabinet its own sheets
    own = sum(len(optimize([c], Settings()).layouts[0].sheets) for c in
              [Cabinet(**{**vars(c), "qty": 1}) for c in load_cabinets(EXAMPLE) for _ in range(c.qty)])
    assert len(carcass.sheets) < own
    assert any(len(sh.cabinets) > 1 for sh in carcass.sheets)
    assert not any(p.offcut for p in carcass.parts)
    # backs are still packed together
    backs = next(l for l in r.layouts if l.material == s.back_material)
    assert all(sh.cabinets == [] for sh in backs.sheets)


def _cabinet_sequence(layout):
    """Order cabinets are cut in, ignoring parts cut from other cabinets' offcuts."""
    seq = []
    for sh in layout.sheets:
        for seg in sh.segments:
            if seg.offcut:
                continue
            for p in seg.placements:
                if not p.offcut:
                    assert p.part.cabinet == seg.cabinet
            if not seq or seq[-1] != seg.cabinet:
                seq.append(seg.cabinet)
    return seq


def test_offcuts_save_sheets_but_keep_grouping():
    base = dict(group_by_cabinet=True)
    strict = optimize(load_cabinets(EXAMPLE), Settings(**base, use_offcuts=False)).layouts[0]
    r = optimize(load_cabinets(EXAMPLE), Settings(**base))
    _check_layout(r)
    lay = r.layouts[0]
    assert len(lay.sheets) < len(strict.sheets)
    # everything not cut from an offcut is still grouped, in CSV order
    expected = list(dict.fromkeys(p.cabinet for p in r.parts if p.material == lay.material))
    seq = _cabinet_sequence(lay)
    assert seq == [c for c in expected if c in seq]
    moved = [p for p in lay.parts if p.offcut]
    assert moved and all(p.part.cabinet in sh.offcut_cabinets
                         for sh in lay.sheets for g in sh.segments for p in g.placements if p.offcut)


def test_edge_banding_front_edges_only():
    from cutopt.edgebanding import banding_report, cabinet_banding
    s = Settings(edge_banding=True)
    base = cabinet_banding(Cabinet("B", "base", 36, 30, 24, 1, 1), s)
    # 2 sides (30), bottom, FRONT top stringer, shelf; not rear stringer, back rails, back
    assert sorted(base.edges) == sorted([("Side", 30), ("Side", 30), ("Bottom", 34.5),
                                         ("Top Stringer", 34.5), ("Shelf", 34.4375)])
    wall = cabinet_banding(Cabinet("W", "wall", 30, 30, 12, 2, 0), s)
    assert sorted(n for n, _ in wall.edges) == ["Bottom", "Side", "Side", "Top"]
    assert wall.total == 2 * wall.per_cabinet
    r = banding_report([Cabinet("W", "wall", 30, 30, 12, 2, 0)], s)
    assert r.edges == 8
    assert r.net == 2 * (30 + 30 + 28.5 + 28.5)
    assert abs(r.gross - (r.net + 8 * 1.0) * 1.10) < 1e-9
    assert r.rolls == 1


def test_edge_banding_does_not_change_cut_sizes():
    a = optimize(load_cabinets(EXAMPLE), Settings())
    b = optimize(load_cabinets(EXAMPLE), Settings(edge_banding=True))
    assert [(p.name, p.length, p.width) for p in a.parts] == \
           [(p.name, p.length, p.width) for p in b.parts]


def test_face_to_shelf_depth():
    cab = Cabinet("B", "base", 36, 30, 24, 1, 1)
    shelf = next(p for p in cabinet_parts(cab, Settings()) if p.name == "Shelf")
    assert shelf.width == 23.75 - 0.125            # default 1/8" from the front
    shelf = next(p for p in cabinet_parts(cab, Settings(shelf_setback=1)) if p.name == "Shelf")
    assert shelf.width == 22.75
    with pytest.raises(ValueError, match="shelf setback"):
        cabinet_parts(cab, Settings(shelf_setback=30))
