"""Why is the climate here what it is?

CartoVox shows a temperature map, a rainfall map and a wind map, and leaves the
author to infer the model that connects them. The commonest question people
asked after seeing it was some form of *why is it like that there* — which the
maps cannot answer, because a map shows a value and the question is about a
cause.

This module answers it by **decomposition**. A cell's climate is expressed as
a departure from the average for its own latitude, and that departure is
attributed to named causes with a number against each:

    47.3 N, 12.1 E   annual mean 3.4 C
      the average for this latitude is        9.1 C
      standing 1,860 m up costs               -11.5 C
      a warm current upwind adds              +2.3 C
      being far inland adds                   +1.2 C
      unexplained                             +2.3 C

The last line is the important one. These are diagnostics computed from the
fields the simulation already solved, not a re-run of the model, so they do
not close perfectly — and the part they do not explain is reported rather than
quietly folded into the largest term. Every attribution plus the residual sums
exactly to the departure, which is a property worth testing and is tested.

What is attributed, and how
---------------------------

* **Latitude** is the baseline: the area-weighted mean for the cell's own
  latitude band. Everything else is a departure from it.
* **Elevation** uses the world's own lapse rate against the mean elevation of
  the band. This one is exact rather than estimated.
* **Ocean currents** use the saved sea-surface anomaly over the upwind fetch,
  because what warms a coast is the water the wind crossed to reach it.
* **Continentality** uses distance from open water, which is what makes an
  interior swing further between seasons than a shore at the same latitude.
* **Upwind fetch** decides rainfall supply: air that crossed ocean carries
  water and air that crossed a continent has already dropped it.
* **Orography** is the ascent along that upwind path — enhancement climbing a
  range, rain shadow descending behind it.

The upwind trace follows the annual wind backwards from the cell, so it is the
model's own wind that decides where the air came from, not a guess.

Its labels, causes, notes and method are interface text (world/ui_text.py
``Text``): the English is what the Climate lab and the tests read, and the
climate-why route's sidecars let the inspector say them in the reader's
language. The plain-text ``summary`` lines stay English.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Figure, Text

SCHEMA_VERSION = 1

#: How far upwind to look, in kilometres. Roughly a day and a half of air
#: travel: far enough to cross a coast or a range, near enough that the wind
#: at the cell still describes it.
UPWIND_REACH_KM = 900.0
UPWIND_STEPS = 24

#: Latitude band used for the "average for this latitude" baseline. Wide
#: enough to hold a useful sample, narrow enough that it is still a latitude.
BAND_HALF_WIDTH_DEG = 2.5

#: Continentality is measured against this reach; beyond it, further inland
#: makes little additional difference.
CONTINENTAL_REACH_KM = 1200.0

#: Sensitivity coefficients for the terms that cannot be derived exactly.
#: Each is a diagnostic scaling, and whatever they fail to explain lands in
#: the residual where it can be seen.
CURRENT_SENSITIVITY = 0.55      # degrees per degree of upwind SST anomaly
CONTINENTAL_WARMING_C = 1.6     # annual-mean effect of a deep interior
CONTINENTAL_RANGE_C = 14.0      # extra summer-to-winter swing, deep interior
FETCH_MM = 780.0                # rainfall from a fully oceanic fetch

#: Orographic rainfall follows the *net* climb from where the air started,
#: not the sum of every rise along the way. Summing each bump turned 900 km
#: of rough ground into ten kilometres of "ascent" and produced a term six
#: thousand millimetres wide.
OROGRAPHIC_MM_PER_M = 0.42

#: Air that crossed something higher than this cell dropped its water there.
#: Without this term a rain-shadow desert was credited with the whole climb
#: that dried it out.
RAIN_SHADOW_MM_PER_M = 0.34

#: Neither orographic term may exceed this, because past it the diagnostic is
#: asserting more than a linear response can support.
OROGRAPHIC_CAP_MM = 1800.0

#: When an unexplained rainfall surplus is worth a next step. The causes
#: above credit rain only to the sea's supply along the upwind path, so a
#: cell watered by moisture recycled from land, or by moisture the solver's
#: tracers could not follow, keeps that rain in its residual. The saved
#: source tracers (precip_*_source_mm) say which, and the inspector says so.
#:
#: A surplus counts when it is at least a quarter of the cell's own rain,
#: most of a class on the annual rainfall map (its classes are 250-500 mm
#: wide around 1,000 mm), so it is a difference the author can see on the
#: map. On a measured Quick world (seed 7) 19% of land cells pass, and 4%
#: also have the recycled share below. The floor keeps a desert's few
#: millimetres from qualifying: 100 mm is the map's 125-225 mm class.
RAIN_SURPLUS_SHARE = 0.25
RAIN_SURPLUS_FLOOR_MM = 100.0
#: Recycled rain is notable once it is most of the rain: the sentence says
#: "most", and Earth's continents average about 40% (van der Ent et al.
#: 2010), as did the land median of the measured world (41%).
RECYCLED_SHARE_NOTABLE = 0.5
#: The share the World health check already names as rain with an
#: unresolved source (climate_lab, "climate.rain_without_source").
UNRESOLVED_SHARE_NOTABLE = 0.15
#: The map that shows each cell's source split.
MOISTURE_SOURCE_VIEW = "moisture_provenance"


def rain_source_note(rain_mm, surplus_mm, recycled_mm,
                     unresolved_mm) -> Optional[Dict[str, Any]]:
    """Why a cell is wetter than its named causes say, when the tracers know.

    Returns None unless the unexplained surplus is large and the saved
    source split accounts for it. Shares are of the cell's annual rain, the
    denominator the moisture provenance map uses. No new physics: every
    number here was saved by the climate solver.
    """
    values = (rain_mm, surplus_mm, recycled_mm, unresolved_mm)
    if any(value is None or not math.isfinite(float(value)) for value in values):
        return None
    rain = float(rain_mm)
    surplus = float(surplus_mm)
    if surplus < max(RAIN_SURPLUS_SHARE * rain, RAIN_SURPLUS_FLOOR_MM):
        return None
    denominator = max(rain, 0.5)
    reasons = []
    recycled = float(recycled_mm) / denominator
    if recycled >= RECYCLED_SHARE_NOTABLE:
        reasons.append({"source": "recycled", "share": round(recycled, 3),
                        "mm": round(float(recycled_mm), 0)})
    unresolved = float(unresolved_mm) / denominator
    if unresolved >= UNRESOLVED_SHARE_NOTABLE:
        reasons.append({"source": "unresolved", "share": round(unresolved, 3),
                        "mm": round(float(unresolved_mm), 0)})
    if not reasons:
        return None
    return {
        "reasons": reasons,
        "surplus_mm": round(surplus, 0),
        "view": MOISTURE_SOURCE_VIEW,
        # The map's own layer for the first reason ("recycled" and
        # "unresolved" are the moisture provenance map's variant keys).
        "variant": reasons[0]["source"],
        "thresholds": {
            "surplus_share_of_rain": RAIN_SURPLUS_SHARE,
            "surplus_floor_mm": RAIN_SURPLUS_FLOOR_MM,
            "recycled_share": RECYCLED_SHARE_NOTABLE,
            "unresolved_share": UNRESOLVED_SHARE_NOTABLE,
        },
    }


def _read_fields(world_dir: str, names) -> Dict[str, np.ndarray]:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    out: Dict[str, np.ndarray] = {}
    with np.load(path, allow_pickle=False) as data:
        for name in names:
            if name in data.files:
                out[name] = np.asarray(data[name])
    if "elevation" not in out:
        raise ValueError("world_data.npz has no elevation grid")
    return out


def _cell_of(latitude: float, longitude: float,
             shape) -> Tuple[int, int, float, float]:
    height, width = shape
    row = min(height - 1, max(0, int((90.0 - latitude) / 180.0 * height)))
    column = int((longitude + 180.0) / 360.0 * width) % width
    return (row, column,
            90.0 - (row + 0.5) * 180.0 / height,
            -180.0 + (column + 0.5) * 360.0 / width)


def _band_mask(shape, row: int, half_width_deg: float = BAND_HALF_WIDTH_DEG):
    """Rows within `half_width_deg` of a row's own latitude."""
    height = shape[0]
    span = max(1, int(round(half_width_deg / (180.0 / height))))
    low = max(0, row - span)
    high = min(height, row + span + 1)
    return slice(low, high)


