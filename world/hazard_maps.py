"""Hazard and weather-climate maps read from a saved world.

Seven on-request views, every one a stated rule over fields the simulation
already saved. Nothing here is simulated anew and nothing is written back:

* **Seismic hazard** -- plate seams by kind (collision and subduction high,
  transform medium-high, rift and ridge low to moderate) and by closing rate
  (``boundary_intensity``). A subduction seam reaches far behind the trench on
  the overriding side, which is found by asking which side stands higher.
  Representative focal zones sit along every seam; on a subduction seam their
  depth rises with distance behind the trench, as a Wadati-Benioff zone does.
* **Tsunami exposure** -- low coasts that open-sea paths connect to a
  subduction or arc seam, weakening with distance over water.
* **Snow depth / snow season** -- the hydrology snow rule (snow below 2 C,
  degree-day melt) replayed over the four solved seasons to recover the pack
  each season, read as peak depth and as months under snow.
* **Tropical cyclones** -- tracks from many seeded years of the weather-year
  storm model, counted as passages within 250 km per decade.
* **Monsoon** -- the summer-minus-winter rainfall swing and the reversal of
  the prevailing wind between the solstice seasons.
* **Storms & fog** -- thunderstorms, tornado-prone plains, dust storms,
  blizzards and fog, each a clear rule over seasonal temperature, rain, wind,
  relief, cover and sea-surface anomaly.

An ENSO-like oscillation view is deliberately absent: the saved sea-surface
anomaly holds a steady annual cold tongue from equatorial upwelling but no
thermocline that moves, so nothing in it can swing (see the report in
``ENSO_NOTE``).
"""

from __future__ import annotations

import json
import math
import os
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from .manifest import saved_world_stamp
from .ui_text import Figure, Joined, Text, signed_figure


SEASONS = ("midwinter", "spring", "midsummer", "autumn")

HAZARD_VIEW_IDS = (
    "seismic_hazard", "tsunami_exposure", "snow_depth", "snow_season",
    "tropical_cyclones", "monsoon", "storm_climate",
)
CATEGORY_VIEWS = frozenset({
    "seismic_hazard", "tsunami_exposure", "snow_depth", "snow_season",
    "monsoon",
})
SCALAR_VIEWS = frozenset({"tropical_cyclones", "storm_climate"})
MONSOON_RECIPE_VERSION = 3

ENSO_NOTE = (
    "The saved sea-surface anomaly comes from the currents and from water the "
    "annual winds draw up from below, so each basin has a steady cold tongue "
    "on its eastern side; its thermocline is a fixed slope, not a moving "
    "layer, so there is nothing that could swing between El Niño and La "
    "Niña.")

# Boundary codes, as world/tectonics.py numbers them.
NONE, COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM = range(7)
SEAM_NAMES = {
    COLLIDE: "collision seam", SUBDUCT: "subduction seam",
    ARC: "island-arc seam", RIFT: "rift", RIDGE: "spreading ridge",
    TRANSFORM: "transform fault",
}


# ---------------------------------------------------------------------------
# Class tables: key, label, colour, stable value, hover description
# ---------------------------------------------------------------------------

SEISMIC_CLASSES = (
    ("very_high", "Very high", "#b8322a", 4,
     "Beside a fast subduction or collision seam."),
    ("high", "High", "#e57a37", 3,
     "Near a convergent seam, or on a fast transform fault."),
    ("moderate", "Moderate", "#ecc35c", 2,
     "Rift zones, slow seams, or the outer reach of a convergent belt."),
    ("low", "Low", "#c9dc9f", 1,
     "Spreading ridges and the far edges of active belts."),
)
FOCAL_CLASSES = (
    ("focus_shallow", "Shallow quakes · under 70 km", "#f6efe0", 101,
     "Crustal and trench quakes; the ones that shake towns."),
    ("focus_intermediate", "Intermediate · 70–300 km", "#3a97b8", 102,
     "Under the overriding side, where the sinking slab lies deeper."),
    ("focus_deep", "Deep · 300–700 km", "#8a6bd0", 103,
     "Far behind fast subduction seams only."),
)
TSUNAMI_CLASSES = (
    ("high", "High exposure", "#b8322a", 3,
     "Low coast facing a subduction or arc seam within about 1,000 km."),
    ("moderate", "Moderate exposure", "#e8873b", 2,
     "Low coast across open sea from a seam, or higher coast near one."),
    ("low", "Low exposure", "#ecc96a", 1,
     "Distant seams, or coasts that stand high."),
    ("source", "Tsunami-making seams", "#9c2f63", 9,
     "Subduction and arc seams at sea: where great tsunamis start."),
)
SNOW_DEPTH_BOUNDS_CM = (0.0, 3.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0)
SNOW_DEPTH_CLASSES = (
    # Lavender to violet, so snow on a coast never reads as shallow sea.
    ("under_3", "Under 3 cm", "#ebe9f2", 1, ""),
    ("3_5", "3–5 cm", "#dcd8ec", 2, ""),
    ("5_10", "5–10 cm", "#c7c0e2", 3, ""),
    ("10_20", "10–20 cm", "#aea3d4", 4, ""),
    ("20_50", "20–50 cm", "#9283c3", 5, ""),
    ("50_100", "50–100 cm", "#7764b0", 6, ""),
    ("100_200", "100–200 cm", "#5d4797", 7, ""),
    ("200_plus", "Over 200 cm", "#432f78", 8, ""),
    ("lasting", "Snow all year", "#ffffff", 9,
     "The pack never melts out: snowfields and ice."),
)
SNOW_SEASON_CLASSES = (
    ("m1_2", "1–2 months", "#e4e1ef", 1, ""),
    ("m3_4", "3–4 months", "#c3bbe0", 2, ""),
    ("m5_6", "5–6 months", "#9b8dc8", 3, ""),
    ("m7_8", "7–8 months", "#7562ad", 4, ""),
    ("m9_11", "9–11 months", "#523e8c", 5, ""),
    ("m12", "All year", "#ffffff", 6, "Snow lies through every month."),
)
MONSOON_CLASSES = (
    ("strong", "Strong monsoon", "#1d6b5a", 3,
     "Wind reverses and the wet season out-rains the dry by 5+ mm a day."),
    ("monsoon", "Monsoon", "#4fa384", 2,
     "Wind reverses and the wet season out-rains the dry by 2+ mm a day."),
    ("summer_rain", "Summer rains", "#b9d68a", 1,
     "A wet summer without the wind turning round."),
    ("arrows", "Wet-season wind", "#f3eee2", 101,
     "Where the rain-bearing wind blows from in the wet season."),
)

CLASS_TABLES = {
    "seismic_hazard": SEISMIC_CLASSES + FOCAL_CLASSES,
    "tsunami_exposure": TSUNAMI_CLASSES,
    "snow_depth": SNOW_DEPTH_CLASSES,
    "snow_season": SNOW_SEASON_CLASSES,
    "monsoon": MONSOON_CLASSES,
}

SEA_FOG_RADIUS_KM = 80.0
SEA_FOG_ANOMALY_C = 0.4
CYCLONE_YEARS = 32
CYCLONE_RADIUS_KM = 250.0
HURRICANE_WIND_MS = 33.0
SNOW_DENSITY = 0.3            # seasonal pack, water depth to snow depth
SNOW_COVER_SWE_MM = 7.5       # 2.5 cm of snow at that density
LASTING_SWE_MM = 50.0


# ---------------------------------------------------------------------------
# Saved fields and geometry
# ---------------------------------------------------------------------------

_BASE_FIELDS = (
    "elevation", "land", "boundary_type", "boundary_intensity", "plate_id",
    "temp_annual", "precip_annual", "aridity", "canopy", "wind_u", "wind_v",
    "sst_anomaly", "salt_pan", "lake", "lake_regime_id", "ice_fraction",
)
SEASONAL_FIELDS = tuple(
    f"season_{season}_{kind}" for season in SEASONS
    for kind in ("temperature", "precip_raw", "wind_u", "wind_v"))

REQUIRED_FIELDS = {
    "seismic_hazard": ("elevation", "land", "boundary_type",
                       "boundary_intensity", "plate_id"),
    "tsunami_exposure": ("elevation", "land", "boundary_type",
                         "boundary_intensity"),
    "snow_depth": ("elevation", "land", "temp_annual", "precip_annual")
    + tuple(f"season_{s}_{k}" for s in SEASONS
            for k in ("temperature", "precip_raw")),
    "monsoon": ("elevation", "land", "precip_annual")
    + SEASONAL_FIELDS,
    "tropical_cyclones": ("elevation", "land") + tuple(
        f"season_{s}_{k}" for s in SEASONS
        for k in ("temperature", "pressure", "wind_u", "wind_v",
                  "precip_raw")),
    "storm_climate": ("elevation", "land", "temp_annual", "precip_annual",
                      "aridity", "canopy", "wind_u", "wind_v",
                      "sst_anomaly") + SEASONAL_FIELDS,
}
REQUIRED_FIELDS["snow_season"] = REQUIRED_FIELDS["snow_depth"]


class _Geo:
    """Cell sizes of an equirectangular grid on a sphere of this radius."""

    def __init__(self, height: int, width: int, radius_km: float):
        self.h, self.w = int(height), int(width)
        self.radius_km = float(radius_km)
        self.lat = 90.0 - (np.arange(self.h) + 0.5) * 180.0 / self.h
        self.dlat_km = math.pi * self.radius_km / self.h
        self.dlon_km = np.maximum(
            2.0 * math.pi * self.radius_km / self.w
            * np.cos(np.deg2rad(self.lat)), 1e-3)


