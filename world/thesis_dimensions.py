"""A local physical-size suffix for named-reference placement instructions."""
from __future__ import annotations

import re

from .brief_sizing import resolve
from .brief_units import NUMBER, convert, pattern as unit_pattern, value

# Keep invalid suffixes with their owning local request, including decimal dots.
SURFACE = r"(?:rectangular\s+|rectangle\s+)?area\b(?:(?!;|\n|[.!?](?=\s|$)).)*?"
SUFFIX = (r"(?P<dimensions>\s+with\s+(?:radius|diameter|size|(?:rectangular\s+|rectangle\s+)?area)\b"
          r"(?:(?!;|\n|[.!?](?=\s|$)).)*?)?")


def geometry(words, latitude, radius_km, default_radius):
    if not words:
        return {"shape": "circle", "radius_km": default_radius}
    unit = unit_pattern("km")
    circle = re.fullmatch(rf"\s*with\s+(radius|diameter)\s+({NUMBER})\s*({unit})\s*", words, re.I)
    rectangle = re.fullmatch(rf"\s*with\s+size\s+({NUMBER})\s*({unit})?\s+by\s+({NUMBER})\s*({unit})\s*",
                             words, re.I)
    surface = re.fullmatch(
        rf"\s*with\s+(?P<rect>rectangular\s+|rectangle\s+)?area\s+(?P<area>{NUMBER})\s*"
        rf"(?P<unit>{unit_pattern('km²')}|(?:%|percent)\s+of\s+(?:the\s+)?planet)"
        rf"(?:\s+at\s+ratio\s+(?P<wide>{NUMBER})\s*:\s*(?P<high>{NUMBER}))?\s*", words, re.I)
    if circle:
        request = {"region": {"shape": "circle", "lat": latitude}, "measure": circle[1].lower(),
                   "distance": value(circle[2]), "unit": circle[3]}
    elif rectangle:
        request = {"region": {"shape": "rect", "lat": latitude}, "unit": "km",
                   "height": convert(value(rectangle[1]), rectangle[2] or rectangle[4], "km"),
                   "width": convert(value(rectangle[3]), rectangle[4], "km")}
    elif surface:
        wide = value(surface["wide"]) if surface["wide"] else None
        if wide is not None and (not surface["rect"] or wide <= 0 or value(surface["high"]) <= 0):
            raise ValueError("Use a positive width-to-height ratio with a rectangular area.")
        percent = re.search(r"%|percent", surface["unit"], re.I)
        request = {"region": {"shape": "rect" if surface["rect"] else "circle", "lat": latitude},
                   "mode": "area", "area": value(surface["area"]),
                   "area_unit": "planet_percent" if percent else surface["unit"],
                   "aspect_ratio": wide / value(surface["high"]) if wide is not None else 1}
    else:
        raise ValueError("Use supported units and a valid radius, diameter, height-by-width size or surface area.")
    result = resolve(request, radius_km)
    return {"shape": result["shape"], **result["sizes"]}
