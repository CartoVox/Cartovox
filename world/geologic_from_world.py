"""Deep Time from a world the author already built ("Age my world").

A history normally starts from a supercontinent the model draws or the
author paints. This one starts from a finished globe: its plates, its
continental crust, its land and sea and its climate become the history's
first era, and the same solver runs them 100 to 400 million years forward.
The world itself is only read; keeping an era builds a new world, exactly as
a kept era of any other history does. See docs/deep-time-age-my-world.md.

What the world saves and what is inferred:

* carried -- plate ids (each plate kept as one piece on the coarse grid),
  continental crust, land and sea, elevation, annual temperature and rain,
  land ice, plate-boundary kinds, each plate's Euler pole
  (tectonic_provenance.json), continental surface age, and the planet's star,
  orbit, tilt, day and radius from world_config.json;
* inferred -- plate speeds (the world's are rescaled into the history's own
  speed range, keeping each plate's rank), oceanic crust age (from depth, by
  the history's own subsidence law), crust thickness (from elevation, by the
  history's own isostasy, so era 0 is in balance and does not slump), and
  terranes and the mantle (the model's own, seeded from the world's seed).
"""
from __future__ import annotations

import dataclasses
import io
import json
import math
import os
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np
from PIL import Image

from .analysis import label_components
from .geologic_history import (
    CONTINENTAL, EVENT_ARC, EVENT_COLLISION, EVENT_RIFTING, EVENT_SPREADING,
    EVENT_STABLE, EVENT_SUBDUCTION, OCEANIC, CycleConfig, GeologicCycle,
    GeologicState, with_tectonic_tempo)
from .disc_worlds import disc_of
from .manifest import read_json
from .ui_text import Text

#: How far forward an author may age a world, in million years.
DURATIONS = (100.0, 200.0, 300.0, 400.0)
#: The history grids a world may be aged on (rows; columns are twice that).
HEIGHTS = (120, 180)
DEFAULT_HEIGHT = 180
#: Eras of an aged world, in million years (a fresh cycle keeps twenty).
SNAPSHOT_MYR = 10.0
#: Today's carbon dioxide: an aged world starts in its own present, not in
#: the greenhouse past a fresh cycle ramps down from.
PRESENT_CO2_PPM = 420.0
#: A coarse cell is land when at least half the world's cells under it are,
#: and a lone cell at least this much land stays as an island, so small
#: islands survive the coarser grid without fattening any coast.
LAND_SHARE = 0.5
ISLAND_SHARE = 0.2
#: The world's boundary classes (world/tectonics.py) as history events.
BOUNDARY_EVENTS = {1: EVENT_COLLISION, 2: EVENT_SUBDUCTION, 3: EVENT_ARC,
                   4: EVENT_RIFTING, 5: EVENT_SPREADING}
#: Planet settings a world built from an aged era inherits from its source,
#: unless the author changed them in Create (studio_routes/jobs.py).
PLANET_SETTINGS = (
    "radius_km", "gravity", "axial_tilt_deg", "day_length_hours",
    "rotation_direction", "illumination_mode", "substellar_lat_deg",
    "substellar_lon_deg", "year_length_days", "stellar_irradiance_wm2",
    "star_luminosity_solar", "star_mass_solar", "orbital_distance_au",
    "orbital_eccentricity", "longitude_of_periapsis_deg",
    "precession_period_years", "apsidal_precession_period_years",
    "obliquity_cycle_amplitude_deg", "obliquity_cycle_period_years",
    "spin_orbit_resonance", "chaotic_obliquity", "surface_pressure_bar",
    "atmospheric_greenhouse_c", "ocean_salinity_ppt", "tides_enabled",
    "moon_mass_lunar", "moon_distance_km", "moon_orbital_period_days",
    "moon_inclination_deg", "exomoon_enabled", "host_mass_jupiter",
    "host_radius_jupiter", "host_internal_temperature_k", "host_obliquity_deg",
    "exomoon_distance_km", "exomoon_inclination_deg", "exomoon_eccentricity",
    "exomoon_sub_host_lon_deg", "rings_enabled", "star_system",
    "companion_mass_solar", "companion_luminosity_solar",
    "binary_separation_au", "companion_distance_au", "companion_longitude_deg")


# ---------------------------------------------------------------------------
# The source world
# ---------------------------------------------------------------------------