class _PlaneGeo(_Geo):
    """Cell sizes of a frame of square cells that does not wrap (a
    continent's equal-area frame, world/frames.py ``LAEAFrame``), sampled
    ``height`` by ``width``: every cell the same size; ``lat`` each row's
    mean latitude."""

    def __init__(self, frame, height: int, width: int):
        self.h, self.w = int(height), int(width)
        self.radius_km = float(frame.radius_km)
        self.dlat_km = float(frame.cell_km) * frame.h / self.h
        self.dlon_km = np.full(self.h, float(frame.cell_km) * frame.w / self.w)
        rows = np.clip(((np.arange(self.h) + 0.5) * frame.h / self.h).astype(int), 0,
                       frame.h - 1)
        self.lat = np.nanmean(np.asarray(frame.lat_deg, dtype=float)[rows], axis=1)


def _geo_for(source, height: int, width: int, radius_km: float) -> _Geo:
    """The cell sizes of ``source``'s frame at ``height`` by ``width``: the
    world's equirectangular grid, or a continent's frame of square cells."""
    from .field_source import FieldSource, WorldFieldSource
    if isinstance(source, FieldSource) and not isinstance(source, WorldFieldSource):
        frame = source.frame
        if not frame.wraps and hasattr(frame, "cell_km"):
            return _PlaneGeo(frame, height, width)
    return _Geo(height, width, radius_km)


#: How often a storm kind is, in words, from its 0..1 storm-climate score.
#: The storm map's reading and every "Frequent storms" line use these.
STORM_WORDS = ((0.6, "frequent"), (0.35, "common"), (0.15, "occasional"))


def storm_word(value):
    """The word for one storm-climate score, or "" below occasional."""
    return next((word for floor, word in STORM_WORDS if value >= floor), "")


def _document(where, name: str) -> str:
    """A side document of a saved world folder or of a field source."""
    from .field_source import FieldSource
    if isinstance(where, FieldSource):
        return where.path(name)
    return os.path.join(where, name)


def _radius_km(where) -> float:
    try:
        with open(_document(where, "world_config.json"),
                  encoding="utf-8") as handle:
            return float((json.load(handle) or {}).get("radius_km") or 6371.0)
    except (OSError, TypeError, ValueError):
        return 6371.0


def _config(where):
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(_document(where, "world_config.json"), {}) or {})
    return cfg


_INPUTS = _BASE_FIELDS + SEASONAL_FIELDS + tuple(f"season_{s}_pressure" for s in SEASONS)


def _read_fields(source) -> Dict[str, np.ndarray]:
    """The hazard inputs a field source has."""
    data = source.fields(_INPUTS)
    out: Dict[str, np.ndarray] = {}
    for name in _INPUTS:
        if name in data.files:
            out[name] = np.asarray(data[name])
    return out


@lru_cache(maxsize=2)
def _fields_cached(world_dir: str, stamp: tuple) -> Dict[str, np.ndarray]:
    del stamp
    from .field_source import WorldFieldSource
    return _read_fields(WorldFieldSource(world_dir))


def _fields(world_dir: str) -> Dict[str, np.ndarray]:
    real = os.path.realpath(world_dir)
    return _fields_cached(real, saved_world_stamp(real))


def _source_fields(source) -> Dict[str, np.ndarray]:
    """A field source's hazard inputs; a saved world's are read once."""
    from .field_source import WorldFieldSource
    if isinstance(source, WorldFieldSource):
        return _fields(source.world_dir)
    return _read_fields(source)


def _world_or_source(source, product, compute):
    """A hazard product of a field source: a saved world's through its
    cached reader (``product``), any other source computed directly."""
    from .field_source import WorldFieldSource
    if isinstance(source, WorldFieldSource):
        return product(source.world_dir)
    return compute(source)


def available(fields: Iterable[str], view_id: str) -> bool:
    return set(REQUIRED_FIELDS[view_id]).issubset(set(fields))


def _block(values: np.ndarray, factor: int, how: str = "mean") -> np.ndarray:
    h, w = values.shape
    h2, w2 = h // factor, w // factor
    view = np.asarray(values[:h2 * factor, :w2 * factor], dtype=float).reshape(
        h2, factor, w2, factor)
    if how == "max":
        return view.max(axis=(1, 3))
    return view.mean(axis=(1, 3))


