"""Fog of war on a campaign's world map: what the party has explored.

A campaign may turn fog on for its player map. The fog is the ordered steps
that made it, each revealing or covering one shape in longitude and
latitude, played over a covered world:

* ``area`` -- a polygon, dragged on the map;
* ``circle`` -- ``radius_km`` around one point (around a token, say);
* ``path`` -- a corridor ``radius_km`` wide along a line: a token that
  reveals as it moves adds its march here, one point per move.

A place is visible to the players when the last step that reaches it
revealed it; with fog off, everywhere is. Player mode, the player handout
and the player vault read the same rule (``visible``), and the browser
mirrors it in ``web/campaign-fog.js``. The fog is table state: discovery
snapshots keep it, so putting the board back to the end of a session puts
the fog back too.

On a flat world (docs/design/flat-worlds.md) the points are the sheet's
frame degrees, and inside :func:`world.planar_grid.measuring` every reach
is measured straight on the sheet (``radius_km`` is then unused): a circle
is a circle in km, not a degree's ellipse.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional, Sequence

from . import annotations as anno
from .planar_grid import current_sheet

OPS = ("reveal", "cover")
KINDS = ("area", "circle", "path")
MAX_STEPS = 1000
MAX_POINTS = 300
MAX_RADIUS_KM = 5000.0
EARTH_RADIUS_KM = 6371.0


def empty() -> Dict[str, Any]:
    return {"enabled": False, "steps": []}


def clean_step(value: Any) -> Dict[str, Any]:
    """One fog step, or ValueError."""
    if not isinstance(value, Mapping):
        raise ValueError("A fog step is a shape to reveal or cover")
    op, kind = value.get("op"), value.get("kind")
    if op not in OPS or kind not in KINDS:
        raise ValueError("A fog step reveals or covers an area, a circle or a path")
    minimum = {"area": 3, "circle": 1, "path": 1}[kind]
    points = anno.vertices(value.get("points"), minimum=minimum, limit=MAX_POINTS, label="fog shape")
    step: Dict[str, Any] = {"op": op, "kind": kind, "points": [[round(lon, 4), round(lat, 4)] for lon, lat in points]}
    if kind != "area":
        step["radius_km"] = round(anno.number(value.get("radius_km"), 1.0, MAX_RADIUS_KM, "fog radius"), 1)
    token = anno.text(value.get("token"), 80)
    if token:
        step["token"] = token
    return step


def clean(value: Any) -> Dict[str, Any]:
    """A campaign's fog; anything unreadable in it is dropped, not the fog."""
    if not isinstance(value, Mapping):
        return empty()
    steps = []
    for row in (value.get("steps") or [])[-MAX_STEPS:]:
        try:
            steps.append(clean_step(row))
        except (TypeError, ValueError):
            continue
    return {"enabled": bool(value.get("enabled", False)), "steps": steps}


def _wrap(delta: float) -> float:
    return (delta + 180.0) % 360.0 - 180.0


def distance_km(a: Sequence[float], b: Sequence[float], radius_km: float = EARTH_RADIUS_KM) -> float:
    """Great-circle distance between two [lon, lat] points (straight km on
    the sheet a flat world is measured on)."""
    sheet = current_sheet()
    if sheet is not None:
        return sheet.km(a[1], a[0], b[1], b[0])
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def _segment_km(point, a, b, radius_km):
    """Distance from a point to a short segment, on the plane tangent at the point."""
    sheet = current_sheet()
    if sheet is not None:
        ax, ay = (float(v) for v in sheet.offsets(point[1], point[0], a[1], a[0]))
        dx, dy = (float(v) for v in sheet.offsets(a[1], a[0], b[1], b[0]))
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
        return math.hypot(ax + t * dx, ay + t * dy)
    km = math.pi * radius_km / 180.0
    scale = math.cos(math.radians(point[1]))

    def local(p):
        return (_wrap(p[0] - point[0]) * scale * km, (p[1] - point[1]) * km)

    ax, ay = local(a)
    bx, by = ax + _wrap(b[0] - a[0]) * scale * km, (b[1] - point[1]) * km
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
    return math.hypot(ax + t * dx, ay + t * dy)


