"""Parsing and formatting of imperial lengths (decimal or fractional inches)."""

from __future__ import annotations

import re
from fractions import Fraction


def parse_length(value) -> float:
    """Parse a length in inches.

    Accepts: 34.5, "34.5", "34 1/2", "34-1/2", "1/2", '23 1/4"'.
    """
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower().replace('"', "").replace("in", "").strip()
    if not s:
        raise ValueError("empty length")
    # "34-1/2" -> "34 1/2"
    s = re.sub(r"(\d)-(\d+/\d+)", r"\1 \2", s)
    total = Fraction(0)
    for token in s.split():
        try:
            total += Fraction(token)
        except (ValueError, ZeroDivisionError):
            raise ValueError(f"cannot parse length {value!r}") from None
    return float(total)


def fmt(x: float, denom: int = 16, unit: bool = True) -> str:
    """Format inches as a tape-measure friendly fraction, e.g. 23 1/4"."""
    neg = x < 0
    x = abs(x)
    frac = Fraction(round(x * denom), denom)
    whole = frac.numerator // frac.denominator
    rem = frac - whole
    if rem == 0:
        s = f"{whole}"
    elif whole == 0:
        s = f"{rem.numerator}/{rem.denominator}"
    else:
        s = f"{whole} {rem.numerator}/{rem.denominator}"
    if neg:
        s = "-" + s
    return s + ('"' if unit else "")