def _resize(values: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    from .koppen import _resize_continuous
    return _resize_continuous(np.asarray(values, dtype=float), shape)


def _box_radii(radius_km: float, geo: _Geo):
    ry = max(1, int(round(radius_km / geo.dlat_km)))
    rx = np.clip(np.rint(radius_km / geo.dlon_km), 1, max(1, geo.w // 2 - 1)).astype(int)
    return ry, rx


def _box(field: np.ndarray, radius_km: float, geo: _Geo,
         passes: int = 2) -> np.ndarray:
    """Box blur of a given ground radius; longitude wraps, rows widen poleward."""
    out = np.asarray(field, dtype=float)
    h, w = out.shape
    ry, rx = _box_radii(radius_km, geo)
    reach = int(rx.max())
    cols = np.arange(w)
    hi = cols[None, :] + reach + rx[:, None] + 1
    lo = cols[None, :] + reach - rx[:, None]
    width = (2 * rx + 1).astype(float)[:, None]
    for _ in range(passes):
        padded = np.pad(out, ((ry, ry), (0, 0)), mode="edge")
        cs = np.vstack([np.zeros((1, w)), np.cumsum(padded, axis=0)])
        out = (cs[2 * ry + 1:] - cs[:-2 * ry - 1]) / float(2 * ry + 1)
        padded = np.concatenate([out[:, -reach:], out, out[:, :reach]], axis=1)
        cs = np.hstack([np.zeros((h, 1)), np.cumsum(padded, axis=1)])
        out = (np.take_along_axis(cs, hi, 1)
               - np.take_along_axis(cs, lo, 1)) / width
    return out


def _line_gain(radius_km: float, geo: _Geo) -> float:
    """What a two-cell seam line reads after `_box`, so a seam scores ~1."""
    ry = max(1, int(round(radius_km / geo.dlat_km)))
    return (2 * ry + 1) / 2.0


def _neighbours(values: np.ndarray) -> np.ndarray:
    """N, NE, E, SE, S, SW, W, NW; longitude wraps, poles repeat their row."""
    north = np.vstack([values[:1], values[:-1]])
    south = np.vstack([values[1:], values[-1:]])
    return np.stack([
        north, np.roll(north, -1, axis=1), np.roll(values, -1, axis=1),
        np.roll(south, -1, axis=1), south, np.roll(south, 1, axis=1),
        np.roll(values, 1, axis=1), np.roll(north, 1, axis=1),
    ])


def _coast_ring(mask: np.ndarray) -> np.ndarray:
    """Cells of `mask` that touch a cell outside it."""
    return mask & (_neighbours(mask.astype(np.int8)).min(axis=0) == 0)


def _season_rates(fields: Dict[str, np.ndarray], where,
                  shape: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Seasonal temperature and rainfall (mm/year rate) on `shape`.

    The saved seasonal rainfall is the solver's relative sample; scaled so the
    season-weighted mean is the cell's annual rainfall, as Köppen and the
    Agricultural calendar read it. Bounded sampling cannot invent negative rain.
    The seasons are half-resolution box means: on the land grid each is the
    seasons' one shared reading, the frame with the annual mean's fine detail
    (decision_maps.growing_season_temperatures), as the Agricultural calendar
    and Köppen read them; on the frames' own grid they are read as they are.
    """
    from . import koppen
    from .field_source import FieldSource, WorldFieldSource
    from .seasonal_rainfall import precip_rates, season_weights
    from .grid_sampling import linear_grid
    from .decision_maps import growing_season_temperatures
    if isinstance(where, FieldSource) and not isinstance(where, WorldFieldSource):
        orbit_weights = koppen.season_weights_from(where)
    else:
        orbit_weights = koppen._season_weights(getattr(where, "world_dir", where))
    weights = season_weights(orbit_weights)
    temperature = np.stack(growing_season_temperatures(fields, shape))
    raw = np.stack([
        linear_grid(fields[f"season_{s}_precip_raw"], shape)
        for s in SEASONS])
    annual = linear_grid(fields["precip_annual"], shape)
    return temperature, precip_rates(raw, annual, weights), weights


# ---------------------------------------------------------------------------
# Seismic hazard and earthquake belts
# ---------------------------------------------------------------------------

def _seam_normals(plate: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Unit east/north direction from each seam cell toward the other plate."""
    differs = _neighbours(plate) != plate[None]
    off_e = np.array([0, 1, 1, 1, 0, -1, -1, -1], dtype=float)
    off_n = np.array([1, 1, 0, -1, -1, -1, 0, 1], dtype=float)
    count = np.maximum(differs.sum(axis=0), 1)
    east = (differs * off_e[:, None, None]).sum(axis=0) / count
    north = (differs * off_n[:, None, None]).sum(axis=0) / count
    size = np.hypot(east, north)
    ok = size > 1e-9
    return (np.where(ok, east / np.maximum(size, 1e-9), 0.0),
            np.where(ok, north / np.maximum(size, 1e-9), 0.0))


def _offset_cells(rows: np.ndarray, cols: np.ndarray, east_km, north_km,
                  geo: _Geo) -> Tuple[np.ndarray, np.ndarray]:
    target_rows = np.clip(np.rint(rows - np.asarray(north_km) / geo.dlat_km),
                          0, geo.h - 1).astype(int)
    target_cols = np.rint(cols + np.asarray(east_km)
                          / geo.dlon_km[rows]).astype(int) % geo.w
    return target_rows, target_cols


@lru_cache(maxsize=4)
def _seismic_cached(world_dir: str, stamp: tuple) -> Dict[str, Any]:
    del stamp
    from .field_source import WorldFieldSource
    return seismic_from(WorldFieldSource(world_dir))


def seismic_from(source) -> Dict[str, Any]:
    """Seismic hazard classes and focal zones on a field source's frame."""
    fields = _source_fields(source)
    elevation_full = np.asarray(fields["elevation"], dtype=float)
    full_shape = elevation_full.shape
    factor = 2 if full_shape[0] % 2 == 0 and full_shape[1] % 2 == 0 else 1
    kind_full = np.asarray(fields["boundary_type"], dtype=np.int16)
    intensity_full = np.clip(
        np.asarray(fields["boundary_intensity"], dtype=float), 0.0, 1.2)
    # Work at half resolution: seismic belts are hundreds of km wide, and a
    # 50 km cell is plenty to draw them; the score is upsampled smoothly.
    if factor > 1:
        kind = kind_full[::factor, ::factor].copy()
        # Keep every seam cell the block holds; a seam is one or two cells.
        for dr in range(factor):
            for dc in range(factor):
                sample = kind_full[dr::factor, dc::factor]
                kind = np.where(kind == NONE, sample, kind)
        intensity = _block(intensity_full, factor, "max")
        plate = np.asarray(fields["plate_id"])[::factor, ::factor]
        elevation = _block(elevation_full, factor)
    else:
        kind, intensity = kind_full, intensity_full
        plate = np.asarray(fields["plate_id"])
        elevation = elevation_full
    geo = _geo_for(source, kind.shape[0], kind.shape[1], _radius_km(source))
    rate = 0.4 + 0.6 * np.clip(intensity, 0.0, 1.0)

    # Which side of a subduction or arc seam overrides: the side that stands
    # higher a couple of hundred km back from the seam (the arc, the coastal
    # range or the continent), against the deep sea floor on the other.
    convergent = (kind == SUBDUCT) | (kind == ARC)
    east, north = _seam_normals(plate)
    rows, cols = np.nonzero(convergent)
    smooth = _box(elevation, 120.0, geo, passes=1)
    own_r, own_c = _offset_cells(rows, cols, -east[rows, cols] * 220.0,
                                 -north[rows, cols] * 220.0, geo)
    far_r, far_c = _offset_cells(rows, cols, east[rows, cols] * 220.0,
                                 north[rows, cols] * 220.0, geo)
    # Unit direction from each convergent seam cell toward the overriding
    # side, whichever plate the cell itself was drawn on.
    toward = np.where(smooth[own_r, own_c] > smooth[far_r, far_c], -1.0, 1.0)
    inland_e = np.zeros(kind.shape)
    inland_n = np.zeros(kind.shape)
    inland_e[rows, cols] = toward * east[rows, cols]
    inland_n[rows, cols] = toward * north[rows, cols]

    def seam(mask, radius_km):
        return np.clip(_box(np.where(mask, rate, 0.0), radius_km, geo)
                       * _line_gain(radius_km, geo), 0.0, 1.2)

    # The band behind the trench: each convergent seam cell lends its rate
    # to a point 150 km into the overriding side, spread over the belt.
    band_source = np.zeros(kind.shape)
    if rows.size:
        inland_r, inland_c = _offset_cells(
            rows, cols, inland_e[rows, cols] * 150.0,
            inland_n[rows, cols] * 150.0, geo)
        np.maximum.at(band_source, (inland_r, inland_c), rate[rows, cols])
    band = np.clip(_box(band_source, 150.0, geo) * _line_gain(150.0, geo)
                   * 0.9, 0.0, 1.2)

    contributions = (
        (1.0, band),
        (0.9, seam(kind == SUBDUCT, 70.0)),
        (0.85, seam(kind == ARC, 70.0)),
        (0.95, seam(kind == COLLIDE, 220.0)),
        (0.75, seam(kind == TRANSFORM, 80.0)),
        (0.5, seam(kind == RIFT, 110.0)),
        (0.3, seam(kind == RIDGE, 50.0)),
    )
    quiet = np.ones(kind.shape)
    for weight, part in contributions:
        quiet *= 1.0 - np.clip(weight * part, 0.0, 0.98)
    score = 1.0 - quiet
    score_full = np.clip(_resize(score, full_shape), 0.0, 1.0)
    classes = np.zeros(full_shape, dtype=np.int16)
    for threshold, value in ((0.08, 1), (0.22, 2), (0.45, 3), (0.70, 4)):
        classes[score_full >= threshold] = value
    foci = _focal_zones(kind, rate, inland_e, inland_n, geo)
    return {"score": score_full, "classes": classes, "foci": foci,
            "geo": geo, "kind": kind, "factor": factor}


def _focal_zones(kind, rate, inland_e, inland_n,
                 geo: _Geo) -> List[Dict[str, Any]]:
    """A few representative focal zones per seam, strongest first.

    Candidates are seam cells, taken greedily by rate times seam weight with
    at least 900 km between picks. Behind a subduction or arc seam the zones
    deepen toward the overriding side: intermediate 250 km in, deep 550 km
    in on fast seams only, roughly a 45-degree slab.
    """
    weights = {COLLIDE: 0.95, SUBDUCT: 1.0, ARC: 0.9, TRANSFORM: 0.75,
               RIFT: 0.5, RIDGE: 0.3}
    candidate = np.isin(kind, tuple(weights))
    rows, cols = np.nonzero(candidate)
    if not rows.size:
        return []
    weight = np.array([weights[int(k)] for k in kind[rows, cols]])
    priority = weight * rate[rows, cols]
    order = np.lexsort((cols, rows, -priority))
    lat = np.deg2rad(geo.lat[rows])
    lon = np.deg2rad((cols + 0.5) / geo.w * 360.0 - 180.0)
    xyz = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                    np.sin(lat)], axis=1)
    spacing = math.cos(900.0 / geo.radius_km)
    picked: List[int] = []
    for index in order:
        if picked and float(np.max(xyz[picked] @ xyz[index])) > spacing:
            continue
        picked.append(int(index))
        if len(picked) >= 72:
            break
    foci = []
    for index in picked:
        row, col = int(rows[index]), int(cols[index])
        seam_kind = int(kind[row, col])
        strength = float(rate[row, col])
        base = {"seam": SEAM_NAMES[seam_kind], "strength": round(strength, 3)}
        foci.append({**base, "row": row, "col": col,
                     "depth": "focus_shallow"})
        if seam_kind in (SUBDUCT, ARC):
            for distance, depth, floor in ((250.0, "focus_intermediate", 0.0),
                                           (550.0, "focus_deep", 0.75)):
                if strength < floor:
                    continue
                r, c = _offset_cells(
                    np.array([row]), np.array([col]),
                    inland_e[row, col] * distance,
                    inland_n[row, col] * distance, geo)
                foci.append({**base, "row": int(r[0]), "col": int(c[0]),
                             "depth": depth})
    return foci


def seismic(world_dir: str) -> Dict[str, Any]:
    real = os.path.realpath(world_dir)
    return _seismic_cached(real, saved_world_stamp(real))


# ---------------------------------------------------------------------------
# Tsunami exposure
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _tsunami_cached(world_dir: str, stamp: tuple) -> Dict[str, Any]:
    del stamp
    from .field_source import WorldFieldSource
    return tsunami_from(WorldFieldSource(world_dir))


def tsunami_from(source) -> Dict[str, Any]:
    """Tsunami exposure classes on a field source's frame."""
    fields = _source_fields(source)
    elevation = np.asarray(fields["elevation"], dtype=float)
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    kind = np.asarray(fields["boundary_type"], dtype=np.int16)
    intensity = np.clip(np.asarray(fields["boundary_intensity"], dtype=float),
                        0.0, 1.0)
    geo_full = _geo_for(source, shape[0], shape[1], _radius_km(source))
    sea_share = _box((~land).astype(float), 90.0, geo_full, passes=1)
    seeds = ((kind == SUBDUCT) | (kind == ARC)) & (sea_share > 0.3)

    # Spread the source strength over open water at quarter resolution:
    # strength falls by e every 1,600 km of sea and land blocks it.
    factor = 4 if shape[0] % 4 == 0 and shape[1] % 4 == 0 else 1
    sea = _block((~land).astype(float), factor) > 0.5
    strength = _block(np.where(seeds, 0.45 + 0.55 * intensity, 0.0),
                      factor, "max")
    geo = _geo_for(source, sea.shape[0], sea.shape[1], geo_full.radius_km)
    potential = np.where(sea | (strength > 0), strength, 0.0)
    passable = sea | (strength > 0)
    steps = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1),
                   (-1, -1), (-1, 1), (1, -1), (1, 1)):
        source_rows = np.clip(np.arange(geo.h) + dr, 0, geo.h - 1)
        dy = geo.dlat_km * abs(dr)
        dx = geo.dlon_km[source_rows] * abs(dc)
        decay = np.exp(-np.hypot(dx, dy) / 1600.0)[:, None]
        steps.append((dr, dc, decay))
    for _ in range(400):
        best = potential
        for dr, dc, decay in steps:
            shifted = np.roll(potential, -dc, axis=1)
            if dr:
                shifted = np.vstack([shifted[:1], shifted[:-1]]) if dr < 0 \
                    else np.vstack([shifted[1:], shifted[-1:]])
            best = np.maximum(best, shifted * decay)
        best = np.where(passable, best, 0.0)
        if np.array_equal(best, potential):
            break
        potential = best
    reach = np.clip(_resize(potential, shape), 0.0, 1.0)
    # A coast cell takes the strongest water beside it.
    sea_reach = np.where(land, 0.0, reach)
    beside = _neighbours(sea_reach).max(axis=0)
    coast_land = _coast_ring(land)
    coast_sea = _coast_ring(~land)
    # How low the coast lies: the 26 km cell mean of a delta or barrier coast
    # is a few metres; a cliffed coast stands hundreds of metres up.
    lowness = np.clip((260.0 - np.maximum(elevation, 0.0)) / 240.0, 0.15, 1.0)
    exposure = np.where(coast_land, beside * lowness, 0.0)
    # Drawn as a band two cells either side of the shoreline, so a coast
    # reads at book size; the class is the coast's own.
    band = coast_land | coast_sea
    for _ in range(2):
        band = band | (_neighbours(band.astype(np.int8)).max(axis=0) > 0)
    for _ in range(3):
        exposure = np.where(band & (exposure <= 0.0),
                            _neighbours(exposure).max(axis=0), exposure)
    exposure = np.where(band, exposure, 0.0)
    classes = np.zeros(shape, dtype=np.int16)
    for threshold, value in ((0.15, 1), (0.32, 2), (0.55, 3)):
        classes[exposure >= threshold] = value
    seam = seeds & ~land
    seam = seam | ((_neighbours(seam.astype(np.int8)).max(axis=0) > 0)
                   & ~land)
    classes[seam] = 9
    return {"classes": classes, "exposure": exposure, "reach": reach}


