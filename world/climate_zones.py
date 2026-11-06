"""Places where the author says what the climate is.

"When I say there is a large desert in the center of the continent (which is
the main location in the world), it never inserts a desert." The thesis
reading heard "desert" and offered to make the whole planet arid, which is a
different request: one desert, in one place, on the continent the story is
set on.

A zone is that request written down: a climate (desert, dry, wet, cold,
warm), a place on a landmass (its centre, or a side of it) and a size. It is
resolved against the land -- the continent a sentence means is the largest
one, and "the centre" is its middle, not a coordinate chosen before the land
existed; the land it is resolved on is the structure the candidate card was
drawn from (:func:`reference_anchors`), so the card and the world built from
it place the zone alike -- and applied to the solved climate the same way an
imported map's painted classes are: rainfall and temperature are blended
most of the way toward what the climate implies, with a soft edge, so the
winds, the rain shadows and the rivers that follow are still the model's.
A desert's rainfall is aimed under Köppen's dryness line where it lies, the
line the biome map draws deserts by, so it is a desert on a cool continent
as well as a hot one. A cold country's winter is aimed under Köppen's line
for snowy winters the same way (:func:`cooling_targets`), so it is cold on
the equator as well as in the north.

A region described after the world is built ("desert" written in a drawn
circle) becomes a zone with the drawn shape instead of a resolved place.
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Köppen's line for snowy winters: a coldest month under -3 °C, the test a
#: cold zone's check reads (:func:`climate_holds`).
COLD_LINE_C = -3.0
#: How far under that line a cold zone's coldest month aims, so a build a
#: degree or two warmer than its card still holds it.
COLD_MARGIN_C = 2.0
#: The most a cold zone may cool a cell, on every season alike. The ten
#: degrees a painted class may move (`map_intent.TEMP_LIMIT_C`) took a zone
#: within about 18° of the equator from a 19 °C winter to 9 °C and no
#: further (61 of 74 cards within 18° failed their check, 2026-10-15). The
#: warmest winter in any zone's measured core was 31 °C on the 240 cards
#: measured, so 35 degrees takes every one of them under the line; 30 left
#: equatorial lowlands at 0 °C and one small zone 13% frozen
#: (docs/scientific-evidence/cold-zone-aim-2026-10-15).
COLD_LIMIT_C = 35.0

#: What each climate asks of the ground, on the same 0..1 scales the map
#: reader uses for painted classes (see `world.map_intent`). A cold zone's
#: coldest month also aims under Köppen's line (``coldest_c``,
#: :func:`cooling_targets`), as a desert's rainfall aims under his dryness
#: line (``aridity``, :func:`dryness_targets`).
ZONE_CLIMATES: Dict[str, Dict[str, Any]] = {
    "desert": {"moisture": 0.0, "aridity": 0.25, "label": "desert"},
    "dry": {"moisture": 0.2, "aridity": 0.75, "label": "dry steppe"},
    "wet": {"moisture": 0.95, "label": "wet, green country"},
    "cold": {"temperature": 0.1, "coldest_c": COLD_LINE_C - COLD_MARGIN_C,
             "label": "cold country"},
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
#: would stop a desert at steppe. A zone has none: every zone that dries its
#: ground aims under Köppen's line in ratio (:data:`DESERT_LINE`), which can
#: never take it below its aim. The 5% floor it had stopped cold uplands, where
#: the line is 60 mm and 600 mm falls, at aridity 0.5: 7-13% of two cards'
#: cores sat on the desert's edge, on one side on the card and the other in
#: the build (placed-zone-steering-2026-10-16).
PRECIP_FLOOR = 0.0
#: Köppen's aridity (rain over his dryness line, `biomes.classify`) below
#: which ground is desert. A desert or dry zone aims at a share of that line
#: (``aridity`` in `ZONE_CLIMATES`) where the rainfall its moisture implies
#: would not reach it: 150 mm is a desert only where the line is above
#: 300 mm, about 8 °C and warmer, so on a cool continent a placed desert
#: came out steppe or green (7 of 32 cards under 15% desert, 2026-10-12).
#: Each cell aims at the drier of the two: a quarter of the line for a
#: desert, well under 0.5, and three quarters for dry country, the middle
#: of the steppe band. A desert never adds rain: ground already drier than
#: its aim keeps the rain it had. The aim is approached in ratio, not in
#: millimetres (`map_intent.apply_climate_intent`): pulled linearly, the
#: tenth of the solve left at the core and the more left on the soft edge
#: kept cold, wet ground steppe, and a desert on a wet southern continent
#: was a quarter desert where the ratio makes it four fifths.
DESERT_LINE = 0.5
#: A desert is not one even sheet of sand. Aimed at a quarter of the line
#: everywhere, a placed desert's core read 100% desert (79.5% before the
#: aim was met in full, 2026-10-16), with no upland steppe and no wetter
#: patch. Below the treeline (above it the biome map draws the alpine zone
#: whatever falls) the aim is raised where the ground stands above the
#: height :data:`DESERT_REFERENCE` of the core's area lies under, doubling
#: for every :data:`DESERT_RELIEF_M` (toward the Hoggar the rain about
#: doubles every 700 m: some 17 mm a year at In Salah, 290 m, and 47 at
#: Tamanrasset, 1,380 m), and where the solve itself was wetter than that
#: share of the core, by the ratio to the power :data:`DESERT_RAIN_KEEP`
#: (the side a sea's air reaches first). Together they lift it at most
#: :data:`DESERT_LIFT_MAX`-fold, to the line itself. A desert still never
#: gains rain. The references are area-weighted over the core, so a card and
#: its build lift alike: twelve cards' cores went from 100% desert to 87-97%
#: (median 91%), three Quick builds to 92-95%, each within 1.4 points of its
#: card (docs/scientific-evidence/varied-desert-cores-2026-10-22).
DESERT_RELIEF_M = 600.0
DESERT_RAIN_KEEP = 0.25
DESERT_LIFT_MAX = 4.0
DESERT_REFERENCE = 0.65
#: How far inside a drawn shape ("desert" written in a drawn circle) its
#: climate comes in full. It was four cells: 640 km on a card, 430 on a
#: Sketch build and 106 on a Full one, so a card drew a drawn desert's
#: rim wetter than any build. This is about the Full grid's four cells.
DRAWN_EDGE_KM = 100.0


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
    from .manifest import load_world_brief
    return normalise_zones((load_world_brief(world_dir) or {}).get("climate_zones"))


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


# ---------------------------------------------------------------------------
# One place for a zone, on the card and in the world built from it
# ---------------------------------------------------------------------------
#
# A card resolved its zone on the 240 x 120 structure and the build on its
# own finished land, and the two often disagreed: a well-inland anchor 20°
# apart, or, with two near-equal landmasses, a different landmass (seed 20:
# 9.5 against 16.2 million km²). Every consumer now resolves the zone on one
# reference: the tectonic structure at the card's size, before the seam is
# moved (so the anchor is in the plates' own longitudes), turned into each
# consumer's frame by that consumer's own seam shift. The land a zone is
# laid on is still each consumer's own; only where it sits and how big it is
# come from the reference.

#: The grid placed climates are resolved on: the size cards are drawn at.
REFERENCE_GRID = (240, 120)


def _xyz(lat: float, lon: float) -> np.ndarray:
    lat_r, lon_r = math.radians(lat), math.radians(lon)
    return np.array([math.cos(lat_r) * math.cos(lon_r),
                     math.cos(lat_r) * math.sin(lon_r), math.sin(lat_r)])


def resolve_anchors(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]]
                    ) -> Optional[List[Dict[str, Any]]]:
    """Where each zone sits on ``land``: ``{"centre", "radius_km"}``, or None
    when there is no land to place it on."""
    from .analysis import label_components
    from .sphere import jump_flood_distance
    land = np.asarray(land, dtype=bool)
    if not zones or not land.any():
        return None
    _labels, comps = label_components(grid, land)
    if not comps:
        return None
    biggest = max(comps, key=lambda comp: comp["area_km2"])
    cells = np.asarray(biggest["cells"])
    interior_km, _nearest = jump_flood_distance(grid, ~land)
    reach_km = math.sqrt(float(biggest["area_km2"]) / math.pi)
    return [{"centre": [float(v) for v in _anchor(grid, cells, interior_km, zone["where"])],
             "radius_km": float(ZONE_SIZES[zone["size"]] * reach_km)} for zone in zones]


def rotate_anchors(anchors: Optional[Sequence[Mapping[str, Any]]], degrees: float
                   ) -> Optional[List[Dict[str, Any]]]:
    """``anchors`` turned east by ``degrees``, as a seam shift turns the map."""
    if anchors is None:
        return None
    turn = math.radians(float(degrees))
    cos, sin = math.cos(turn), math.sin(turn)
    return [{**anchor, "centre": [cos * anchor["centre"][0] - sin * anchor["centre"][1],
                                  sin * anchor["centre"][0] + cos * anchor["centre"][1],
                                  anchor["centre"][2]]} for anchor in anchors]


_REFERENCE_CACHE: "OrderedDict[str, Optional[List[Dict[str, Any]]]]" = OrderedDict()
_REFERENCE_LOCK = threading.Lock()


def reference_anchors(cfg, zones: Sequence[Mapping[str, Any]], *, seed: int,
                      tectonic_intent: Optional[Mapping[str, Any]] = None
                      ) -> Optional[List[Dict[str, Any]]]:
    """Each zone resolved on the reference structure, in the plates' own frame.

    The reference is the tectonic stage at :data:`REFERENCE_GRID` for this
    seed and config, with the seam left where the plates put it
    (``center_continents`` off); turn the anchors into a frame with
    :func:`rotate_anchors` by that frame's seam shift. ``tectonic_intent``
    is the drawing as the build reads it; without it the config's own
    ``tectonic_intent_path`` is read, as the build's tectonics read it.
    """
    import dataclasses
    import json
    from .preview import structure_for_config
    if not zones:
        return None
    width, height = REFERENCE_GRID
    small = dataclasses.replace(cfg, width=width, height=height, seed=int(seed),
                                center_continents=False)
    key = json.dumps([dataclasses.asdict(small), list(zones), tectonic_intent],
                     sort_keys=True, default=str)
    with _REFERENCE_LOCK:
        if key in _REFERENCE_CACHE:
            _REFERENCE_CACHE.move_to_end(key)
            cached = _REFERENCE_CACHE[key]
            return None if cached is None else [dict(item) for item in cached]
    grid, _tec, _elev, land = structure_for_config(small, int(seed), tectonic_intent)
    anchors = resolve_anchors(grid, land, zones)
    with _REFERENCE_LOCK:
        _REFERENCE_CACHE[key] = anchors
        while len(_REFERENCE_CACHE) > 64:
            _REFERENCE_CACHE.popitem(last=False)
    return None if anchors is None else [dict(item) for item in anchors]


def _placed_on(grid, land: np.ndarray, labels: np.ndarray, anchor: Mapping[str, Any]):
    """A resolved zone laid on this land: its centre, radius, and the
    landmass it covers most of (the nearest one when it covers none)."""
    centre = np.asarray(anchor["centre"], dtype=np.float64)
    centre /= max(float(np.linalg.norm(centre)), 1e-12)
    radius = float(anchor["radius_km"])
    facing = grid.xyz @ centre
    distance = np.arccos(np.clip(facing, -1.0, 1.0)) * float(grid.radius_km)
    within = land & (distance <= radius) & (labels >= 0)
    if within.any():
        weight = np.bincount(labels[within], weights=grid.cell_area_km2[within])
        own_id = int(np.argmax(weight))
    else:
        own_id = int(labels[np.unravel_index(int(np.argmax(np.where(land, facing, -2.0))),
                                             land.shape)])
    return centre, radius, labels == own_id


def zone_fields(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]],
                *, masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0,
                anchors: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The moisture and temperature intents the zones ask for.

    NaN where no zone has an opinion, and a confidence that eases from one at
    a zone's core to nothing at its edge. `masks` are drawn shapes (a region
    brief) with their climates in `mask_climates`. ``confidence`` holds each
    of ``zones``' own confidence, in order, for the checks that measure them
    (:func:`zone_shares`).

    ``anchors`` are where the zones were resolved already, one per zone
    (:func:`reference_anchors`): each is laid at its centre and radius on
    the landmass it covers most of here. Without them each zone is resolved
    on ``land`` itself.
    """
    from .analysis import label_components
    from .sculpt_stroke import PortableNoise
    from .sphere import jump_flood_distance

    land = np.asarray(land, dtype=bool)
    shape = land.shape
    moisture = np.full(shape, np.nan)
    moisture_conf = np.zeros(shape)
    aim = np.full(shape, np.nan)
    coldest_aim = np.full(shape, np.nan)
    temperature = np.full(shape, np.nan)
    temperature_conf = np.zeros(shape)
    placed: List[Dict[str, Any]] = []
    each: List[np.ndarray] = []

    def lay(climate, confidence):
        spec = ZONE_CLIMATES[climate]
        for key, field, conf in (("moisture", moisture, moisture_conf),
                                 ("temperature", temperature, temperature_conf)):
            if key not in spec:
                continue
            stronger = confidence > conf
            field[stronger] = spec[key]
            if key == "moisture":
                aim[stronger] = spec.get("aridity", np.nan)
            else:
                coldest_aim[stronger] = spec.get("coldest_c", np.nan)
            conf[stronger] = confidence[stronger]

    noise = PortableNoise(int(seed) & 0x7FFFFFFF)
    if zones and land.any():
        labels, comps = label_components(grid, land)
        if comps and anchors is None:
            biggest = max(comps, key=lambda comp: comp["area_km2"])
            cells = np.asarray(biggest["cells"])
            interior_km, _nearest = jump_flood_distance(grid, ~land)
            own = labels == biggest["id"]
            reach_km = math.sqrt(float(biggest["area_km2"]) / math.pi)
            placements = [(_anchor(grid, cells, interior_km, zone["where"]),
                           ZONE_SIZES[zone["size"]] * reach_km, own)
                          for zone in zones]
        elif comps:
            placements = [_placed_on(grid, land, labels, anchor) for anchor in anchors]
        else:
            placements = []
        for zone, (centre, radius, own) in zip(zones, placements):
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
            each.append(confidence)
            # A desert's or dry country's rain is aimed in full over the land
            # its check measures, easing out over the soft edge beyond, as a
            # cold zone's winter is (:func:`cooling_targets`). Steered at the
            # confidence itself, the measured core's outer half kept half the
            # solve's rain, so what it held was the solve's: the card's small
            # solve and the build's disagreed there by up to 17 points, and
            # by 2 at the middle (placed-zone-steering-2026-10-16).
            lay(zone["climate"], _smooth(confidence / CORE_CONFIDENCE)
                if "aridity" in ZONE_CLIMATES[zone["climate"]] else confidence)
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
        # A drawn shape eases in from its edge rather than a step, over a
        # distance on the ground (:data:`DRAWN_EDGE_KM`). The distance is to
        # the nearest cell outside; the edge is half a cell short of it.
        inside_km, _ = jump_flood_distance(grid, ~mask)
        cell_km = math.pi * float(grid.radius_km) / max(grid.h, 1)
        confidence = np.where(mask, np.clip((inside_km - 0.5 * cell_km) / DRAWN_EDGE_KM,
                                            0.0, 1.0), 0.0)
        lay(climate, confidence)
        placed.append({"climate": climate, "where": "drawn",
                       "land_km2": round(float(grid.cell_area_km2[mask & land].sum()), 0)})
    return {"moisture": moisture, "moisture_confidence": moisture_conf,
            "aridity_aim": aim, "coldest_aim_c": coldest_aim,
            "temperature": temperature, "temperature_confidence": temperature_conf,
            "placed": placed,
            "confidence": each or [np.zeros(shape) for _zone in zones]}


