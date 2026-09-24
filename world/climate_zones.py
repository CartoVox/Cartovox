"""Places where the author says what the climate is.

"When I say there is a large desert in the center of the continent (which is
the main location in the world), it never inserts a desert." The thesis
reading heard "desert" and offered to make the whole planet arid, which is a
different request: one desert, in one place, on the continent the story is
set on.

A zone is that request written down: a climate (desert, dry, wet, cold,
warm), a place on a landmass (its centre, or a side of it) and a size. It is
resolved against the finished land -- the continent a sentence means is the
largest one, and "the centre" is its middle, not a coordinate chosen before
the land existed -- and applied to the solved climate the same way an
imported map's painted classes are: rainfall and temperature are blended
most of the way toward what the climate implies, with a soft edge, so the
winds, the rain shadows and the rivers that follow are still the model's.

A region described after the world is built ("desert" written in a drawn
circle) becomes a zone with the drawn shape instead of a resolved place.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: What each climate asks of the ground, on the same 0..1 scales the map
#: reader uses for painted classes (see `world.map_intent`).
ZONE_CLIMATES: Dict[str, Dict[str, Any]] = {
    "desert": {"moisture": 0.0, "label": "desert"},
    "dry": {"moisture": 0.2, "label": "dry steppe"},
    "wet": {"moisture": 0.95, "label": "wet, green country"},
    "cold": {"temperature": 0.1, "label": "cold country"},
    "warm": {"temperature": 0.85, "label": "warm country"},
}

#: Where on a landmass a zone sits. The four sides are read against the
#: landmass itself, so "the north of the continent" is its northern part
#: wherever on the planet that continent is.
ZONE_PLACES = ("centre", "north", "south", "east", "west")

#: How big a zone is, as a share of the landmass's own radius (the radius of
#: a disc with its area).
ZONE_SIZES = {"small": 0.3, "medium": 0.45, "large": 0.6, "vast": 0.78}

MAX_ZONES = 8

#: How far toward the zone's climate the solved one is pulled at its core.
#: Most of the way, so a desert is a desert, but not all of it, so a river
#: that rises in wet mountains still runs through it.
PRECIP_STEER = 0.9
TEMP_STEER = 0.8
#: A desert has to be allowed to be far drier than the solve; the painted
#: class floor (40% of the solved rain) keeps a forest-green map honest and
#: would stop a desert at steppe.
PRECIP_FLOOR = 0.05


def normalise_zone(raw: Any) -> Optional[Dict[str, Any]]:
    """A zone as `{"climate", "where", "size"}`, or None if unreadable."""
    if not isinstance(raw, Mapping):
        return None
    climate = str(raw.get("climate") or "").strip().lower()
    where = str(raw.get("where") or "centre").strip().lower()
    size = str(raw.get("size") or "medium").strip().lower()
    if climate not in ZONE_CLIMATES or where not in ZONE_PLACES:
        return None
    if size not in ZONE_SIZES:
        size = "medium"
    return {"climate": climate, "where": where, "size": size}


def normalise_zones(raw: Any) -> List[Dict[str, Any]]:
    zones: List[Dict[str, Any]] = []
    seen = set()
    for item in raw if isinstance(raw, (list, tuple)) else []:
        zone = normalise_zone(item)
        if zone is None:
            continue
        key = (zone["climate"], zone["where"])
        if key in seen:
            continue
        seen.add(key)
        zones.append(zone)
        if len(zones) >= MAX_ZONES:
            break
    return zones


def describe_zone(zone: Mapping[str, Any]) -> str:
    """"a large desert across the centre of the largest continent"."""
    label = ZONE_CLIMATES[zone["climate"]]["label"]
    where = ("the centre" if zone["where"] == "centre"
             else f"the {zone['where']}")
    size = "" if zone["size"] == "medium" else f"{zone['size']} "
    return f"a {size}{label} across {where} of the largest continent"


def load_zones(world_dir: str) -> List[Dict[str, Any]]:
    """The zones the saved World Brief asks for."""
    from .manifest import read_json
    brief = read_json(os.path.join(world_dir, "world_brief.json"), {}) or {}
    return normalise_zones(brief.get("climate_zones") if isinstance(brief, Mapping) else None)


# ---------------------------------------------------------------------------
# Resolving a zone on the finished land
# ---------------------------------------------------------------------------

def _anchor(grid, cells: np.ndarray, interior_km: np.ndarray, where: str):
    """The zone's middle: a well-inland cell of the landmass, on its side."""
    rows, cols = cells[:, 0], cells[:, 1]
    xyz = grid.xyz[rows, cols]
    middle = xyz.mean(axis=0)
    middle /= max(float(np.linalg.norm(middle)), 1e-12)
    lat = grid.lat2d_deg[rows, cols]
    # Longitude unwrapped around the landmass's own middle, so a continent
    # astride the seam has an east and a west rather than two halves.
    mid_lon = math.degrees(math.atan2(middle[1], middle[0]))
    lon = ((grid.lon2d_deg[rows, cols] - mid_lon + 180.0) % 360.0) - 180.0
    inland = interior_km[rows, cols]
    keep = inland >= 0.35 * float(inland.max())
    if where != "centre":
        axis = {"north": lat, "south": -lat, "east": lon, "west": -lon}[where]
        cut = np.percentile(axis, 70)
        side = axis >= cut
        if (side & keep).any():
            keep = side & keep
        elif side.any():
            keep = side
    candidates = np.nonzero(keep)[0]
    target = xyz[candidates].mean(axis=0)
    target /= max(float(np.linalg.norm(target)), 1e-12)
    best = candidates[int(np.argmax(xyz[candidates] @ target))]
    return xyz[best]


