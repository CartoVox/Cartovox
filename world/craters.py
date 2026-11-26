"""Craters an author places: a caldera, an impact crater, a maar.

A crater is a painted stroke of one point (``tool: "crater"`` in
world/sculpt_stroke.py), so it is laid on the World map, a continent map and
a region map the way every stroke is, and folds back to the world as each
world cell's mean of it (world/continent_sculpt.py). Its ``radius_km`` is
the reach of the landform; the rim stands at ``radius_km / REACH``.

Three kinds, each a radial profile:

* **Caldera.** The summit of a mountain or volcano collapsed into its
  emptied magma chamber (Crater Lake, Santorini, Aso). The floor stands a
  share of the summit's height below the summit (``depth_share``), flat
  across the middle, with a steep inner wall up to the rim. Ground already
  lower than the bowl is left as it is. Where the flanks fall away below the
  floor (a caldera wider than the mountain), a low rim is raised round it,
  so the bowl always closes.
* **Impact crater.** A raised rim, a bowl and an ejecta apron falling off as
  the inverse cube of distance (Melosh 1989, Impact Cratering, ch. 6 and 8).
  Small craters are simple bowls, depth a fifth of the diameter and rim
  height 0.036 of it (Pike 1977); past the simple-to-complex transition
  (about 4 km on Earth in crystalline rock) the floor is flat, the depth
  grows only as the 0.3 power of the diameter and a central peak rises in
  the middle. The transition scales as one over the planet's surface
  gravity (Melosh 1989, ch. 8: about 15-20 km on the Moon, 7 km on Mars),
  so a light world keeps larger craters simple. It is measured against the
  mean ground round it, so it can sit on land or drowned at sea.
* **Maar.** A small explosion crater where rising magma met groundwater
  (the Eifel maars, Ukinrek): a shallow flat-floored bowl at most a few
  hundred metres deep, with a low ring of tephra.

**The lake is the simulation's.** The bowl is a closed depression and the
lake model fills it from the rain that falls in it (world/lake_equilibrium);
a wet crater holds a crater lake, a dry one stays a dry bowl or a salt pan.
Left to the world's drainage history, an overflowing crater has its rim cut
down like any old humid basin (world/basin_outlets.py). ``keep_lake`` holds
the bowl and its rim as a kept lake basin is held (world/feature_keeps.py):
the ground stays as placed through the ice, the erosion, the drainage
repair and the outlet passes, and the water still follows the climate
(:func:`kept_ground`).

Nothing here writes a world directory; :func:`world_gravity_ms2` reads
the planet's gravity from its saved config.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence

import numpy as np


#: The kinds an author can place.
KINDS = ("caldera", "impact", "maar")
#: The landform reaches this many rim radii: the ejecta apron or the
#: caldera's outer rim, falling to nothing at its edge.
REACH = 1.6
#: A caldera's floor depth, as a share of the summit's height (Crater Lake
#: is about 0.3 of Mazama's; a share of 0.9 leaves almost no mountain).
DEPTH_SHARE = 0.3
MIN_DEPTH_SHARE = 0.05
MAX_DEPTH_SHARE = 0.9
#: A caldera's flat floor reaches this share of its rim radius; the inner
#: wall rises over the rest.
CALDERA_FLOOR = 0.7
#: The least a caldera's rim stands above its floor, as a share of the
#: depth and in metres, where the flanks fall away below the floor: the
#: remnant of the collapsed edifice (Crater Lake's rim stands well over
#: half its depth above the floor).
CALDERA_FREEBOARD = 0.25
CALDERA_FREEBOARD_M = 20.0
#: How wide a caldera's raised rim is, in rim radii: its crest band's half
#: width, never under three quarters of the map's cell so that the band
#: is a closed ring of cells on any map, and the fall either side of it.
RIM_WIDTH = 0.12
RIM_CELLS = 0.75
#: The simple-to-complex transition diameter on Earth, km (Melosh 1989:
#: 2 km in sedimentary rock, 4 km in crystalline).
SIMPLE_COMPLEX_KM = 4.0
#: The surface gravity that transition was measured at, m/s^2; on another
#: planet it moves as one over the gravity (:func:`transition_km`).
EARTH_GRAVITY_MS2 = 9.80665
#: The gravities the transition is worked out for: the world settings'
#: own range (world/config.py LIMITS["gravity"]).
MIN_GRAVITY_MS2 = 0.5
MAX_GRAVITY_MS2 = 40.0
#: Simple craters: depth and rim height over diameter (Pike 1977).
SIMPLE_DEPTH = 0.2
SIMPLE_RIM = 0.036
#: Complex craters: how depth and rim height grow past the transition.
COMPLEX_DEPTH_POWER = 0.3
COMPLEX_RIM_POWER = 0.4
#: A complex crater's flat floor (share of the rim radius) and its central
#: peak's radius and height (share of the depth).
COMPLEX_FLOOR = 0.5
PEAK_RADIUS = 0.25
PEAK_HEIGHT = 0.5
MAX_IMPACT_DEPTH_M = 7000.0
#: A maar: depth and rim height over diameter, and their ceilings in metres.
MAAR_DEPTH = 0.1
MAAR_RIM = 0.02
MAAR_MAX_DEPTH_M = 250.0
MAAR_MAX_RIM_M = 60.0
MAAR_FLOOR = 0.4
#: Interior ground is set against the mean height of the ground round the
#: crater; outside it the apron follows the ground. Between these radii the
#: two blend.
BLEND_INNER = 0.85
BLEND_OUTER = 1.15
#: A kept crater lake holds the bowl and the rim out to this many radii.
KEPT_RADIUS = 1.3


def _smoothstep(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def rim_radius_km(params: Mapping[str, Any]) -> float:
    return float(params["radius_km"]) / REACH


def validate(operation: Mapping[str, Any]) -> dict:
    """The crater's own settings, or ``ValueError``."""
    kind = str(operation.get("crater_kind") or "impact")
    if kind not in KINDS:
        raise ValueError(f"A crater is a {', '.join(KINDS)}")
    raw = operation.get("depth_share", DEPTH_SHARE)
    try:
        share = float(DEPTH_SHARE if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("A caldera's depth is a share of its summit's height") from exc
    if not math.isfinite(share):
        raise ValueError("A caldera's depth is a share of its summit's height")
    path = operation.get("path") or []
    if len(path) != 1:
        raise ValueError("A crater is placed at one centre")
    if str(operation.get("fill") or "line") != "line":
        raise ValueError("A crater is placed at a centre, not as a polygon")
    return {"crater_kind": kind,
            "depth_share": min(MAX_DEPTH_SHARE, max(MIN_DEPTH_SHARE, share)),
            "keep_lake": bool(operation.get("keep_lake", False))}


def transition_km(gravity_ms2: Optional[float] = None) -> float:
    """The simple-to-complex transition diameter on a planet of surface
    gravity ``gravity_ms2``: Earth's 4 km times Earth's gravity over it
    (Melosh 1989, ch. 8; Pike 1980 found it so on the Moon, Mars and
    Mercury). Earth's when the gravity is not known."""
    try:
        gravity = float(gravity_ms2)
    except (TypeError, ValueError):
        return SIMPLE_COMPLEX_KM
    if not math.isfinite(gravity) or gravity <= 0.0:
        return SIMPLE_COMPLEX_KM
    gravity = min(MAX_GRAVITY_MS2, max(MIN_GRAVITY_MS2, gravity))
    return SIMPLE_COMPLEX_KM * (EARTH_GRAVITY_MS2 / gravity)


def world_gravity_ms2(world_dir: str) -> float:
    """A saved world's surface gravity, m/s^2: its saved config's, else the
    settings' default (the planet a build without one makes)."""
    import os
    from .config import CONFIG
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    raw = saved.get("gravity") if isinstance(saved, dict) else None
    try:
        gravity = float(raw)
    except (TypeError, ValueError):
        return float(CONFIG.gravity)
    return gravity if math.isfinite(gravity) and gravity > 0.0 else float(CONFIG.gravity)


def _profile(kind: str, diameter_km: float, r: np.ndarray,
             simple_complex_km: float = SIMPLE_COMPLEX_KM) -> np.ndarray:
    """An impact crater's or a maar's height above the ground round it, on
    a planet whose craters turn complex past ``simple_complex_km``."""
    if kind == "maar":
        depth = min(MAAR_DEPTH * diameter_km * 1000.0, MAAR_MAX_DEPTH_M)
        rim = min(MAAR_RIM * diameter_km * 1000.0, MAAR_MAX_RIM_M)
        floor, peak = MAAR_FLOOR, False
    elif diameter_km <= simple_complex_km:
        depth = SIMPLE_DEPTH * diameter_km * 1000.0
        rim = SIMPLE_RIM * diameter_km * 1000.0
        floor, peak = None, False
    else:
        ratio = diameter_km / simple_complex_km
        depth = min(SIMPLE_DEPTH * simple_complex_km * 1000.0 * ratio ** COMPLEX_DEPTH_POWER,
                    MAX_IMPACT_DEPTH_M)
        rim = SIMPLE_RIM * simple_complex_km * 1000.0 * ratio ** COMPLEX_RIM_POWER
        floor, peak = COMPLEX_FLOOR, True
    bottom = rim - depth
    if floor is None:
        inside = bottom + depth * r * r
    else:
        inside = bottom + depth * _smoothstep((r - floor) / (1.0 - floor))
    if peak:
        bell = 0.5 * (1.0 + np.cos(np.pi * np.minimum(r / PEAK_RADIUS, 1.0)))
        inside = inside + PEAK_HEIGHT * depth * bell
    far = REACH ** -3.0
    apron = rim * (np.maximum(r, 1.0) ** -3.0 - far) / (1.0 - far)
    return np.where(r <= 1.0, inside, np.maximum(apron, 0.0))


def crater_heights(params: Mapping[str, Any], h: np.ndarray,
                   distance_km: np.ndarray, cell_km: float = 0.0) -> np.ndarray:
    """New heights of the cells a crater reaches: ``h`` their heights before
    it, ``distance_km`` their distance from its centre on the ground, on a
    map of ``cell_km`` cells. An impact crater turns complex at the
    transition of the planet's gravity, ``params["gravity_ms2"]`` (Earth's
    when absent)."""
    h = np.asarray(h, dtype=np.float64)
    rim_km = rim_radius_km(params)
    r = np.asarray(distance_km, dtype=np.float64) / rim_km
    if params["crater_kind"] == "caldera":
        inner = r <= 1.0
        summit = float(h[inner].max()) if inner.any() else float(h.max())
        outer = r >= 1.2
        low = float(h[outer].min()) if outer.any() else summit
        # The summit's height above the sea; a seamount's above the sea
        # floor round it.
        height = summit if summit > 0.0 else summit - low
        depth = params["depth_share"] * max(height, 0.0)
        floor = summit - depth
        wall = _smoothstep((r - CALDERA_FLOOR) / (1.0 - CALDERA_FLOOR))
        bowl = floor + (h - floor) * wall
        new = np.where(inner, np.minimum(h, bowl), h)
        crest = floor + max(CALDERA_FREEBOARD * depth, CALDERA_FREEBOARD_M)
        band = max(RIM_WIDTH, RIM_CELLS * float(cell_km) / rim_km)
        ring = np.exp(-0.5 * (np.maximum(np.abs(r - 1.0) - band, 0.0) / RIM_WIDTH) ** 2)
        raised = new + (crest - new) * ring
        return np.where((r > CALDERA_FLOOR) & (new < crest), np.maximum(new, raised), new)
    around = (r >= 1.0)
    level = float(h[around].mean()) if around.any() else float(h.mean())
    z = _profile(params["crater_kind"], 2.0 * rim_km, r,
                 transition_km(params.get("gravity_ms2")))
    blend = _smoothstep((r - BLEND_INNER) / (BLEND_OUTER - BLEND_INNER))
    return (1.0 - blend) * (level + z) + blend * (h + z)


def is_crater(operation: Any) -> bool:
    return (isinstance(operation, Mapping) and str(operation.get("tool") or "") == "crater"
            and str(operation.get("mode") or "") in ("stroke", "fold"))


def _held_radius_km(operation: Mapping[str, Any]) -> Optional[float]:
    """How far round its centre a lake-keeping edit holds the ground: a
    crater that keeps its lake out to ``KEPT_RADIUS`` rim radii, a stamped
    cenote, maar or crater lake its bowl and rim (world/sculpt_stamp.py
    LAKE_SHAPES) unless it is dug in as a dome or only its rim is laid."""
    if is_crater(operation):
        if not operation.get("keep_lake"):
            return None
        return float(operation["radius_km"]) / REACH * KEPT_RADIUS
    if str(operation.get("tool") or "") != "stamp":
        return None
    from .sculpt_stamp import LAKE_SHAPES
    share = LAKE_SHAPES.get(str(operation.get("stamp_shape") or ""))
    if (share is None or float(operation.get("delta_m") or 0.0) <= 0.0
            or str(operation.get("stamp_blend") or "add") in ("max", "raise")):
        return None
    return float(operation["radius_km"]) * share


def keeps_lake(operation: Any) -> bool:
    """Whether an edit holds a lake's bowl and rim (:func:`kept_ground`)."""
    if not isinstance(operation, Mapping) or not operation.get("enabled", True):
        return False
    try:
        return _held_radius_km(operation) is not None
    except (KeyError, TypeError, ValueError):
        return False


def kept_ground(grid, operations: Sequence[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """The world cells the edits that keep a lake hold: a crater's bowl and
    its rim out to ``KEPT_RADIUS`` rim radii, a stamped lake's bowl and rim;
    None when there are none."""
    from .edit_schema import enabled_operations
    mask = None
    for operation in enabled_operations(operations):
        point = (operation.get("path") or [{}])[0]
        try:
            radius = _held_radius_km(operation)
            if radius is None:
                continue
            lat, lon = float(point["lat"]), float(point["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        a, b = math.radians(lat), math.radians(lon)
        centre = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
        distance = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre), -1.0, 1.0))
        held = distance * float(grid.radius_km) <= radius
        if not held.any():
            # A lake finer than a world cell keeps the cell it lies in.
            row = min(grid.h - 1, max(0, int((90.0 - lat) / 180.0 * grid.h)))
            col = int((lon + 180.0) / 360.0 * grid.w) % grid.w
            held[row, col] = True
        mask = held if mask is None else mask | held
    return mask


def kept_on(operations: Sequence[Mapping[str, Any]], lat: np.ndarray, lon: np.ndarray,
            planet_radius_km: float) -> Optional[np.ndarray]:
    """The cells at ``lat``, ``lon`` (degrees) of a continent or region map's
    tile the edits laid on it that keep a lake hold, as :func:`kept_ground`
    holds the world's cells; None when there are none. The tile's erosion,
    its rivers' corridors and its coast forms leave them as laid
    (world/continent_terrain.py ``tile_ground``), and its water holds the
    lake in them as the world's lake model does
    (world/continent_hydrology.py ``hollow_lakes``)."""
    from .edit_schema import enabled_operations
    mask = None
    for operation in enabled_operations(operations):
        point = (operation.get("path") or [{}])[0]
        try:
            radius = _held_radius_km(operation)
            if radius is None:
                continue
            a, b = math.radians(float(point["lat"])), math.radians(float(point["lon"]))
        except (KeyError, TypeError, ValueError):
            continue
        p, q = np.radians(lat), np.radians(lon)
        cosine = np.sin(p) * math.sin(a) + np.cos(p) * math.cos(a) * np.cos(q - b)
        held = np.arccos(np.clip(cosine, -1.0, 1.0)) * float(planet_radius_km) <= radius
        if held.any():
            mask = held if mask is None else mask | held
    return mask


def hold_kept(grid, operations: Sequence[Mapping[str, Any]], elevation: np.ndarray,
              protection=None):
    """``protection`` (a TerrainProtection, or None) widened to hold the kept
    crater lakes' ground at ``elevation``, the ground as placed; unchanged
    when no crater keeps its lake."""
    mask = kept_ground(grid, operations)
    if mask is None:
        return protection
    from .terrain_protection import TerrainProtection
    held = np.asarray(elevation, dtype=np.float64)
    if protection is not None:
        # A kept area or a built island keeps its own values.
        held = held.copy()
        held[protection.mask] = protection.values
        mask = mask | protection.mask
    return TerrainProtection(mask, np.asarray(held[mask], dtype=np.float64).copy())


def summit_near(z: np.ndarray, distance_km: np.ndarray, reach_km: float) -> Optional[int]:
    """The flat index of the highest of ``z`` within ``reach_km``, where a
    caldera snaps; None when no cell is that near."""
    near = np.asarray(distance_km) <= reach_km
    if not near.any():
        return None
    flat = np.flatnonzero(near.ravel())
    return int(flat[int(np.argmax(np.asarray(z).ravel()[flat]))])