def upwind_fields(fields: Mapping[str, np.ndarray], radius_km: float,
                  reach_km: float = UPWIND_REACH_KM,
                  steps: int = UPWIND_STEPS) -> Dict[str, np.ndarray]:
    """Trace the wind backwards from *every* cell at once.

    The per-cell trace is a Python loop and fitting a model needs the whole
    planet, so this walks the entire grid together: twenty-four vectorised
    steps rather than twenty-four lookups times a million cells.
    """
    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    wind_u = fields.get("wind_u")
    wind_v = fields.get("wind_v")
    if wind_u is None or wind_v is None:
        return {}

    u = np.asarray(wind_u, dtype=float)
    v = np.asarray(wind_v, dtype=float)
    speed = np.hypot(u, v)
    moving = speed > 1e-6
    unit_u = np.where(moving, u / np.maximum(speed, 1e-9), 0.0)
    unit_v = np.where(moving, v / np.maximum(speed, 1e-9), 0.0)

    rows = np.arange(height)[:, None]
    columns = np.arange(width)[None, :]
    latitude = 90.0 - (rows + 0.5) * 180.0 / height
    km_per_row = math.pi * radius_km / height
    km_per_column = (2.0 * math.pi * radius_km / width
                     * np.maximum(np.cos(np.deg2rad(latitude)), 1e-3))

    step_km = reach_km / steps
    d_column = -unit_u * step_km / km_per_column
    d_row = unit_v * step_km / km_per_row

    land = fields.get("land")
    ocean = (~np.asarray(land, dtype=bool) if land is not None
             else elevation <= 0.0)
    sst = fields.get("sst_anomaly")
    sst = np.asarray(sst, dtype=float) if sst is not None else None

    ocean_count = np.zeros(elevation.shape)
    sst_total = np.zeros(elevation.shape)
    sst_count = np.zeros(elevation.shape)
    highest = elevation.copy()
    farthest = elevation.copy()

    for index in range(1, steps + 1):
        r = np.clip(np.rint(rows + d_row * index).astype(int), 0, height - 1)
        c = np.rint(columns + d_column * index).astype(int) % width
        sample = elevation[r, c]
        highest = np.maximum(highest, sample)
        farthest = sample
        wet = ocean[r, c]
        ocean_count += wet
        if sst is not None:
            sst_total += np.where(wet, sst[r, c], 0.0)
            sst_count += wet

    return {
        "ocean_fetch_share": ocean_count / steps,
        "net_climb_m": elevation - farthest,
        "barrier_above_m": np.maximum(highest - elevation, 0.0),
        "sst_anomaly_c": np.divide(sst_total, np.maximum(sst_count, 1.0),
                                   out=np.zeros(elevation.shape),
                                   where=sst_count > 0),
        "has_sst": sst is not None,
    }