def _unwrapped(ring) -> list:
    """The ring's longitudes made continuous, edge by edge, across the date line."""
    xs = [float(ring[0][0])]
    for point in ring[1:]:
        xs.append(xs[-1] + _wrap(float(point[0]) - xs[-1]))
    return xs


def _inside_area(point, ring) -> bool:
    x, y = point
    xs = _unwrapped(ring)
    for probe in (x, x + 360.0, x - 360.0):
        hit = False
        for i in range(len(ring)):
            x1, y1 = xs[i], ring[i][1]
            x2, y2 = xs[(i + 1) % len(ring)], ring[(i + 1) % len(ring)][1]
            if (y1 > y) != (y2 > y) and probe < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                hit = not hit
        if hit:
            return True
    return False


def reaches(step: Mapping[str, Any], lon: float, lat: float,
            radius_km: float = EARTH_RADIUS_KM) -> bool:
    """Whether one fog step's shape covers the place at ``lon, lat``."""
    point = (float(lon), float(lat))
    points = step["points"]
    if step["kind"] == "area":
        return _inside_area(point, points)
    reach = float(step["radius_km"])
    if step["kind"] == "circle" or len(points) == 1:
        return distance_km(point, points[0], radius_km) <= reach
    return any(_segment_km(point, a, b, radius_km) <= reach for a, b in zip(points, points[1:]))


def visible(fog: Optional[Mapping[str, Any]], lon: float, lat: float,
            radius_km: float = EARTH_RADIUS_KM) -> bool:
    """Whether the players can see this place: the last step reaching it decides."""
    if not fog or not fog.get("enabled"):
        return True
    shown = False
    for step in fog.get("steps") or []:
        if reaches(step, lon, lat, radius_km):
            shown = step["op"] == "reveal"
    return shown