def _smooth(x):
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def cooling_targets(climate, fields: Mapping[str, Any], land) -> Optional[np.ndarray]:
    """How far each cold cell is cooled to bring its winter under the line.

    Degrees, zero or less, NaN where no cold zone leads, or None if none
    does. A cell aims at ``coldest_c``, :data:`COLD_MARGIN_C` under
    Köppen's line, by only as much as its coldest month needs (ground
    already that cold needs nothing) and never by more than
    :data:`COLD_LIMIT_C`. Over the land a zone's check measures, where its
    confidence is over :data:`CORE_CONFIDENCE`, the aim is met in full; it
    eases out over the soft edge beyond, so the shift has no step.
    `map_intent.temperature_shift` cools a cell by this or by the zone's
    ordinary pull, whichever is colder, and never warms it.
    """
    land = np.asarray(land, dtype=bool)
    aim = np.asarray(fields["coldest_aim_c"], dtype=np.float64)
    has = ~np.isnan(aim) & land
    if not has.any():
        return None
    coldest = getattr(climate, "temp_coldest", None)
    coldest = np.asarray(climate.temp_annual if coldest is None else coldest,
                         dtype=np.float64)
    edge = _smooth(np.asarray(fields["temperature_confidence"], dtype=np.float64)
                   / CORE_CONFIDENCE)
    need = np.minimum(np.where(has, aim, 0.0) - coldest, 0.0) * edge
    return np.where(has, np.maximum(need, -COLD_LIMIT_C), np.nan)


