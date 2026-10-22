"""Pure, reviewable area positioning on the configured sphere."""
from __future__ import annotations

import math
from collections.abc import Mapping

from .brief_units import convert, number
from .ui_text import Text


def point(value):
    if not isinstance(value, Mapping):
        raise ValueError(Text("Choose a located reference place."))
    return (number(value.get("lat"), Text("Latitude"), -90, 90),
            number(value.get("lon"), Text("Longitude"), -180, 180))


def destination(point, bearing, distance, radius):
    lat, lon = map(math.radians, point)
    heading = math.radians(bearing)
    angle = distance / radius
    newlat = math.asin(max(-1, min(1, math.sin(lat) * math.cos(angle)
                                   + math.cos(lat) * math.sin(angle) * math.cos(heading))))
    newlon = lon + math.atan2(math.sin(heading) * math.sin(angle) * math.cos(lat),
                              math.cos(angle) - math.sin(lat) * math.sin(newlat))
    return math.degrees(newlat), (math.degrees(newlon) + 180) % 360 - 180


def _vectors(first, second):
    return [(math.cos(math.radians(lat)) * math.cos(math.radians(lon)),
             math.cos(math.radians(lat)) * math.sin(math.radians(lon)),
             math.sin(math.radians(lat)))
            for lat, lon in (first, second)]


def interpolate(first, second, fraction):
    """A fraction along the shortest great-circle arc; None for antipodes."""
    if fraction == 0:
        return first
    if fraction == 1:
        return second
    vectors = _vectors(first, second)
    dot = max(-1., min(1., sum(a * b for a, b in zip(*vectors))))
    angle = math.acos(dot)
    if angle < 1e-10:
        return first
    if math.pi - angle < 1e-8:
        return None
    a = math.sin((1 - fraction) * angle) / math.sin(angle)
    b = math.sin(fraction * angle) / math.sin(angle)
    x, y, z = [a * left + b * right for left, right in zip(*vectors)]
    return (math.degrees(math.atan2(z, math.hypot(x, y))),
            (math.degrees(math.atan2(y, x)) + 180) % 360 - 180)


def midpoint(first, second):
    """The middle of the shortest arc, as "between A and B" places an area."""
    x, y, z = [sum(values) for values in zip(*_vectors(first, second))]
    if math.sqrt(x * x + y * y + z * z) < 1e-9:
        return None
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def resolve(request, radius_km):
    """Return a point without changing an area, recipe or author record."""
    if not isinstance(request, Mapping):
        raise ValueError(Text("Placement must be an object."))
    radius = number(radius_km, Text("Planet radius"), 1, 1000000)
    origin = point(request.get("origin"))
    mode = request.get("mode", "offset")
    if mode == "at":
        result = origin
    elif mode == "offset":
        raw = number(request.get("distance", 1000), Text("Distance"), 0, 1000000000)
        distance = convert(raw, str(request.get("unit", "km")), "km")
        limit = min(12000, math.pi * radius)
        if not 0 <= distance <= limit:
            raise ValueError(Text("Distance must be at most {limit} km, within half the planet circumference.",
                                  limit=f"{limit:g}"))
        bearing = number(request.get("bearing", 0), Text("Bearing"), 0, 360)
        result = destination(origin, bearing, distance, radius)
    elif mode == "between":
        target = point(request.get("target"))
        fraction = number(request.get("fraction", .5), Text("Route fraction"), 0, 1)
        result = interpolate(origin, target, fraction)
        if result is None:
            raise ValueError(Text("Opposite reference places have no unique shortest route. "
                                  "Choose another reference or enter coordinates."))
    else:
        raise ValueError(Text("Position mode must be at, offset or between."))
    answer = {"schema_version": 1, "lat": round(result[0], 6), "lon": round(result[1], 6),
              "radius_km": radius, "mode": mode}
    preserve = request.get("preserve_distances", False)
    if not isinstance(preserve, bool):
        raise ValueError(Text("Preserve distance dimensions must be on or off."))
    if preserve:
        from .brief_sizing import relocated_sizes
        answer["sizes"] = relocated_sizes(request.get("region"), answer["lat"], radius)
    return answer