def raster_visibility(fog, width: int, height: int, radius_km=EARTH_RADIUS_KM,
                      *, longitudes=None, latitudes=None):
    """Pixel-centre visibility, matching ``visible`` without a Python pixel loop.

    Work in short latitude bands to bound the temporary arrays even for a
    printable handout. No smoothing: covered pixels must contain no terrain.
    ``longitudes`` and ``latitudes`` are one per column and row, or one per
    pixel for a sheet on another plane (world/region_share.py).
    """
    import numpy as np
    fog = clean(fog)
    if not fog['enabled']:
        return np.ones((height, width), dtype=bool)
    result = np.zeros((height, width), dtype=bool)
    lons = (-180 + (np.arange(width, dtype=float) + .5) * 360 / width
            if longitudes is None else np.asarray(longitudes))
    lats = (90 - (np.arange(height, dtype=float) + .5) * 180 / height
            if latitudes is None else np.asarray(latitudes))
    km = math.pi * radius_km / 180
    sheet = current_sheet()
    for top in range(0, height, 32):
        lat = lats[top:top + 32, None] if lats.ndim == 1 else lats[top:top + 32]
        lon = np.broadcast_to(lons, (len(lat), width)) if lons.ndim == 1 else lons[top:top + 32]
        shown = result[top:top + len(lat)]
        for step in fog['steps']:
            points = step['points']
            if step['kind'] == 'area':
                xs = _unwrapped(points)
                hit = np.zeros(lon.shape, dtype=bool)
                for shift in (0., 360., -360.):
                    inside = np.zeros(lon.shape, dtype=bool)
                    for index, (_, y1) in enumerate(points):
                        end = (index + 1) % len(points)
                        y2 = points[end][1]
                        if y1 == y2:
                            continue
                        crossing = ((y1 > lat) != (y2 > lat)) & (lon + shift <
                            (xs[end] - xs[index]) * (lat - y1) / (y2 - y1) + xs[index])
                        inside ^= crossing
                    hit |= inside
            elif (step['kind'] == 'circle' or len(points) == 1) and sheet is not None:
                x, y = points[0]
                hit = np.hypot(*sheet.offsets(lat, lon, y, x)) <= step['radius_km']
            elif step['kind'] == 'circle' or len(points) == 1:
                x, y = points[0]
                h = (np.sin(np.radians(y - lat) / 2) ** 2 + np.cos(np.radians(lat)) *
                     math.cos(math.radians(y)) * np.sin(np.radians(x - lon) / 2) ** 2)
                distance = 2 * radius_km * np.arcsin(np.minimum(1., np.sqrt(h)))
                hit = distance <= step['radius_km']
            else:
                hit = np.zeros(lon.shape, dtype=bool)
                scale = np.cos(np.radians(lat)) * km
                for a, b in zip(points, points[1:]):
                    if sheet is not None:
                        ax, ay = sheet.offsets(lat, lon, a[1], a[0])
                        dx, dy = (float(v) for v in sheet.offsets(a[1], a[0], b[1], b[0]))
                    else:
                        ax = ((a[0] - lon + 180) % 360 - 180) * scale
                        bx = ax + _wrap(b[0] - a[0]) * scale
                        ay, by = (a[1] - lat) * km, (b[1] - lat) * km
                        dx, dy = bx - ax, by - ay
                    length = dx * dx + dy * dy
                    t = np.zeros(lon.shape)
                    np.divide(-(ax * dx + ay * dy), length, out=t, where=length != 0)
                    t = np.clip(t, 0., 1.)
                    hit |= np.hypot(ax + t * dx, ay + t * dy) <= step['radius_km']
            shown[hit] = step['op'] == 'reveal'
    return result


def token_moved(fog: Dict[str, Any], token: Mapping[str, Any],
                before: Sequence[float], after: Sequence[float]) -> None:
    """Clear the way a revealing token went, in place.

    A token's march is one ``path`` step that grows by a point a move, so a
    long campaign does not spend its steps on every day's walk; it starts a
    new one when something else has been revealed or covered since.
    """
    reach = float(token.get("reveal_km") or 0.0)
    if not fog.get("enabled") or reach <= 0:
        return
    steps = fog["steps"]
    last = steps[-1] if steps else None
    point = [round(float(after[0]), 4), round(float(after[1]), 4)]
    if (last and last["kind"] == "path" and last["op"] == "reveal" and last.get("token") == token["id"]
            and last["radius_km"] == round(reach, 1) and len(last["points"]) < MAX_POINTS
            and last["points"][-1] == [round(float(before[0]), 4), round(float(before[1]), 4)]):
        last["points"].append(point)
        return
    steps.append(clean_step({"op": "reveal", "kind": "path", "radius_km": reach, "token": token["id"],
                             "points": [list(before), point]}))
    del steps[:-MAX_STEPS]


def token_unmoved(fog: Dict[str, Any], token: Mapping[str, Any],
                  here: Sequence[float], back: Sequence[float]) -> bool:
    """Take back the corridor a token's last move cleared, in place.

    Only while that march is still the fog's last step and ends where the
    token stands: its points are dropped back to where the token returns
    (the whole step when that move began it). True when the fog changed;
    False leaves it alone, because something revealed or covered since sits
    on top of the march and peeling it out would rewrite that too.
    """
    steps = fog.get("steps") or []
    last = steps[-1] if steps else None
    at = [round(float(here[0]), 4), round(float(here[1]), 4)]
    to = [round(float(back[0]), 4), round(float(back[1]), 4)]
    if not (last and last["kind"] == "path" and last["op"] == "reveal"
            and last.get("token") == token["id"] and last["points"][-1] == at):
        return False
    points = last["points"]
    while len(points) > 1 and points[-1] != to:
        points.pop()
    if len(points) <= 1:
        steps.pop()
    return True


