"""Bounded numeric requests in the same units as the Limits editor.

Only complete requests are read. Numbers inside narrative prose remain the
author's words; parsing a request never changes generation settings.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from .brief_units import NUMBER, ambiguous, convert, labels, pattern as unit_pattern, value as read_number

ALIASES = {
    "island_count": ("mapped islands", "islands", "island count"),
    "land_component_count": ("separate landmasses", "landmasses", "landmass count"),
    "land_fraction": ("land coverage", "land cover", "land"),
    "largest_land_share": ("largest landmass", "largest continent share"),
    "second_land_share": ("second landmass", "second continent share"),
    "twin_mass_ratio": ("landmass pair ratio", "continent size ratio"),
    "polar_land_share": ("polar land", "land near the poles"),
    "high_latitude_land_share": ("high latitude land", "high-latitude land"),
    "tropical_land_share": ("tropical land", "land in the tropics"),
    "inland_sea_share": ("inland water coverage", "inland sea coverage", "enclosed water coverage"),
    "shallow_sea_share": ("shelf-to-land area", "shelf to land ratio"),
    "highest_peak_m": ("highest peak", "highest mountain", "peak height", "maximum elevation"),
    "deepest_trench_m": ("deepest sea floor", "deepest seafloor", "trench elevation"),
    "inland_sea_area_mkm2": ("inland sea area", "enclosed water area"),
    "land_area_mkm2": ("total land area", "land area"),
    "primary_separation_deg": ("main landmass separation", "continent separation"),
}


#: A single measured number asks for about that value, within this share of
#: it either way: no candidate's highest peak is exactly 8,000 m.
ABOUT = .1


def _bounds(text, expected, fits):
    """(low, high, kind) for a request's numbers, or None; ``fits`` says a value is in range."""
    text = text.strip()
    value_pattern = rf"({NUMBER})\s*({unit_pattern(expected)})?"
    # Units may follow either bound, as in 20%–40% and 5 km to 7 km.
    patterns = (
        (rf"(?:between\s+)?{value_pattern}\s*(?:to|and|–|—|-)\s*{value_pattern}", "range"),
        (rf"{value_pattern}\s*(?:±|\+/-)\s*{value_pattern}", "tolerance"),
        (rf"(?:at least|minimum|min\.?|>=|≥|more than or equal to)\s*{value_pattern}", "min"),
        (rf"(?:at most|maximum|max\.?|<=|≤|less than or equal to)\s*{value_pattern}", "max"),
        (rf"{value_pattern}\s*(?:or more|minimum)", "min"),
        (rf"{value_pattern}\s*(?:or fewer|or less|maximum)", "max"),
        (rf"(?:exactly\s+|=\s*){value_pattern}", "exact"),
        (value_pattern, "about"),
    )
    for pattern, kind in patterns:
        found = re.fullmatch(pattern, text, re.I)
        if not found:
            continue
        groups = found.groups()
        first_unit = groups[1] or (groups[3] if kind in ("range", "tolerance") else "")
        written = [(groups[0], first_unit)]
        if kind in ("range", "tolerance"):
            written.append((groups[2], groups[3] or first_unit))
        try:
            # "8.000 m" is eight metres to some authors and eight kilometres to
            # others; it is unclear only when eight kilometres could be meant.
            if any(ambiguous(number) and fits(convert(read_number(number.replace(".", "")), unit, expected))
                   for number, unit in written):
                return None
            first = convert(read_number(groups[0]), first_unit, expected)
            if kind not in ("range", "tolerance"):
                return (None if kind == "max" else first), (None if kind == "min" else first), kind
            second = convert(read_number(groups[2]), groups[3] or first_unit, expected,
                             difference=kind == "tolerance")
        except ValueError:
            return None
        if kind == "range":
            return first, second, kind
        return (first - second, first + second, kind) if second >= 0 else None
    return None


def _about(value, metric, factor):
    """About ``value``: a band of ABOUT either way, inside the metric's range."""
    spread = abs(value) * ABOUT
    low, high = value - spread, value + spread
    if metric["integer"]:
        low, high = math.ceil(low), math.floor(high)
    # 40% asks for 36–44%, not 36–44.000000000000006%.
    return (float(f"{max(low, metric['min'] / factor):.12g}"),
            float(f"{min(high, metric['max'] / factor):.12g}"))


@lru_cache(maxsize=1024)
def parse_request(text: str) -> dict | None:
    """A complete numeric request, or None when its meaning is not supported."""
    from .brief_limits import metric_ranges
    source = str(text).strip()
    for metric in metric_ranges():
        aliases = ALIASES.get(metric["id"], ())
        if not aliases:
            continue
        names = "(?:" + "|".join(re.escape(name) for name in aliases) + ")"
        found = re.fullmatch(rf"{names}\s*:?\s*(.+)", source, re.I)
        if found is None:
            found = re.fullmatch(rf"(.+?)\s+{names}", source, re.I)
        expected = "%" if metric["percent"] else metric["unit"]
        factor = 100 if metric["percent"] else 1
        parsed = _bounds(found[1], expected,
                         lambda value: metric["min"] <= value * factor <= metric["max"]) if found else None
        if parsed is None:
            continue
        low, high, kind = parsed
        if any(value is not None and (not math.isfinite(value)
                                      or not metric["min"] <= value * factor <= metric["max"]
                                      or metric["integer"] and not float(value).is_integer())
               for value in (low, high)):
            continue
        if low is not None and high is not None and low > high:
            continue
        if kind == "about":
            low, high = _about(low, metric, factor)
        return {"rule": source, "label": source, "metric": metric["id"],
                **{key: value for key, value in (("min", low), ("max", high)) if value is not None},
                "unit": "%" if metric["percent"] else expected}
    return None


def vocabulary():
    from .brief_limits import metric_ranges
    rows = []
    for metric in metric_ranges():
        if metric["id"] not in ALIASES:
            continue
        unit = "%" if metric["percent"] else metric["unit"]
        accepted = f"Accepted units: {', '.join(labels(unit))}. " if metric["unit"] else ""
        rows.append({"phrases": list(ALIASES[metric["id"]]), "sets": metric["id"],
                     "control": "brief-must-have", "value": None,
                     "reads_as": f"Bounds in {metric['unit'] or 'whole counts'}: at least, at most, "
                                 "A to B, or a centre ± tolerance. A single number means about it, "
                                 f"within {ABOUT:.0%} either way; write exactly for an exact bound. "
                                 + accepted
                                 + "Measured across the whole candidate world; does not set "
                                   "generation parameters."})
    return rows