def _world_config(world_dir: str) -> Dict[str, Any]:
    from .config import PlanetConfig
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, Mapping):
        saved = {}
    defaults = {f.name: f.default for f in dataclasses.fields(PlanetConfig)
                if f.default is not dataclasses.MISSING}
    return {**defaults, **saved}


def world_source(world_dir: str, world_id: str) -> Dict[str, Any]:
    """One world as the "Start from a world" list shows it, and whether it
    can be aged (globes only for now)."""
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    shape = str(config.get("world_shape") or "globe")
    if shape == "globe" and disc_of(world_dir) is not None:
        shape = "disc"      # a disc is saved as a region world, not named as one
    row = {"id": world_id, "name": str(manifest.get("name") or world_id),
           "shape": shape, "supported": False, "reason": ""}
    if manifest.get("region_world") and shape != "disc":
        row["shape"] = "region"
        row["reason"] = Text("Region worlds can't be aged in Deep Time yet; only whole globes can.")
    elif shape != "globe":
        row["reason"] = Text("Only globe worlds can be aged in Deep Time for now. Flat, disc, ring and torus worlds aren't supported yet.")
    elif not _has_fields(world_dir):
        row["reason"] = Text("This world has no saved plates and land to start from. Rebuild it first.")
    else:
        row["supported"] = True
    return row


def _has_fields(world_dir: str) -> bool:
    path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as saved:
            return {"elevation", "plate_id"} <= set(saved.files)
    except (OSError, ValueError):
        return False


def require_globe(world_dir: str, world_id: str) -> Dict[str, Any]:
    row = world_source(world_dir, world_id)
    if not row["supported"]:
        raise ValueError(row["reason"])
    return row


def planet_settings(world_dir: str) -> Dict[str, Any]:
    """The planet settings that differ from the defaults, for the world an
    aged era becomes."""
    from .config import PlanetConfig
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    defaults = PlanetConfig()
    out = {}
    for name in PLANET_SETTINGS:
        if name in saved and saved[name] != getattr(defaults, name, None):
            value = saved[name]
            if isinstance(value, (bool, int, float, str)):
                out[name] = value
    return out


def history_config(world_dir: str, *, extra_myr: float,
                   height: int = DEFAULT_HEIGHT,
                   tempo: str = "measured") -> CycleConfig:
    """A history config for aging this world: its seed, star, orbit, day,
    tilt and radius, run ``extra_myr`` forward from its present."""
    from .config import LIMITS
    from .orbit import deep_time_orbit_terms
    extra = float(extra_myr)
    if extra not in DURATIONS:
        raise ValueError(Text("Age a world by 100, 200, 300 or 400 million years."))
    height = int(height)
    if height not in HEIGHTS:
        raise ValueError(Text("Choose a standard or detailed timeline."))
    world = _world_config(world_dir)

    def bounded(name: str, value: Any) -> float:
        low, high = LIMITS[name]
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{name} must be a finite number")
        return max(low, min(high, number))

    seed = abs(int(world.get("seed") or 0)) % (2 ** 31)
    cfg = dataclasses.replace(
        CycleConfig(), seed=seed, width=height * 2, height=height,
        radius_km=bounded("radius_km", world.get("radius_km", 6100.0)),
        duration_myr=extra, lookahead_myr=0.0, step_myr=5.0,
        # Ten-million-year eras: a built world's plates meet at boundaries
        # that are already active, and its first eras move fastest.
        snapshot_interval_myr=SNAPSHOT_MYR,
        star_luminosity_solar=bounded("star_luminosity_solar", world.get("star_luminosity_solar", 1.0)),
        star_mass_solar=float(world.get("star_mass_solar") or 1.0),
        orbital_distance_au=bounded("orbital_distance_au", world.get("orbital_distance_au", 1.0)),
        day_length_hours=bounded("day_length_hours", world.get("day_length_hours", 24.0)),
        co2_start_ppm=PRESENT_CO2_PPM, co2_end_ppm=PRESENT_CO2_PPM,
        # Only the scripted timetable reads these; the mantle driver times
        # breakups from the crust, as an aged world needs.
        breakup_end_myr=extra * 0.36, convergence_start_myr=extra * 0.46)
    if world.get("illumination_mode") == "fixed":
        cfg = dataclasses.replace(
            cfg, illumination_mode="fixed",
            substellar_lat_deg=max(-90.0, min(90.0, float(world.get("substellar_lat_deg") or 0.0))),
            substellar_lon_deg=max(-180.0, min(180.0, float(world.get("substellar_lon_deg") or 0.0))))
    orbit = {name: world[name] for name in (
        "axial_tilt_deg", "orbital_eccentricity", "precession_period_years",
        "apsidal_precession_period_years", "obliquity_cycle_amplitude_deg",
        "obliquity_cycle_period_years") if isinstance(world.get(name), (int, float))
        and not isinstance(world.get(name), bool)}
    orbit = {name: bounded(name, value) for name, value in orbit.items()}
    orbit["chaotic_obliquity"] = world.get("chaotic_obliquity") is True
    orbit["exomoon_enabled"] = world.get("exomoon_enabled") is True
    cfg = dataclasses.replace(cfg, **deep_time_orbit_terms(orbit))
    cfg = with_tectonic_tempo(cfg, tempo)
    if world.get("exomoon_enabled") is True:
        from .exomoon import deep_time_terms
        cfg = dataclasses.replace(cfg, **deep_time_terms({
            **world, "exomoon_enabled": True,
            "star_luminosity_solar": cfg.star_luminosity_solar,
            "orbital_distance_au": cfg.orbital_distance_au}))
    # The exact plate count follows from the world's plates on the history
    # grid (``seed_cycle``); the world's setting is the first estimate.
    plates = int(np.clip(int(world.get("n_plates") or 12), 2, 80))
    return dataclasses.replace(cfg, plate_mask=PLATE_RECORD, n_plates=plates).validate()