def _zonal_mean(field: np.ndarray, mask: np.ndarray = None) -> np.ndarray:
    """The mean of each row, broadcast back across it.

    Masked when a mask is given, because "the average for this latitude"
    should mean the average *on land* when the cell is on land. Averaging
    land together with sea left every land departure carrying a systematic
    offset of several degrees that had nothing to do with the place.
    """
    field = np.asarray(field, dtype=float)
    if mask is None:
        return np.repeat(np.mean(field, axis=1, keepdims=True),
                         field.shape[1], axis=1)
    mask = np.asarray(mask, dtype=bool)
    counts = mask.sum(axis=1, keepdims=True)
    totals = np.where(mask, field, 0.0).sum(axis=1, keepdims=True)
    rows = np.divide(totals, counts, out=np.zeros_like(totals),
                     where=counts > 0)
    # A row with no land at all falls back to its unmasked mean.
    plain = np.mean(field, axis=1, keepdims=True)
    rows = np.where(counts > 0, rows, plain)
    return np.repeat(rows, field.shape[1], axis=1)


def fit_response(target: np.ndarray, predictors: Mapping[str, np.ndarray],
                 mask: np.ndarray, known: np.ndarray = None,
                 signs: Mapping[str, int] = None) -> Dict[str, Any]:
    """Least squares of a departure against named predictors, on this world.

    The alternative was a table of coefficients guessed once and applied to
    every planet. Measured against real worlds those guesses left residuals
    larger than the terms they were supposed to explain — an attribution that
    explains less than it leaves over is not an explanation. Fitting to the
    world in hand also means an alien planet gets its own numbers rather than
    Earth's.
    """
    names = [name for name in predictors]
    known = (np.zeros_like(np.asarray(target, dtype=float)) if known is None
             else np.asarray(known, dtype=float))
    # `target` is what is left after the known physics; `full` is the whole
    # departure, which is what a reader actually wants explained.
    full = np.asarray(target, dtype=float) + known
    sample = mask & np.isfinite(target) & np.isfinite(known)
    for name in names:
        sample &= np.isfinite(predictors[name])
    count = int(sample.sum())
    if count < 50 or not names:
        return {"available": False, "samples": count,
                "coefficients": {name: 0.0 for name in names},
                "r_squared": 0.0, "r_squared_after_known": 0.0}

    observed = np.asarray(target, dtype=float)[sample]
    columns = {name: np.asarray(predictors[name], dtype=float)[sample]
               for name in names}

    # Where physics fixes a sign, the fit may not contradict it. Rainfall
    # cannot be *reduced* by orographic lift, and a term labelled "orographic
    # lift" carrying a negative coefficient is a mislabel rather than a
    # finding. A predictor that comes out the wrong way round is dropped and
    # the rest refitted, so its share lands in the residual where it shows.
    signs = dict(signs or {})
    dropped: List[str] = []
    while names:
        design = np.column_stack(
            [columns[name] for name in names] + [np.ones(observed.shape[0])])
        solution, _r, _rank, _sv = np.linalg.lstsq(design, observed,
                                                   rcond=None)
        offending = [name for name, value in zip(names, solution[:-1])
                     if name in signs and value * signs[name] < 0.0]
        if not offending:
            break
        names = [name for name in names if name not in offending]
        dropped.extend(offending)
    if not names:
        design = np.ones((observed.shape[0], 1))
        solution, _r, _rank, _sv = np.linalg.lstsq(design, observed,
                                                   rcond=None)
    predicted = design @ solution
    variance = float(np.var(observed))
    r_squared = (1.0 - float(np.var(observed - predicted)) / variance
                 if variance > 1e-12 else 0.0)

    # And how much of the *whole* departure the complete attribution covers,
    # known physics included. Reporting only the fitted part understated a
    # temperature decomposition that already explains most of itself through
    # the lapse rate.
    whole = full[sample]
    whole_predicted = predicted + known[sample]
    whole_variance = float(np.var(whole))
    r_squared_total = (
        1.0 - float(np.var(whole - whole_predicted)) / whole_variance
        if whole_variance > 1e-12 else 0.0)
    return {
        "available": True,
        "samples": count,
        "coefficients": {name: float(value)
                         for name, value in zip(names, solution[:-1])},
        "offset": float(solution[-1]),
        "dropped": dropped,
        # Reported as measured. A negative r-squared means these causes
        # explain the place worse than its own latitude average does, and
        # clamping it to zero hid exactly that.
        "r_squared": round(float(r_squared_total), 4),
        "r_squared_after_known": round(float(r_squared), 4),
    }