def dryness_targets(cfg, climate, fields: Mapping[str, Any], land, *,
                    elevation=None, area=None, treeline=None) -> Optional[np.ndarray]:
    """The rainfall each desert or dry cell aims at; NaN elsewhere, or None.

    Köppen's line is read as the biome map reads it (`biomes.classify`), at
    the temperature the zones themselves leave (a cold zone over a desert
    lowers the line too). A desert's aim is lifted on its uplands and its
    wetter ground (:func:`desert_lift`); ``elevation`` is the ground the
    climate was solved on (None: no upland lift), ``area`` each cell's and
    ``treeline`` the height the biome map draws the alpine zone above.
    """
    from .biomes import koppen_offset
    from .map_intent import moisture_target_mm, temperature_shift
    land = np.asarray(land, dtype=bool)
    aim = np.asarray(fields["aridity_aim"], dtype=np.float64)
    has = ~np.isnan(aim) & land
    if not has.any():
        return None
    shift, _steered = temperature_shift(climate.temp_annual, fields, land,
                                        temp_steer=TEMP_STEER)
    temp = np.asarray(climate.temp_annual, dtype=np.float64) + shift
    line = np.maximum(20.0 * temp + koppen_offset(cfg, climate), 60.0)
    target = np.minimum(moisture_target_mm(np.where(has, fields["moisture"], 0.5)),
                        np.where(has, aim, 0.0) * line)
    annual = np.asarray(climate.precip_annual, dtype=np.float64)
    desert = has & (aim < DESERT_LINE)
    target = target * desert_lift(desert, fields["moisture_confidence"], annual / line,
                                  elevation=elevation, area=area, treeline=treeline)
    target = np.where(aim < DESERT_LINE, np.minimum(target, annual), target)
    return np.where(has, target, np.nan)