#: What a from-world history records as its plate source, where a painted
#: run records the painting's file name.
PLATE_RECORD = "initial_plates.png"


# ---------------------------------------------------------------------------
# Downsampling the world onto the history grid
# ---------------------------------------------------------------------------

def _starts(source: int, target: int) -> np.ndarray:
    owner = (np.arange(source) * target) // source
    return np.searchsorted(owner, np.arange(target))


def _nearest(source: int, target: int) -> np.ndarray:
    return np.minimum(((np.arange(target) + 0.5) * source / target).astype(np.int64),
                      source - 1)


class _Blocks:
    """Each history cell's block of world cells (the world cells whose
    centres fall inside it), or the nearest world cell where the world is
    the coarser of the two."""

    def __init__(self, shape: Tuple[int, int], height: int, width: int):
        self.h, self.w = shape
        self.height, self.width = height, width
        self.rows = _starts(self.h, height) if self.h >= height else None
        self.cols = _starts(self.w, width) if self.w >= width else None
        rows = (np.diff(np.append(self.rows, self.h)) if self.rows is not None
                else np.ones(height))
        cols = (np.diff(np.append(self.cols, self.w)) if self.cols is not None
                else np.ones(width))
        self.count = rows[:, None] * cols[None, :].astype(np.float64)

    def total(self, values: np.ndarray) -> np.ndarray:
        a = np.asarray(values)
        if self.cols is not None:
            a = np.add.reduceat(a, self.cols, axis=1, dtype=np.float64)
        else:
            a = a[:, _nearest(self.w, self.width)].astype(np.float64)
        if self.rows is not None:
            a = np.add.reduceat(a, self.rows, axis=0, dtype=np.float64)
        else:
            a = a[_nearest(self.h, self.height)]
        return a

    def mean(self, values: np.ndarray) -> np.ndarray:
        return self.total(values) / self.count


def _neighbour_any(mask: np.ndarray) -> np.ndarray:
    out = np.zeros_like(mask)
    padded = np.pad(mask, ((1, 1), (0, 0)))
    for dr in (-1, 0, 1):
        rows = padded[1 + dr:1 + dr + mask.shape[0]]
        for dc in (-1, 0, 1):
            if dr or dc:
                out |= np.roll(rows, dc, axis=1)
    return out