def trace_upwind(fields: Mapping[str, np.ndarray], row: int, column: int,
                 radius_km: float, reach_km: float = UPWIND_REACH_KM,
                 steps: int = UPWIND_STEPS) -> Dict[str, Any]:
    """Follow the annual wind backwards from a cell.

    The model's own wind decides where the air came from. Without a wind
    field there is nothing honest to say, so the trace reports that instead
    of assuming a direction.
    """
    elevation = fields["elevation"]
    height, width = elevation.shape
    wind_u = fields.get("wind_u")
    wind_v = fields.get("wind_v")
    if wind_u is None or wind_v is None:
        return {"available": False,
                "note": Text("This world has no saved wind field, so where the "
                             "air came from cannot be traced.")}

    u = float(wind_u[row, column])
    v = float(wind_v[row, column])
    speed = math.hypot(u, v)
    if speed < 1e-6:
        return {"available": False,
                "note": Text("The wind here is calm, so there is no upwind "
                             "direction to follow.")}

    km_per_row = math.pi * radius_km / height
    latitude = 90.0 - (row + 0.5) * 180.0 / height
    km_per_column = (2.0 * math.pi * radius_km / width
                     * max(math.cos(math.radians(latitude)), 1e-3))

    # Backwards along the wind: -u is west-to-east reversed, and row index
    # grows southward so a northward wind steps to a smaller row.
    step_km = reach_km / steps
    d_column = -(u / speed) * step_km / km_per_column
    d_row = (v / speed) * step_km / km_per_row

    land = fields.get("land")
    sst = fields.get("sst_anomaly")
    ocean_steps = 0
    sampled = 0
    sst_total = 0.0
    sst_samples = 0
    here_elevation = float(elevation[row, column])
    highest = here_elevation
    farthest = here_elevation
    path: List[Tuple[int, int]] = []

    for index in range(1, steps + 1):
        r = int(round(row + d_row * index))
        c = int(round(column + d_column * index)) % width
        if r < 0 or r >= height:
            break
        path.append((r, c))
        sampled += 1
        sample = float(elevation[r, c])
        # Net climb and the tallest barrier crossed, rather than the sum of
        # every rise: on rough ground that sum is a sawtooth artefact.
        highest = max(highest, sample)
        farthest = sample
        wet = (not bool(land[r, c])) if land is not None else sample <= 0.0
        if wet:
            ocean_steps += 1
            if sst is not None:
                sst_total += float(sst[r, c])
                sst_samples += 1

    if not sampled:
        return {"available": False,
                "note": Text("The upwind path leaves the map at the pole.")}

    bearing = (math.degrees(math.atan2(u, v)) + 360.0) % 360.0
    return {
        "available": True,
        "from_bearing_deg": round((bearing + 180.0) % 360.0, 1),
        "wind_speed_ms": round(speed, 2),
        "reach_km": round(reach_km, 1),
        "ocean_fetch_share": round(ocean_steps / sampled, 4),
        "net_climb_m": round(here_elevation - farthest, 1),
        "barrier_above_m": round(max(highest - here_elevation, 0.0), 1),
        "sst_anomaly_c": (round(sst_total / sst_samples, 3)
                          if sst_samples else None),
        "samples": sampled,
        "path": path,
    }


def _cause(name: str) -> str:
    """A predictor's name as the explanation shows it: its catalogue word."""
    words = {
        "elevation": Text("elevation"),
        "continentality": Text("continentality"),
        "distance from the sea": Text("distance from the sea"),
        # "Upwind fetch" is the meteorologist's word; a newcomer read
        # "Upwind fetch: -734 mm" as a negative fetch, and "Sea the wind
        # crossed" as a broken sentence.
        "upwind fetch": Text("sea on the wind's way here"),
        "orographic lift": Text("orographic lift"),
        "rain shadow": Text("rain shadow"),
        "ocean current": Text("ocean current"),
    }
    return words.get(name, name)


def _term(cause: str, effect: float, unit: str, note: str) -> Dict[str, Any]:
    # ``id`` is the predictor's own name, for a reader that words it its way.
    return {"id": cause, "cause": _cause(cause), "effect": round(float(effect), 2), "unit": unit,
            "note": note}


def explain_cell(world_dir: str, latitude: float, longitude: float,
                 model: Mapping[str, Any] = None) -> Dict[str, Any]:
    """Attribute one cell's climate to named causes, with the residual."""
    latitude = float(latitude)
    longitude = ((float(longitude) + 180.0) % 360.0) - 180.0
    if not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90 degrees")

    fields = _read_fields(world_dir, (
        "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "wind_u", "wind_v", "sst_anomaly", "aridity",
        "precip_recycled_source_mm", "precip_unresolved_source_mm"))
    elevation = fields["elevation"]
    height, width = elevation.shape
    row, column, cell_lat, cell_lon = _cell_of(latitude, longitude,
                                               elevation.shape)

    from .config import load_saved_config
    from .manifest import read_json
    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))
    lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))

    band = _band_mask(elevation.shape, row)
    upwind = trace_upwind(fields, row, column, radius_km)
    # A disc world's latitudes are rings round its hub (world/disc_worlds.py):
    # the same baseline, said as the disc reads it.
    from .disc_worlds import disc_of
    from .flat_closer import sheet_for
    disc = disc_of(world_dir)
    sheet = None if disc is not None else sheet_for(world_dir)

    result: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "latitude_deg": round(cell_lat, 3),
        "longitude_deg": round(cell_lon, 3),
        "elevation_m": round(float(elevation[row, column]), 1),
        "is_land": (bool(fields["land"][row, column])
                    if "land" in fields else None),
        "upwind": {key: value for key, value in upwind.items()
                   if key != "path"},
        "method": Text(
            "Each figure is a departure from the average for this latitude, "
            "attributed to a named cause. These are diagnostics read from the "
            "solved fields rather than a re-run of the model, so what they do "
            "not account for is reported as unexplained rather than folded "
            "into the largest term."),
    }
    if disc is not None:
        result["disc"] = True
        result["method"] = Text(
            "Each figure is a departure from the average round the disc at this "
            "distance from the hub, attributed to a named cause. These are "
            "diagnostics read from the solved fields rather than a re-run of the "
            "model, so what they do not account for is reported as unexplained "
            "rather than folded into the largest term.")
    elif sheet is not None:
        result["flat"] = True
        result["method"] = Text(
            "Each figure is a departure from the average across this band of the "
            "sheet, attributed to a named cause. These are diagnostics read from "
            "the solved fields rather than a re-run of the model, so what they do "
            "not account for is reported as unexplained rather than folded into "
            "the largest term.")
    shape = "disc" if disc is not None else "flat" if sheet is not None else "globe"

    prepared = model if model is not None else build_model(world_dir)
    models = prepared["models"]
    upwind_grid = prepared["upwind"]
    cell_predictors = {
        "elevation": float(prepared["lift"][row, column]),
        "continentality": float(prepared["inland"][row, column]
                                - np.mean(prepared["inland"][band, :])),
        "distance from the sea": float(prepared["inland"][row, column]
                                       - np.mean(prepared["inland"][band, :])),
    }
    if upwind_grid:
        cell_predictors["upwind fetch"] = float(
            upwind_grid["ocean_fetch_share"][row, column]
            - np.mean(upwind_grid["ocean_fetch_share"][band, :]))
        cell_predictors["orographic lift"] = float(
            max(upwind_grid["net_climb_m"][row, column], 0.0))
        cell_predictors["rain shadow"] = float(
            upwind_grid["barrier_above_m"][row, column])
        if upwind_grid.get("has_sst"):
            cell_predictors["ocean current"] = float(
                upwind_grid["sst_anomaly_c"][row, column])

    for key, field_name, unit, label in (
            ("temperature", "temp_annual", "C", Text("Annual mean temperature")),
            ("precipitation", "precip_annual", "mm", Text("Annual rainfall"))):
        if field_name in fields and key in models:
            values = np.asarray(fields[field_name], dtype=float)
            result[key] = _explain_block(
                label, unit, float(values[row, column]),
                float(np.mean(values[band, :])), models[key], cell_predictors,
                shape)

    if "seasonality" in models:
        swing = (np.asarray(fields["temp_warmest"], dtype=float)
                 - np.asarray(fields["temp_coldest"], dtype=float))
        block = _explain_block(
            Text("Summer-to-winter range"), "C", float(swing[row, column]),
            float(np.mean(swing[band, :])), models["seasonality"],
            cell_predictors, shape)
        block["axial_tilt_deg"] = round(
            float(getattr(prepared["config"], "axial_tilt_deg", 0.0)), 2)
        result["seasonality"] = block

    rain = result.get("precipitation")
    if rain and "precip_recycled_source_mm" in fields \
            and "precip_unresolved_source_mm" in fields:
        note = rain_source_note(
            rain["value"], rain["unexplained"],
            float(fields["precip_recycled_source_mm"][row, column]),
            float(fields["precip_unresolved_source_mm"][row, column]))
        if note:
            rain["source_note"] = note

    if disc is not None:
        _on_disc_map(world_dir, disc, latitude, longitude, result)
    if result.get("is_land"):
        result["levers"] = levers(prepared, upwind, row, column,
                                  float(elevation[row, column]), lapse)
    result["summary"] = _summarise(result)
    return result