def tsunami(world_dir: str) -> Dict[str, Any]:
    real = os.path.realpath(world_dir)
    return _tsunami_cached(real, saved_world_stamp(real))


# ---------------------------------------------------------------------------
# Snow
# ---------------------------------------------------------------------------

def _monthly(temperature: np.ndarray, precip: np.ndarray,
             weights: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Twelve steps between four seasons centred on their quarters."""
    rows_t, rows_p, rows_w = [], [], []
    for month in range(12):
        low, third = divmod(month, 3)
        high, share = (low + 1) % 4, third / 3.0
        rows_t.append(temperature[low] * (1.0 - share)
                      + temperature[high] * share)
        rows_p.append(precip[low] * (1.0 - share) + precip[high] * share)
        rows_w.append(weights[low] * (1.0 - share) + weights[high] * share)
    w = np.asarray(rows_w, dtype=float)
    return np.stack(rows_t), np.stack(rows_p), w / max(float(w.sum()), 1e-9)


def snow_cycle(temperature: np.ndarray, precip_rate: np.ndarray,
               weights: np.ndarray, *, melt_base_c: float,
               melt_factor: float, year_days: float,
               cycles: int = 6) -> Tuple[np.ndarray, np.ndarray]:
    """Replay the hydrology snow store; return mid-season and end-season SWE.

    The same rule ``Hydrology`` runs: the share of precipitation that falls as
    snow ramps from none at 2 °C to all at -4 °C, and a degree-day melt above
    the base temperature empties the pack. The store is spun up to a steady
    climatological year, then each season's pack is read halfway through the
    season (the mean of before and after its melt) and at its end.
    """
    snow = np.zeros(temperature.shape[1:], dtype=float)
    middle = np.zeros(temperature.shape, dtype=float)
    end = np.zeros(temperature.shape, dtype=float)
    for cycle in range(cycles):
        for index, weight in enumerate(weights):
            t = temperature[index]
            depth = np.maximum(precip_rate[index], 0.0) * weight
            snow = snow + depth * np.clip((2.0 - t) / 6.0, 0.0, 1.0)
            before = snow
            melt = np.minimum(snow, np.maximum(t - melt_base_c, 0.0)
                              * melt_factor * year_days * weight)
            snow = np.minimum(snow - melt, 20000.0)
            if cycle == cycles - 1:
                middle[index] = 0.5 * (before + snow)
                end[index] = snow
    return middle, end


@lru_cache(maxsize=4)
def _snow_cached(world_dir: str, stamp: tuple) -> Dict[str, Any]:
    del stamp
    from .field_source import WorldFieldSource
    return snow_from(WorldFieldSource(world_dir))


def snow_from(source) -> Dict[str, Any]:
    """Snow depth and season classes on a field source's frame."""
    fields = _source_fields(source)
    from .seasonal_inputs import validate_seasonal_fields
    validate_seasonal_fields(fields, REQUIRED_FIELDS["snow_depth"])
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    # The seasonal frames are saved at half resolution; each season keeps its
    # own departure from the annual mean at the frame's scale and takes the
    # fine detail from the annual mean, saved on the land grid with every
    # ridge in it. The snow map read them so first; it is now the one reading
    # every season reader makes (seasonal_temperature.py).
    temperature, precip, weights = _season_rates(fields, source, shape)
    cfg = _config(source)
    # Step the store month by month: the four solved seasons are centred on
    # their quarters of the year, and each month between two of them takes
    # the straight line between their temperature and rainfall (the way the
    # Köppen months are read). Only land holds a snowpack, so only land runs.
    monthly_t, monthly_p, monthly_w = _monthly(
        temperature[:, land], precip[:, land], weights)
    middle_land, end_land = snow_cycle(
        monthly_t, monthly_p, monthly_w,
        melt_base_c=float(getattr(cfg, "snowmelt_base_temperature_c", 0.0)),
        melt_factor=float(getattr(cfg, "snowmelt_factor_mm_c_day", 3.0)),
        year_days=float(getattr(cfg, "year_length_days", 365.25)),
        cycles=4)
    peak_cm = np.zeros(shape)
    peak_cm[land] = middle_land.max(axis=0) / 10.0 / SNOW_DENSITY
    lasting = np.zeros(shape, dtype=bool)
    lasting[land] = end_land.min(axis=0) >= LASTING_SWE_MM
    months = np.zeros(shape, dtype=np.int16)
    months[land] = (middle_land >= SNOW_COVER_SWE_MM).sum(axis=0)
    months[lasting] = 12
    depth_class = np.zeros(shape, dtype=np.int16)
    some = land & (peak_cm >= 0.5)
    bins = np.digitize(peak_cm, SNOW_DEPTH_BOUNDS_CM[1:], right=False) + 1
    depth_class[some] = bins[some]
    depth_class[lasting] = 9
    season_class = np.zeros(shape, dtype=np.int16)
    for low, high, value in ((1, 2, 1), (3, 4, 2), (5, 6, 3), (7, 8, 4),
                             (9, 11, 5), (12, 12, 6)):
        season_class[land & (months >= low) & (months <= high)] = value
    return {"peak_cm": np.where(land, peak_cm, 0.0), "months": months,
            "depth_class": depth_class, "season_class": season_class,
            "lasting": lasting}


def snow(world_dir: str) -> Dict[str, Any]:
    real = os.path.realpath(world_dir)
    return _snow_cached(real, saved_world_stamp(real))


# ---------------------------------------------------------------------------
# Monsoon
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _monsoon_cached(world_dir: str, stamp: tuple) -> Dict[str, Any]:
    del stamp
    from .field_source import WorldFieldSource
    return monsoon_from(WorldFieldSource(world_dir))


def monsoon_from(source) -> Dict[str, Any]:
    """Monsoon classes and wet-season winds on a field source's frame."""
    fields = _source_fields(source)
    from .seasonal_inputs import validate_seasonal_fields
    validate_seasonal_fields(fields, REQUIRED_FIELDS["monsoon"])
    from .grid_sampling import linear_grid, overlapping_mask
    seasonal_shape = np.asarray(fields["season_midwinter_temperature"]).shape
    temperature, precip, weights = _season_rates(fields, source, seasonal_shape)
    u = np.stack([np.asarray(fields[f"season_{s}_wind_u"], dtype=float)
                  for s in SEASONS])
    v = np.stack([np.asarray(fields[f"season_{s}_wind_v"], dtype=float)
                  for s in SEASONS])
    # Local summer is the warmer solstice season, so both hemispheres and any
    # obliquity read the same way.
    north_summer = temperature[2] >= temperature[0]
    summer = np.where(north_summer, 2, 0)
    winter = 2 - summer
    take = lambda stack, index: np.take_along_axis(stack, index[None], 0)[0]
    p_summer, p_winter = take(precip, summer), take(precip, winter)
    year_days = float(_config(source).year_length_days)
    swing = (p_summer - p_winter) / year_days        # mm per local day
    annual_mm = np.maximum(np.tensordot(weights, precip, axes=(0, 0)), 1e-9)
    # The summer half: the two warmest of the four seasons.
    order = np.argsort(temperature, axis=0)
    warm = np.zeros(seasonal_shape)
    for rank in (2, 3):
        index = order[rank]
        warm += take(precip, index) * weights[index]
    share = warm / annual_mm
    us, vs = take(u, summer), take(v, summer)
    uw, vw = take(u, winter), take(v, winter)
    speed_s, speed_w = np.hypot(us, vs), np.hypot(uw, vw)
    cosine = (us * uw + vs * vw) / np.maximum(speed_s * speed_w, 1e-9)
    reversal = (cosine <= math.cos(math.radians(120.0))) & (
        np.maximum(speed_s, speed_w) >= 3.0)
    wet = (swing >= 2.0) & (share >= 0.55)
    land_full = np.asarray(fields["land"], dtype=bool)
    shape = land_full.shape
    # A monsoon is a land climate: over open sea the same swing is only the
    # rain belt's yearly march, which would paint every tropical ocean.
    land = overlapping_mask(land_full, seasonal_shape)
    classes = np.zeros(seasonal_shape, dtype=np.int16)
    classes[wet & ~reversal & land] = 1
    classes[wet & reversal & land] = 2
    classes[wet & reversal & land & (swing >= 5.0)] = 3
    # The wet-season wind is drawn over monsoon land and the seas that feed
    # it, up to 500 km out.
    geo = _Geo(seasonal_shape[0], seasonal_shape[1], _radius_km(source))
    arrow_zone = _box((classes >= 2).astype(float), 250.0, geo) > 0.02
    # The painted classes are read from the same measures resampled smoothly
    # to the saved grid, so their edges follow the coast rather than blocks.
    swing_f, share_f = linear_grid(swing, shape), linear_grid(share, shape)
    cosine_f = linear_grid(cosine, shape)
    speed_f = linear_grid(np.maximum(speed_s, speed_w), shape)
    reversal_f = (cosine_f <= math.cos(math.radians(120.0))) & (speed_f >= 3.0)
    wet_f = (swing_f >= 2.0) & (share_f >= 0.55)
    full = np.zeros(shape, dtype=np.int16)
    full[wet_f & ~reversal_f & land_full] = 1
    full[wet_f & reversal_f & land_full] = 2
    full[wet_f & reversal_f & land_full & (swing_f >= 5.0)] = 3
    return {"classes": full, "native": classes, "swing": swing,
            "share": share, "reversal": reversal, "summer_u": us,
            "summer_v": vs, "north_summer": north_summer,
            "grid_swing": swing_f, "grid_share": share_f,
            "grid_cosine": cosine_f, "grid_speed": speed_f,
            "grid_summer_u": linear_grid(us, shape),
            "grid_summer_v": linear_grid(vs, shape),
            "year_length_days": year_days, "arrow_zone": arrow_zone}


def monsoon(world_dir: str) -> Dict[str, Any]:
    real = os.path.realpath(world_dir)
    return _monsoon_cached(real, saved_world_stamp(real))


# ---------------------------------------------------------------------------
# Storms & fog
# ---------------------------------------------------------------------------

STORM_VARIANTS = ("thunderstorms", "tornadoes", "dust", "blizzards", "fog")
STORM_NAMES = {"thunderstorms": "Thunderstorms", "tornadoes": "Tornadoes",
               "dust": "Dust storms", "blizzards": "Blizzards", "fog": "Fog"}


@lru_cache(maxsize=4)
def _storms_cached(world_dir: str, stamp: tuple) -> Dict[str, np.ndarray]:
    del stamp
    from .field_source import WorldFieldSource
    return storms_from(WorldFieldSource(world_dir))


def storms_from(source) -> Dict[str, np.ndarray]:
    """Storm and fog likelihoods on a field source's frame."""
    fields = _source_fields(source)
    from .seasonal_inputs import validate_seasonal_fields
    validate_seasonal_fields(fields, REQUIRED_FIELDS["storm_climate"])
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    elevation = np.asarray(fields["elevation"], dtype=float)
    geo = _Geo(shape[0], shape[1], _radius_km(source))
    temperature, precip, weights = _season_rates(fields, source, shape)
    wind = np.stack([np.hypot(
        _resize(fields[f"season_{s}_wind_u"], shape),
        _resize(fields[f"season_{s}_wind_v"], shape)) for s in SEASONS])
    order = np.argsort(temperature, axis=0)
    take = lambda stack, index: np.take_along_axis(stack, index[None], 0)[0]
    warmest, coldest = order[3], order[0]
    t_warm, t_cold = take(temperature, warmest), take(temperature, coldest)
    p_warm, p_cold = take(precip, warmest), take(precip, coldest)
    w_cold = take(wind, coldest)
    latitude = np.abs(geo.lat)[:, None]
    canopy = np.clip(np.asarray(fields["canopy"], dtype=float), 0.0, 1.0)
    aridity = np.asarray(fields["aridity"], dtype=float)
    relief = np.sqrt(np.maximum(
        _box(elevation ** 2, 60.0, geo, 1) - _box(elevation, 60.0, geo, 1) ** 2,
        0.0))

    # Thunderstorms: heat and moisture together, over land, where nearly all
    # lightning strikes. Read season by season, so the wet season counts wherever it falls and
    # nothing jumps where the hemispheres swap their summers.
    convective = (np.clip(precip / 3000.0, 0.0, 1.0) ** 0.75
                  * np.clip((temperature - 14.0) / 14.0, 0.0, 1.0))
    thunder = np.where(land, convective.max(axis=0), 0.0)

    # Tornado-prone plains: flat mid-latitude land with a warm, humid spring
    # and high or desert ground upwind to put dry air over the moist layer.
    spring_t = 0.5 * (temperature[1] + temperature[3])
    spring_p = 0.5 * (precip[1] + precip[3])
    band = (np.clip((latitude - 22.0) / 8.0, 0.0, 1.0)
            * np.clip((52.0 - latitude) / 8.0, 0.0, 1.0))
    flat = np.clip((350.0 - relief) / 250.0, 0.0, 1.0) * (elevation < 1500.0)
    # Humid enough to feed storms, short of the rainforest: the belt between
    # the moist lowlands and the dry interior.
    warm_humid = (np.clip((spring_t - 8.0) / 8.0, 0.0, 1.0)
                  * np.clip((spring_p - 120.0) / 380.0, 0.0, 1.0)
                  * np.clip((aridity - 0.5) / 0.5, 0.0, 1.0)
                  * np.clip((4.0 - aridity) / 2.0, 0.0, 1.0))
    u = np.asarray(fields["wind_u"], dtype=float)
    v = np.asarray(fields["wind_v"], dtype=float)
    speed = np.maximum(np.hypot(u, v), 1e-6)
    dry_source = (elevation > 1200.0) | (land & (aridity < 0.5))
    highland = _box(dry_source.astype(float), 250.0, geo, 1)
    upwind = np.zeros(shape)
    for distance in (400.0, 800.0, 1200.0):
        rows = np.arange(shape[0])[:, None].repeat(shape[1], axis=1)
        cols = np.arange(shape[1])[None, :].repeat(shape[0], axis=0)
        r, c = _offset_cells(rows, cols, -u / speed * distance,
                             -v / speed * distance, geo)
        upwind = np.maximum(upwind, highland[r, c])
    tornado = np.where(land, band * flat * warm_humid
                       * np.clip(upwind * 3.0, 0.0, 1.0), 0.0)

    # Dust and sandstorms: dry, bare, windy ground; dry lake beds and closed
    # basins are the great dust sources.
    windiest = wind.max(axis=0)
    dry = np.clip((0.7 - aridity) / 0.6, 0.0, 1.0)
    bare = 1.0 - canopy
    windy = np.clip((windiest - 2.5) / 7.0, 0.0, 1.0)
    pans = np.array(fields.get("salt_pan", np.zeros(shape)), dtype=bool, copy=True)
    if "lake_regime_id" in fields:
        pans |= np.asarray(fields["lake_regime_id"]) == 5
    standing_lake = np.asarray(fields.get("lake", np.zeros(shape)), dtype=bool)
    if "lake_regime_id" in fields:
        standing_lake = standing_lake | np.isin(fields["lake_regime_id"], (1, 2, 3, 4))
    pans &= ~standing_lake
    pan_source = _box(pans.astype(float), 150.0, geo, 1)
    dust = np.where(land & ~standing_lake, dry * bare * (0.25 + 0.75 * windy)
                    * (1.0 + 1.5 * np.clip(pan_source * 4.0, 0.0, 1.0)), 0.0)
    dust = np.clip(dust, 0.0, 1.0)

    # Blizzards: strong cold-season wind over open ground with snow to carry,
    # falling or already lying (the replayed snow season).
    snow_rate = p_cold * np.clip((2.0 - t_cold) / 6.0, 0.0, 1.0)
    lying = np.clip(_world_or_source(source, snow, snow_from)["months"] / 5.0, 0.0, 1.0)
    snow_supply = np.maximum(np.clip(snow_rate / 500.0, 0.0, 1.0) ** 0.7,
                             lying * 0.8)
    blizzard = np.where(
        land,
        snow_supply * np.clip((w_cold - 2.5) / 6.0, 0.0, 1.0)
        * (1.0 - 0.6 * canopy) * np.clip((-t_cold - 1.0) / 6.0, 0.0, 1.0),
        0.0)

    # Fog: warm air over cold upwelled water on a coast, and still, humid
    # valley floors in the cool season.
    # Sea fog is a coastal thing: water at least 0.4 C colder than its
    # latitude (the cold current or upwelling the marine zones call out),
    # within about 300 km of land, under warm-season air.
    anomaly = np.asarray(fields["sst_anomaly"], dtype=float)
    land_near = _box(land.astype(float), 150.0, geo, 1) > 0.01
    cold_water = np.where(land | ~land_near, 0.0,
                          np.clip((-anomaly - SEA_FOG_ANOMALY_C) / 1.1, 0.0, 1.0))
    coast_reach = _box(cold_water, SEA_FOG_RADIUS_KM, geo, 1) * 2.0
    near_sea = _box((~land).astype(float), 100.0, geo, 1)
    sea_fog = (np.clip(coast_reach, 0.0, 1.0)
               * np.clip(near_sea * 2.5, 0.0, 1.0)
               * np.clip((t_warm - 8.0) / 10.0, 0.0, 1.0))
    floor = _box(elevation, 80.0, geo, 1) - elevation
    valley = np.clip(floor / 120.0, 0.0, 1.0)
    calm = np.clip((5.0 - np.hypot(u, v)) / 3.0, 0.0, 1.0)
    humid = np.clip((aridity - 0.7) / 0.8, 0.0, 1.0)
    cool = (np.clip((t_cold + 6.0) / 6.0, 0.0, 1.0)
            * np.clip((14.0 - t_cold) / 6.0, 0.0, 1.0))
    valley_fog = np.where(land, (0.4 + 0.6 * valley) * calm * humid * cool, 0.0)
    fog = np.clip(np.maximum(sea_fog, valley_fog), 0.0, 1.0)
    return {
        "thunderstorms": np.clip(thunder, 0.0, 1.0).astype(np.float32),
        "tornadoes": np.clip(tornado, 0.0, 1.0).astype(np.float32),
        "dust": dust.astype(np.float32),
        "blizzards": np.clip(blizzard, 0.0, 1.0).astype(np.float32),
        "fog": fog.astype(np.float32),
    }


def storms(world_dir: str) -> Dict[str, np.ndarray]:
    real = os.path.realpath(world_dir)
    return _storms_cached(real, saved_world_stamp(real))


# ---------------------------------------------------------------------------
# Tropical cyclones
# ---------------------------------------------------------------------------

# load_year, the planet's rotation and the author's weather options.
_CYCLONE_CACHE = "cyclone-passages"
_CYCLONE_INPUTS = ("world_data.npz", "world_config.json", "orbital_forcing.json", "weather_sheet.json")


@lru_cache(maxsize=4)
def _cyclones_cached(world_dir: str, stamp: tuple) -> Dict[str, np.ndarray]:
    from .kept_answers import read_input_arrays

    saved = read_input_arrays(world_dir, _CYCLONE_CACHE, _CYCLONE_INPUTS)
    if saved is None:
        return _draw_cyclones(world_dir)
    return {**saved, "years": int(saved["years"])}


def keep_cyclones(world_dir: str) -> None:
    """Prime the session and keep the grids under the warm-up's document lock."""
    from .kept_answers import arrays_held, kept_arrays

    if arrays_held(world_dir, _CYCLONE_CACHE, inputs=_CYCLONE_INPUTS):
        cyclones(world_dir)
    else:
        kept_arrays(world_dir, _CYCLONE_CACHE, lambda: cyclones(world_dir),
                    inputs=_CYCLONE_INPUTS)


def _draw_cyclones(world_dir: str) -> Dict[str, Any]:
    from .config import rotation_sign
    from .weather_events import (
        DayClock, _area_weights, _expected_counts, _genesis_potential, _genesis_windows,
        _latlon_of, _trace_cyclone, _window_days, normalise_option, storm_room)
    from .weather_sheet import resolve_weather_options
    from .weather_year import load_year

    year = load_year(world_dir)
    cfg = _config(world_dir)
    spin = rotation_sign(cfg)
    options = resolve_weather_options(world_dir)
    frequency = normalise_option("frequency", options["frequency"])
    intensity = normalise_option("intensity", options["intensity"])
    variability = normalise_option("variability", options["variability"])
    clock = DayClock(year)
    year_days = clock.year_days
    weights = _area_weights(year)
    windows = _genesis_windows(year, clock, 0.0, weights)
    # A larger world draws its many storms over fewer years, a smaller one its
    # few over the same: the passages are counted per decade either way.
    room = storm_room(year)
    expected, _fronts, _c, _f = _expected_counts(windows, year_days, frequency, room)
    years = max(1, min(CYCLONE_YEARS, int(round(CYCLONE_YEARS / max(room, 1e-9)))))
    shares = np.array([w["cyclone_share"] * _window_days(w, year_days)
                       for w in windows], dtype=float)
    # Counted on one-degree cells: a 250 km disc is a few of them, and the
    # density is smooth enough to resample to the saved grid afterwards.
    shape = year.shape
    coarse = 2 if shape[1] >= 720 and shape[0] % 2 == 0 \
        and shape[1] % 2 == 0 else 1
    count_shape = (shape[0] // coarse, shape[1] // coarse)
    passages = severe = np.zeros(count_shape, dtype=float)
    if expected <= 0 or shares.sum() <= 0:
        return {"passages": passages, "severe": severe,
                "years": years}
    # The windows keep only their shares; each window's map is redrawn.
    births = [np.cumsum((_genesis_potential(year, "cyclone", w["phase"], 0.0).astype(float) ** 2
                         * weights).ravel())
              for w in windows]
    geo = _Geo(count_shape[0], count_shape[1], _radius_km(world_dir))
    disc = _disc_offsets(geo, CYCLONE_RADIUS_KM)
    rng = np.random.default_rng([int(getattr(cfg, "seed", 0) or 0), 7417])
    tracks: List[Tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for _year in range(years):
        sea_offset = float(variability * rng.normal(0.0, 1.5))
        wander = float(variability * 1.2)
        count = int(rng.poisson(expected))
        picks = rng.choice(len(windows), size=count, p=shares / shares.sum())
        for pick in picks:
            mass = births[int(pick)]
            if mass[-1] <= 0:
                continue
            flat = int(np.searchsorted(mass, rng.uniform(0.0, mass[-1])))
            row, col = divmod(min(flat, mass.size - 1), shape[1])
            window = windows[int(pick)]
            day = (window["day_start"] + rng.uniform(
                0.0, _window_days(window, year_days))) % year_days
            lat, lon = _latlon_of(year, row, col)
            traced = _trace_cyclone(year, clock, rng, lat, lon, day,
                                    intensity, sea_offset, wander, spin)
            if traced["track"]:
                tracks.append(_dense_track(traced["track"]))
    passages = _passages(tracks, geo, disc, 0.0)
    severe = _passages(tracks, geo, disc, HURRICANE_WIND_MS)
    per_decade = 10.0 / years
    return {"passages": passages * per_decade, "severe": severe * per_decade,
            "years": years}


def _disc_offsets(geo: _Geo, radius_km: float) -> Tuple[np.ndarray, np.ndarray]:
    """Per row, the flat-cell offsets within `radius_km`, padded to one width.

    Returns (rows, cols, valid) tables of shape (h, k): the target row and
    the column shift of each disc cell, and whether that slot is used.
    """
    ry = int(math.ceil(radius_km / geo.dlat_km))
    per_row = []
    for row in range(geo.h):
        pairs = []
        for dr in range(-ry, ry + 1):
            target = row + dr
            if target < 0 or target >= geo.h:
                continue
            north = dr * geo.dlat_km
            half = math.sqrt(max(radius_km ** 2 - north ** 2, 0.0))
            reach = min(int(half / geo.dlon_km[target]), geo.w // 2)
            pairs.extend((target, dc) for dc in range(-reach, reach + 1))
        per_row.append(pairs)
    # Storms die by 66 degrees; wider polar discs are cut to the width of
    # the 72-degree row rather than padding every row to a whole circle.
    width = max(len(pairs) for row, pairs in enumerate(per_row)
                if abs(geo.lat[row]) <= 72.0)
    rows = np.zeros((geo.h, width), dtype=np.int64)
    cols = np.zeros((geo.h, width), dtype=np.int64)
    valid = np.zeros((geo.h, width), dtype=bool)
    for row, pairs in enumerate(per_row):
        pairs = pairs[:width]
        if pairs:
            block = np.asarray(pairs, dtype=np.int64)
            rows[row, :len(pairs)] = block[:, 0]
            cols[row, :len(pairs)] = block[:, 1]
            valid[row, :len(pairs)] = True
    return rows, cols, valid


def _dense_track(track: List[Dict[str, Any]]
                 ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A daily track resampled to points about a degree apart."""
    lat = np.array([p["lat"] for p in track], dtype=float)
    lon = np.array([p["lon"] for p in track], dtype=float)
    wind = np.array([p["wind"] for p in track], dtype=float)
    if lat.size < 2:
        return lat, lon, wind
    dlat = np.diff(lat)
    dlon = (np.diff(lon) + 180.0) % 360.0 - 180.0
    dwind = np.diff(wind)
    steps = np.maximum(1, np.ceil(np.maximum(np.abs(dlat), np.abs(dlon)))
                       ).astype(int)
    segment = np.repeat(np.arange(steps.size), steps)
    start = np.repeat(np.cumsum(steps) - steps, steps)
    share = (np.arange(int(steps.sum())) - start + 1) / steps[segment]
    return (np.concatenate([lat[:1], lat[segment] + dlat[segment] * share]),
            np.concatenate([lon[:1], lon[segment] + dlon[segment] * share]),
            np.concatenate([wind[:1], wind[segment] + dwind[segment] * share]))


def _passages(tracks, geo: _Geo, disc, minimum_wind: float) -> np.ndarray:
    """How many tracks pass within the disc radius of each cell.

    Each storm counts once per cell however long it lingers: the stamped
    cells are made unique per storm before they are added up.
    """
    disc_rows, disc_cols, valid = disc
    cell_count = geo.h * geo.w
    keys = []
    for storm, (lat, lon, wind) in enumerate(tracks):
        keep = wind >= minimum_wind
        if not keep.any():
            continue
        row = np.clip(((90.0 - lat[keep]) / 180.0 * geo.h).astype(int),
                      0, geo.h - 1)
        col = (((lon[keep] + 180.0) % 360.0) / 360.0 * geo.w).astype(int) \
            % geo.w
        cells = (disc_rows[row] * geo.w
                 + (col[:, None] + disc_cols[row]) % geo.w)[valid[row]]
        keys.append(np.unique(cells) + storm * cell_count)
    if not keys:
        return np.zeros((geo.h, geo.w))
    cells = np.concatenate(keys) % cell_count
    return np.bincount(cells, minlength=cell_count).reshape(
        geo.h, geo.w).astype(float)


def cyclones(world_dir: str) -> Dict[str, np.ndarray]:
    from .freshness import input_stamp

    real = os.path.realpath(world_dir)
    return _cyclones_cached(real, input_stamp(real, _CYCLONE_INPUTS))


# ---------------------------------------------------------------------------
# Catalogue, painting and readings
# ---------------------------------------------------------------------------

def _row(entry, value=None) -> Dict[str, Any]:
    key, label, colour, number, description = entry
    row = {"key": key, "label": label, "color": colour,
           "value": int(number if value is None else value), "default": True}
    if description:
        row["description"] = description
    return row


def native_classes(world_dir: str, view_id: str) -> np.ndarray:
    """The class raster a categorical hazard view paints, on the saved grid."""
    if view_id == "seismic_hazard":
        return seismic(world_dir)["classes"]
    if view_id == "tsunami_exposure":
        return tsunami(world_dir)["classes"]
    if view_id == "snow_depth":
        return snow(world_dir)["depth_class"]
    if view_id == "snow_season":
        return snow(world_dir)["season_class"]
    if view_id == "monsoon":
        return monsoon(world_dir)["classes"]
    raise ValueError(f"not a categorical hazard view: {view_id}")


def native_scalar(world_dir: str, view_id: str,
                  variant: Optional[str]) -> np.ndarray:
    """The field a hazard plate is painted from, on the saved grid."""
    if view_id == "storm_climate":
        return storms(world_dir)[variant or STORM_VARIANTS[0]]
    if view_id == "tropical_cyclones":
        fields = cyclones(world_dir)
        values = fields["severe" if variant == "severe" else "passages"]
        shape = np.asarray(_fields(world_dir)["land"]).shape
        return np.maximum(_resize(values, shape), 0.0)
    raise ValueError(f"not a scalar hazard view: {view_id}")


def categories(world_dir: str, view_id: str) -> List[Dict[str, Any]]:
    """The key, with hover descriptions.

    Snow, monsoon and tsunami keys are fixed scales and always list every
    class, so a world without snow still shows what the colours would mean.
    Seismic classes and focal depths list only what this world has; the
    wind arrows only appear when there is a monsoon to draw them on.
    """
    rows = [_row(entry) for entry in CLASS_TABLES[view_id]]
    if view_id not in {"seismic_hazard", "monsoon"}:
        return rows
    values = native_classes(world_dir, view_id)
    if view_id == "seismic_hazard":
        present = {int(v) for v in np.unique(values) if int(v) > 0}
        depths = {focus["depth"] for focus in seismic(world_dir)["foci"]}
        rows = [row for row in rows
                if row["value"] in present or row["key"] in depths]
        if not rows:
            rows = [_row(entry) for entry in SEISMIC_CLASSES]
    elif not np.any((values == 2) | (values == 3)):
        rows = [row for row in rows if row["value"] < 100]
    return rows


def paint(rgb: np.ndarray, shade: np.ndarray, values: np.ndarray,
          rows: List[Dict[str, Any]], selected: set, land: np.ndarray,
          view_id: str) -> np.ndarray:
    """Classes over the plain relief; at sea a hazard is a lighter wash."""
    from world.dynamic_map_paint import ImageColor_getrgb
    sea_alpha = {"seismic_hazard": 0.55, "monsoon": 0.45}.get(view_id, 1.0)
    for row in rows:
        if row["key"] not in selected or row["value"] > 100:
            continue
        mask = values == int(row["value"])
        if view_id in ("snow_depth", "snow_season", "monsoon"):
            mask &= land
        if not mask.any():
            continue
        colour = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        lit = colour * (0.80 + 0.26 * shade[..., None])
        alpha = np.where(land, 1.0, sea_alpha)[..., None]
        if view_id == "tsunami_exposure" and row["key"] == "source":
            alpha = np.ones_like(alpha)
        blended = rgb * (1.0 - alpha) + lit * alpha
        rgb = np.where(mask[..., None], blended, rgb)
    return rgb


def draw_marks(image, world_dir: str, view_id: str, selected: set,
               scale: int, frame=None) -> None:
    """Focal zones on the seismic map; wet-season wind arrows on the monsoon.

    Both are cells of the world's hazard grid (its own grid coarsened),
    placed through ``frame``, the map's (world/frames.py; the world's own
    grid when None, where a mark sits on its cell as it always has). A mark
    near the edge is drawn again on the far edge only where the frame wraps.
    """
    from PIL import ImageDraw
    from world.dynamic_map_paint import ImageColor_getrgb, _world_placer
    draw = ImageDraw.Draw(image)
    width, height = image.size
    given_frame = frame
    frame, place = _world_placer(world_dir, image.size, (scale, scale), frame)
    copies = frame.copies(width)
    if view_id == "seismic_hazard":
        data = seismic(world_dir)
        factor = data["factor"] * scale
        colours = {row[0]: ImageColor_getrgb(row[2]) for row in FOCAL_CLASSES}
        for focus in sorted(data["foci"], key=lambda f: f["depth"],
                            reverse=True):
            if focus["depth"] not in selected:
                continue
            x, y = place((focus["col"] + 0.5) * factor, (focus["row"] + 0.5) * factor)
            radius = (2.2 + 2.6 * focus["strength"]) * scale
            for shift in copies:
                cx = x + shift
                if cx + radius + 2 < 0 or cx - radius - 2 > width:
                    continue
                draw.ellipse((cx - radius - scale, y - radius - scale,
                              cx + radius + scale, y + radius + scale),
                             fill=(38, 32, 30))
                draw.ellipse((cx - radius, y - radius, cx + radius,
                              y + radius), fill=colours[focus["depth"]])
        return
    if view_id == "monsoon" and "arrows" in selected:
        data = monsoon(world_dir)
        native = data["native"]
        zone = data["arrow_zone"]
        h, w = native.shape
        factor_x, factor_y = width / w, height / h
        if given_frame is not None:
            # On a map's own frame (a continent's or a region's tile) the
            # arrows stand on the world's cells, where ``place`` reads
            # them, not on the picture's: so each keeps its place on the
            # ground at every zoom and in every tile.
            full_h, full_w = np.shape(data["classes"])[:2]
            factor_x, factor_y = scale * full_w / w, scale * full_h / h
        # About ten degrees apart when the samples support it. Coarse frames
        # get fewer arrows, not arrows stretched across whole continents.
        step_x, step_y = max(1, int(round(w / 36))), max(1, int(round(h / 18)))
        ink, halo = (246, 240, 226), (27, 42, 51)
        for row in range(step_y // 2, h, step_y):
            for col in range(step_x // 2, w, step_x):
                if not zone[row, col]:
                    continue
                u = float(data["summer_u"][row, col])
                v = float(data["summer_v"][row, col])
                size = math.hypot(u, v)
                if size < 1.0:
                    continue
                length = min(1.0, 0.5 + size / 14.0) * min(width / 36, height / 18) * 0.7
                line = min(1.6 * scale, length * 0.16)
                dx, dy = u / size * length, -v / size * length
                cx, cy = place((col + 0.5) * factor_x, (row + 0.5) * factor_y)
                x0 = cx - dx / 2
                y0 = cy - dy / 2
                x1, y1 = x0 + dx, y0 + dy
                for shift in copies:
                    if max(x0, x1) + shift < -8 or min(x0, x1) + shift > width + 8:
                        continue
                    outline = _arrow_outline(
                        x0 + shift, y0, x1 + shift, y1, line / 2.0,
                        length * 0.3)
                    # The halo is the arrow itself nudged a pixel or two in
                    # eight directions, so it is even on every side.
                    for turn in range(8):
                        halo_width = min(1.2 * scale, length * 0.12)
                        ox = halo_width * math.cos(turn * math.pi / 4)
                        oy = halo_width * math.sin(turn * math.pi / 4)
                        draw.polygon([(px + ox, py + oy) for px, py in outline],
                                     fill=halo)
                    draw.polygon(outline, fill=ink)


def _arrow_outline(x0: float, y0: float, x1: float, y1: float,
                   half_width: float, head: float) -> List[Tuple[float, float]]:
    """A filled arrow from (x0, y0) to (x1, y1) as one polygon."""
    angle = math.atan2(y1 - y0, x1 - x0)
    ca, sa = math.cos(angle), math.sin(angle)
    neck = max(math.hypot(x1 - x0, y1 - y0) - head, 0.0)
    wing = max(head * 0.62, half_width * 2.2)

    def at(along: float, across: float) -> Tuple[float, float]:
        return (x0 + along * ca - across * sa, y0 + along * sa + across * ca)
    return [at(0.0, -half_width), at(neck, -half_width), at(neck, -wing),
            at(neck + head, 0.0), at(neck, wing), at(neck, half_width),
            at(0.0, half_width)]


COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def _from_direction(u: float, v: float) -> Optional[str]:
    if not (math.isfinite(u) and math.isfinite(v)) or math.hypot(u, v) < 0.5:
        return None
    toward = (math.degrees(math.atan2(u, v)) + 360.0) % 360.0
    origin = (toward + 180.0) % 360.0
    return COMPASS[int((origin + 22.5) // 45.0) % 8]


def _label(table, value: int) -> Optional[str]:
    for entry in table:
        if entry[3] == int(value):
            return entry[1]
    return None


def _cell(array: np.ndarray, row: int, col: int,
          shape: Tuple[int, int]) -> float:
    array = np.asarray(array)
    if array.shape != tuple(shape):
        row = min(array.shape[0] - 1, int(row * array.shape[0] / shape[0]))
        col = min(array.shape[1] - 1, int(col * array.shape[1] / shape[1]))
    return float(array[row, col])


def _nearest_seam(world_dir: str, row: int, col: int,
                  shape: Tuple[int, int]) -> Optional[Tuple[str, float]]:
    data = seismic(world_dir)
    kind, geo, factor = data["kind"], data["geo"], data["factor"]
    r, c = min(geo.h - 1, row // factor), min(geo.w - 1, col // factor)
    reach = int(math.ceil(900.0 / geo.dlat_km))
    rows = np.arange(max(0, r - reach), min(geo.h, r + reach + 1))
    cols = np.arange(c - reach * 4, c + reach * 4 + 1) % geo.w
    window = kind[np.ix_(rows, cols)]
    found = np.nonzero(window != NONE)
    if not found[0].size:
        return None
    lat0 = math.radians(geo.lat[r])
    lon0 = math.radians((c + 0.5) / geo.w * 360.0 - 180.0)
    lat = np.deg2rad(geo.lat[rows[found[0]]])
    lon = np.deg2rad((cols[found[1]] + 0.5) / geo.w * 360.0 - 180.0)
    cosine = (np.sin(lat0) * np.sin(lat)
              + np.cos(lat0) * np.cos(lat) * np.cos(lon - lon0))
    distance = np.arccos(np.clip(cosine, -1.0, 1.0)) * geo.radius_km
    best = int(np.argmin(distance))
    seam = int(window[found[0][best], found[1][best]])
    return SEAM_NAMES.get(seam, "plate seam"), float(distance[best])


def reading(world_dir: str, view_id: str, row: int, col: int) -> Dict[str, Any]:
    """One line about this cell on this view: the class and its cause."""
    source_revision = None
    if view_id == "monsoon":
        from .render_cache import view_revision
        source_revision = view_revision(world_dir, view_id)
    land = np.asarray(_fields(world_dir)["land"], dtype=bool)
    shape = land.shape
    on_land = bool(land[row, col])
    line = ""
    evidence = None
    if view_id == "seismic_hazard":
        value = int(seismic(world_dir)["classes"][row, col])
        label = _label(SEISMIC_CLASSES, value)
        seam = _nearest_seam(world_dir, row, col, shape)
        # Each piece is said in the reader's language (world/ui_text.py).
        parts = [Text("{label} seismic hazard", label=Text(label)) if label else Text("Stable ground")]
        if seam and seam[1] < 60.0:
            parts.append(Text("on a {seam}", seam=Text(seam[0])))
        elif seam and seam[1] <= 900.0:
            parts.append(Text("{seam} {distance} km away", seam=Text(seam[0]),
                              distance=Figure(int(round(seam[1], -1)), ",")))
        line = Joined(parts, " · ")
    elif view_id == "tsunami_exposure":
        value = int(tsunami(world_dir)["classes"][row, col])
        label = _label(TSUNAMI_CLASSES, value)
        if value == 9:
            line = Text("Tsunami-making seam")
        elif label:
            line = Text(label)
        else:
            line = Text("Inland") if on_land else Text("Open sea")
    elif view_id in ("snow_depth", "snow_season"):
        data = snow(world_dir)
        if not on_land:
            line = Text("Sea")
        elif data["lasting"][row, col]:
            line = Text("Snow all year")
        else:
            peak = float(data["peak_cm"][row, col])
            months = int(data["months"][row, col])
            if peak < 0.5:
                line = Text("No snow cover")
            elif months == 1:
                line = Text("Peak {peak} cm · 1 month under snow", peak=Figure(peak, ",.0f"))
            else:
                line = Text("Peak {peak} cm · {months} months under snow",
                            peak=Figure(peak, ",.0f"), months=months)
    elif view_id == "monsoon":
        data = monsoon(world_dir)
        value = int(data["classes"][row, col])
        swing = float(data["grid_swing"][row, col])
        label = _label(MONSOON_CLASSES, value) or "No monsoon"
        parts = [Text(label), Text("summer {swing} mm/day", swing=signed_figure(swing, 1))]
        origin = _from_direction(float(data["grid_summer_u"][row, col]),
                                 float(data["grid_summer_v"][row, col]))
        if value >= 2 and origin:
            parts.append(Text("rain wind from {origin}", origin=origin))
        line = Joined(parts, " · ")
        evidence = {
            "derivation": "monsoon", "version": MONSOON_RECIPE_VERSION,
            "source_revision": source_revision,
            "scope": {"row": row, "col": col, "grid_shape": list(shape)},
            "seasonal_grid_shape": list(data["native"].shape),
            "class_id": value, "land": on_land,
            "rain_swing_mm_per_local_day": swing,
            "warm_season_rain_fraction": float(data["grid_share"][row, col]),
            "wind_reversal_cosine": float(data["grid_cosine"][row, col]),
            "maximum_solstice_wind_m_s": float(data["grid_speed"][row, col]),
            "local_days_per_year": data["year_length_days"],
            "provenance": "Derived from four saved seasons with bounded periodic interpolation",
        }
    elif view_id == "tropical_cyclones":
        data = cyclones(world_dir)
        passages = _cell(data["passages"], row, col, shape)
        severe = _cell(data["severe"], row, col, shape)
        line = Joined([Text("{count} cyclones a decade within 250 km", count=Figure(passages, ".1f")),
                       Text("{count} at hurricane strength", count=Figure(severe, ".1f"))], " · ")
    elif view_id == "storm_climate":
        data = storms(world_dir)
        parts = []
        for key in STORM_VARIANTS:
            value = float(data[key][row, col])
            word = storm_word(value)
            if word:
                parts.append(Text("{name} " + word, name=Text(STORM_NAMES[key])))
        line = Joined(parts, " · ") if parts else Text("No storm hazard stands out")
    else:
        raise ValueError(f"not a hazard view: {view_id}")
    if source_revision is not None and view_revision(world_dir, view_id) != source_revision:
        raise ValueError("The saved world changed while reading Monsoon evidence; retry the reading")
    return {"view": view_id, "line": line, **({"evidence": evidence} if evidence else {})}


def _cyclone_row_in_range(world_dir, fields, row):
    """Bound the track and the disc it stamps on the counting grid."""
    from .weather_events import CYCLONE_POLE_LIMIT_DEG, MAX_DEGREES_PER_DAY
    from .weather_year import STORM_MAX_LATITUDE_DEG

    h, w = fields["season_midwinter_temperature"].shape
    count_h = h // 2 if w >= 720 and h % 2 == 0 and w % 2 == 0 else h
    target = int(row * count_h / fields["land"].shape[0])
    # The last daily step can go beyond the cut-off. Include a further
    # row for rounding the track coordinates and mapping to cell edges.
    limit = max(STORM_MAX_LATITUDE_DEG, CYCLONE_POLE_LIMIT_DEG) + MAX_DEGREES_PER_DAY
    margin = math.ceil(CYCLONE_RADIUS_KM * count_h / (math.pi * _radius_km(world_dir)))
    first = math.floor((90.0 - limit) / 180.0 * count_h) - margin - 1
    return first <= target < count_h - first


def _window(field, row, col, ry, rx):
    """A neighbourhood with the same pole and seam handling as _box."""
    h, w = field.shape
    rows = field[max(0, row - ry):min(h, row + ry + 1)]
    if 2 * rx + 1 >= w:
        return rows
    return rows[:, np.arange(col - rx, col + rx + 1) % w]


def _possible_sea_fog(world_dir, fields, row, col):
    # The other four storm scores and valley fog are land-only. If the
    # sea-fog box contains no cold water, no season can make fog frequent.
    anomaly = fields["sst_anomaly"]
    geo = _Geo(*anomaly.shape, _radius_km(world_dir))
    ry, rx = _box_radii(SEA_FOG_RADIUS_KM, geo)
    return np.any(_window(anomaly, row, col, ry, rx[row]) < -SEA_FOG_ANOMALY_C)


def cell_hazards(world_dir: str, row: int, col: int) -> Dict[str, Any]:
    """The inspector's hazard section: the cheap views, read at one cell."""
    fields = _fields(world_dir)
    land = np.asarray(fields["land"], dtype=bool)
    out: Dict[str, Any] = {}
    if available(fields, "seismic_hazard"):
        value = int(seismic(world_dir)["classes"][row, col])
        out["seismic"] = _label(SEISMIC_CLASSES, value) or "Stable"
    # Only the three neighbour passes in tsunami_from carry a land
    # exposure to sea. The offshore seam class isn't a cell warning.
    if available(fields, "tsunami_exposure") and _window(land, row, col, 3, 3).any():
        value = int(tsunami(world_dir)["classes"][row, col])
        if value in (1, 2, 3):
            out["tsunami"] = _label(TSUNAMI_CLASSES, value)
    if land[row, col] and available(fields, "snow_depth"):
        data = snow(world_dir)
        if data["lasting"][row, col]:
            out["snow"] = "All year"
        elif float(data["peak_cm"][row, col]) >= 0.5:
            months = int(data["months"][row, col])
            out["snow"] = (f"{months} month{'' if months == 1 else 's'}, "
                           f"peak {float(data['peak_cm'][row, col]):,.0f} cm")
        else:
            out["snow"] = "No snow cover"
    if land[row, col] and available(fields, "monsoon"):
        label = _label(MONSOON_CLASSES,
                       int(monsoon(world_dir)["classes"][row, col]))
        if label:
            out["monsoon"] = label
    if available(fields, "tropical_cyclones") and _cyclone_row_in_range(world_dir, fields, row):
        try:
            passages = _cell(cyclones(world_dir)["passages"], row, col,
                             land.shape)
        except LookupError:
            passages = 0.0
        if passages >= 0.5:
            out["cyclones"] = f"{passages:.0f} a decade within 250 km"
    if available(fields, "storm_climate") and (
            land[row, col] or _possible_sea_fog(world_dir, fields, row, col)):
        data = storms(world_dir)
        frequent = [STORM_NAMES[key] for key in STORM_VARIANTS
                    if storm_word(float(data[key][row, col])) == "frequent"]
        if frequent:
            out["storms"] = ", ".join(frequent)
    return out
