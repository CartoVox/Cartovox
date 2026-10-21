"""Exact, bounded numeric requests in the same units as the Limits editor.

Only complete requests are read. Numbers inside narrative prose remain the
author's words; parsing a request never changes generation settings.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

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
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
UNIT = r"(?:%|percent|km|m|metres?|meters?|degrees?|°|M\s*km[²2])"
VALUE = rf"({NUMBER})\s*({UNIT})?"


def _bounds(text):
    text = text.strip().lower().replace("million km", "m km")
    # Units may follow either bound, as in 20%–40% and 5 km to 7 km.
    patterns = (
        (rf"(?:between\s+)?{VALUE}\s*(?:to|and|–|—|-)\s*{VALUE}", "range"),
        (rf"{VALUE}\s*(?:±|\+/-)\s*{VALUE}", "tolerance"),
        (rf"(?:at least|minimum|min\.?|>=|≥|more than or equal to)\s*{VALUE}", "min"),
        (rf"(?:at most|maximum|max\.?|<=|≤|less than or equal to)\s*{VALUE}", "max"),
        (rf"{VALUE}\s*(?:or more|minimum)", "min"),
        (rf"{VALUE}\s*(?:or fewer|or less|maximum)", "max"),
        (rf"(?:exactly\s+|=\s*)?{VALUE}", "exact"),
    )
    for pattern, kind in patterns:
        found = re.fullmatch(pattern, text, re.I)
        if not found:
            continue
        groups = found.groups()
        first, unit = float(groups[0]), groups[1]
        if kind in ("range", "tolerance"):
            second, other_unit = float(groups[2]), groups[3]
            unit = unit or other_unit
            if other_unit and unit and other_unit.lower() != unit.lower():
                return None
            low, high = (first, second) if kind == "range" else (first - second, first + second)
            if kind == "tolerance" and second < 0:
                return None
        else:
            low = None if kind == "max" else first
            high = None if kind == "min" else first
        return low, high, (unit or "").lower()
    return None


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
        parsed = _bounds(found[1]) if found else None
        if parsed is None:
            continue
        low, high, unit = parsed
        expected = metric["unit"]
        if metric["percent"]:
            if unit not in ("%", "percent"):
                continue  # 0.3 land is ambiguous; request 30% land explicitly.
            scale = .01
        elif expected == "m":
            if unit not in ("m", "metre", "metres", "meter", "meters", "km"):
                continue
            scale = 1000 if unit == "km" else 1
        elif expected == "°":
            if unit not in ("°", "degree", "degrees"):
                continue
            scale = 1
        elif expected == "M km²":
            if not re.fullmatch(r"m\s*km[²2]", unit):
                continue
            scale = 1
        else:
            if unit:
                continue
            scale = 1
        bounds = [None if value is None else value * scale for value in (low, high)]
        factor = 100 if metric["percent"] else 1
        if any(value is not None and (not math.isfinite(value)
               or not metric["min"] <= value * factor <= metric["max"]
               or metric["integer"] and not float(value).is_integer()) for value in bounds):
            continue
        if bounds[0] is not None and bounds[1] is not None and bounds[0] > bounds[1]:
            continue
        return {"rule": source, "label": source, "metric": metric["id"],
                **{key: value for key, value in zip(("min", "max"), bounds) if value is not None},
                "unit": "%" if metric["percent"] else expected}
    return None


def vocabulary():
    from .brief_limits import metric_ranges
    rows = []
    for metric in metric_ranges():
        if metric['id'] not in ALIASES:
            continue
        rows.append({'phrases':[name for name in ALIASES[metric['id']]],
            'sets':metric['id'],'control':'brief-must-have','value':None,
            'reads_as':f"Exact bounds or a tolerance in {metric['unit'] or 'whole counts'}; "
                       'use at least, at most, A to B, or a centre ± tolerance. '
                       'Measured across the whole candidate world; does not set generation parameters.'})
    return rows