#: The cause a disc's own map adds to an explanation: the detail its finer
#: ground gives a place beyond its hidden globe's cell.
DISC_MAP_CAUSE = "the disc's own map"


def _on_disc_map(world_dir: str, disc: Mapping[str, Any], latitude: float, longitude: float,
                 result: Dict[str, Any]) -> None:
    """A disc place's explanation read at its own cell of the disc's map
    (world/disc_worlds.py ``disc_cell``): its warmth and rain are the map's,
    and what the map's finer ground adds beyond the globe's cell is a cause
    of its own, so each decomposition still closes. Where it lies is its
    distance from the hub and its bearing."""
    from .disc_worlds import disc_cell, hub_of
    result["hub"] = hub_of(disc, latitude, longitude)
    cell = disc_cell(world_dir, latitude, longitude)
    if cell is None:
        return
    result["elevation_m"] = cell["elevation_m"]
    result["is_land"] = bool(cell["land"])
    for key, field, unit in (("temperature", "temperature_c", "C"),
                             ("precipitation", "precipitation_mm", "mm")):
        block = result.get(key)
        if not block or cell.get(field) is None:
            continue
        local = float(cell[field])
        extra = local - float(block["value"])
        block["attribution"].append({
            "id": DISC_MAP_CAUSE, "cause": Text("Finer ground on the disc’s own map"),
            "effect": round(extra, 2), "unit": unit,
            "note": Text("The disc's own map is finer than the hidden globe it is solved on: "
                         "this is what its ground adds here.")})
        block["value"] = round(local, 2)
        block["departure"] = round(local - float(block["latitude_average"]), 2)


#: The eight compass points a wind is said to come from.
_COMPASS = (Text("north"), Text("north-east"), Text("east"), Text("south-east"),
            Text("south"), Text("south-west"), Text("west"), Text("north-west"))

#: How far a lever's height step reaches, in metres: a hill's worth of
#: sculpting, a size an author can picture.
LEVER_STEP_M = 500.0