def coarse_world(world_dir: str, height: int) -> Dict[str, Any]:
    """The world's fields on a history grid of ``height`` rows."""
    width = height * 2
    path = os.path.join(world_dir, "world_data.npz")
    out: Dict[str, Any] = {}
    with np.load(path, allow_pickle=False) as saved:
        names = set(saved.files)
        elevation = np.asarray(saved["elevation"], dtype=np.float32)
        blocks = _Blocks(elevation.shape, height, width)
        land_full = (np.asarray(saved["land"], dtype=bool) if "land" in names
                     else elevation > 0.0)
        share = blocks.mean(land_full)
        land = share >= LAND_SHARE
        land |= (share >= ISLAND_SHARE) & ~_neighbour_any(land)
        land_count = blocks.total(land_full)
        sea_count = blocks.count - land_count
        land_height = blocks.total(np.where(land_full, elevation, 0.0)) / np.maximum(land_count, 1.0)
        sea_height = blocks.total(np.where(land_full, 0.0, elevation)) / np.maximum(sea_count, 1.0)
        # Land stands above the sea and sea below it, cell for cell: the
        # history's land is its ground above sea level, so era 0's coast is
        # the world's coast on this grid exactly.
        out["elevation_m"] = np.where(
            land, np.maximum(np.where(land_count > 0, land_height, 50.0), 1.0),
            np.minimum(np.where(sea_count > 0, sea_height, -50.0), -1.0)).astype(np.float32)
        out["land"] = land
        out["full_land"] = land_full
        del elevation

        crust = (np.asarray(saved["continental_crust"], dtype=bool)
                 if "continental_crust" in names else land_full)
        out["continental"] = blocks.mean(crust) >= 0.5
        out["crust_saved"] = "continental_crust" in names
        if "surface_crust_age_myr" in names:
            age = np.asarray(saved["surface_crust_age_myr"], dtype=np.float32)
            weight = crust & (age > 0.0)
            out["continental_age_myr"] = (blocks.total(np.where(weight, age, 0.0))
                                          / np.maximum(blocks.total(weight), 1.0))
            out["continental_age_known"] = blocks.total(weight) > 0
        del crust

        plates = np.asarray(saved["plate_id"]).astype(np.int32)
        best = np.full((height, width), -1.0)
        plate = np.full((height, width), -1, dtype=np.int32)
        for identity in np.unique(plates):
            if identity < 0:
                continue
            count = blocks.total(plates == identity)
            wins = count > best
            plate[wins] = int(identity)
            best[wins] = count[wins]
        out["plate_id"] = plate
        del plates

        if "boundary_type" in names:
            boundary = np.asarray(saved["boundary_type"]).astype(np.int8)
            best = np.zeros((height, width))
            kind = np.zeros((height, width), dtype=np.int8)
            for code in BOUNDARY_EVENTS:
                count = blocks.total(boundary == code)
                wins = count > best
                kind[wins] = code
                best[wins] = count[wins]
            out["boundary"] = kind
            del boundary

        for source, target in (("temp_annual", "temperature_c"),
                               ("precip_annual", "precipitation_mm")):
            if source in names:
                out[target] = blocks.mean(np.asarray(saved[source], dtype=np.float32)).astype(np.float32)
        if "ice_thickness_m" in names:
            ice = blocks.mean(np.asarray(saved["ice_thickness_m"], dtype=np.float32))
            out["ice_thickness_m"] = np.where(land, ice, 0.0).astype(np.float32)
    return out


# ---------------------------------------------------------------------------
# The cycle
# ---------------------------------------------------------------------------

def _one_piece_plates(grid, plate: np.ndarray) -> np.ndarray:
    """The coarse plate map as the painted-plate contract wants it: numbers
    from 1, each plate one piece. A plate split by the coarser grid keeps
    its largest piece; the rest goes to its nearest neighbours."""
    painted = np.where(plate >= 0, plate + 1, 0).astype(np.int16)
    for number in np.unique(painted):
        if number <= 0:
            continue
        labels, pieces = label_components(grid, painted == number, describe=False)
        if len(pieces) > 1:
            keep = max(pieces, key=lambda row: row["area_km2"])["id"]
            painted[(painted == number) & (labels != keep)] = 0
    return painted


def _pole_xyz(pole: Mapping[str, Any]) -> Optional[np.ndarray]:
    try:
        lat = math.radians(float(pole["latitude_deg"]))
        lon = math.radians(float(pole["longitude_deg"]))
    except (KeyError, TypeError, ValueError):
        return None
    return np.array([math.cos(lat) * math.cos(lon),
                     math.cos(lat) * math.sin(lon), math.sin(lat)])


