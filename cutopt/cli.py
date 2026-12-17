"""Command-line interface:  cutopt cabinets.csv -o cutplan.pdf"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .cabinets import load_cabinets
from .models import Settings
from .optimizer import optimize
from .units import parse_length


def _sheet(value: str) -> tuple[float, float]:
    try:
        a, b = value.lower().split("x")
        a, b = parse_length(a), parse_length(b)
    except ValueError:
        raise argparse.ArgumentTypeError("sheet size must look like 96x48") from None
    return max(a, b), min(a, b)


def _len(value: str) -> float:
    try:
        return parse_length(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def build_parser() -> argparse.ArgumentParser:
    d = Settings()
    ap = argparse.ArgumentParser(
        prog="cutopt",
        description="Plan plywood cuts for cabinets: track-saw crosscuts, then table-saw rips.")
    ap.add_argument("csv", help="cabinet list (columns: name,type,width,height,depth,qty,shelves)")
    ap.add_argument("-o", "--output", help="PDF to write (default: <csv name>_cutplan.pdf)")
    ap.add_argument("--png-dir", help="also write one PNG per sheet into this folder")
    ap.add_argument("--text", help="also write the cut list as a text file")
    ap.add_argument("--kerf", type=_len, default=d.kerf, help='blade kerf (default 1/8)')
    ap.add_argument("--max-rip", type=_len, default=d.max_rip,
                    help="table-saw rip capacity right of the blade (default 48)")
    ap.add_argument("--sheet", type=_sheet, default=(d.sheet_length, d.sheet_width),
                    help="sheet size, length along grain x width (default 96x48)")
    ap.add_argument("--edge-trim", type=_len, default=d.edge_trim,
                    help="amount trimmed off every sheet edge (default 0)")
    ap.add_argument("--thickness", type=_len, default=d.carcass_thickness,
                    help="carcass plywood thickness (default 3/4)")
    ap.add_argument("--back-thickness", type=_len, default=d.back_thickness,
                    help="back plywood thickness (default 1/4)")
    ap.add_argument("--top-stringer", type=_len, default=d.top_stringer_width,
                    help="base-cabinet top stringer width (default 4)")
    ap.add_argument("--back-top", type=_len, default=d.back_top_width,
                    help="Back Top rail width; 0 = none (default 8)")
    ap.add_argument("--back-bottom", type=_len, default=d.back_bottom_width,
                    help="Back Bottom rail width; 0 = none (default 4)")
    ap.add_argument("--shelf-setback", type=_len, default=d.shelf_setback,
                    help="face-to-shelf depth: front of the box to the shelf front (default 1/8)")
    ap.add_argument("--grain-style", choices=["vertical", "horizontal"], default=d.grain_style,
                    help="vertical: sides & back run up/down (default); "
                         "horizontal: every part runs horizontally")
    ap.add_argument("--group-by-cabinet", action="store_true",
                    help="each 3/4\" sheet holds the parts of one cabinet only")
    ap.add_argument("--no-offcuts", action="store_true",
                    help="with --group-by-cabinet: never cut parts from another cabinet's offcuts")
    ap.add_argument("--edge-banding", action="store_true",
                    help="report edge banding for the front edges and show it on drawings")
    ap.add_argument("--band-allowance", type=_len, default=d.band_allowance,
                    help="extra banding per edge for trimming (default 1)")
    ap.add_argument("--band-waste", type=float, default=d.band_waste_pct,
                    help="extra %% banding on top of the total (default 10)")
    ap.add_argument("--band-roll", type=float, default=d.band_roll_ft,
                    help="banding roll length in feet, for the roll count (default 50)")
    ap.add_argument("--no-grain", action="store_true",
                    help="allow parts to be rotated (ignore grain direction)")
    ap.add_argument("--no-assembly", action="store_true",
                    help="leave out the per-cabinet assembly drawings")
    ap.add_argument("-q", "--quiet", action="store_true", help="don't print the cut list")
    return ap


def settings_from_args(a) -> Settings:
    return Settings(kerf=a.kerf, max_rip=a.max_rip, sheet_length=a.sheet[0],
                    sheet_width=a.sheet[1], edge_trim=a.edge_trim,
                    respect_grain=not a.no_grain, grain_style=a.grain_style,
                    group_by_cabinet=a.group_by_cabinet,
                    use_offcuts=not a.no_offcuts,
                    edge_banding=a.edge_banding, band_allowance=a.band_allowance,
                    band_waste_pct=a.band_waste, band_roll_ft=a.band_roll, carcass_thickness=a.thickness,
                    back_thickness=a.back_thickness, top_stringer_width=a.top_stringer,
                    back_top_width=a.back_top, back_bottom_width=a.back_bottom,
                    shelf_setback=a.shelf_setback)


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    from .instructions import full_text
    from .render import export_pdf, export_pngs, export_text, summary_lines

    try:
        result = optimize(load_cabinets(a.csv), settings_from_args(a))
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if not a.quiet:
        print("\n".join(summary_lines(result)))
        print()
        print(full_text(result))
    out = Path(a.output) if a.output else Path(a.csv).with_name(Path(a.csv).stem + "_cutplan.pdf")
    export_pdf(result, out, assembly=not a.no_assembly)
    print(f"Wrote {out}")
    if a.png_dir:
        for p in export_pngs(result, a.png_dir, assembly=not a.no_assembly):
            print(f"Wrote {p}")
    if a.text:
        print(f"Wrote {export_text(result, a.text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
