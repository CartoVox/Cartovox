"""The Climate Lab: inspect the model rather than infer it from maps.

CartoVox solves insolation, pressure, winds, currents, moisture transport and
rainfall, and then shows an author nine separate maps and leaves them to work
out how those maps are related. People interested in the climate pipeline kept
asking for the pipeline, not more pictures of its output.

Four surfaces, each answering a question the maps cannot:

* **Profiles** — a slice along the latitude and up the elevation through a
  clicked point, so a place can be seen in the context of its own band and
  its own terrain rather than alone.
* **The moisture path** — where the air that rains here came from, drawn,
  with what it lost climbing on the way.
* **Plausibility, with locations** — a score for a planet says nothing an
  author can act on. These checks name coordinates.
* **The review bundle** — seed, resolved configuration, seasonal evidence and
  the places a reviewer chose, in one file they can send back.

Nothing here re-runs the simulation. Every answer is read from the solved
fields, which is also why each one states what it could not account for.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .climate_explain import (UPWIND_REACH_KM, _read_fields, _zonal_mean,
                              cached_model, explain_cell, residual_field,
                              trace_upwind)

SCHEMA_VERSION = 1

#: Version of the shared finding contract returned by ``plausibility``.
#: Climate Lab's endpoint schema remains at version 1; this nested version lets
#: consumers add defaults for an older finding without mistaking a heuristic
#: question for a scored health failure.
PLAUSIBILITY_FINDING_SCHEMA_VERSION = 2

#: Samples along a profile. Enough to draw, few enough to send.
PROFILE_SAMPLES = 160

#: A plausibility check reports at most this many places, and says how many
#: more it found. Ten thousand pins is not a finding.
MAX_LOCATIONS = 12

#: How far from the fitted expectation a cell must sit to be worth naming.
RESIDUAL_SIGMA = 3.5


def _grid_position(latitude: float, longitude: float, shape):
    height, width = shape
    row = min(height - 1, max(0, int((90.0 - latitude) / 180.0 * height)))
    column = int((longitude + 180.0) / 360.0 * width) % width
    return row, column


def _lat_of(row: int, height: int) -> float:
    return 90.0 - (row + 0.5) * 180.0 / height


def _lon_of(column: int, width: int) -> float:
    return -180.0 + (column + 0.5) * 360.0 / width


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

def profiles(world_dir: str, latitude: float,
             longitude: float) -> Dict[str, Any]:
    """Slices through a clicked point: along its latitude, and up its terrain.

    The latitude slice shows the place among its peers — a wet coast beside
    the dry interior at the same distance from the equator. The elevation
    slice sorts the same band by height, which is what makes the lapse rate
    visible as a line rather than a claim.
    """
    fields = _read_fields(world_dir, (
        "elevation", "land", "temp_annual", "precip_annual"))
    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    row, column = _grid_position(latitude, longitude, elevation.shape)
    land = (np.asarray(fields["land"], dtype=bool) if "land" in fields
            else elevation > 0.0)

    step = max(1, width // PROFILE_SAMPLES)
    columns = np.arange(0, width, step)
    along = {
        "longitude_deg": [round(_lon_of(int(c), width), 3) for c in columns],
        "elevation_m": [round(float(elevation[row, c]), 1) for c in columns],
        "is_land": [bool(land[row, c]) for c in columns],
    }
    for name, key, digits in (("temp_annual", "temperature_c", 2),
                              ("precip_annual", "precip_mm", 1)):
        if name in fields:
            values = np.asarray(fields[name], dtype=float)
            along[key] = [round(float(values[row, c]), digits) for c in columns]

    # Everything on land in this band, ordered by height. The lapse rate is
    # the slope of this cloud, and drawing it is more convincing than saying
    # what the constant is.
    band = slice(max(0, row - 4), min(height, row + 5))
    band_land = land[band, :]
    by_height: Dict[str, Any] = {"available": bool(band_land.any())}
    if band_land.any():
        heights = elevation[band, :][band_land]
        order = np.argsort(heights)
        pick = order[np.linspace(0, order.size - 1,
                                 min(PROFILE_SAMPLES, order.size)).astype(int)]
        by_height["elevation_m"] = [round(float(v), 1)
                                    for v in heights[pick]]
        if "temp_annual" in fields:
            temperature_grid = np.asarray(fields["temp_annual"], dtype=float)
            temperature = temperature_grid[band, :][band_land]
            by_height["temperature_c"] = [round(float(v), 2)
                                          for v in temperature[pick]]

            # Measured on within-row anomalies, not on the raw cloud. A band
            # nine rows deep spans twenty degrees of latitude, and the
            # latitude gradient inside it dragged the fitted slope down to
            # 3.9 C per km on a world built with 6.2. Removing each row's own
            # mean leaves height as the only thing varying.
            rows_index = np.repeat(
                np.arange(band.start, band.stop)[:, None],
                land.shape[1], axis=1)[band_land]
            anomaly_t = np.empty_like(temperature)
            anomaly_h = np.empty_like(heights)
            for value in np.unique(rows_index):
                here = rows_index == value
                anomaly_t[here] = temperature[here] - temperature[here].mean()
                anomaly_h[here] = heights[here] - heights[here].mean()
            if float(np.ptp(anomaly_h)) > 200.0:
                slope = np.polyfit(anomaly_h, anomaly_t, 1)[0]
                by_height["measured_lapse_c_per_km"] = round(
                    float(-slope * 1000.0), 3)
                by_height["lapse_method"] = (
                    "Fitted on within-row anomalies, so the latitude "
                    "gradient across the band does not enter the slope.")

    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    by_height["configured_lapse_c_per_km"] = round(
        float(getattr(cfg, "lapse_rate_c_per_km", 6.2)), 3)

    return {
        "schema_version": SCHEMA_VERSION,
        "latitude_deg": round(_lat_of(row, height), 3),
        "longitude_deg": round(_lon_of(column, width), 3),
        "along_latitude": along,
        "by_elevation": by_height,
        "note": ("The latitude slice is this place among its peers; the "
                 "elevation slice is the same band sorted by height, so the "
                 "lapse rate shows as a slope rather than a claim."),
    }


# ---------------------------------------------------------------------------
# The moisture path
# ---------------------------------------------------------------------------

def moisture_path(world_dir: str, latitude: float, longitude: float,
                  reach_km: float = UPWIND_REACH_KM) -> Dict[str, Any]:
    """Where the air came from, and what it lost climbing to get here."""
    fields = _read_fields(world_dir, (
        "elevation", "land", "wind_u", "wind_v", "precip_annual",
        "temp_annual", "sst_anomaly", "precip_ocean_source_mm",
        "precip_recycled_source_mm", "precip_unresolved_source_mm",
        "moisture_unresolved_fraction"))
    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    row, column = _grid_position(latitude, longitude, elevation.shape)

    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))

    trace = trace_upwind(fields, row, column, radius_km, reach_km=reach_km)
    if not trace.get("available"):
        return {"schema_version": SCHEMA_VERSION, "available": False,
                "note": trace.get("note", "No upwind path could be traced.")}

    land = (np.asarray(fields["land"], dtype=bool) if "land" in fields
            else elevation > 0.0)
    precipitation = fields.get("precip_annual")
    # Reversed so the path reads the way the air travelled: source first.
    steps = list(reversed(trace.get("path") or []))
    points = []
    highest = -math.inf
    wettest = None
    for order, (r, c) in enumerate(steps):
        here = float(elevation[r, c])
        climbing = here > highest
        highest = max(highest, here)
        rain = (round(float(np.asarray(precipitation)[r, c]), 1)
                if precipitation is not None else None)
        # The wettest point on the way, not a sum: rainfall is millimetres
        # per year at a place, and adding it across cells produces a number
        # with no meaning — the first version reported 15,526 mm.
        if rain is not None and (wettest is None or rain > wettest[0]):
            wettest = (rain, here)
        points.append({
            "latitude_deg": round(_lat_of(int(r), height), 3),
            "longitude_deg": round(_lon_of(int(c), width), 3),
            "elevation_m": round(here, 1),
            "over_water": not bool(land[r, c]),
            "precip_mm": rain,
            "climbing": bool(climbing),
        })

    source_fields = {
        "ocean": fields.get("precip_ocean_source_mm"),
        "recycled": fields.get("precip_recycled_source_mm"),
        "unresolved": fields.get("precip_unresolved_source_mm"),
    }
    if all(value is not None for value in source_fields.values()):
        source_mm = {
            key: round(float(np.asarray(value)[row, column]), 1)
            for key, value in source_fields.items()
        }
        total = max(sum(source_mm.values()), 1e-12)
        source_accounting = {
            "method": "versioned_source_tracers",
            "source_mm": source_mm,
            "source_fraction": {
                key: round(value / total, 4)
                for key, value in source_mm.items()
            },
            "note": (
                "Ocean evaporation and recycled terrestrial moisture are "
                "tracked beside the rainfall solve. Unresolved is numerical "
                "transport gain that could not be assigned conservatively."
            ),
        }
    else:
        source_accounting = {
            "method": "legacy_ocean_fetch",
            "source_mm": None,
            "source_fraction": None,
            "note": (
                "This world predates moisture source tracers. Re-simulate to "
                "separate ocean, recycled, and unresolved moisture."
            ),
        }

    return {
        "schema_version": SCHEMA_VERSION,
        "available": True,
        "latitude_deg": round(_lat_of(row, height), 3),
        "longitude_deg": round(_lon_of(column, width), 3),
        "from_bearing_deg": trace["from_bearing_deg"],
        "wind_speed_ms": trace["wind_speed_ms"],
        "reach_km": trace["reach_km"],
        "ocean_fetch_share": trace["ocean_fetch_share"],
        "source_accounting": source_accounting,
        "net_climb_m": trace["net_climb_m"],
        "barrier_above_m": trace["barrier_above_m"],
        "wettest_on_path_mm": (round(wettest[0], 1) if wettest else None),
        "wettest_on_path_elevation_m": (round(wettest[1], 1)
                                        if wettest else None),
        "shortfall_mm": (
            round(wettest[0] - float(np.asarray(precipitation)[row, column]), 1)
            if wettest is not None and precipitation is not None else None),
        "path": points,
        "note": ("The path follows the model's own annual wind backwards. "
                 "The shortfall is how much more rain fell at the wettest "
                 "point on the way than reaches here — the water the air "
                 "gave up before arriving."),
    }


# ---------------------------------------------------------------------------
# Plausibility, with places
# ---------------------------------------------------------------------------

def _locations_from(mask: np.ndarray, strength: np.ndarray, shape,
                    unit: str, limit: int = MAX_LOCATIONS) -> Dict[str, Any]:
    """The worst offenders, as coordinates, plus how many more there were."""
    height, width = shape
    rows, columns = np.nonzero(mask)
    if rows.size == 0:
        return {"count": 0, "locations": []}
    values = np.abs(np.asarray(strength)[rows, columns])
    order = np.argsort(values)[::-1][:limit]
    return {
        "count": int(rows.size),
        "shown": int(min(limit, rows.size)),
        "locations": [{
            "latitude_deg": round(_lat_of(int(rows[i]), height), 3),
            "longitude_deg": round(_lon_of(int(columns[i]), width), 3),
            "value": round(float(np.asarray(strength)[rows[i], columns[i]]), 2),
            "unit": unit,
        } for i in order],
    }


def plausibility(world_dir: str) -> Dict[str, Any]:
    """Climate checks that name coordinates rather than scoring a planet.

    A single number for a world tells an author nothing they can act on. Each
    check here answers "where", and the residual-based one is the interesting
    case: it finds the places the world's own explanation does not cover, so
    it points at whatever the named causes are missing rather than at a rule
    somebody thought to write down.
    """
    fields = _read_fields(world_dir, (
        "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
        "precip_annual", "ice_fraction", "wind_u", "wind_v", "sst_anomaly",
        "precip_ocean_source_mm", "precip_recycled_source_mm",
        "precip_unresolved_source_mm", "moisture_unresolved_fraction"))
    elevation = np.asarray(fields["elevation"], dtype=float)
    shape = elevation.shape
    land = (np.asarray(fields["land"], dtype=bool) if "land" in fields
            else elevation > 0.0)
    checks: List[Dict[str, Any]] = []

    land_cells = max(int(land.sum()), 1)

    def add(check_id, title, status, summary, found, note="", *,
            category="plausibility_warning", confidence="medium",
            score_effect=0, units=None, evidence=None,
            recommended_action="Inspect the named cells and their climate explanation.",
            layer="relief"):
        # A check whose own note admits the finding can be legitimate should
        # not shout. Severity follows how much of the world is involved.
        share = found.get("count", 0) / land_cells
        if status == "warning" and share < 0.02:
            status = "note"
        if status == "pass":
            severity = "none"
        elif category == "question_to_inspect":
            severity = "question"
        else:
            severity = status
        affected_share = round(share, 5)
        checks.append({
            "finding_schema_version": PLAUSIBILITY_FINDING_SCHEMA_VERSION,
            "id": check_id,
            "title": title,
            "status": status,
            "category": category,
            "severity": severity,
            "confidence": confidence,
            "score_effect": int(score_effect),
            "summary": summary,
            "affected_count": int(found.get("count", 0)),
            "affected_share": affected_share,
            "units": units,
            "evidence": dict(evidence or {}),
            "caveat": note,
            "recommended_action": recommended_action,
            "layer": layer,
            # Compatibility aliases retained for existing review bundles and
            # third-party readers while they adopt the explicit contract.
            "note": note,
            "share_of_land": affected_share,
            **found,
        })

    # 1. Ice where it is comfortably above freezing.
    if "ice_fraction" in fields and "temp_annual" in fields:
        ice = np.asarray(fields["ice_fraction"], dtype=float)
        temperature = np.asarray(fields["temp_annual"], dtype=float)
        mask = (ice > 0.35) & (temperature > 5.0)
        found = _locations_from(mask, temperature, shape, "C")
        add("climate.warm_ice", "Ice on warm ground",
            "warning" if found["count"] else "pass",
            f"{found['count']} cells hold ice where the annual mean is above "
            "5 C." if found["count"] else
            "No ice sits on ground that is comfortably above freezing.",
            found,
            "Permanent ice needs a cold season, not merely a cold year, so a "
            "few cells here can be legitimate; a field of them is not.",
            units="C",
            evidence={"ice_fraction_minimum": 0.35,
                      "annual_temperature_minimum_c": 5.0},
            recommended_action=(
                "Inspect the temperature and ice layers at the named cells; "
                "compare the coldest season before changing the world."),
            layer="temperature")

    # 2. Heavy rain whose saved moisture accounting cannot explain.
    model = cached_model(world_dir)
    upwind = model.get("upwind") or {}
    if ("precip_annual" in fields
            and "moisture_unresolved_fraction" in fields):
        precipitation = np.asarray(fields["precip_annual"], dtype=float)
        unresolved = np.asarray(
            fields["moisture_unresolved_fraction"], dtype=float)
        mask = land & (precipitation > 1500.0) & (unresolved > 0.15)
        found = _locations_from(mask, unresolved, shape, "fraction")
        add("climate.rain_without_source", "Rain with unresolved moisture source",
            "warning" if found["count"] else "pass",
            f"{found['count']} wet cells derive over 15% of their diagnosed "
            "moisture from unresolved numerical transport."
            if found["count"] else
            "Heavy rainfall is attributable to ocean or recycled moisture.",
            found,
            "Unresolved moisture is a model-accounting limitation, not proof "
            "that the place could not be wet.",
            category="plausibility_warning", confidence="high",
            units="fraction", evidence={
                "method": "versioned_source_tracers",
                "annual_precipitation_minimum_mm": 1500.0,
                "unresolved_source_fraction_minimum": 0.15,
            },
            recommended_action=(
                "Inspect the moisture path and source fractions; treat a broad "
                "unresolved field as a solver-calibration issue."),
            layer="precipitation")
    elif "precip_annual" in fields and upwind:
        precipitation = np.asarray(fields["precip_annual"], dtype=float)
        dry_fetch = upwind["ocean_fetch_share"] < 0.02
        mask = land & dry_fetch & (precipitation > 1500.0)
        found = _locations_from(mask, precipitation, shape, "mm")
        add("climate.rain_without_source", "Rain without nearby ocean fetch",
            "note" if found["count"] else "pass",
            f"{found['count']} cells receive over 1,500 mm although the air "
            "path sampled by this diagnostic crossed almost no water."
            if found["count"] else
            "Heavy rainfall everywhere has an upwind moisture source.",
            found,
            "Recycled continental moisture is real, so this is a question "
            "rather than an error. The diagnostic measures ocean fetch, not "
            "all terrestrial evapotranspiration and moisture recycling.",
            category="question_to_inspect", confidence="medium", units="mm/year",
            evidence={"annual_precipitation_minimum_mm": 1500.0,
                      "ocean_fetch_share_maximum": 0.02,
                      "method": "legacy_ocean_fetch"},
            recommended_action=(
                "Open the precipitation layer and inspect the moisture path; "
                "look for continental recycling before treating it as a fault."),
            layer="precipitation")

    # 3. A summer colder than the annual mean, or a winter warmer than it.
    if "temp_warmest" in fields and "temp_coldest" in fields:
        warm = np.asarray(fields["temp_warmest"], dtype=float)
        cold = np.asarray(fields["temp_coldest"], dtype=float)
        annual = np.asarray(fields["temp_annual"], dtype=float)
        mask = (warm < annual - 0.01) | (cold > annual + 0.01)
        found = _locations_from(mask, warm - cold, shape, "C")
        add("climate.season_ordering", "Seasons out of order",
            "error" if found["count"] else "pass",
            f"{found['count']} cells report a warmest season below the annual "
            "mean or a coldest season above it." if found["count"] else
            "Every cell's warmest and coldest seasons bracket its annual mean.",
            found,
            "This one has no benign reading: it would mean the seasonal "
            "aggregation disagrees with itself.",
            category="health_failure", confidence="high", score_effect=-18,
            units="C",
            evidence={"comparison": (
                "warmest >= annual >= coldest for every cell")},
            recommended_action=(
                "Regenerate the climate fields and inspect seasonal aggregation "
                "at the first named cell."),
            layer="temperature")

    # 4. Where this world's own explanation runs out.
    for key, unit, label in (("temperature", "C", "Temperature"),
                             ("precipitation", "mm", "Rainfall")):
        residual = residual_field(world_dir, key, model=model)
        if not residual.get("available"):
            continue
        values = residual["residual"]
        finite = np.isfinite(values)
        if not finite.any():
            continue
        sigma = float(np.nanstd(values[finite]))
        if sigma <= 0.0:
            continue
        mask = finite & (np.abs(values) > RESIDUAL_SIGMA * sigma)
        found = _locations_from(mask, values, shape, unit)
        add(f"climate.unexplained_{key}", f"{label} the causes do not explain",
            "note" if found["count"] else "pass",
            f"{found['count']} cells sit more than {RESIDUAL_SIGMA:g} standard "
            f"deviations from what latitude, terrain and fetch predict."
            if found["count"] else
            f"{label} everywhere is within {RESIDUAL_SIGMA:g} standard "
            "deviations of its explanation.",
            found,
            "Not a fault. These are the places worth looking at, because "
            "something is happening there that the named causes do not "
            "describe.",
            category="question_to_inspect", confidence="low", units=unit,
            evidence={"residual_sigma_threshold": RESIDUAL_SIGMA,
                      "named_causes": ["latitude", "terrain", "ocean fetch"]},
            recommended_action=(
                f"Inspect the {key} explanation at the named cells and compare "
                "it with neighboring terrain and moisture paths."),
            layer="temperature" if key == "temperature" else "precipitation")

    counts: Dict[str, int] = {}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "finding_schema_version": PLAUSIBILITY_FINDING_SCHEMA_VERSION,
        "checks": checks,
        "counts": counts,
        "note": ("Every check names coordinates. A single score for a planet "
                 "is not something an author can act on."),
    }


# ---------------------------------------------------------------------------
# The review bundle
# ---------------------------------------------------------------------------

def review_bundle(world_dir: str,
                  locations: Sequence[Mapping[str, Any]] = (),
                  reviewer_note: str = "") -> Dict[str, Any]:
    """Everything a climate reviewer needs to reproduce and argue with a world.

    Seed and resolved configuration so the world can be rebuilt; the fitted
    response and its explanatory power so the reviewer can see what the model
    accounts for; the plausibility checks with their coordinates; and a full
    explanation of every place the reviewer picked out.
    """
    from .config import load_saved_config
    from .manifest import read_json

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, migration = load_saved_config(saved)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}

    model = cached_model(world_dir)
    fitted = {}
    for key, block in (model.get("models") or {}).items():
        fitted[key] = {
            "explains_share": block.get("r_squared"),
            "coefficients": block.get("coefficients"),
            "fixed": block.get("fixed"),
            "dropped": block.get("dropped"),
            "samples": block.get("samples"),
        }

    places = []
    for entry in list(locations)[:40]:
        try:
            latitude = float(entry.get("lat", entry.get("latitude_deg")))
            longitude = float(entry.get("lon", entry.get("longitude_deg")))
        except (TypeError, ValueError):
            continue
        try:
            places.append({
                "label": str(entry.get("label") or "")[:120],
                "explanation": explain_cell(world_dir, latitude, longitude,
                                            model=model),
                "moisture_path": moisture_path(world_dir, latitude, longitude),
            })
        except (OSError, ValueError):
            continue

    orbital = read_json(os.path.join(world_dir, "orbital_forcing.json"), {})
    return {
        "schema_version": SCHEMA_VERSION,
        "format": "atlas-climate-review",
        "world": {
            "id": manifest.get("id") or os.path.basename(
                os.path.realpath(world_dir)),
            "name": manifest.get("name") or summary.get("name"),
            "seed": saved.get("seed", getattr(cfg, "seed", None)),
            "preset": manifest.get("preset"),
        },
        "resolved_config": saved,
        "config_migration": migration,
        "planet": {
            "radius_km": getattr(cfg, "radius_km", None),
            "axial_tilt_deg": getattr(cfg, "axial_tilt_deg", None),
            "day_length_hours": getattr(cfg, "day_length_hours", None),
            "rotation_direction": getattr(cfg, "rotation_direction", None),
            "year_length_days": getattr(cfg, "year_length_days", None),
            "orbital_eccentricity": getattr(cfg, "orbital_eccentricity", None),
            "surface_pressure_bar": getattr(cfg, "surface_pressure_bar", None),
            "lapse_rate_c_per_km": getattr(cfg, "lapse_rate_c_per_km", None),
            "climate_samples_per_year": getattr(
                cfg, "climate_samples_per_year", None),
        },
        "orbital_forcing": orbital or None,
        "fitted_response": fitted,
        "plausibility": plausibility(world_dir),
        "reviewed_locations": places,
        "reviewer_note": str(reviewer_note or "")[:4000],
        "limits": [
            "Attributions are diagnostics read from the solved fields, not a "
            "re-run of the model; each states what it could not account for.",
            "Coefficients are fitted to this world, so they describe this "
            "planet and should not be carried to another.",
            "Nothing here is sent anywhere. The bundle is written locally and "
            "shared only if you choose to.",
        ],
    }


# ---------------------------------------------------------------------------
# The seasonal scrubber
# ---------------------------------------------------------------------------

#: Fields saved per season by `generate.py`.
SEASONAL_LAYERS = {
    "temperature": {"label": "Temperature", "unit": "C"},
    "pressure": {"label": "Surface pressure anomaly", "unit": "rel"},
    "wind_u": {"label": "Wind, eastward", "unit": "m/s"},
    "wind_v": {"label": "Wind, northward", "unit": "m/s"},
    # Saved as the solver's relative rainfall; read out as mm a year at
    # that season's rate (``_seasonal_rain_rates``), as Koppen reads it.
    "precip_raw": {"label": "Rainfall, yearly rate", "unit": "mm"},
}


def _block_mean(values: np.ndarray, shape) -> np.ndarray:
    """``values`` reduced to a stored frame's grid, the way the frames were
    (``climate.seasonal_frames``: a block mean over whole blocks)."""
    values = np.asarray(values, dtype=float)
    rows, columns = (int(value) for value in shape)
    if values.shape == (rows, columns):
        return values
    down = max(1, values.shape[0] // rows)
    across = max(1, values.shape[1] // columns)
    return values[:rows * down, :columns * across].reshape(
        rows, down, columns, across).mean(axis=(1, 3))


def _seasonal_rain_rates(world_dir: str, data, season_names):
    """The saved seasonal rainfall as mm/year rates, by season.

    ``season_*_precip_raw`` is relative rainfall from before the solver
    calibrated it, a few units where the annual map says hundreds of
    millimetres. Each frame cell is scaled so its four samples average,
    season-weighted, to that cell's saved annual precipitation. Without all
    four samples and the annual field there is nothing to scale against.

    Returns the rates by season, the full-grid annual field and that field
    at the frames' grid, or None.
    """
    from .decision_maps import (SEASONS, season_weights_for,
                                seasonal_precip_rates)
    names = [f"season_{name}_precip_raw" for name in SEASONS]
    if (list(season_names) != list(SEASONS)
            or not set(names + ["precip_annual"]).issubset(data.files)):
        return None
    raw = np.stack([np.asarray(data[name], dtype=float) for name in names])
    annual = _block_mean(data["precip_annual"], raw.shape[1:])
    rates = seasonal_precip_rates(raw, annual, season_weights_for(world_dir))
    return ({season: rates[index] for index, season in enumerate(SEASONS)},
            np.asarray(data["precip_annual"], dtype=float), annual)


def _frame_resolution_note(shape) -> str:
    """What the stored seasonal grid is, said with the divisor it was stored at."""
    from .climate import SEASONAL_FRAME_DIVISOR as divisor
    height, width = (int(value) for value in shape)
    share = "half" if divisor == 2 else f"1/{divisor}"
    return (f"Seasonal frames are stored at {share} the simulation resolution "
            f"each way, {width} × {height} cells. They show where a pattern "
            "is, not a value to quote; the cell inspector reads the full grid.")


def seasonal_frames(world_dir: str, layer: str = "temperature",
                    at: Mapping[str, float] = None) -> Dict[str, Any]:
    """One layer across the year, for scrubbing.

    Saved at half resolution, which is what a scrubber needs — it is for
    reading the pattern move, and the cell inspector still answers exact
    values from the full-resolution annual fields. A world generated before
    these frames were kept says so rather than showing a blank year.
    """
    if layer not in SEASONAL_LAYERS:
        raise ValueError(f"Unknown seasonal layer {layer!r}")
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")

    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    season_names = list(getattr(cfg, "seasons", ()) or
                        ("midwinter", "spring", "midsummer", "autumn"))

    frames = []
    point_series = []
    with np.load(path, allow_pickle=False) as data:
        available = set(data.files)
        rain_rates = (_seasonal_rain_rates(world_dir, data, season_names)
                      if layer == "precip_raw" else None)
        for name in season_names:
            key = f"season_{name}_{layer}"
            if key not in available:
                continue
            if layer == "precip_raw" and rain_rates is None:
                continue
            values = (rain_rates[0][name] if rain_rates is not None
                      else np.asarray(data[key], dtype=float))
            finite = values[np.isfinite(values)]
            frames.append({
                "season": name,
                "shape": list(values.shape),
                "min": round(float(finite.min()), 3) if finite.size else None,
                "max": round(float(finite.max()), 3) if finite.size else None,
                "mean": round(float(finite.mean()), 3) if finite.size else None,
            })
            if at:
                height, width = values.shape
                row, column = _grid_position(
                    float(at.get("lat", 0.0)), float(at.get("lon", 0.0)),
                    values.shape)
                value = float(values[row, column])
                if rain_rates is not None:
                    # A point is quoted against its own cell's annual
                    # rainfall, the figure the cell inspector shows, not
                    # the frame block's average of it.
                    _rates, annual, frame_annual = rain_rates
                    cell = _grid_position(
                        float(at.get("lat", 0.0)), float(at.get("lon", 0.0)),
                        annual.shape)
                    block = float(frame_annual[row, column])
                    value = (value * float(annual[cell]) / block
                             if block > 0 else 0.0)
                point_series.append({
                    "season": name,
                    "value": round(value, 3),
                })

    if not frames:
        return {
            "schema_version": SCHEMA_VERSION,
            "available": False,
            "layer": layer,
            "note": ("This world was generated before seasonal frames were "
                     "kept. Re-simulate it to scrub through its year; the "
                     "annual and extreme-season maps are unaffected."),
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "available": True,
        "layer": layer,
        "label": SEASONAL_LAYERS[layer]["label"],
        "unit": SEASONAL_LAYERS[layer]["unit"],
        "layers": [{"id": key, **value}
                   for key, value in SEASONAL_LAYERS.items()],
        "frames": frames,
        "at_point": point_series or None,
        "resolution_note": _frame_resolution_note(frames[0]["shape"]),
    }


# ---------------------------------------------------------------------------
# Before and after
# ---------------------------------------------------------------------------

#: Parameters a comparison may change. Each is a cause the climate model
#: actually reads; anything else would produce a difference map with no
#: mechanism behind it.
COMPARABLE = {
    "axial_tilt_deg": "Axial tilt",
    "day_length_hours": "Day length",
    "rotation_direction": "Spin direction",
    "year_length_days": "Year length",
    "surface_pressure_bar": "Surface pressure",
    "solar_constant": "Stellar flux",
    "orbital_eccentricity": "Orbital eccentricity",
    "atmospheric_greenhouse_c": "Greenhouse warming",
    "target_ice_fraction": "Ice target",
    "climate_samples_per_year": "Climate samples a year",
}

#: Working grid for a comparison. Climate is re-solved twice, so this trades
#: a coarse answer now against an exact one in several minutes — and the
#: question a comparison asks is "which way and roughly how much".
COMPARE_WIDTH = 180
COMPARE_HEIGHT = 90


def _downsample(field: np.ndarray, height: int, width: int) -> np.ndarray:
    source = np.asarray(field, dtype=float)
    rows = np.clip((np.arange(height) + 0.5) / height * source.shape[0],
                   0, source.shape[0] - 1).astype(int)
    columns = np.clip((np.arange(width) + 0.5) / width * source.shape[1],
                      0, source.shape[1] - 1).astype(int)
    return source[np.ix_(rows, columns)]


def compare_climate(world_dir: str, changes: Mapping[str, Any],
                    width: int = COMPARE_WIDTH,
                    height: int = COMPARE_HEIGHT) -> Dict[str, Any]:
    """Re-solve this world's climate with one thing changed, and diff it.

    The terrain is held fixed and taken from the world itself, so the only
    difference between the two runs is what the author asked to change. That
    is what makes the result a comparison rather than two different planets.

    Solved at a coarse working resolution, and the response says so: the
    question is which way and roughly how much, not a value to quote.
    """
    import dataclasses

    from .climate import Climate
    from .config import LIMITS, clamp_field, load_saved_config
    from .manifest import read_json
    from .sphere import Grid

    requested = {}
    rejected = {}
    for name, value in (changes or {}).items():
        if name not in COMPARABLE:
            rejected[name] = ("not a parameter the climate model reads; a "
                              "difference map for it would have no mechanism "
                              "behind it")
            continue
        try:
            requested[name] = clamp_field(name, value)[0]
        except (TypeError, ValueError) as exc:
            rejected[name] = str(exc)
    if not requested:
        raise ValueError("Nothing comparable was changed. Comparable: "
                         + ", ".join(sorted(COMPARABLE)))

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    base_cfg, _migration = load_saved_config(saved)
    fields = _read_fields(world_dir, ("elevation", "land"))
    elevation = _downsample(fields["elevation"], height, width)
    land = (_downsample(np.asarray(fields["land"], dtype=float), height,
                        width) > 0.5
            if "land" in fields else elevation > 0.0)

    base_cfg = dataclasses.replace(
        base_cfg, width=width, height=height,
        moisture_iterations=min(int(getattr(base_cfg, "moisture_iterations",
                                            40)), 24),
        current_iterations=min(int(getattr(base_cfg, "current_iterations",
                                           90)), 60))
    changed_cfg = dataclasses.replace(base_cfg, **requested)
    grid = Grid(width, height, float(getattr(base_cfg, "radius_km", 6100.0)))

    before = Climate(grid, base_cfg, elevation, land).run()
    after = Climate(grid, changed_cfg, elevation, land).run()

    area = np.asarray(grid.cell_area_km2, dtype=float)
    comparisons = []
    for key, label, unit, digits in (
            ("temp_annual", "Annual mean temperature", "C", 2),
            ("precip_annual", "Annual rainfall", "mm", 1),
            ("ice_fraction", "Ice cover", "share", 4)):
        first = getattr(before, key, None)
        second = getattr(after, key, None)
        if first is None or second is None:
            continue
        first = np.asarray(first, dtype=float)
        second = np.asarray(second, dtype=float)
        difference = second - first
        on_land = land & np.isfinite(difference)
        found = _locations_from(on_land, difference, difference.shape, unit)
        comparisons.append({
            "field": key,
            "label": label,
            "unit": unit,
            "before_mean": round(float(np.average(first, weights=area)), digits),
            "after_mean": round(float(np.average(second, weights=area)), digits),
            "mean_change": round(
                float(np.average(difference, weights=area)), digits),
            "land_mean_change": (
                round(float(np.average(difference[land], weights=area[land])),
                      digits) if land.any() else None),
            "largest_changes": found["locations"],
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "changed": {name: {"label": COMPARABLE[name],
                           "from": getattr(base_cfg, name, None),
                           "to": value}
                    for name, value in requested.items()},
        "rejected": rejected,
        "resolution": {"width": width, "height": height},
        "comparisons": comparisons,
        "note": ("Terrain is held fixed and taken from this world, so the "
                 "only difference between the two runs is what you changed. "
                 f"Both are solved at {width}x{height}, which answers which "
                 "way and roughly how much — not a value to quote."),
    }