def token_placed(fog: Dict[str, Any], token: Mapping[str, Any]) -> None:
    """A revealing token shows the players what is around it where it stands."""
    reach = float(token.get("reveal_km") or 0.0)
    if fog.get("enabled") and reach > 0:
        fog["steps"].append(clean_step({"op": "reveal", "kind": "circle", "radius_km": reach,
                                        "token": token["id"], "points": [[token["lon"], token["lat"]]]}))
        del fog["steps"][:-MAX_STEPS]



def path_samples(points: Sequence[Sequence[float]], reach_km: float,
                 radius_km: float = EARTH_RADIUS_KM, limit: int = 2000) -> list:
    """Points every half ``reach_km`` along a path: circles there cover the corridor."""
    out = [list(points[0])]
    for a, b in zip(points, points[1:]):
        count = max(1, min(400, math.ceil(distance_km(a, b, radius_km) / max(reach_km / 2.0, 1e-6))))
        for index in range(1, count + 1):
            t = index / count
            out.append([a[0] + _wrap(b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t])
    return out[:limit]


def svg_mask_shapes(step: Mapping[str, Any], width: float, height: float,
                    radius_km: float = EARTH_RADIUS_KM) -> str:
    """One step as mask shapes on a longitude x latitude sheet (black reveals)."""
    fill = "black" if step["op"] == "reveal" else "white"

    def x_of(lon):
        return (lon + 180.0) / 360.0 * width

    def y_of(lat):
        return (90.0 - lat) / 180.0 * height

    shapes = []
    if step["kind"] == "area":
        xs = [x_of(lon) for lon in _unwrapped(step["points"])]
        ys = [y_of(p[1]) for p in step["points"]]
        for shift in (-width, 0.0, width):
            if max(xs) + shift < 0 or min(xs) + shift > width:
                continue
            points = " ".join(f"{x + shift:.1f},{y:.1f}" for x, y in zip(xs, ys))
            shapes.append(f'<polygon points="{points}" fill="{fill}"/>')
        return "".join(shapes)
    reach = float(step["radius_km"])
    degrees = reach / (math.pi * radius_km / 180.0)
    centres = (step["points"][:1] if step["kind"] == "circle"
               else path_samples(step["points"], reach, radius_km))
    sheet = current_sheet()
    for lon, lat in centres:
        rx = degrees / max(0.05, math.cos(math.radians(lat))) / 360.0 * width
        ry = degrees / 180.0 * height
        if sheet is not None:
            # The sheet's km are the same at every row: a true circle.
            rx, ry = reach / sheet.width_km * width, reach / sheet.height_km * height
        cx, cy = x_of(lon), y_of(lat)
        for shift in (-width, 0.0, width):
            if cx + shift + rx < 0 or cx + shift - rx > width:
                continue
            shapes.append(f'<ellipse cx="{cx + shift:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{fill}"/>')
    return "".join(shapes)


def svg_fog(fog: Optional[Mapping[str, Any]], width: float, height: float,
            radius_km: float = EARTH_RADIUS_KM, colour: str = "#0b0c0f") -> str:
    """The fog as SVG over a longitude x latitude sheet, or '' with fog off."""
    if not fog or not fog.get("enabled"):
        return ""
    shapes = "".join(svg_mask_shapes(step, width, height, radius_km) for step in fog.get("steps") or [])
    return (f'<defs><mask id="campaign-fog-mask" maskUnits="userSpaceOnUse" x="0" y="0" '
            f'width="{width}" height="{height}"><rect width="{width}" height="{height}" fill="white"/>'
            f'{shapes}</mask></defs><rect class="fog" width="{width}" height="{height}" fill="{colour}" '
            f'mask="url(#campaign-fog-mask)"/>')