def zone_fields(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]],
                *, masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0) -> Dict[str, Any]:
    """The moisture and temperature intents the zones ask for.

    NaN where no zone has an opinion, and a confidence that eases from one at
    a zone's core to nothing at its edge. `masks` are drawn shapes (a region
    brief) with their climates in `mask_climates`.
    """
    from .analysis import label_components
    from .sculpt_stroke import PortableNoise
    from .sphere import jump_flood_distance

    land = np.asarray(land, dtype=bool)
    shape = land.shape
    moisture = np.full(shape, np.nan)
    moisture_conf = np.zeros(shape)
    temperature = np.full(shape, np.nan)
    temperature_conf = np.zeros(shape)
    placed: List[Dict[str, Any]] = []

    def lay(climate, confidence):
        spec = ZONE_CLIMATES[climate]
        for key, field, conf in (("moisture", moisture, moisture_conf),
                                 ("temperature", temperature, temperature_conf)):
            if key not in spec:
                continue
            stronger = confidence > conf
            field[stronger] = spec[key]
            conf[stronger] = confidence[stronger]

    noise = PortableNoise(int(seed) & 0x7FFFFFFF)
    if zones and land.any():
        labels, comps = label_components(grid, land)
        if comps:
            biggest = max(comps, key=lambda comp: comp["area_km2"])
            cells = np.asarray(biggest["cells"])
            interior_km, _nearest = jump_flood_distance(grid, ~land)
            own = labels == biggest["id"]
            reach_km = math.sqrt(float(biggest["area_km2"]) / math.pi)
            for zone in zones:
                centre = _anchor(grid, cells, interior_km, zone["where"])
                radius = ZONE_SIZES[zone["size"]] * reach_km
                angle = np.arccos(np.clip(grid.xyz @ centre, -1.0, 1.0))
                distance = angle * float(grid.radius_km)
                # Not a circle: the edge wanders by a quarter of the radius,
                # at a scale a few times smaller than the zone itself.
                frequency = max(1.5, float(grid.radius_km) / max(radius, 1.0) * 1.6)
                wander = noise.fbm(grid.xyz[..., 0], grid.xyz[..., 1],
                                   grid.xyz[..., 2], octaves=3, freq=frequency)
                reach = radius * (1.0 + 0.28 * wander)
                confidence = 1.0 - _smooth((distance - 0.65 * reach)
                                           / np.maximum(0.6 * reach, 1e-6))
                confidence = np.where(own, confidence, 0.0)
                lay(zone["climate"], confidence)
                placed.append({**zone, "radius_km": round(radius, 1),
                               "lat": round(float(math.degrees(math.asin(
                                   float(np.clip(centre[2], -1, 1))))), 2),
                               "lon": round(float(math.degrees(math.atan2(
                                   centre[1], centre[0]))), 2),
                               "land_km2": round(float(grid.cell_area_km2[
                                   (confidence > 0.5) & land].sum()), 0)})
    for mask, climate in zip(masks, mask_climates):
        mask = np.asarray(mask, dtype=bool)
        if not mask.any() or climate not in ZONE_CLIMATES:
            continue
        # A drawn shape eases in over a few cells rather than a step.
        inside_km, _ = jump_flood_distance(grid, ~mask)
        cell_km = math.pi * float(grid.radius_km) / max(grid.h, 1)
        confidence = np.where(mask, np.clip(inside_km / (4.0 * cell_km), 0.0, 1.0), 0.0)
        lay(climate, confidence)
        placed.append({"climate": climate, "where": "drawn",
                       "land_km2": round(float(grid.cell_area_km2[mask & land].sum()), 0)})
    return {"moisture": moisture, "moisture_confidence": moisture_conf,
            "temperature": temperature, "temperature_confidence": temperature_conf,
            "placed": placed}


def _smooth(x):
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def apply_zones(climate, grid, land, zones: Sequence[Mapping[str, Any]], *,
                masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0) -> Optional[Dict[str, Any]]:
    """Steer the solved climate toward the zones; None if there are none."""
    if not zones and not len(masks):
        return None
    from .map_intent import apply_climate_intent
    fields = zone_fields(grid, land, zones, masks=masks,
                         mask_climates=mask_climates, seed=seed)
    report = apply_climate_intent(
        climate, fields, land, precip_steer=PRECIP_STEER,
        temp_steer=TEMP_STEER, precip_floor=PRECIP_FLOOR)
    report["zones"] = fields["placed"]
    return report