def _compass(bearing_deg: float) -> Text:
    return _COMPASS[int(((float(bearing_deg) % 360.0) + 22.5) // 45.0) % 8]


def levers(prepared: Mapping[str, Any], upwind: Mapping[str, Any], row: int,
           column: int, elevation_m: float, lapse: float) -> Dict[str, List[Dict[str, Any]]]:
    """What would make this place wetter, drier, warmer or colder.

    Each lever is something an author can do in CartoVox — sculpt a range,
    open a sea, turn the planet's rain or warmth — with its size from this
    world's own fit where there is one, so "lower the range upwind" carries
    the rain the fit charges that range with. ``tool`` names where it is
    done ("sculpt" or "climate"). These are the explanation's own figures
    read the other way round, not a re-run, and say so through "about".
    """
    models = prepared.get("models") or {}
    rain = (models.get("precipitation") or {}).get("coefficients") or {}
    out: Dict[str, List[Dict[str, Any]]] = {"wetter": [], "drier": [], "warmer": [], "colder": []}

    def add(kind, tool, text):
        out[kind].append({"tool": tool, "text": text})

    if upwind.get("available"):
        towards = _compass(upwind.get("from_bearing_deg", 0.0))
        barrier = float(upwind.get("barrier_above_m") or 0.0)
        shadow = float(rain.get("rain shadow") or 0.0)
        if barrier >= 200.0 and shadow < 0.0:
            add("wetter", "sculpt", Text(
                "Lower the high ground upwind, to the {direction}: the air crosses ground {height} m "
                "higher than here and drops its rain there. By this world's own fit that range "
                "takes about {rain} mm a year from this place.",
                direction=towards, height=Figure(barrier, ".0f"), rain=Figure(-shadow * barrier, ".0f")))
        elif shadow < 0.0:
            add("drier", "sculpt", Text(
                "Raise a range upwind, to the {direction}: by this world's own fit every {step} m of "
                "high ground the air must cross takes about {rain} mm a year from this place.",
                direction=towards, step=Figure(LEVER_STEP_M, ".0f"), rain=Figure(-shadow * LEVER_STEP_M, ".0f")))
        share = float(upwind.get("ocean_fetch_share") or 0.0)
        if share < 0.05:
            add("wetter", "sculpt", Text(
                "Bring water closer upwind: none of the air's way here, from the {direction}, "
                "crosses sea. A gulf, inland sea or large lake there would feed it rain.",
                direction=towards))
        elif share < 0.5:
            add("wetter", "sculpt", Text(
                "Bring water closer upwind: only {percent}% of the air's way here, from the "
                "{direction}, crosses sea. A gulf, inland sea or large lake there would feed it rain.",
                percent=Figure(share * 100.0, ".0f"), direction=towards))
        else:
            add("drier", "sculpt", Text(
                "Put land between this place and the sea upwind: {percent}% of the air's way here, "
                "from the {direction}, crosses water and arrives carrying rain.",
                percent=Figure(share * 100.0, ".0f"), direction=towards))
        lift = float(rain.get("orographic lift") or 0.0)
        if lift > 0.0:
            add("wetter", "sculpt", Text(
                "Raise the ground the air climbs on its way here: by this world's own fit every {step} m "
                "of climb wrings about {rain} mm a year more out of it.",
                step=Figure(LEVER_STEP_M, ".0f"), rain=Figure(lift * LEVER_STEP_M, ".0f")))
    cooling = lapse * LEVER_STEP_M / 1000.0
    add("colder", "sculpt", Text(
        "Raise this ground: every {step} m higher is about {degrees} C colder, this world's lapse rate.",
        step=Figure(LEVER_STEP_M, ".0f"), degrees=Figure(cooling, ".1f")))
    if elevation_m >= LEVER_STEP_M:
        add("warmer", "sculpt", Text(
            "Lower this ground: it stands {height} m up, and every {step} m lower is about {degrees} C warmer.",
            height=Figure(elevation_m, ".0f"), step=Figure(LEVER_STEP_M, ".0f"), degrees=Figure(cooling, ".1f")))
    add("wetter", "climate", Text(
        "Raise the planet's rainfall in the Climate panel: every place gets wetter in proportion, "
        "and the terrain stays as it is."))
    add("drier", "climate", Text(
        "Lower the planet's rainfall in the Climate panel: every place gets drier in proportion, "
        "and the terrain stays as it is."))
    add("warmer", "climate", Text(
        "Raise the global temperature in the Climate panel: every place warms by about the same "
        "amount, and the terrain stays as it is."))
    add("colder", "climate", Text(
        "Lower the global temperature in the Climate panel: every place cools by about the same "
        "amount, and the terrain stays as it is."))
    return out


def _departure_block(value: float, baseline: float, terms: List[Dict[str, Any]],
                     unit: str, label: str) -> Dict[str, Any]:
    """Assemble a decomposition and close it with an honest residual."""
    departure = value - baseline
    explained = sum(term["effect"] for term in terms)
    residual = departure - explained
    return {
        "label": label,
        "value": round(float(value), 2),
        "latitude_average": round(float(baseline), 2),
        "departure": round(float(departure), 2),
        "unit": unit,
        "attribution": terms,
        "unexplained": round(float(residual), 2),
        # The property that makes this a decomposition rather than a story.
        "closes": abs(round(explained + residual, 2)
                      - round(departure, 2)) < 0.011,
    }


def build_model(world_dir: str) -> Dict[str, Any]:
    """Fit this world's own climate response, once, for any cell to use."""
    fields = _read_fields(world_dir, (
        "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "wind_u", "wind_v", "sst_anomaly", "ice_thickness_m"))
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))

    elevation = np.asarray(fields["elevation"], dtype=float)
    land = (np.asarray(fields["land"], dtype=bool) if "land" in fields
            else elevation > 0.0)
    upwind = upwind_fields(fields, radius_km)

    from .sphere import Grid, jump_flood_distance
    height, width = elevation.shape
    grid = Grid(width, height, radius_km)
    inland_km, _seed = jump_flood_distance(grid, ~land)
    inland = np.minimum(inland_km / CONTINENTAL_REACH_KM, 1.0)

    # The air over an ice sheet is measured at the ice's surface.
    from .ice_sheets import ice_surface
    surface = ice_surface(elevation, land, fields.get("ice_thickness_m"))
    lift = surface - _zonal_mean(surface, land)
    models: Dict[str, Any] = {}

    if "temp_annual" in fields:
        temperature = np.asarray(fields["temp_annual"], dtype=float)
        # Elevation is not fitted. The simulation applied a known lapse rate,
        # so the answer is already on record — and letting regression find it
        # instead produced 3.3 C per km against the 6.2 the model used,
        # because mountains are also inland and the two predictors traded the
        # effect between them. Known physics is subtracted first and the rest
        # is fitted to what remains.
        lapse = float(getattr(cfg, "lapse_rate_c_per_km", 6.2))
        known = -lift / 1000.0 * lapse
        predictors = {"continentality": inland - _zonal_mean(inland, land)}
        if upwind and upwind.get("has_sst"):
            predictors["ocean current"] = upwind["sst_anomaly_c"]
        fitted = fit_response(
            temperature - _zonal_mean(temperature, land) - known, predictors,
            land, known=known)
        fitted["fixed"] = {"elevation": -lapse / 1000.0}
        fitted["fixed_note"] = Text(
            "Elevation is not fitted: the simulation applied "
            "{lapse} C per km and that is what is charged here.", lapse=Figure(lapse, ".1f"))
        models["temperature"] = fitted

    if "precip_annual" in fields and upwind:
        precipitation = np.asarray(fields["precip_annual"], dtype=float)
        predictors = {
            "upwind fetch": (upwind["ocean_fetch_share"]
                             - _zonal_mean(upwind["ocean_fetch_share"], land)),
            "orographic lift": np.maximum(upwind["net_climb_m"], 0.0),
            "rain shadow": upwind["barrier_above_m"],
        }
        models["precipitation"] = fit_response(
            precipitation - _zonal_mean(precipitation, land), predictors, land,
            # Lift adds rain; a barrier upwind takes it away. Neither may be
            # fitted the other way round.
            signs={"orographic lift": +1, "rain shadow": -1})

    if "temp_warmest" in fields and "temp_coldest" in fields:
        swing = (np.asarray(fields["temp_warmest"], dtype=float)
                 - np.asarray(fields["temp_coldest"], dtype=float))
        predictors = {"distance from the sea": inland - _zonal_mean(inland, land),
                      "elevation": lift}
        models["seasonality"] = fit_response(
            swing - _zonal_mean(swing, land), predictors, land)
        models["seasonality"]["fixed"] = {}

    return {"models": models, "upwind": upwind, "inland": inland,
            "lift": lift, "land": land, "config": cfg,
            "radius_km": radius_km}


#: How each fitted predictor's figure is written in its note.
_NOTES = {
    "elevation": lambda value: f"{value:.0f}",
    "continentality": lambda value: f"{value:.2f}",
    "ocean current": lambda value: f"{abs(value):.1f}",
    "upwind fetch": lambda value: f"{abs(value) * 100.0:.0f}",
    "orographic lift": lambda value: f"{value:.0f}",
    "rain shadow": lambda value: f"{value:.0f}",
    "distance from the sea": lambda value: f"{value:.2f}",
}


def _note_for(name: str, value: float, shape: str = "globe") -> str:
    """A plain sentence for a fitted predictor, filled with the cell's
    figure: interface text (world/ui_text.py), said in the reader's
    language, whose one value is always ``{value}``."""
    if name not in _NOTES:
        return f"{value:.2f}"
    figure, above = _NOTES[name](value), value >= 0
    if shape == "disc":
        if name == "elevation":
            return (Text("{value} m above the average height at this distance from the hub.", value=figure) if above
                    else Text("{value} m below the average height at this distance from the hub.", value=figure))
        if name in ("continentality", "distance from the sea"):
            return Text("{value} of the way inland, against the average at this distance from the hub.", value=figure)
        if name == "ocean current":
            return (Text("The water upwind runs {value} C warmer than is usual at this distance from the hub.", value=figure) if above
                    else Text("The water upwind runs {value} C cooler than is usual at this distance from the hub.", value=figure))
        if name == "upwind fetch":
            return (Text("The wind crosses {value}% more sea on its way here than is usual at this distance from the hub.",
                         value=figure) if above
                    else Text("The wind crosses {value}% less sea on its way here than is usual at this distance from the hub.",
                              value=figure))
    elif shape == "flat":
        if name == "elevation":
            return (Text("{value} m above the average height of this band of the sheet.", value=figure) if above
                    else Text("{value} m below the average height of this band of the sheet.", value=figure))
        if name in ("continentality", "distance from the sea"):
            return Text("{value} of the way inland, against the average of this band of the sheet.", value=figure)
        if name == "ocean current":
            return (Text("The water upwind runs {value} C warmer than is usual in this band of the sheet.", value=figure) if above
                    else Text("The water upwind runs {value} C cooler than is usual in this band of the sheet.", value=figure))
        if name == "upwind fetch":
            return (Text("The wind crosses {value}% more sea on its way here than is usual in this band of the sheet.",
                         value=figure) if above
                    else Text("The wind crosses {value}% less sea on its way here than is usual in this band of the sheet.",
                              value=figure))
    if name == "elevation":
        return (Text("{value} m above the average height at this latitude.", value=figure) if above
                else Text("{value} m below the average height at this latitude.", value=figure))
    if name in ("continentality", "distance from the sea"):
        return Text("{value} of the way inland, against the latitude average.", value=figure)
    if name == "ocean current":
        return (Text("The water upwind runs {value} C warmer than its latitude.", value=figure) if above
                else Text("The water upwind runs {value} C cooler than its latitude.", value=figure))
    if name == "upwind fetch":
        return (Text("The wind crosses {value}% more sea on its way here than is usual at this latitude.",
                     value=figure) if above
                else Text("The wind crosses {value}% less sea on its way here than is usual at this latitude.",
                          value=figure))
    if name == "orographic lift":
        return Text("The air rose {value} m net on its way here.", value=figure)
    return Text("The air crossed ground {value} m higher than here.", value=figure)


def _explain_block(label: str, unit: str, value: float, baseline: float,
                   model: Mapping[str, Any],
                   cell_predictors: Mapping[str, float],
                   shape: str = "globe") -> Dict[str, Any]:
    terms = []
    for name, coefficient in (model.get("fixed") or {}).items():
        contribution = coefficient * float(cell_predictors.get(name, 0.0))
        if abs(contribution) >= 0.005:
            terms.append(_term(name, contribution, unit,
                               _note_for(name,
                                         float(cell_predictors.get(name, 0.0)),
                                         shape)))
    for name, coefficient in (model.get("coefficients") or {}).items():
        contribution = coefficient * float(cell_predictors.get(name, 0.0))
        if abs(contribution) < 0.005:
            continue
        terms.append(_term(name, contribution, unit,
                           _note_for(name, float(cell_predictors.get(name, 0.0)),
                                     shape)))
    block = _departure_block(value, baseline, terms, unit, label)
    block["fit"] = {
        "r_squared": model.get("r_squared", 0.0),
        "samples": model.get("samples", 0),
        "note": Text("Coefficients are fitted to this world rather than assumed, "
                     "so they describe the planet in front of you. The r-squared "
                     "is how much of the variation across all land they account "
                     "for; a low one means these causes are not the whole story "
                     "here."),
    }
    if model.get("fixed_note"):
        block["fit"]["fixed_note"] = model["fixed_note"]
    return block


def _summarise(result: Mapping[str, Any]) -> List[str]:
    """A few readable sentences, strongest cause first."""
    lines = []
    for key in ("temperature", "precipitation", "seasonality"):
        block = result.get(key)
        if not block:
            continue
        unit = block["unit"]
        if result.get("disc"):
            against = "for this distance from the hub"
        elif result.get("flat"):
            against = "for this band of the sheet"
        else:
            against = "for this latitude"
        lines.append(
            f"{block['label']} is {block['value']} {unit}, against "
            f"{block['latitude_average']} {unit} {against}.")
        ranked = sorted(block["attribution"],
                        key=lambda term: -abs(term["effect"]))
        for term in ranked[:2]:
            if abs(term["effect"]) < 0.05:
                continue
            sign = "+" if term["effect"] >= 0 else ""
            lines.append(f"  {term['cause'].capitalize()}: "
                         f"{sign}{term['effect']} {unit}. {term['note']}")
        if abs(block["unexplained"]) >= 0.05:
            lines.append(f"  Unexplained: {block['unexplained']} {unit}.")
    return lines


# ---------------------------------------------------------------------------
# Serving
# ---------------------------------------------------------------------------

#: Fitting reads the whole planet, so a click should not pay for it twice.
#: Keyed by world directory and the data file's modification time, so a
#: re-simulated world refits rather than answering from the old planet.
_MODEL_CACHE: Dict[Tuple[str, float], Dict[str, Any]] = {}
_MODEL_CACHE_LIMIT = 4


def cached_model(world_dir: str) -> Dict[str, Any]:
    path = os.path.join(world_dir, "world_data.npz")
    try:
        stamp = os.path.getmtime(path)
    except OSError as exc:
        raise FileNotFoundError("This world has no saved cell data") from exc
    key = (os.path.realpath(world_dir), stamp)
    model = _MODEL_CACHE.get(key)
    if model is None:
        model = build_model(world_dir)
        if len(_MODEL_CACHE) >= _MODEL_CACHE_LIMIT:
            _MODEL_CACHE.pop(next(iter(_MODEL_CACHE)))
        _MODEL_CACHE[key] = model
    return model


def explain(world_dir: str, latitude: float, longitude: float) -> Dict[str, Any]:
    """The public entry point: explain one cell, reusing this world's fit."""
    return explain_cell(world_dir, latitude, longitude,
                        model=cached_model(world_dir))


def residual_field(world_dir: str, key: str = "temperature",
                   model: Mapping[str, Any] = None) -> Dict[str, Any]:
    """The unexplained part of one response, everywhere on the planet.

    The residual is not only an honesty device. A cell the named causes
    cannot account for is precisely where the model did something they do not
    describe, so this doubles as a way to *find* the places worth looking at
    rather than reporting one score for the whole world.
    """
    prepared = model if model is not None else cached_model(world_dir)
    fitted = prepared["models"].get(key)
    if not fitted or not fitted.get("available"):
        return {"available": False}

    fields = _read_fields(world_dir, (
        "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "wind_u", "wind_v", "sst_anomaly"))
    land = prepared["land"]
    upwind = prepared["upwind"]
    inland = prepared["inland"]
    lift = prepared["lift"]

    if key == "temperature":
        value = np.asarray(fields["temp_annual"], dtype=float)
        lapse = float(getattr(prepared["config"], "lapse_rate_c_per_km", 6.2))
        known = -lift / 1000.0 * lapse
        columns = {"continentality": inland - _zonal_mean(inland, land)}
        if upwind and upwind.get("has_sst"):
            columns["ocean current"] = upwind["sst_anomaly_c"]
    elif key == "precipitation":
        value = np.asarray(fields["precip_annual"], dtype=float)
        known = np.zeros(value.shape)
        columns = {
            "upwind fetch": (upwind["ocean_fetch_share"]
                             - _zonal_mean(upwind["ocean_fetch_share"], land)),
            "orographic lift": np.maximum(upwind["net_climb_m"], 0.0),
            "rain shadow": upwind["barrier_above_m"],
        } if upwind else {}
    else:
        value = (np.asarray(fields["temp_warmest"], dtype=float)
                 - np.asarray(fields["temp_coldest"], dtype=float))
        known = np.zeros(value.shape)
        columns = {"distance from the sea": inland - _zonal_mean(inland, land),
                   "elevation": lift}

    predicted = known + float(fitted.get("offset", 0.0))
    for name, coefficient in (fitted.get("coefficients") or {}).items():
        if name in columns:
            predicted = predicted + coefficient * columns[name]
    residual = (value - _zonal_mean(value, land)) - predicted
    return {"available": True, "residual": np.where(land, residual, np.nan),
            "value": value, "land": land}
