"""The sea as a living place: marine zones and where the fish are.

"Adding underwater biome, food resources and water resource maps just like
in the land would provide much more depth to the oceans." (tester round
2026-09-23). The land has biomes, farmland and aquifers; the sea had depth,
currents and ice.

Both maps here are read from fields the simulation already saves -- depth,
sea-surface temperature through the year, the current-driven temperature
anomaly, ice, tides and river discharge -- by rules an oceanographer would
recognise, and neither is a stock assessment:

* **Marine zones** classify each ocean cell by what would live in its sunlit
  water: warm reefs, cold kelp coasts, tidal flats and seagrass, upwelling
  coasts, shelf seas, the polar ice edge, warm and cool open ocean, and the
  hadal trenches.
* **Fisheries** is a relative productivity index. Life in the sea is limited
  by nutrients far more than by light, and nutrients come from three places:
  the sea floor, where water is shallow enough to stir it (shelves); deep
  water brought up where currents run cold along a coast (upwelling); and
  rivers. Warm, deep, still open ocean is a desert.
"""
from __future__ import annotations

from functools import lru_cache
import os

import numpy as np

from .manifest import saved_world_stamp

REQUIRED_FIELDS = frozenset({
    "elevation", "land", "temp_annual", "temp_coldest", "ice_fraction",
})
OPTIONAL_FIELDS = ("sst_anomaly", "intertidal_fraction", "discharge_mean_m3s",
                   "is_river", "current_v")

# Key, label, colour and stable field value; zero is land and never painted.
MARINE_CLASSES = (
    ("reef", "Coral reefs · warm, clear shallows", (78, 196, 188), 1),
    ("kelp", "Kelp coasts · cold, rich shallows", (74, 128, 88), 2),
    ("tidal", "Tidal flats & seagrass meadows", (150, 176, 120), 3),
    ("upwelling", "Upwelling coast · cold, rising nutrients", (70, 160, 120), 4),
    ("shelf", "Sunlit shelf sea", (64, 128, 176), 5),
    ("polar", "Polar sea & ice edge", (186, 222, 236), 6),
    ("open_cool", "Cool open ocean", (44, 88, 140), 7),
    ("open_warm", "Warm open ocean · blue-water gyre", (30, 62, 122), 8),
    ("trench", "Hadal trench", (14, 22, 52), 9),
    # Sea-floor habitats fed by chemistry, not sunlight: marked round the
    # vent fields and seeps the geosites find (world/geosites.py), never by
    # classify_arrays itself.
    ("vents", "Hydrothermal vents · life without sunlight", (150, 110, 168), 10),
    ("seeps", "Cold seeps · methane-fed beds", (120, 170, 140), 11),
)
MARINE_BY_VALUE = {row[3]: row for row in MARINE_CLASSES}

#: Depths, in metres below the sea surface.
REEF_DEPTH_M = 70.0
KELP_DEPTH_M = 60.0
TIDAL_DEPTH_M = 25.0
SHELF_DEPTH_M = 200.0
TRENCH_DEPTH_M = 6500.0


def _coast_distance_cells(land: np.ndarray, limit: int) -> np.ndarray:
    """Cells to the nearest land, up to `limit`, on the world sphere."""
    distance = np.full(land.shape, limit + 1, dtype=np.int32)
    frontier = land.copy()
    distance[frontier] = 0
    for step in range(1, limit + 1):
        grown = _cross_sum(frontier.astype(np.uint8)) > 0
        new = grown & ~frontier
        distance[new] = step
        frontier = grown
    return distance


def _cross_sum(values):
    """Self and four scalar neighbours on the same sphere as Grid.roll_y.

    Longitude wraps. Crossing a pole meets the same polar row half a world
    around, never the opposite pole. This is local heuristic mixing, not an
    area-conserving physical diffusion solve.
    """
    north = np.empty_like(values)
    south = np.empty_like(values)
    north[1:] = values[:-1]
    south[:-1] = values[1:]
    half = values.shape[1] // 2
    north[0] = np.roll(values[0], half)
    south[-1] = np.roll(values[-1], half)
    return values + north + south + np.roll(values, 1, 1) + np.roll(values, -1, 1)