def _weighted_quantile(values, weights, share):
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(cumulative, share * cumulative[-1])])


def desert_lift(desert, confidence, solved_aridity, *, elevation=None, area=None,
                treeline=None):
    """How many times a desert cell's aim is raised (:data:`DESERT_RELIEF_M`,
    :data:`DESERT_RAIN_KEEP`); 1 outside the deserts and on ground no higher
    or wetter than the core's reference (:data:`DESERT_REFERENCE`). The core
    is where the desert is aimed in full. Ground above ``treeline`` is the
    alpine zone whatever its rain, so it is neither lifted nor counted."""
    desert = np.asarray(desert, dtype=bool)
    lift = np.ones(desert.shape)
    if elevation is not None and treeline is not None:
        alpine = ((np.asarray(elevation, dtype=np.float64) > treeline)
                  & (np.asarray(treeline, dtype=np.float64) > 300.0))
        desert = desert & ~alpine
    core = desert & (np.asarray(confidence, dtype=np.float64) >= 1.0 - 1e-9)
    if not core.any():
        return lift
    weights = (np.ones(desert.shape) if area is None
               else np.broadcast_to(np.asarray(area, dtype=np.float64), desert.shape))[core]
    solved = np.maximum(np.asarray(solved_aridity, dtype=np.float64), 1e-9)
    reference = max(_weighted_quantile(solved[core], weights, DESERT_REFERENCE), 1e-9)
    wetter = np.power(np.maximum(solved / reference, 1.0), DESERT_RAIN_KEEP)
    higher = np.ones(desert.shape)
    if elevation is not None:
        ground = np.asarray(elevation, dtype=np.float64)
        rise = np.maximum(ground - _weighted_quantile(ground[core], weights, DESERT_REFERENCE), 0.0)
        higher = np.power(2.0, rise / DESERT_RELIEF_M)
    return np.where(desert, np.minimum(wetter * higher, DESERT_LIFT_MAX), 1.0)