def _saved_motions(world_dir: str) -> Dict[int, Tuple[np.ndarray, float]]:
    provenance = read_json(os.path.join(world_dir, "tectonic_provenance.json"), {}) or {}
    motions = {}
    for row in provenance.get("plates") or []:
        if not isinstance(row, Mapping) or row.get("id") is None:
            continue
        pole = _pole_xyz(row.get("euler_pole") or {})
        speed = row.get("angular_speed_deg_per_myr")
        if pole is None or not isinstance(speed, (int, float)) or not math.isfinite(speed):
            continue
        motions[int(row["id"])] = (pole, float(speed))
    return motions


def _history_speeds(world_speeds: np.ndarray, world: Mapping[str, Any],
                    cfg: CycleConfig) -> np.ndarray:
    """The world's plate speeds in the history's own range, rank kept.

    A finished world's plate speeds draw its boundaries and are several
    times what a history moves plates at (0.6 to 3.2 degrees per million
    years against 0.25 to 0.85): carried as they are, a continent would
    lap the planet in a run. Each speed keeps its place between the world's
    own slowest and fastest setting, in the history's range.
    """
    low = float(world.get("plate_speed_min") or np.min(world_speeds))
    high = float(world.get("plate_speed_max") or np.max(world_speeds))
    span = max(high - low, 1e-6)
    place = np.clip((world_speeds - low) / span, 0.0, 1.0)
    return (cfg.plate_speed_min_deg_myr
            + place * (cfg.plate_speed_max_deg_myr - cfg.plate_speed_min_deg_myr))


def _calibrate_greenhouse(cycle: GeologicCycle, coarse: Mapping[str, Any]) -> float:
    """The carbon dioxide at which the history's climate is the world's.

    The history's climate is a proxy (``GeologicCycle._climate``), not the
    finished world's model, and the two disagree on any one planet by
    several degrees. Run as it is, the first step after era 0 would jump to
    the proxy's climate -- on a test world, from 7 C of mean land warmth to
    -0.3 C and an ice age that dropped the sea by 90 m. So the run's carbon
    dioxide, which the world does not save, is the one that gives the
    proxy the world's own mean land temperature at era 0, by the proxy's
    3 C per doubling; held through the run, with the weathering balance
    moving it as in any other history.
    """
    temperature = coarse.get("temperature_c")
    land = coarse["land"]
    if temperature is None or not land.any():
        return float(cycle.cfg.co2_end_ppm)
    from .geologic_history import DEEP_TIME_SENSITIVITY_C
    area = cycle.grid.cell_area_km2
    model, _ = cycle._climate(0.0, coarse["elevation_m"])
    gap = float(np.average(temperature[land], weights=area[land])
                - np.average(model[land], weights=area[land]))
    ppm = float(np.clip(cycle.cfg.co2_end_ppm * 2.0 ** (gap / DEEP_TIME_SENSITIVITY_C),
                        CO2_RANGE_PPM[0], CO2_RANGE_PPM[1]))
    cycle.cfg = dataclasses.replace(cycle.cfg, co2_start_ppm=round(ppm, 1),
                                    co2_end_ppm=round(ppm, 1)).validate()
    return ppm


#: The carbon dioxide a calibrated history may run at: from a little under
#: a glacial maximum's to a hothouse's.
CO2_RANGE_PPM = (150.0, 4000.0)


def land_iou(a: np.ndarray, b: np.ndarray) -> float:
    a, b = np.asarray(a, dtype=bool), np.asarray(b, dtype=bool)
    union = np.count_nonzero(a | b)
    return 1.0 if not union else float(np.count_nonzero(a & b)) / union


