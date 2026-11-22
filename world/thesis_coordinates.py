"""Explicit coordinate/radius instructions become reviewed area proposals."""
from __future__ import annotations

import hashlib
import re

from .brief_units import NUMBER, convert, pattern as unit_pattern, value
from .thesis_dimensions import SURFACE

LOCATIONS = (
    rf"(?P<lat>{NUMBER})\s*°?\s*(?P<ns>north|south|n|s)\s*(?:,\s*|\s+)"
    rf"(?P<lon>{NUMBER})\s*°?\s*(?P<ew>east|west|e|w)\b",
    rf"latitude\s+(?P<lat>{NUMBER})\s*(?:°|degrees?)?\s*,?\s*longitude\s+(?P<lon>{NUMBER})\s*(?:°|degrees?)?",
)


def _reason(text, match, words, lat, lon):
    """Why a coordinate instruction cannot be proposed as written, or ''."""
    from .thesis_places import negates_feature
    before = text[max(0, match.start() - 40):match.start()]
    if (negates_feature(text, match.start())
            or re.search(r"\b(?:maybe|perhaps|possibly|might|could)\s*$", before, re.I)):
        return "Negative or uncertain coordinates need your choice."
    if words.get("ns") and (lat < 0 or lon < 0):
        return "Use unsigned numbers with N/S/E/W, or signed numbers with latitude and longitude."
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return "Use latitude from -90 to 90 and longitude from -180 to 180 degrees."
    return ""


def read_coordinates(text, feature_pattern, radii, planet_radius_km=6100.):
    from .region_briefs import normalise_region, read_description, explain
    prefix = (rf"\b(?:(?P<size>small|medium|large|vast)\s+)?(?P<feature>{feature_pattern})\b"
              r"\s+at\s+")
    unit = unit_pattern("km")
    suffix = (rf"(?:\s+(?:with\s+)?(?:(?P<measure>radius|diameter)\s+(?P<radius>{NUMBER})\s*(?P<unit>{unit})"
              rf"|size\s+(?P<height>{NUMBER})\s*(?P<hunit>{unit})?\s+by\s+(?P<width>{NUMBER})\s*(?P<wunit>{unit})"
              rf"|(?P<surface>{SURFACE})))?"
              r"(?=\s*(?:[,;!?\n]|\.(?!\d)|$))")
    proposals, leftovers, spans = [], [], []
    for location in LOCATIONS:
        for match in re.finditer(prefix + location + suffix, text, re.I):
            spans.append(match.span())
            words = match.groupdict()
            lat, lon = value(words["lat"]), value(words["lon"])
            reason = _reason(text, match, words, lat, lon)
            if words.get("ns", "").lower() in ("s", "south"):
                lat = -lat
            if words.get("ew", "").lower() in ("w", "west"):
                lon = -lon
            if words["radius"]:
                radius = convert(value(words["radius"]), words["unit"], "km")
            else:
                radius = radii[words["size"] or "medium"]
            if (words.get("measure") or "").lower() == "diameter":
                radius /= 2
            if not 10 <= radius <= 2500:
                reason = "Use an area radius from 10 to 2,500 km, after unit conversion."
            geometry = {"shape": "circle", "radius_km": radius}
            size_key = f"{radius:g}"
            if words.get("height"):
                from .brief_sizing import resolve
                try:
                    height = convert(value(words["height"]), words["hunit"] or words["wunit"], "km")
                    width = convert(value(words["width"]), words["wunit"], "km")
                    sized = resolve({"region": {"shape": "rect", "lat": lat}, "mode": "set", "unit": "km",
                                     "height": height, "width": width},
                                    planet_radius_km)
                    geometry = {"shape": "rect", **sized["sizes"]}
                    size_key = f"size:{height:g}x{width:g}"
                except (TypeError, ValueError, OverflowError) as error:
                    reason = str(error)
            if words.get("surface"):
                from .thesis_dimensions import geometry as size_geometry
                try:
                    geometry = size_geometry("with " + words["surface"], lat, planet_radius_km, radius)
                    size_key = " ".join(words["surface"].casefold().split())
                except (TypeError, ValueError, OverflowError) as error:
                    reason = str(error)
            if reason:
                leftovers.append({"text": match[0], "reason": reason})
                continue
            feature = words["feature"].lower()
            # A changed planet radius changes the geometry, but the same
            # written area must not be offered again after it was applied.
            key = f"{feature}|{lat:g}|{lon:g}|{size_key}"
            identity = hashlib.sha256(key.encode()).hexdigest()[:12]
            region = normalise_region(dict(id=f"edit_thesis_coordinate_{identity}",
                                           name=f"{feature.capitalize()} · {lat:g}°, {lon:g}°",
                                           text=feature, lat=lat, lon=lon, **geometry))
            review = (" Review these explicit coordinates and radius before applying."
                      if geometry["shape"] == "circle"
                      else " Review these explicit coordinates and rectangular dimensions before applying.")
            proposals.append(dict(id=region["id"], at=match.start(), evidence=match[0], feature=feature,
                                  where="coordinates", size=words["size"] or "medium", region=region,
                                  reading=explain(read_description(feature), region) + review))
    # An unsupported local radius must not fall through as a planet radius.
    for location in LOCATIONS:
        for match in re.finditer(prefix + location, text, re.I):
            if any(start <= match.start() < end for start, end in spans):
                continue
            tail = text[match.end():]
            if not re.match(r"\s+(?:with\s+)?(?:radius|diameter|size|(?:rectangular\s+|rectangle\s+)?area)\b",
                            tail, re.I):
                continue
            boundary = re.search(r";|\n|[.!?](?=\s|$)", tail)
            end = match.end() + (boundary.start() if boundary else len(tail))
            spans.append((match.start(), end))
            leftovers.append({"text": text[match.start():end],
                              "reason": "Use a supported distance unit and a valid radius, "
                                        "diameter or height-by-width size."})
    return sorted(proposals, key=lambda row: row["at"]), leftovers, spans