def apply_zones(climate, grid, land, zones: Sequence[Mapping[str, Any]], *,
                cfg, masks: Sequence[np.ndarray] = (),
                mask_climates: Sequence[str] = (),
                seed: int = 0,
                anchors: Optional[Sequence[Mapping[str, Any]]] = None,
                elevation=None) -> Optional[Dict[str, Any]]:
    """Steer the solved climate toward the zones; None if there are none.

    ``cfg`` is the world's configuration: Köppen's seasonal allowance, which
    a desert's rainfall is aimed under (:func:`dryness_targets`). ``anchors``
    are the zones resolved on the reference structure and turned into this
    map's frame (:func:`reference_anchors`), so the card and the build lay
    each zone in one place. ``elevation`` is the ground the climate was
    solved on, whose uplands lift a desert's aim.
    """
    if not zones and not len(masks):
        return None
    from .map_intent import apply_climate_intent
    fields = zone_fields(grid, land, zones, masks=masks,
                         mask_climates=mask_climates, seed=seed, anchors=anchors)
    fields["temperature_cooling_c"] = cooling_targets(climate, fields, land)
    # The biome map's alpine zone (`biomes.classify`).
    from .disc_shape import treeline_lat_deg
    treeline = (float(cfg.treeline_base_m)
                - float(cfg.treeline_fall_m_per_deg) * treeline_lat_deg(grid.lat2d_deg, cfg))
    fields["precip_target_mm"] = dryness_targets(cfg, climate, fields, land,
                                                 elevation=elevation,
                                                 area=grid.cell_area_km2,
                                                 treeline=treeline)
    report = apply_climate_intent(
        climate, fields, land, precip_steer=PRECIP_STEER,
        temp_steer=TEMP_STEER, precip_floor=PRECIP_FLOOR)
    if fields["temperature_cooling_c"] is not None:
        report["bounds"]["cold_zone_cooling_c"] = COLD_LIMIT_C
    report["zones"] = fields["placed"]
    return report


# ---------------------------------------------------------------------------
# What a zone holds: the check a card and the world built from it share
# ---------------------------------------------------------------------------
#
# A placed desert used to be seen only in the built world: no card showed it
# and no check measured it. A card now applies the zones to a climate of its
# own (`world.card_climate`) and the built world is re-checked against the
# card by the check's id (`world.candidate_promise`), so both answer the same
# question: how much of the zone is the climate it was given.