def _on_world_grid(mask: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """A history-grid mask read at each world cell's centre."""
    rows = np.minimum(((np.arange(shape[0]) + 0.5) * mask.shape[0] / shape[0]).astype(np.int64),
                      mask.shape[0] - 1)
    cols = np.minimum(((np.arange(shape[1]) + 0.5) * mask.shape[1] / shape[1]).astype(np.int64),
                      mask.shape[1] - 1)
    return mask[np.ix_(rows, cols)]


def seed_cycle(world_dir: str, cfg: CycleConfig) -> Tuple[GeologicCycle, Dict[str, Any]]:
    """A cycle whose first era is the built world, and how faithful it is."""
    world = _world_config(world_dir)
    coarse = coarse_world(world_dir, cfg.height)
    from .sphere import Grid
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    area = grid.cell_area_km2
    continental = coarse["continental"]
    share = float(area[continental].sum() / grid.total_area_km2)
    if share < 0.03:
        # A world of islands on ocean crust: its land is the crust it has.
        continental = continental | coarse["land"]
        share = float(area[continental].sum() / grid.total_area_km2)
    if not 0.03 <= share <= 0.85:
        raise ValueError(Text("This world has too little or too much continental crust for Deep Time to age it."))
    painted = _one_piece_plates(grid, coarse["plate_id"])
    count = len([n for n in np.unique(painted) if n > 0])
    if count < 2:
        raise ValueError(Text("This world has fewer than two plates on the Deep Time grid, so its plates have nothing to move against."))
    cfg = dataclasses.replace(cfg, n_plates=count,
                              continental_fraction=float(np.clip(share, 0.08, 0.65))).validate()
    cycle = GeologicCycle(cfg, continental, painted)

    # The world's plate motions: its Euler poles, its speeds in the
    # history's range. A plate the provenance does not describe keeps the
    # model's own motion.
    motions = _saved_motions(world_dir)
    model_to_world = [int(number) - 1 for number in cycle.painted_numbers]
    known = [index for index, plate in enumerate(model_to_world) if plate in motions]
    if known:
        speeds = _history_speeds(
            np.array([motions[model_to_world[i]][1] for i in known]), world, cfg)
        for index, speed in zip(known, speeds):
            cycle.plate_euler_xyz[index] = motions[model_to_world[index]][0]
            cycle.plate_speed_deg_myr[index] = float(speed)
            cycle.plate_base_speed[index] = float(speed)

    state = cycle.state
    kind = state.crust_kind
    elevation = coarse["elevation_m"].astype(np.float32)
    # Oceanic crust: its age from its depth and its thickness from what is
    # left over, by the history's own subsidence and buoyancy
    # (``GeologicCycle._transport``), so the sea floor holds its depth.
    ocean = kind == OCEANIC
    depth_age = np.clip(((-2500.0 - elevation) / 155.0), 0.0, None) ** 2
    ocean_age = np.clip(np.where(elevation < -2500.0, depth_age, 10.0), 1.0, 200.0)
    ocean_floor = -2500.0 - 155.0 * np.sqrt(ocean_age)
    ocean_thick = 7.0 + np.maximum(elevation - ocean_floor, 0.0) / 185.0
    # Continental crust: as thick as its height needs (240 m stands on 34 km,
    # 62 m more per km), between a stretched margin and a plateau's root.
    continent_thick = np.clip(34.0 + (elevation - 240.0) / 62.0, 20.0, 75.0)
    continent_age = state.crust_age_myr
    if "continental_age_myr" in coarse:
        continent_age = np.where(coarse["continental_age_known"],
                                 coarse["continental_age_myr"], continent_age)
    state.crust_age_myr = np.where(ocean, ocean_age, continent_age).astype(np.float32)
    state.crust_thickness_km = np.where(ocean, ocean_thick, continent_thick).astype(np.float32)
    state.elevation_m = elevation
    if "boundary" in coarse:
        event = np.zeros(kind.shape, dtype=np.uint8) + EVENT_STABLE
        for code, value in BOUNDARY_EVENTS.items():
            event[coarse["boundary"] == code] = value
        state.last_event = event
        state.last_event_myr = np.where(event != EVENT_STABLE, 0.0, -1.0).astype(np.float32)
    greenhouse_ppm = _calibrate_greenhouse(cycle, coarse)
    for name in ("temperature_c", "precipitation_mm"):
        if name in coarse:
            setattr(state, name, coarse[name])
    ice = coarse.get("ice_thickness_m")
    if ice is not None and ice.any():
        # The world's sea already stands where its own ice left it, and its
        # ground is already pressed down under that ice. The history counts
        # its sea level from an ice-free planet and loads the ground afresh
        # each step, so era 0 starts on that footing: the same coast, with
        # the sea lowered by the world's ice and the ground's hollow under it.
        from .geologic_history import ICE_DENSITY, MANTLE_DENSITY, WATER_DENSITY
        ocean = ~(elevation > 0.0)
        volume = float(np.sum(ice * 1e-3 * area))
        drop = volume * (ICE_DENSITY / WATER_DENSITY) / max(float(area[ocean].sum()), 1e-9) * 1e3
        state.ice_thickness_m = ice
        state.isostatic_depression_m = (ice * (ICE_DENSITY / MANTLE_DENSITY)).astype(np.float32)
        state.sea_level_m = -float(drop)
        state.elevation_m = (elevation - np.float32(drop)).astype(np.float32)

    era0 = state.relative_elevation_m > 0.0
    fidelity = {
        "history_grid": [cfg.width, cfg.height],
        "world_grid": [int(coarse["full_land"].shape[1]), int(coarse["full_land"].shape[0])],
        # Era 0 against the world's land on the history grid (by construction
        # the same), and against the world's own land at its own grid: what
        # the coarser grid loses.
        "era0_land_iou": round(land_iou(era0, coarse["land"]), 4),
        "era0_land_iou_world_grid": round(land_iou(
            _on_world_grid(era0, coarse["full_land"].shape), coarse["full_land"]), 4),
        "land_share_world": round(float(coarse["full_land"].mean()), 4),
        "plates_world": int(len([p for p in np.unique(coarse["plate_id"]) if p >= 0])),
        "plates_history": count,
        # Cells whose era-0 plate is the world's plate there.
        "plate_agreement": round(float(np.mean(
            np.asarray(model_to_world)[state.plate_id] == coarse["plate_id"])), 4),
        "plates_with_saved_motion": len(known),
        "continental_crust_saved": bool(coarse["crust_saved"]),
        "co2_ppm": round(greenhouse_ppm, 1),
        "sea_level_m": round(float(state.sea_level_m), 2),
    }
    del coarse["full_land"]
    return cycle, fidelity


def _name_phases(history) -> None:
    """Name each era's phase as ``GeologicCycle._name_phase`` does, without
    its one assumption that fails here: a fresh cycle starts as an assembled
    supercontinent breaking up, so its first era and the sixty million years
    after it are named for that. An aged world starts wherever it was."""
    cfg = history.config
    previous = None
    for snapshot in history.snapshots:
        share = float(snapshot.metrics.get("largest_continental_component_share", 0.0))
        before = share if previous is None else previous
        rifted = (snapshot.last_rift_myr is not None
                  and snapshot.age_myr - snapshot.last_rift_myr <= 60.0)
        if share + 1e-9 >= cfg.supercontinent_share:
            snapshot.phase = "assembled supercontinent"
        elif rifted or share < before - 0.03:
            snapshot.phase = "breakup"
        elif share > before + 0.03:
            snapshot.phase = "reassembly"
        else:
            snapshot.phase = "dispersal"
        previous = share


def after_run(history, fidelity: Dict[str, Any]) -> Dict[str, Any]:
    """Name the eras' phases from the world's own start, and add how far the
    first step moved the coast (era 0 against the next)."""
    _name_phases(history)
    if len(history.snapshots) > 1:
        first = history.snapshots[0].state
        second = history.snapshots[1].state
        fidelity = dict(fidelity)
        fidelity["next_era_land_iou"] = round(land_iou(
            first.relative_elevation_m > 0.0, second.relative_elevation_m > 0.0), 4)
        fidelity["next_era_myr"] = float(history.snapshots[1].age_myr)
    return fidelity


def drawing_pngs(cycle: GeologicCycle) -> Tuple[bytes, bytes]:
    """The starting crust and plates as the editor's own drawings would
    record them, for a history that keeps both beside its eras."""
    crust = Image.fromarray(np.where(cycle.initial_mask, 255, 0).astype(np.uint8), "L")
    numbers = np.asarray(cycle.painted_numbers)
    plates = numbers[cycle.painted_plates].astype(np.uint8)
    rgba = np.zeros(plates.shape + (4,), dtype=np.uint8)
    rgba[..., 0] = plates
    rgba[..., 3] = 255
    out = []
    for image in (crust, Image.fromarray(rgba, "RGBA")):
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        out.append(stream.getvalue())
    return out[0], out[1]


def source_record(world_id: str, world_dir: str, extra_myr: float) -> Dict[str, Any]:
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    return {"world_id": world_id, "world_name": str(manifest.get("name") or world_id),
            "extra_myr": float(extra_myr), "settings": planet_settings(world_dir)}


__all__ = ["DURATIONS", "HEIGHTS", "after_run", "coarse_world", "drawing_pngs",
           "history_config", "land_iou", "planet_settings", "require_globe",
           "seed_cycle", "source_record", "world_source"]
