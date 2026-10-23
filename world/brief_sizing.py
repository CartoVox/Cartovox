"""Read-only area sizing on the configured sphere, shared by prose and UI.

An area is a spherical circle or a latitude/longitude box. It can be sized by
a distance (radius, diameter, or height by width), scaled from its current
size, or sized to a surface area.
"""
from __future__ import annotations

import math
from collections.abc import Mapping

from .brief_units import convert, number
from .ui_text import Text

#: The native bounds of an area's sizes.
SIZE_BOUNDS = {"radius_km": (10, 2500), "lat_span_deg": (.1, 90), "lon_span_deg": (.1, 180)}
POLE = Text("At a pole, use the existing angular size controls.")
#: What a size outside :data:`SIZE_BOUNDS` is called when it is refused.
SIZE_LABELS = {"radius_km": Text("Radius in km"), "lat_span_deg": Text("Height in degrees of latitude"),
               "lon_span_deg": Text("Width in degrees of longitude")}


def area_km2(shape, sizes, latitude, radius):
    """The surface area of a circle or box on a sphere of ``radius`` km."""
    if shape == "circle":
        return 4 * math.pi * radius ** 2 * math.sin(sizes["radius_km"] / (2 * radius)) ** 2
    half_height = math.radians(sizes["lat_span_deg"]) / 2
    return (2 * radius ** 2 * math.radians(sizes["lon_span_deg"])
            * math.cos(math.radians(latitude)) * math.sin(half_height))


def _area_sizes(request, shape, latitude, radius):
    """The sizes whose surface area is the requested one, inside native bounds."""
    raw = number(request.get("area"), Text("Requested surface area"), 1e-12, 1e18)
    unit = request.get("area_unit", "km²")
    sphere = 4 * math.pi * radius ** 2
    if unit == "planet_percent":
        target = sphere * number(raw, Text("Share of planet"), 1e-12, 100) / 100
    else:
        target = convert(raw, str(unit), "km²")
    if shape == "circle":
        lower, upper = 10., min(2500., math.pi * radius)

        def measure(reach):
            return area_km2("circle", {"radius_km": reach}, latitude, radius)
    else:
        ratio = number(request.get("aspect_ratio", 1), Text("Rectangle width / height"), .05, 20)
        parallel = math.cos(math.radians(latitude))
        if abs(parallel) < 1e-10:
            raise ValueError(POLE)
        lower = max(math.radians(.1), math.radians(.1) * parallel / ratio)
        upper = min(math.pi / 2, 2 * math.radians(90 - abs(latitude)), math.pi * parallel / ratio)

        def measure(height):
            return 2 * radius ** 2 * ratio * height * math.sin(height / 2)
    if lower > upper or not measure(lower) * (1 - 1e-12) <= target <= measure(upper) * (1 + 1e-12):
        raise ValueError(Text("Requested surface area does not fit the size bounds, latitude and "
                              "rectangle ratio. Adjust the area, ratio or centre."))
    if shape == "circle":
        reach = 2 * radius * math.asin(math.sqrt(min(1., target / sphere)))
        return {"radius_km": min(upper, max(lower, reach))}
    # The monotone inverse stays inside native bounds, including at their endpoints.
    low, high = lower, upper
    for _ in range(64):
        middle = (low + high) / 2
        if measure(middle) < target:
            low = middle
        else:
            high = middle
    height = (low + high) / 2
    return {"lat_span_deg": min(90., max(.1, math.degrees(height))),
            "lon_span_deg": min(180., max(.1, math.degrees(ratio * height / parallel)))}


def _distance_sizes(request, shape, latitude, radius):
    """The sizes of a circle's radius or diameter, or a box's height by width."""
    unit = str(request.get("unit", "km"))

    def distance(key):
        return convert(number(request.get(key), Text("Requested distance"), 1e-9, 1000000000), unit, "km")
    if shape == "circle":
        measure = request.get("measure", "radius")
        if measure not in ("radius", "diameter"):
            raise ValueError(Text("Choose radius or diameter."))
        return {"radius_km": distance("distance") / (2 if measure == "diameter" else 1)}
    parallel = math.cos(math.radians(latitude))
    if abs(parallel) < 1e-10:
        raise ValueError(POLE)
    return {"lat_span_deg": math.degrees(distance("height") / radius),
            "lon_span_deg": math.degrees(distance("width") / (radius * parallel))}


def resolve(request, radius_km):
    """Sizes for an area, for review; nothing is written."""
    if not isinstance(request, Mapping):
        raise ValueError(Text("Sizing must be an object."))
    region = request.get("region")
    if not isinstance(region, Mapping) or region.get("shape") not in ("circle", "rect"):
        raise ValueError(Text("Size a circular or rectangular area; keep polygon outlines in the area tools."))
    radius = number(radius_km, Text("Planet radius"), 1, 1000000)
    lat = number(region.get("lat", 0), Text("Latitude"), -90, 90)
    mode = request.get("mode", "set")
    shape = region["shape"]
    if mode == "area":
        sizes = _area_sizes(request, shape, lat, radius)
    elif mode == "scale":
        scale = number(request.get("percent"), Text("Size percentage"), 10, 1000) / 100
        keys = ["radius_km"] if shape == "circle" else ["lat_span_deg", "lon_span_deg"]
        sizes = {key: number(region.get(key), Text("Current size"), 1e-12, 1000000) * scale for key in keys}
    elif mode == "set":
        sizes = _distance_sizes(request, shape, lat, radius)
    else:
        raise ValueError(Text("Sizing mode must be set, scale or area."))
    for key, size in sizes.items():
        number(size, SIZE_LABELS[key], *SIZE_BOUNDS[key])
    if shape == "rect" and abs(lat) + sizes["lat_span_deg"] / 2 > 90 + 1e-9:
        raise ValueError(Text("Height crosses a pole. Reduce the height or move the centre before sizing."))
    answer = {"schema_version": 1, "shape": shape, "sizes": sizes, "planet_radius_km": radius}
    if mode == "area":
        answer["surface_area_km2"] = area_km2(shape, sizes, lat, radius)
        answer["planet_share_percent"] = 100 * answer["surface_area_km2"] / (4 * math.pi * radius ** 2)
    return answer


def relocated_sizes(region, latitude, radius_km):
    """Keep a rectangle's meridian height and centre-parallel width when moved."""
    if not isinstance(region, Mapping) or region.get("shape") != "rect":
        raise ValueError(Text("Preserving distance dimensions needs a rectangular area."))
    original = resolve({"region": region, "mode": "scale", "percent": 100}, radius_km)["sizes"]
    old_lat = number(region.get("lat"), Text("Current latitude"), -90, 90)
    new_lat = number(latitude, Text("New latitude"), -90, 90)
    old_parallel = math.cos(math.radians(old_lat))
    new_parallel = math.cos(math.radians(new_lat))
    if min(abs(old_parallel), abs(new_parallel)) < 1e-10:
        raise ValueError(POLE)
    moved = {**region, **original, "lat": new_lat,
             "lon_span_deg": original["lon_span_deg"] * old_parallel / new_parallel}
    return resolve({"region": moved, "mode": "scale", "percent": 100}, radius_km)["sizes"]