#: How each climate is told on the ground, cell by cell (:func:`climate_holds`),
#: the share of a placed zone that has to be it (``floor``, percent), and the
#: most of a place the author avoids that may be it (``ceiling``, percent).
#: Desert and dry use the dryness test the biome map is drawn with (Köppen's
#: aridity below 0.5 is desert, below 1 steppe); cold is a coldest season
#: below -3 °C, Köppen's line for snowy winters.
#:
#: The floors are measured (2026-10-12, large zones on the Balanced shape,
#: 240 x 120 cards, seeds 1-23 and nine others), since a desert and dry
#: country aim under Köppen's line where they lie (`DESERT_LINE`): a placed
#: desert was 82-98% of its zone on all 32 cards (median 93%), dry country
#: 79-100% steppe or desert. Seventeen desert and eight dry seeds built at
#: Quick held 71-95% and 74-95%, the zone laid where the card laid it
#: (:func:`reference_anchors`); card and build were 5.3 points apart at the
#: median for a desert (the build 5.2 points wetter on average) and at most
#: 16.4, so at 60% every card passes with room for its build. Before the
#: aim, 7 of 32 cards were under 15% and the same builds held 1-81% (median
#: 43%): a desert on a cool continent was steered to 150 mm, which there is
#: steppe. Wet held all 14 cards at 60%. Cold was held to 30% while the
#: ten-degree pull could not freeze a zone within about 18° of the equator
#: (61 of 74 such cards under 30%); aimed under the line
#: (:func:`cooling_targets`) every one of 240 cards across ten zone
#: placements and four land shapes, and all 16 Sketch builds from the
#: equator to 64°, was 100% frozen in winter (2026-10-15), so it shares the
#: 60% the other placed climates ask for. Since a desert's and dry country's
#: rain is aimed in full over the core too (2026-10-16), 12 desert Quick
#: builds and their cards were all 100% desert and 8 dry ones 92-100%
#: steppe or desert, each card within 1.1 points of its build; the floors
#: stay to catch a zone laid on other land. Since a desert's uplands and
#: wetter side are lifted (:data:`DESERT_RELIEF_M`, 2026-10-22) its core is
#: 87-97% desert on twelve cards and within 1.4 points on three builds. Warm is not proposed by any
#: phrase yet.
ZONE_TESTS: Dict[str, Dict[str, Any]] = {
    "desert": {"is": "desert", "floor": 60, "ceiling": 25},
    "dry": {"is": "steppe or desert", "floor": 60, "ceiling": 40},
    "wet": {"is": "neither steppe nor desert", "floor": 60, "ceiling": 40},
    "cold": {"is": "frozen in winter", "floor": 60, "ceiling": 30},
    "warm": {"is": "warm all year", "floor": 50, "ceiling": 30},
}
#: The part of a zone its check measures: where its confidence is over half,
#: the area `zone_fields` already reports as the zone's land.
CORE_CONFIDENCE = 0.5


def climate_holds(climate: str, *, aridity, temp_annual, temp_coldest) -> np.ndarray:
    """Where the ground is ``climate``, by the test :data:`ZONE_TESTS` names."""
    if climate == "desert":
        return np.asarray(aridity) < 0.5
    if climate == "dry":
        return np.asarray(aridity) < 1.0
    if climate == "wet":
        return np.asarray(aridity) >= 1.0
    if climate == "cold":
        return np.asarray(temp_coldest) < COLD_LINE_C
    return np.asarray(temp_annual) >= 18.0


def zone_metric(zone: Mapping[str, Any]) -> str:
    """The metric a zone's share is read under: ``zone_desert_centre_large_share``."""
    return f"zone_{zone['climate']}_{zone['where']}_{zone['size']}_share"


def zone_shares(grid, land: np.ndarray, zones: Sequence[Mapping[str, Any]], *,
                seed: int, aridity, temp_annual, temp_coldest,
                anchors: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, float]:
    """Each zone's share of its own land that is its climate, 0 to 1.

    The zone is laid on ``land`` exactly as the build lays it (at its
    ``anchors``, or resolved on ``land`` itself without them, with the same
    seeded edge), whether or not it was applied: a place a rule avoids is
    measured the same way.
    """
    if not zones:
        return {}
    land = np.asarray(land, dtype=bool)
    fields = zone_fields(grid, land, zones, seed=int(seed), anchors=anchors)
    area = grid.cell_area_km2
    shares: Dict[str, float] = {}
    for zone, confidence in zip(zones, fields["confidence"]):
        core = (confidence > CORE_CONFIDENCE) & land
        total = float(area[core].sum())
        holds = climate_holds(zone["climate"], aridity=aridity,
                              temp_annual=temp_annual, temp_coldest=temp_coldest)
        shares[zone_metric(zone)] = (round(float(area[core & holds].sum()) / total, 4)
                                     if total > 0 else 0.0)
    return shares


_RULE_LISTS = (("must_have", "must", "Must have"), ("prefer", "prefer", "Prefer"),
               ("avoid", "avoid", "Avoid"))


def _negated(lowered: str, start: int) -> bool:
    from .brief import _NEGATION
    from .metrics import _NOT
    window = lowered[max(0, start - 40):start]
    return bool(_NEGATION.search(window) or _NOT.search(window))