def effective_sst(temp_annual, land, *, sst_anomaly=None, current_v=None):
    """Surface temperature with the currents' own heat carried in it.

    The saved annual temperature over the sea is close to a function of
    latitude, so zones drawn from it alone are straight bands round the
    planet. The sea is not like that: a current running poleward carries
    warm water far from the tropics and one running back cools the coast it
    passes. The solver's surface anomaly and the poleward part of the
    relative current vector put that bend back as a habitat heuristic,
    a few degrees at most, then a light
    smoothing keeps it a water mass rather than a speckle. Upwelled water is
    in the anomaly too, several degrees of it, and the saved temperature
    already holds it, so only the first degree of the anomaly is
    exaggerated.
    """
    land = np.asarray(land, dtype=bool)
    sst = np.asarray(temp_annual, dtype=float).copy()
    height, width = land.shape
    if sst_anomaly is not None:
        sst += 3.0 * np.clip(np.asarray(sst_anomaly, dtype=float), -1.0, 1.0)
    if current_v is not None:
        latitude = np.linspace(90.0, -90.0, height)[:, None]
        poleward = np.asarray(current_v, dtype=float) * np.sign(latitude)
        sst += np.clip(15.0 * poleward, -5.0, 5.0)
    ocean = ~land
    for _ in range(max(2, width // 240)):
        total = np.where(ocean, sst, 0.0)
        count = ocean.astype(float)
        summed = _cross_sum(total)
        counted = _cross_sum(count)
        sst = np.where(ocean & (counted > 0), summed / np.maximum(counted, 1.0), sst)
    return sst


def classify_arrays(*, elevation, land, temp_annual, temp_coldest,
                    ice_fraction, sst_anomaly=None,
                    intertidal_fraction=None, current_v=None) -> np.ndarray:
    """Marine zone per cell; 0 on land."""
    land = np.asarray(land, dtype=bool)
    depth = -np.asarray(elevation, dtype=float)
    sst = effective_sst(temp_annual, land, sst_anomaly=sst_anomaly,
                        current_v=current_v)
    coldest = np.asarray(temp_coldest, dtype=float)
    ice = np.asarray(ice_fraction, dtype=float)
    ocean = ~land
    height, width = land.shape
    near = _coast_distance_cells(land, max(2, width // 180)) <= max(2, width // 180)
    anomaly = (np.asarray(sst_anomaly, dtype=float) if sst_anomaly is not None
               else np.zeros(land.shape))
    tidal = (np.asarray(intertidal_fraction, dtype=float)
             if intertidal_fraction is not None else np.zeros(land.shape))

    out = np.zeros(land.shape, dtype=np.int8)
    out[ocean & (sst >= 18.0)] = 8
    out[ocean & (sst < 18.0)] = 7
    out[ocean & (depth >= TRENCH_DEPTH_M)] = 9
    shelf = ocean & (depth < SHELF_DEPTH_M)
    out[shelf] = 5
    # Cold water welling up along a coast. The anomaly is the cooling of the
    # surface by the currents and by the water the wind draws up from below,
    # several degrees off an upwelling coast; a degree and a half of it is the
    # point at which fisheries count the water as fully upwelled.
    upwelling = (ocean & near & (anomaly <= -1.5) & (sst > 2.0)
                 & (depth < 3000.0))
    out[upwelling] = 4
    out[ocean & (depth < TIDAL_DEPTH_M) & (tidal >= 0.03) & (sst > 2.0)] = 3
    out[ocean & near & (depth < KELP_DEPTH_M) & (sst >= 4.0) & (sst <= 17.0)
        & (ice < 0.05)] = 2
    out[ocean & (depth < REEF_DEPTH_M) & (coldest >= 18.0)] = 1
    # Sea water freezes a little below zero; a sea whose year averages
    # about that, or that is iced over most of the year, is polar. The saved
    # ice cover follows latitude alone (see world/sea_ice.py), so it only
    # decides where it is heavy; the current-bent temperature draws the edge.
    out[ocean & ((ice >= 0.5) | (sst <= -1.0))] = 6
    return out


def productivity_arrays(*, elevation, land, temp_annual, temp_coldest,
                        ice_fraction, sst_anomaly=None, discharge_mean_m3s=None,
                        is_river=None, current_v=None) -> np.ndarray:
    """Relative fisheries productivity, 0 (blue desert) to 1; NaN on land."""
    land = np.asarray(land, dtype=bool)
    depth = np.maximum(-np.asarray(elevation, dtype=float), 0.0)
    sst = effective_sst(temp_annual, land, sst_anomaly=sst_anomaly,
                        current_v=current_v)
    ice = np.clip(np.asarray(ice_fraction, dtype=float), 0.0, 1.0)
    height, width = land.shape
    # Shelves: the sea floor within reach of the waves keeps nutrients in the
    # light.
    shelf = np.clip(1.0 - depth / 400.0, 0.0, 1.0) ** 0.7
    anomaly = (np.asarray(sst_anomaly, dtype=float) if sst_anomaly is not None
               else np.zeros(land.shape))
    near = _coast_distance_cells(land, max(3, width // 90))
    coastal = np.clip(1.0 - near / max(3.0, width / 90.0), 0.0, 1.0)
    upwelling = np.clip(-anomaly / 1.5, 0.0, 1.0) * (0.35 + 0.65 * coastal)
    # Rivers carry the land's nutrients out into the sea round their mouths.
    plume = np.zeros(land.shape)
    if discharge_mean_m3s is not None:
        discharge = np.where(land, np.asarray(discharge_mean_m3s, dtype=float), 0.0)
        mouths = land & (_coast_distance_cells(~land, 1) <= 1) & (discharge > 50.0)
        if is_river is not None:
            mouths &= np.asarray(is_river, dtype=bool)
        source = np.where(mouths, np.log10(np.maximum(discharge, 1.0)) / 5.0, 0.0)
        for _ in range(max(2, width // 120)):
            spread = _cross_sum(source) / 5.0
            # Only river mouths seed land cells. Reapply the barrier on every
            # pass so a plume cannot tunnel through another strip of land.
            source = np.where(~land | mouths, np.maximum(source, spread * 0.92), 0.0)
        plume = np.clip(source, 0.0, 1.0)
    # Cold water holds more oxygen and more life than a warm gyre; the ice
    # shuts the light off half the year.
    temperature = np.clip(1.0 - (sst - 8.0) / 30.0, 0.35, 1.0)
    frozen = 1.0 - 0.75 * ice
    base = 0.08 + 0.55 * shelf + 0.55 * upwelling + 0.45 * plume
    value = np.clip(base * temperature * frozen, 0.0, 1.0)
    return np.where(land, np.nan, value)


def _load(source):
    from .field_source import source_for
    source = source_for(source)
    data = source.fields(REQUIRED_FIELDS | set(OPTIONAL_FIELDS))
    if not REQUIRED_FIELDS.issubset(data.files):
        missing = sorted(REQUIRED_FIELDS - set(data.files))
        raise ValueError("saved marine fields missing: " + ", ".join(missing))
    fields = {name: np.asarray(data[name]) for name in REQUIRED_FIELDS}
    for name in OPTIONAL_FIELDS:
        fields[name] = np.asarray(data[name]) if name in data.files else None
    return fields


def classify_source(source) -> np.ndarray:
    """Marine zones for every sea cell of a field source's frame."""
    fields = _load(source)
    return classify_arrays(
        elevation=fields["elevation"], land=fields["land"],
        temp_annual=fields["temp_annual"], temp_coldest=fields["temp_coldest"],
        ice_fraction=fields["ice_fraction"], sst_anomaly=fields["sst_anomaly"],
        intertidal_fraction=fields["intertidal_fraction"],
        current_v=fields["current_v"])


def productivity_source(source) -> np.ndarray:
    """The fisheries index for every sea cell of a field source's frame."""
    fields = _load(source)
    return productivity_arrays(
        elevation=fields["elevation"], land=fields["land"],
        temp_annual=fields["temp_annual"], temp_coldest=fields["temp_coldest"],
        ice_fraction=fields["ice_fraction"], sst_anomaly=fields["sst_anomaly"],
        discharge_mean_m3s=fields["discharge_mean_m3s"],
        is_river=fields["is_river"], current_v=fields["current_v"])


@lru_cache(maxsize=8)
def _classify_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return classify_source(WorldFieldSource(world_dir))


@lru_cache(maxsize=8)
def _productivity_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return productivity_source(WorldFieldSource(world_dir))


def classify_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _classify_cached(real, saved_world_stamp(real))


def productivity_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _productivity_cached(real, saved_world_stamp(real))


#: Marine habitat value of each sea-floor geosite kind.
VENT_HABITAT = {"vent_field": 10, "cold_seep": 11}
#: How far round a vent field its habitat is marked, so a site one cell
#: wide still reads on a world map.
VENT_MARK_KM = 60.0


def mark_vents(classes: np.ndarray, sites, radius_km: float = 6100.0) -> np.ndarray:
    """``classes`` with each sea-floor vent field and seep marked as its
    habitat in a small disc of sea round it."""
    out = np.array(classes, copy=True)
    rows, cols = out.shape
    cell_km = np.pi * float(radius_km) / rows
    reach = max(1, int(round(VENT_MARK_KM / cell_km)))
    for site in sites or ():
        value = VENT_HABITAT.get(site.get("kind"))
        if value is None:
            continue
        r0, c0 = int(site["row"]), int(site["col"])
        for dr in range(-reach, reach + 1):
            r = r0 + dr
            if not 0 <= r < rows:
                continue
            for dc in range(-reach, reach + 1):
                if dr * dr + dc * dc > reach * reach + reach:
                    continue
                c = (c0 + dc) % cols
                if out[r, c] > 0:
                    out[r, c] = value
    return out


def habitats_saved_world(world_dir: str) -> np.ndarray:
    """The marine zones with the sea-floor vents and seeps marked; the plain
    zones where the sites cannot be read."""
    classes = classify_saved_world(world_dir)
    try:
        from world.geosite_inputs import _read_json
        from world.geosites import world_geosites
        sites = [row for row in world_geosites(world_dir).get("sites") or []
                 if row.get("family") == "vent"]
        config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
        radius = float(config.get("radius_km", 6100.0) or 6100.0)
    except (OSError, ValueError, KeyError, TypeError):
        return classes
    return mark_vents(classes, sites, radius) if sites else classes


def class_row(value: int):
    return MARINE_BY_VALUE.get(int(value))