def rule_zones(brief: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every Must have, Prefer and Avoid rule that names a climate in a place.

    Read with the description's own phrases (``brief.zone_matches``), so
    "Must have: a large desert in the centre" is the same zone the
    description proposes. A rule is one check, so it is read for the first
    placed climate it names. ``places`` is whether the rule asks for the
    climate (Must have or Prefer) rather than against it (Avoid, or "no
    desert in the centre"), and ``said`` is the rule as the page shows it.
    """
    from .brief import zone_matches
    from .story_contract import rule_text
    rows: List[Dict[str, Any]] = []
    for key, mode, word in _RULE_LISTS:
        for index, rule in enumerate(brief.get(key) or []):
            text = rule_text(rule)
            lowered = text.lower()
            found = zone_matches(lowered)
            if not found:
                continue
            first = found[0]
            places = (mode == "avoid") == _negated(lowered, first["start"])
            rows.append({"key": key, "index": index, "mode": mode, "text": text,
                         "said": f"{word}: {text}", "zone": first["zone"],
                         "places": places, "evidence": first["evidence"],
                         "span": (first["start"], first["end"])})
    return rows


def _same_place(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return left["climate"] == right["climate"] and left["where"] == right["where"]


def zone_plan(brief: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Which zones a card applies, and which it measures.

    ``applied`` are the brief's placed climates, as the build applies them;
    ``measured`` are those and every place a rule says to avoid a climate
    in, which is measured on the climate as it comes and never placed.
    """
    applied = normalise_zones(brief.get("climate_zones"))
    measured = list(applied)
    keys = {zone_metric(zone) for zone in applied}
    for row in rule_zones(brief):
        if row["places"] or zone_metric(row["zone"]) in keys:
            continue
        keys.add(zone_metric(row["zone"]))
        measured.append(row["zone"])
    return {"applied": applied, "measured": measured}


def _where_word(zone: Mapping[str, Any]) -> str:
    return "centre" if zone["where"] == "centre" else zone["where"]


def _placed_check(zone: Mapping[str, Any], mode: str, metrics: Any) -> Dict[str, Any]:
    from .metrics import _measure, _new_check
    test = ZONE_TESTS[zone["climate"]]
    label = (f"Placed {ZONE_CLIMATES[zone['climate']]['label']}, {_where_word(zone)}: "
             f"share of the zone that is {test['is']}")
    check = _new_check("range", mode, mode == "must", label,
                       f"placed {zone['climate']} {zone['where']} {zone['size']}",
                       metric=zone_metric(zone), low=test["floor"], unit="%",
                       method=("Resolved on the largest landmass as the build "
                               f"places it: {describe_zone(zone)}."))
    return _measure(check, metrics, 100)


def _avoided_check(row: Mapping[str, Any], metrics: Any) -> Dict[str, Any]:
    from .metrics import _measure, _new_check
    zone = row["zone"]
    test = ZONE_TESTS[zone["climate"]]
    label = (f"Avoided {ZONE_CLIMATES[zone['climate']]['label']}, {_where_word(zone)}: "
             f"share of that land that is {test['is']}")
    check = _new_check("range", "avoid", True, label, f"avoided {row['text']}",
                       metric=zone_metric(zone), high=test["ceiling"], unit="%",
                       method=("Measured on the climate as it comes, nothing "
                               f"placed: {describe_zone(zone)}."))
    return _measure(check, metrics, 100)


#: Why a rule that places a climate is left to the author until it is placed.
UNPLACED = ("A climate in a place is placed rather than searched for: Apply "
            "“{label}” in What CartoVox read, and each card and the world built "
            "from it are measured for it.")


def zone_checks(brief: Mapping[str, Any], metrics: Any = None
                ) -> Tuple[Dict[Tuple[str, int], Optional[Dict[str, Any]]],
                           List[Dict[str, Any]]]:
    """The checks placed climates make, and the rules that name one.

    Returns ``(by_rule, placed)``. ``by_rule`` maps a rule, as ``(list,
    position)``, to the check that stands for it, or None when another
    rule's check already does. ``placed`` are the checks of placed climates
    no rule asked for.

    A placed climate is measured: a Must have that asks for it makes the
    check a must, otherwise it is a preference. A rule that asks for a
    climate not yet placed is left to the author with the way to place it
    (:data:`UNPLACED`); a rule against one ("Avoid: a desert in the centre")
    places nothing and is measured on the climate as it comes.
    """
    from .metrics import _new_check
    rows = rule_zones(brief)
    by_rule: Dict[Tuple[str, int], Optional[Dict[str, Any]]] = {}
    placed: List[Dict[str, Any]] = []
    for zone in normalise_zones(brief.get("climate_zones")):
        claims = [row for row in rows if row["places"] and _same_place(row["zone"], zone)]
        # "Avoid: no desert in the centre" asks for one as firmly as a must.
        firm = [row for row in claims if row["mode"] != "prefer"]
        check = _placed_check(zone, "must" if firm else "prefer", metrics)
        if not claims:
            placed.append(check)
            continue
        first = (firm or claims)[0]
        for row in claims:
            by_rule[(row["key"], row["index"])] = check if row is first else None
    for row in rows:
        where = (row["key"], row["index"])
        if where in by_rule:
            continue
        if row["places"]:
            label = ("Avoid: " if row["mode"] == "avoid" else "") + row["text"]
            by_rule[where] = _new_check(
                "unread", row["mode"], row["mode"] != "prefer", label, row["text"],
                unmeasured=UNPLACED.format(label=describe_zone(row["zone"])))
        else:
            by_rule[where] = _avoided_check(row, metrics)
    return by_rule, placed


def zone_conflicts(brief: Mapping[str, Any]) -> List[str]:
    """A climate both placed and avoided in the same place."""
    placed = normalise_zones(brief.get("climate_zones"))
    return [f"“{row['said']}” avoids {describe_zone(row['zone'])}, which the "
            "brief places. Remove the placed climate or the rule."
            for row in rule_zones(brief)
            if not row["places"] and any(_same_place(row["zone"], zone) for zone in placed)]


def rule_notes(brief: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """``(list, note)`` for each rule asking for a climate not yet placed."""
    placed = normalise_zones(brief.get("climate_zones"))
    return [(row["key"], f"{row['said'].split(': ', 1)[0]}: “{row['text']}” is "
             "left to you until it is placed. "
             + UNPLACED.format(label=describe_zone(row["zone"])))
            for row in rule_zones(brief)
            if row["places"] and not any(_same_place(row["zone"], zone) for zone in placed)]


# ---------------------------------------------------------------------------
# The saved world, measured the way its card was
# ---------------------------------------------------------------------------

_SAVED_CACHE: "OrderedDict[tuple, Dict[str, float]]" = OrderedDict()
_SAVED_CACHE_MAX = 16
_SAVED_LOCK = threading.Lock()


def saved_zone_metrics(world_dir: str, brief: Mapping[str, Any]) -> Dict[str, float]:
    """Each measured zone's share on the saved world's own climate.

    The zone is resolved on the saved land at the saved seed, as the build
    resolved it, and read on the saved dryness and temperatures. Empty when
    the brief measures no zone or the archive cannot be read.
    """
    import json
    import os

    from .config import CONFIG
    from .manifest import read_json
    from .sphere import Grid

    measured = zone_plan(brief)["measured"]
    if not measured:
        return {}
    archive = os.path.join(world_dir, "world_data.npz")
    try:
        stat = os.stat(archive)
    except OSError:
        return {}
    key = (os.path.realpath(archive), stat.st_mtime_ns, stat.st_size,
           json.dumps(measured, sort_keys=True))
    with _SAVED_LOCK:
        cached = _SAVED_CACHE.get(key)
        if cached is not None:
            _SAVED_CACHE.move_to_end(key)
            return dict(cached)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius_km = float(saved.get("radius_km") or CONFIG.radius_km)
        seed = int(saved.get("seed") or 0)
        with np.load(archive, allow_pickle=False) as fields:
            land = np.asarray(fields["land"], dtype=bool)
            aridity = np.asarray(fields["aridity"], dtype=np.float64)
            temp_annual = np.asarray(fields["temp_annual"], dtype=np.float64)
            temp_coldest = np.asarray(fields["temp_coldest"], dtype=np.float64)
    except (OSError, KeyError, ValueError, TypeError):
        return {}
    if land.ndim != 2 or aridity.shape != land.shape or not radius_km > 0:
        return {}
    height, width = land.shape
    shares = zone_shares(Grid(int(width), int(height), radius_km), land, measured,
                         seed=seed, aridity=aridity, temp_annual=temp_annual,
                         temp_coldest=temp_coldest,
                         anchors=_saved_anchors(world_dir, measured, saved))
    with _SAVED_LOCK:
        _SAVED_CACHE[key] = dict(shares)
        _SAVED_CACHE.move_to_end(key)
        while len(_SAVED_CACHE) > _SAVED_CACHE_MAX:
            _SAVED_CACHE.popitem(last=False)
    return shares


def _saved_anchors(world_dir: str, zones: Sequence[Mapping[str, Any]],
                   saved_config: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """Where a saved world's zones sit: where its build laid them.

    A placed zone is read from the build's own report (``world_summary.json``
    ``climate_zones``); a zone only measured -- a place a rule avoids -- is
    resolved on the reference structure and turned by the world's saved
    seam shift, as the build would have laid it. None, so each zone is
    resolved on the saved land itself, for land no card was drawn from (an
    imported map, a deep-time era) or when the record cannot be read.
    """
    import dataclasses
    import os

    from .manifest import read_json
    if (saved_config.get("terrain_heightmap_path")
            or saved_config.get("geologic_foundation_path")):
        return None
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    report = [row for row in ((summary.get("climate_zones") or {}).get("zones") or [])
              if isinstance(row, Mapping) and row.get("lat") is not None]
    anchors: List[Optional[Dict[str, Any]]] = []
    for zone in zones:
        row = next((row for row in report if all(
            row.get(key) == zone[key] for key in ("climate", "where", "size"))), None)
        anchors.append(None if row is None else {
            "centre": [float(v) for v in _xyz(float(row["lat"]), float(row["lon"]))],
            "radius_km": float(row["radius_km"])})
    missing = [zone for zone, anchor in zip(zones, anchors) if anchor is None]
    if missing:
        frame = summary.get("frame") or {}
        try:
            from .config import load_saved_config
            cfg, _migration = load_saved_config(dict(saved_config))
            cfg = dataclasses.replace(cfg, out_dir=world_dir)
            shift = (float(frame.get("seam_shift_cells") or 0) * 360.0
                     / float(frame.get("grid_width") or cfg.width))
            resolved = rotate_anchors(reference_anchors(cfg, missing, seed=int(cfg.seed)),
                                      shift)
        except (OSError, ValueError, TypeError, KeyError):
            return None
        if resolved is None:
            return None
        found = iter(resolved)
        anchors = [anchor if anchor is not None else next(found) for anchor in anchors]
    return anchors
