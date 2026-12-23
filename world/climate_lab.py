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

The inspectors read saved solved fields. The comparison below re-solves
climate twice on fixed coarse terrain; its summary and map previews use those
same two results and state their resolution and limits.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .hover_reading import world_shape
from .ui_text import Figure, Joined, Text, messages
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
                by_height["lapse_method"] = _lapse_method(world_dir)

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
        "note": _profile_note(world_dir),
    }


def _profile_note(world_dir: str) -> Text:
    shape = world_shape(world_dir)
    if shape == "disc":
        return Text("The ring at this distance from the hub is this place among "
                    "its peers; the elevation slice is the same band sorted by "
                    "height, so the lapse rate shows as a slope rather than a claim.")
    if shape == "flat":
        return Text("The slice across this band of the sheet is this place among "
                    "its peers; the elevation slice is the same band sorted by "
                    "height, so the lapse rate shows as a slope rather than a claim.")
    return Text("The latitude slice is this place among its peers; the "
                "elevation slice is the same band sorted by height, so the "
                "lapse rate shows as a slope rather than a claim.")


def _lapse_method(world_dir: str) -> Text:
    shape = world_shape(world_dir)
    if shape == "disc":
        return Text("Fitted on within-row anomalies, so the change from hub to "
                    "rim across the band does not enter the slope.")
    if shape == "flat":
        return Text("Fitted on within-row anomalies, so the change across the "
                    "sheet's bands does not enter the slope.")
    return Text("Fitted on within-row anomalies, so the latitude "
                "gradient across the band does not enter the slope.")


def _residual_summary(world_dir: str, count: int, sigma: Any) -> Text:
    shape = world_shape(world_dir)
    if shape == "disc":
        return Text("{count} cells sit more than {sigma} standard deviations "
                    "from what distance from the hub, terrain and fetch predict.",
                    count=count, sigma=sigma)
    if shape == "flat":
        return Text("{count} cells sit more than {sigma} standard deviations "
                    "from what this band of the sheet, terrain and fetch predict.",
                    count=count, sigma=sigma)
    return Text("{count} cells sit more than {sigma} standard deviations "
                "from what latitude, terrain and fetch predict.",
                count=count, sigma=sigma)


# ---------------------------------------------------------------------------
# The moisture path
# ---------------------------------------------------------------------------

def _rain_sources(fields, row, column):
    """Read the destination's saved tracer budget independently of its wind."""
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
        return {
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
        return {
            "method": "legacy_ocean_fetch",
            "source_mm": None,
            "source_fraction": None,
            "note": (
                "This world predates moisture source tracers. Re-simulate to "
                "separate ocean, recycled, and unresolved moisture."
            ),
        }


def moisture_path(world_dir: str, latitude: float, longitude: float,
                  reach_km: float = UPWIND_REACH_KM) -> Dict[str, Any]:
    """Read the saved rain sources and sample the annual upwind corridor."""
    fields = _read_fields(world_dir, (
        "elevation", "land", "wind_u", "wind_v", "precip_annual",
        "temp_annual", "sst_anomaly", "precip_ocean_source_mm",
        "precip_recycled_source_mm", "precip_unresolved_source_mm",
        "ocean_evaporation_mm", "land_evapotranspiration_mm"))
    elevation = np.asarray(fields["elevation"], dtype=float)
    height, width = elevation.shape
    row, column = _grid_position(latitude, longitude, elevation.shape)

    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    radius_km = float(getattr(cfg, "radius_km", 6100.0))

    accounting = _rain_sources(fields, row, column)
    trace = trace_upwind(fields, row, column, radius_km, reach_km=reach_km)
    if not trace.get("available"):
        return {"schema_version": SCHEMA_VERSION, "available": False, "source_accounting": accounting,
                "note": trace.get("note", "No upwind path could be traced.")}

    land = (np.asarray(fields["land"], dtype=bool) if "land" in fields
            else elevation > 0.0)
    precipitation = fields.get("precip_annual")
    # Reversed so the path reads the way the air travelled: source first.
    steps = list(reversed(trace.get("path") or []))
    points = []
    highest = -math.inf
    wettest = None
    source_sites = {}
    for r, c in steps:
        here = float(elevation[r, c])
        climbing = here > highest
        highest = max(highest, here)
        rain = (round(float(np.asarray(precipitation)[r, c]), 1)
                if precipitation is not None else None)
        # The wettest point on the way, not a sum: rainfall is millimetres
        # per year at a place, and adding it across cells produces a number
        # with no meaning — the first version reported 15,526 mm.
        if rain is not None and (wettest is None or rain > wettest[0]):
            wettest = (rain, here, r, c)
        # Annual wind gives a possible corridor. Evaporation is a measured
        # local flux; it does not identify where a particular parcel began.
        surface = "land" if land[r, c] else "ocean"
        flux = fields.get("land_evapotranspiration_mm" if land[r, c] else "ocean_evaporation_mm")
        if flux is not None:
            value = float(flux[r, c])
            if math.isfinite(value) and value > source_sites.get(surface, {}).get("evaporation_mm", 0):
                source_sites[surface] = {
                    "surface": surface, "latitude_deg": round(_lat_of(int(r), height), 3),
                    "longitude_deg": round(_lon_of(int(c), width), 3), "evaporation_mm": value,
                }
        points.append({
            "latitude_deg": round(_lat_of(int(r), height), 3),
            "longitude_deg": round(_lon_of(int(c), width), 3),
            "elevation_m": round(here, 1),
            "over_water": not bool(land[r, c]),
            "precip_mm": rain,
            "climbing": bool(climbing),
        })


    return {
        "schema_version": SCHEMA_VERSION,
        "available": True,
        "latitude_deg": round(_lat_of(row, height), 3),
        "longitude_deg": round(_lon_of(column, width), 3),
        "from_bearing_deg": trace["from_bearing_deg"],
        "wind_speed_ms": trace["wind_speed_ms"],
        "reach_km": trace["reach_km"],
        "ocean_fetch_share": trace["ocean_fetch_share"],
        "source_accounting": accounting,
        "upwind_evaporation_sites": list(source_sites.values()),
        "net_climb_m": trace["net_climb_m"],
        "barrier_above_m": trace["barrier_above_m"],
        "wettest_on_path_mm": (round(wettest[0], 1) if wettest else None),
        "wettest_on_path_location": ({"latitude_deg": round(_lat_of(int(wettest[2]), height), 3),
                                     "longitude_deg": round(_lon_of(int(wettest[3]), width), 3)}
                                    if wettest else None),
        "wettest_on_path_elevation_m": (round(wettest[1], 1)
                                        if wettest else None),
        "shortfall_mm": (
            round(wettest[0] - float(np.asarray(precipitation)[row, column]), 1)
            if wettest is not None and precipitation is not None else None),
        "path": points,
        "note": ("The path follows the model's own annual wind backwards. "
                 "The shortfall is how much more rain fell at the wettest "
                 "point on the way than at this cell."),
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


def _author_ground(world_dir: str, land: np.ndarray):
    """The ground the author supplied on an imported or drawn world, or None."""
    from .config import load_saved_config
    from .health_places import author_ground
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        cfg, _migration = load_saved_config(saved)
    except (TypeError, ValueError):
        return None
    return author_ground(cfg, world_dir, land)


def _finding_place(mask, strength, check_id: str, author) -> Dict[str, Any]:
    """A finding's place around its worst cell, and whose ground it is on.

    The same place the Simulation health findings save
    (world/health_places.py), so Show on map frames and outlines it.
    """
    from .health_places import ground_reading, mask_place
    if mask is None or not np.asarray(mask).any():
        return {}
    mask = np.asarray(mask, dtype=bool)
    focus = None
    if strength is not None:
        rows, columns = np.nonzero(mask)
        worst = int(np.argmax(np.abs(np.asarray(strength)[rows, columns])))
        focus = (int(rows[worst]), int(columns[worst]))
    place = mask_place(mask, "cells", focus=focus)
    out: Dict[str, Any] = {"place": place} if place else {}
    reading = ground_reading(check_id, place, author)
    if reading is not None:
        out["ground"] = reading
    return out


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
    # A disc world's checks keep to the disc: past its rim is its hidden
    # globe's sea and land the disc never shows.
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    if disc is not None:
        rows_lat = 90.0 - (np.arange(shape[0]) + 0.5) * 180.0 / shape[0]
        land = land & (rows_lat >= 90.0 - float(disc["rim_deg"]))[:, None]
    checks: List[Dict[str, Any]] = []

    land_cells = max(int(land.sum()), 1)
    author = _author_ground(world_dir, land)

    def add(check_id, title, status, summary, found, note="", *,
            category="plausibility_warning", confidence="medium",
            score_effect=0, units=None, evidence=None,
            recommended_action=Text("Inspect the named cells and their climate explanation."),
            layer="relief", mask=None, strength=None, explain=False):
        # A check whose own note admits the finding can be legitimate should
        # not shout. Severity follows how much of the world is involved.
        share = found.get("count", 0) / land_cells
        located = _finding_place(mask, strength, check_id, author) if found.get("count") else {}
        if explain and found.get("count"):
            # Explain this cell at the worst place (web/cell-inspector.js),
            # where a large rainfall surplus links on to the moisture map.
            located["explain"] = {"kind": "climate"}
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
            **located,
        })
        # The words in the reader's language (world/ui_text.py): the
        # English stays in each field for exports and older readers.
        said = messages(checks[-1], ("title", "summary", "caveat", "note",
                                     "recommended_action"))
        if said is not None:
            checks[-1]["i18n"] = said

    # 1. Ice where it is comfortably above freezing.
    if "ice_fraction" in fields and "temp_annual" in fields:
        ice = np.asarray(fields["ice_fraction"], dtype=float)
        temperature = np.asarray(fields["temp_annual"], dtype=float)
        mask = (ice > 0.35) & (temperature > 5.0)
        found = _locations_from(mask, temperature, shape, "C")
        add("climate.warm_ice", Text("Ice on warm ground"),
            "warning" if found["count"] else "pass",
            Text("{count} cells hold ice where the annual mean is above 5 C.",
                 count=found["count"]) if found["count"] else
            Text("No ice sits on ground that is comfortably above freezing."),
            found,
            Text("Permanent ice needs a cold season, not merely a cold year, so a "
                 "few cells here can be legitimate; a field of them is not."),
            units="C",
            evidence={"ice_fraction_minimum": 0.35,
                      "annual_temperature_minimum_c": 5.0},
            recommended_action=Text(
                "Inspect the temperature and ice layers at the named cells; "
                "compare the coldest season before changing the world."),
            layer="temperature", mask=mask, strength=temperature)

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
        add("climate.rain_without_source", Text("Rain with unresolved moisture source"),
            "warning" if found["count"] else "pass",
            Text("{count} wet cells derive over 15% of their diagnosed "
                 "moisture from unresolved numerical transport.", count=found["count"])
            if found["count"] else
            Text("Heavy rainfall is attributable to ocean or recycled moisture."),
            found,
            Text("Unresolved moisture is a model-accounting limitation, not proof "
                 "that the place could not be wet."),
            category="plausibility_warning", confidence="high",
            units="fraction", evidence={
                "method": "versioned_source_tracers",
                "annual_precipitation_minimum_mm": 1500.0,
                "unresolved_source_fraction_minimum": 0.15,
            },
            recommended_action=Text(
                "Inspect the moisture path and source fractions; treat a broad "
                "unresolved field as a solver-calibration issue."),
            layer="precipitation", mask=mask, strength=unresolved, explain=True)
    elif "precip_annual" in fields and upwind:
        precipitation = np.asarray(fields["precip_annual"], dtype=float)
        dry_fetch = upwind["ocean_fetch_share"] < 0.02
        mask = land & dry_fetch & (precipitation > 1500.0)
        found = _locations_from(mask, precipitation, shape, "mm")
        add("climate.rain_without_source", Text("Rain without nearby ocean fetch"),
            "note" if found["count"] else "pass",
            Text("{count} cells receive over 1,500 mm although the air "
                 "path sampled by this diagnostic crossed almost no water.",
                 count=found["count"])
            if found["count"] else
            Text("Heavy rainfall everywhere has an upwind moisture source."),
            found,
            Text("Recycled continental moisture is real, so this is a question "
                 "rather than an error. The diagnostic measures ocean fetch, not "
                 "all terrestrial evapotranspiration and moisture recycling."),
            category="question_to_inspect", confidence="medium", units="mm/year",
            evidence={"annual_precipitation_minimum_mm": 1500.0,
                      "ocean_fetch_share_maximum": 0.02,
                      "method": "legacy_ocean_fetch"},
            recommended_action=Text(
                "Open the precipitation layer and inspect the moisture path; "
                "look for continental recycling before treating it as a fault."),
            layer="precipitation", mask=mask, strength=precipitation, explain=True)

    # 3. A summer colder than the annual mean, or a winter warmer than it.
    if "temp_warmest" in fields and "temp_coldest" in fields:
        warm = np.asarray(fields["temp_warmest"], dtype=float)
        cold = np.asarray(fields["temp_coldest"], dtype=float)
        annual = np.asarray(fields["temp_annual"], dtype=float)
        mask = (warm < annual - 0.01) | (cold > annual + 0.01)
        found = _locations_from(mask, warm - cold, shape, "C")
        add("climate.season_ordering", Text("Seasons out of order"),
            "error" if found["count"] else "pass",
            Text("{count} cells report a warmest season below the annual "
                 "mean or a coldest season above it.", count=found["count"])
            if found["count"] else
            Text("Every cell's warmest and coldest seasons bracket its annual mean."),
            found,
            Text("This one has no benign reading: it would mean the seasonal "
                 "aggregation disagrees with itself."),
            category="health_failure", confidence="high", score_effect=-18,
            units="C",
            evidence={"comparison": (
                "warmest >= annual >= coldest for every cell")},
            recommended_action=Text(
                "Regenerate the climate fields and inspect seasonal aggregation "
                "at the first named cell."),
            layer="temperature", mask=mask, strength=warm - cold)

    # 4. Where this world's own explanation runs out. Each field's words
    # are whole messages, so a language can inflect its own noun.
    sigma_text = Figure(RESIDUAL_SIGMA, "g")
    residual_words = {
        "temperature": (
            Text("Temperature the causes do not explain"),
            Text("Temperature everywhere is within {sigma} standard deviations "
                 "of its explanation.", sigma=sigma_text),
            Text("Inspect the temperature explanation at the named cells and "
                 "compare it with neighboring terrain and moisture paths.")),
        "precipitation": (
            Text("Rainfall the causes do not explain"),
            Text("Rainfall everywhere is within {sigma} standard deviations "
                 "of its explanation.", sigma=sigma_text),
            Text("Inspect the precipitation explanation at the named cells and "
                 "compare it with neighboring terrain and moisture paths.")),
    }
    for key, unit in (("temperature", "C"), ("precipitation", "mm")):
        title, calm, action = residual_words[key]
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
        add(f"climate.unexplained_{key}", title,
            "note" if found["count"] else "pass",
            _residual_summary(world_dir, found["count"], sigma_text)
            if found["count"] else calm,
            found,
            Text("Not a fault. These are the places worth looking at, because "
                 "something is happening there that the named causes do not "
                 "describe."),
            category="question_to_inspect", confidence="low", units=unit,
            evidence={"residual_sigma_threshold": RESIDUAL_SIGMA,
                      "named_causes": ["latitude", "terrain", "ocean fetch"]},
            recommended_action=action,
            layer="temperature" if key == "temperature" else "precipitation",
            mask=mask, strength=values, explain=True)

    counts: Dict[str, int] = {}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    if disc is not None:
        # Where each place is on the disc: its distance from the hub and its
        # bearing, not its hidden globe's degrees.
        from .disc_worlds import hub_of
        for check in checks:
            for place in check.get("locations") or []:
                place["hub"] = hub_of(disc, place["latitude_deg"], place["longitude_deg"])
    return {
        "schema_version": SCHEMA_VERSION,
        "finding_schema_version": PLAUSIBILITY_FINDING_SCHEMA_VERSION,
        **({"disc": True} if disc is not None else {}),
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
    "pressure": {"label": "Pressure anomaly", "unit": "hPa"},
    "wind_u": {"label": "Wind, eastward", "unit": "m/s"},
    "wind_v": {"label": "Wind, northward", "unit": "m/s"},
    # Saved as the solver's relative rainfall; read out as mm a year at
    # that season's rate (``_seasonal_rain_rates``), as Koppen reads it.
    "precip_raw": {"label": "Rainfall, yearly rate", "unit": "mm/year"},
    # The soil's store each season, carried from one to the next
    # (world/soil_water.py), as a share of field capacity, over land.
    "soil_water": {"label": "Soil water", "unit": "%",
                   "field": "soil_water_{season}_storage", "land_only": True},
}


#: The seasonal layers a disc's own map refines: its temperature, in °C on
#: the map itself, and its rainfall, the globe's rate scaled by the map's
#: own share of it at the point (the map keeps the globe's means over each
#: of its cells, so the share is the local detail the globe cannot show).
DISC_SEASONAL_LAYERS = ("temperature", "precip_raw")


def _disc_seasons(world_dir: str, layer: str, season_names: Sequence[str],
                  frames: List[Dict[str, Any]], point_series: List[Dict[str, Any]],
                  at: Optional[Mapping[str, float]]) -> Optional[Dict[str, Any]]:
    """A disc's seasons read on its own map, in place in ``frames`` and
    ``point_series``: each frame's range and mean over the disc's own cells
    inside the rim (temperature), and a point's value at its own cell of the
    map. Returns where the point lies from the hub and the map's cell, or
    None for a layer the map does not hold or a disc not yet built (the
    globe's reading stands)."""
    from .disc_worlds import disc_map, hub_reading, plane_km
    if layer not in DISC_SEASONAL_LAYERS:
        return None
    names = ["temp_annual", "precip_annual"]
    if layer == "temperature":
        names += [f"season_{name}_temperature" for name in season_names]
    try:
        plane = disc_map(world_dir, names)
    except (OSError, ValueError, KeyError):
        return None
    if plane is None or any(name not in plane["fields"] for name in names):
        return None
    fields, inside = plane["fields"], plane["inside"]
    if layer == "temperature":
        for frame in frames:
            values = np.asarray(fields[f"season_{frame['season']}_temperature"], dtype=float)
            shown = inside & np.isfinite(values)
            if shown.any():
                frame.update(min=round(float(values[shown].min()), 3),
                             max=round(float(values[shown].max()), 3),
                             mean=round(float(values[shown].mean()), 3))
    out: Dict[str, Any] = {"cell_km": round(float(plane["cell_km"]), 3)}
    if not at or not point_series:
        return out
    x, y = plane_km(plane["disc"], float(at.get("lat", 0.0)), float(at.get("lon", 0.0)))
    x, y = float(x), float(y)
    cell = float(plane["cell_km"])
    col = int(np.clip((x - float(plane["x_km"][0])) / cell + 0.5, 0, len(plane["x_km"]) - 1))
    row = int(np.clip((float(plane["y_km"][0]) - y) / cell + 0.5, 0, len(plane["y_km"]) - 1))
    if not bool(inside[row, col]):
        return out
    if layer == "temperature":
        for point in point_series:
            value = float(fields[f"season_{point['season']}_temperature"][row, col])
            if math.isfinite(value):
                point["value"] = round(value, 3)
    else:
        # The globe's rate at the point, scaled by the map's own share.
        from .grid_sampling import linear_grid
        path = os.path.join(world_dir, "world_data.npz")
        with np.load(path, allow_pickle=False) as data:
            annual = np.asarray(data["precip_annual"], dtype=float)
        globe = float(annual[_grid_position(float(at["lat"]), float(at["lon"]), annual.shape)])
        local = float(fields["precip_annual"][row, col])
        if globe > 1e-6 and math.isfinite(local):
            share = local / globe
            for point in point_series:
                point["value"] = round(float(point["value"]) * share, 3)
    out.update(row=row, col=col, **hub_reading(x, y))
    return out


def _region_seasons(shown, layer: str, season_names: Sequence[str],
                    frames: List[Dict[str, Any]]) -> bool:
    """A region world's seasons read on the region's own map, in place in
    ``frames``: its temperature and its rainfall, a yearly rate in mm. False
    for a layer that map does not hold, or a region not built from the world
    as it is (the planet's cells inside the region stand)."""
    field = {"temperature": "season_{}_temperature", "precip_raw": "season_{}_precip_mm"}.get(layer)
    if field is None:
        return False
    names = {name: field.format(name) for name in season_names}
    fields = shown.built(tuple(names.values()))
    if fields is None:
        return False
    read = {}
    for season, name in names.items():
        values = np.asarray(fields[name], dtype=float)
        values = values[np.isfinite(values)]
        if not values.size:
            return False
        read[season] = {"min": round(float(values.min()), 3), "max": round(float(values.max()), 3),
                        "mean": round(float(values.mean()), 3)}
    for frame in frames:
        frame.update(read[frame["season"]])
    return True


def _region_note(on_map: bool) -> Text:
    """How a region world's seasons were read."""
    if on_map:
        return Text("The range and the mean are read on the region's own map, over the region "
                    "alone. Four seasonal samples do not describe individual months.")
    return Text("The range and the mean are read from the planet's coarser map, over the region "
                "alone. Four seasonal samples do not describe individual months.")


def _layer_field(layer: str, season: str) -> str:
    return SEASONAL_LAYERS[layer].get("field", "season_{season}_" + layer).format(season=season)


def _layer_values(layer: str, values):
    if layer == "soil_water":
        from .soil_water import STORAGE_STEPS
        return np.asarray(values, dtype=float) * (100.0 / STORAGE_STEPS)
    return np.asarray(values, dtype=float)

SEASONAL_READING_VERSION = 3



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
    if list(season_names) != list(SEASONS):
        raise ValueError("Rainfall readings require the four standard saved seasons in calendar order")
    if not set(names + ["precip_annual"]).issubset(data.files):
        return None
    raw = np.stack([np.asarray(data[name], dtype=float) for name in names])
    from .grid_sampling import linear_grid
    if np.asarray(data["precip_annual"]).shape != np.asarray(data["elevation"]).shape:
        raise ValueError("Annual rainfall must share the simulation grid")
    annual = linear_grid(data["precip_annual"], raw.shape[1:])
    rates = seasonal_precip_rates(raw, annual, season_weights_for(world_dir))
    return ({season: rates[index] for index, season in enumerate(SEASONS)},
            np.asarray(data["precip_annual"], dtype=float), annual)


def _frame_resolution_note(shape, native_shape, disc: bool = False) -> Text:
    """Describe the actual saved grids, including legacy and irregular layouts.

    A disc world is told of its disc: the hidden globe it is simulated on,
    and that globe's grid, are never shown to its author."""
    height, width = (int(value) for value in shape)
    native_h, native_w = native_shape
    relation = Text("half the simulation resolution each way" if
                    (height * 2, width * 2) == tuple(native_shape) else
                    "the simulation resolution" if tuple(shape) == tuple(native_shape)
                    else "a separate saved resolution")
    if disc:
        return Text("Seasonal frames use {relation}. The mean over the disc is weighted by "
                    "area. Four seasonal samples do not describe individual months or add "
                    "finer climate detail.", relation=relation)
    return Text("Seasonal frames use {relation}: {width} × {height} cells; "
                "the simulation grid is {native_width} × {native_height}. "
                "The global mean is area-weighted. Four seasonal samples do not "
                "describe individual months or add finer climate detail.",
                relation=relation, width=width, height=height,
                native_width=native_w, native_height=native_h)


def seasonal_frames(world_dir: str, layer: str = "temperature",
                    at: Mapping[str, float] = None) -> Dict[str, Any]:
    """One layer across the year, for scrubbing.

    Saved frames describe coarse seasonal evidence, not monthly observations.
    Rainfall at a point uses the shared bounded sample at its native cell,
    normalized against that cell's annual total.
    """
    if layer not in SEASONAL_LAYERS:
        raise ValueError(f"Unknown seasonal layer {layer!r}")
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")

    from .freshness import input_stamp, digest
    sources = ("world_data.npz", "world_config.json")
    before = input_stamp(world_dir, sources)
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    season_names = list(getattr(cfg, "seasons", ()) or
                        ("midwinter", "spring", "midsummer", "autumn"))
    # A disc world's hidden globe is read on the disc alone: past its rim is
    # sea the disc never shows.
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    # A region world is read over its region: the planet it lies on is out
    # of its author's sight.
    from .home_climate import window
    shown = window(world_dir) if disc is None else None
    from .calendar import seasonless
    from .planar_grid import sheet_grid, sheet_of
    sheet = sheet_of(cfg)

    frames = []
    point_series = []
    with np.load(path, allow_pickle=False) as data:
        available = set(data.files)
        names = [_layer_field(layer, name) for name in season_names]
        missing = [name for name in names if name not in available]
        if layer == "precip_raw" and "precip_annual" not in available:
            missing.append("precip_annual")
        if missing:
            return {
                "schema_version": SCHEMA_VERSION, "available": False, "layer": layer,
                "missing_fields": missing,
                "note": Text("This world lacks complete saved seasonal evidence for "
                             "this layer. Re-simulate it to read its full year; other layers "
                             "and annual maps remain available."),
            }
        from .seasonal_inputs import validate_seasonal_fields, frame_version
        validate_seasonal_fields(data, names)
        land_frame = None
        storage_version = frame_version(data)
        if "elevation" not in available:
            raise ValueError("Seasonal readings require a saved simulation grid")
        native_shape = np.asarray(data["elevation"]).shape
        if len(native_shape) != 2 or min(native_shape) < 1:
            raise ValueError("Seasonal readings require a nonempty simulation grid")
        rain_rates = (_seasonal_rain_rates(world_dir, data, season_names)
                      if layer == "precip_raw" else None)
        point_rain = None
        point_cell = None
        if at:
            latitude, longitude = float(at.get("lat", 0.)), float(at.get("lon", 0.))
            if not np.isfinite([latitude, longitude]).all() or abs(latitude) > 90:
                raise ValueError("Seasonal coordinates require finite longitude and latitude in [-90, 90]")
            point_cell = _grid_position(latitude, longitude, native_shape)
            if rain_rates is not None:
                from .grid_sampling import linear_grid
                from .decision_maps import seasonal_precip_rates, season_weights_for
                raw = np.array([linear_grid(data[name], native_shape)[point_cell] for name in names])
                point_rain = seasonal_precip_rates(
                    raw, rain_rates[1][point_cell], season_weights_for(world_dir))
        for name in season_names:
            key = _layer_field(layer, name)
            if key not in available:
                continue
            if layer == "precip_raw" and rain_rates is None:
                continue
            values = (rain_rates[0][name] if rain_rates is not None
                      else _layer_values(layer, data[key]))
            from .measurements import area_mean
            # Equal-angle rows have unequal physical area. The common radius
            # and longitude factors cancel in the global mean.
            latitudes = np.pi / 2 - (np.arange(values.shape[0]) + .5) * np.pi / values.shape[0]
            area = np.broadcast_to(np.cos(latitudes)[:, None], values.shape)
            if sheet is not None:
                # A flat world's rows are no parallels: its cells are its own.
                area = np.broadcast_to(sheet_grid(sheet, *values.shape).dlon_km[:, :1], values.shape)
            region = values
            if disc is not None:
                on_disc = np.broadcast_to(
                    (np.degrees(latitudes) >= 90.0 - float(disc["rim_deg"]))[:, None], values.shape)
                area = np.where(on_disc, area, 0.0)
                region = values[on_disc]
            if shown is not None:
                cells = shown.cells(values.shape)
                region = values[cells]
            if SEASONAL_LAYERS[layer].get("land_only") and "land" in available:
                if land_frame is None:
                    from .grid_sampling import box_grid
                    land_frame = box_grid(np.asarray(data["land"], dtype=np.float32),
                                          values.shape) > 0
                if shown is not None:
                    over_land = land_frame[cells]
                    if not over_land.any():
                        return {
                            "schema_version": SCHEMA_VERSION, "available": False, "layer": layer,
                            "region": True,
                            "layers": [{"id": key, **value} for key, value in SEASONAL_LAYERS.items()],
                            "note": Text("The planet's map has no land in this region large enough to "
                                         "carry this layer. Read another layer."),
                        }
                    region = region[over_land]
                elif land_frame.any():
                    area = np.where(land_frame, area, 0.0)
                    region = values[land_frame & (area > 0.0)]
            frames.append({
                "season": name,
                "shape": list(values.shape),
                "min": round(float(region.min()), 3),
                "max": round(float(region.max()), 3),
                "mean": round(float(region.mean()) if shown is not None else area_mean(values, area), 3),
            })
            if at:
                height, width = values.shape
                row, column = _grid_position(
                    float(at.get("lat", 0.0)), float(at.get("lon", 0.0)),
                    values.shape)
                value = float(values[row, column])
                if point_rain is not None:
                    value = float(point_rain[season_names.index(name)])
                point_series.append({
                    "season": name,
                    "value": round(value, 3),
                })

    if not frames:
        return {
            "schema_version": SCHEMA_VERSION,
            "available": False,
            "layer": layer,
            "note": Text("This world was generated before seasonal frames were "
                         "kept. Re-simulate it to scrub through its year; the "
                         "annual and extreme-season maps are unaffected."),
        }
    if input_stamp(world_dir, sources) != before:
        raise ValueError("Saved climate inputs changed while reading the seasons; retry the reading")
    from .grid_sampling import compact_shape
    legacy_extent = (storage_version == 1 and any(n % 2 for n in native_shape)
                     and tuple(frames[0]["shape"]) == compact_shape(native_shape)
                     and tuple(frames[0]["shape"]) != tuple(native_shape))
    # A built disc's year is read on its own map, finer than its globe.
    on_map = (_disc_seasons(world_dir, layer, season_names, frames, point_series, at)
              if disc is not None else None)
    on_region_map = shown is not None and _region_seasons(shown, layer, season_names, frames)
    return {
        "schema_version": SCHEMA_VERSION,
        "available": True,
        "layer": layer,
        "label": SEASONAL_LAYERS[layer]["label"],
        "unit": SEASONAL_LAYERS[layer]["unit"],
        "layers": [{"id": key, **value}
                   for key, value in SEASONAL_LAYERS.items()],
        "frames": frames,
        "seasonless": seasonless(cfg, world_dir),
        "flat": sheet is not None,
        "disc": disc is not None,
        "disc_map": on_map,
        "region": shown is not None,
        "at_point": point_series or None,
        "resolution_note": (_region_note(on_region_map) if shown is not None else Joined([
            _frame_resolution_note(frames[0]["shape"], native_shape, disc is not None),
            Text("These legacy frames use a cropped extent; re-simulate for full coverage.")])
            if legacy_extent else
            _frame_resolution_note(frames[0]["shape"], native_shape, disc is not None)),
        "evidence": {
            "version": SEASONAL_READING_VERSION, "source_revision": digest(before),
            "seasonal_frame_version": storage_version,
            "legacy_cropped_extent": legacy_extent,
            "provenance": "derived from saved seasonal fields",
            "frame_grid_shape": frames[0]["shape"], "simulation_grid_shape": list(native_shape),
            "mean_scope": ("the region's land" if shown is not None
                           and SEASONAL_LAYERS[layer].get("land_only")
                           else "the region" if shown is not None
                           else "land, weighted by spherical cell area"
                           if SEASONAL_LAYERS[layer].get("land_only")
                           else "the disc, weighted by its cells' area" if disc is not None
                           else "the whole sheet, weighted by its cells' area" if sheet is not None
                           else "whole globe, weighted by spherical cell area"),
            "point_scope": ("bounded seasonal rainfall sample at native cell, scaled to its annual total"
                            if point_rain is not None else "containing saved seasonal cell"),
            "native_point_cell": list(point_cell) if point_cell is not None else None,
            "frame_point_cell": (list(_grid_position(latitude, longitude, frames[0]["shape"]))
                                 if point_cell is not None else None),
            "units": SEASONAL_LAYERS[layer]["unit"],
        },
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
    # The author's own seasons (world/author_seasons.py).
    "season_strength": "Season strength",
    "season_hold": "Part of the year kept",
    "surface_pressure_bar": "Surface pressure",
    "stellar_irradiance_wm2": "Stellar flux",
    "orbital_eccentricity": "Orbital eccentricity",
    # The star and the orbit's size, which set the stellar flux with it
    # (world/orbit.py stellar_flux_wm2): the planet what-if's star and
    # orbit (world/planet_whatif.py) are applied through here.
    "star_luminosity_solar": "Star luminosity",
    "star_mass_solar": "Star mass",
    "orbital_distance_au": "Orbit distance",
    "atmospheric_greenhouse_c": "Greenhouse warming",
    "global_mean_precip_mm": "Planetary rainfall",
    "target_ice_fraction": "Ice target",
    "climate_samples_per_year": "Climate samples a year",
}

#: An author asks for a warmer or colder planet, not for a greenhouse: this
#: is a change in degrees, added to the greenhouse warming the world already
#: has, which is added to every temperature before the climate is solved
#: (world/climate.py). A tester looked for "global temperature" and found
#: only the greenhouse.
TEMPERATURE_CHANGE = "global_temperature_change_c"
TEMPERATURE_FIELD = "atmospheric_greenhouse_c"

#: And for more or less rain over the whole globe ("add in rainfall onto the
#: entire globe", a Delta V14 tester): a change in per cent of the planet's
#: water budget, the global mean rain the moisture transport is calibrated to
#: (world/climate.py). It scales the year's evaporation from the sea, the
#: water the land returns and the rain together, so the budget still closes;
#: the rivers, lakes, biomes and peoples then follow the new rain.
RAINFALL_CHANGE = "global_rainfall_change_pct"
RAINFALL_FIELD = "global_mean_precip_mm"
#: The change an author may ask for at once, in per cent.
RAINFALL_CHANGE_LIMITS = (-50.0, 100.0)
#: And of the global temperature, in degrees: the panel's slider.
TEMPERATURE_CHANGE_LIMITS = (-10.0, 10.0)

#: The changes that ask for a step from the world as it is, by the field
#: each moves.
CHANGES = {TEMPERATURE_CHANGE: TEMPERATURE_FIELD, RAINFALL_CHANGE: RAINFALL_FIELD}

#: How a changed value is written in a label: after the number.
UNITS = {
    "axial_tilt_deg": "°", "day_length_hours": " h", "year_length_days": " days",
    "surface_pressure_bar": " bar", "stellar_irradiance_wm2": " W/m²",
    "atmospheric_greenhouse_c": " °C", TEMPERATURE_CHANGE: " °C",
    "global_mean_precip_mm": " mm", RAINFALL_CHANGE: "%",
    "star_luminosity_solar": " L☉", "star_mass_solar": " M☉", "orbital_distance_au": " AU",
    "flat_sun_height_km": " km", "flat_wind_turn_deg": "°",
}


def _value_for(name: str, value: Any) -> Any:
    """The value as the config field holds it, or ValueError in plain words."""
    from .config import clamp_field

    if name == "rotation_direction":
        if value not in ("prograde", "retrograde"):
            raise ValueError("spin direction must be prograde or retrograde")
        return value
    if name == "season_hold":
        from .author_seasons import HOLDS
        if value not in HOLDS:
            raise ValueError("the part of the year kept must be year, winter or summer")
        return value
    if isinstance(value, bool):
        raise ValueError(f"{COMPARABLE[name].lower()} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{COMPARABLE[name].lower()} must be a number") from None
    if not math.isfinite(number):
        raise ValueError(f"{COMPARABLE[name].lower()} must be a finite number")
    if name == "climate_samples_per_year":
        number = int(round(number))
    return clamp_field(name, number)[0]


def requested_changes(base_cfg: Any, changes: Mapping[str, Any]):
    """The config fields a change asks for, what the author asked, and refusals.

    Returns ``(fields, changed, rejected)``: ``fields`` maps config fields to
    their new values, ``changed`` describes each request as the author made
    it (``{"label", "field", "from", "to"}``, plus ``"change"`` for the
    global temperature and rainfall), and ``rejected`` says why anything else
    was refused.
    """
    fields: Dict[str, Any] = {}
    changed: Dict[str, Any] = {}
    rejected: Dict[str, str] = {}
    for name, value in (changes or {}).items():
        field = CHANGES.get(name, name)
        if field not in COMPARABLE:
            rejected[name] = ("not a parameter the climate model reads; a "
                              "difference map for it would have no mechanism "
                              "behind it")
            continue
        if field in fields:
            rejected[name] = ("the global temperature and the greenhouse warming are one "
                              "setting; change one of them" if field == TEMPERATURE_FIELD else
                              "the global rainfall and the planetary rainfall are one "
                              "setting; change one of them")
            continue
        current = getattr(base_cfg, field, None)
        try:
            if name in CHANGES:
                try:
                    step = None if isinstance(value, bool) else float(value)
                except (TypeError, ValueError):
                    step = None
                if name == TEMPERATURE_CHANGE:
                    if step is None or not math.isfinite(step):
                        raise ValueError("global temperature must be a number of degrees")
                    wanted = _value_for(field, float(current or 0.0) + step)
                else:
                    if step is None or not math.isfinite(step):
                        raise ValueError("global rainfall must be a number of per cent")
                    low, high = RAINFALL_CHANGE_LIMITS
                    if not low <= step <= high:
                        raise ValueError(f"global rainfall can change by {low:g}% to "
                                         f"+{high:g}% at once")
                    if not float(current or 0.0) > 0.0:
                        raise ValueError("this world has no rain to change")
                    wanted = _value_for(field, round(float(current) * (1.0 + step / 100.0), 1))
            else:
                wanted = _value_for(field, value)
        except (TypeError, ValueError) as exc:
            rejected[name] = str(exc)
            continue
        fields[field] = wanted
        changed[name] = {"label": ("Global temperature" if name == TEMPERATURE_CHANGE
                                   else "Global rainfall" if name == RAINFALL_CHANGE
                                   else COMPARABLE[field]),
                         "field": field, "from": current, "to": wanted}
        if name == TEMPERATURE_CHANGE:
            changed[name]["change"] = round(float(wanted) - float(current or 0.0), 3)
        elif name == RAINFALL_CHANGE:
            changed[name]["change"] = round((float(wanted) / float(current) - 1.0) * 100.0, 3)
    seasons = [name for name in ("season_strength", "season_hold") if name in fields]
    if seasons:
        # Two numbers, one choice: the label says it as the author made it.
        from .author_seasons import choice
        before = choice(base_cfg)
        after = (float(fields.get("season_strength", before[0])), fields.get("season_hold", before[1]))
        for name in seasons:
            changed[name]["seasons"] = [list(before), list(after)]
    return fields, changed, rejected


def _season_words(strength: float, hold: str) -> Any:
    """A choice of seasons by its name, or its strength where it has none."""
    from .author_seasons import LABELS, preset_of
    preset = preset_of({"season_strength": strength, "season_hold": hold})
    if preset != "own":
        return LABELS[preset]
    held = {"winter": LABELS["no_summer"], "summer": LABELS["no_winter"]}.get(hold)
    percent = _number(round(strength * 100))
    return (Text("{choice} at {percent}% strength", choice=held, percent=percent) if held
            else Text("{percent}% strength", percent=percent))


def current_settings(world_dir: str) -> Dict[str, Any]:
    """This world's own value of each setting a comparison may change.

    The Climate Lab shows it beside the field and starts the field from it,
    so typing a new value is plainly typing a new value. The global
    temperature has none: it is a change from the world as built.
    """
    from .config import load_saved_config
    from .manifest import read_json

    from .flat_library import is_flat_world
    if is_flat_world(world_dir):
        from .flat_lab import current_settings as flat_settings
        return flat_settings(world_dir)
    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    values = {name: getattr(cfg, name, None) for name in COMPARABLE}
    return {name: value for name, value in values.items()
            if isinstance(value, (int, float, str)) and not isinstance(value, bool)}


def _number(value: Any) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


#: Each setting's name inside a restore point's name, lowercase as the
#: name has it ("Climate: axial tilt 23° → 30°"): COMPARABLE's labels and
#: the disc rings' (world/disc_worlds.py RING_CHANGES).
_SETTING_WORDS = {
    "axial_tilt_deg": Text("axial tilt"), "day_length_hours": Text("day length"),
    "rotation_direction": Text("spin direction"), "year_length_days": Text("year length"),
    "surface_pressure_bar": Text("surface pressure"), "stellar_irradiance_wm2": Text("stellar flux"),
    "orbital_eccentricity": Text("orbital eccentricity"),
    "star_luminosity_solar": Text("star luminosity"), "star_mass_solar": Text("star mass"),
    "orbital_distance_au": Text("orbit distance"),
    "atmospheric_greenhouse_c": Text("greenhouse warming"),
    "global_mean_precip_mm": Text("planetary rainfall"), "target_ice_fraction": Text("ice target"),
    "climate_samples_per_year": Text("climate samples a year"),
    "season_strength": Text("season strength"), "season_hold": Text("the part of the year kept"),
    "disc_warm": Text("the warmest ring"), "disc_band": Text("the warm band"),
    "disc_cold": Text("the cold ring"),
    # A flat world's sun and spin (world/flat_lab.py).
    "flat_sun_height_km": Text("sun height"), "flat_sun_reach": Text("sunlight reach"),
    "flat_season_swing": Text("season swing"), "flat_wind_turn_deg": Text("wind turn"),
    "flat_spin_gradient": Text("spin gradient"),
}
#: Words a setting's value may be (a spin, a disc ring's place).
_VALUE_WORDS = {"prograde", "retrograde", "toward the rim", "two-thirds of the way out",
                "halfway out", "at the hub", "usual", "narrow", "wide",
                "a third of the way out", "none", "year", "winter", "summer"}


def _value_text(value: Any, unit: str) -> Any:
    """A setting's value with its unit, as a message where it has words."""
    if unit == " days":
        return Text("{count} days", count=_number(value))
    if isinstance(value, str) and value in _VALUE_WORDS:
        return Text(value)
    if isinstance(value, Mapping) and "km" in value:
        # A disc ring placed at a distance of the author's own.
        return Text("{distance} km from the hub", distance=f"{float(value['km']):,.0f}")
    return f"{_number(value)}{unit}"


def change_label(changed: Mapping[str, Mapping[str, Any]]) -> str:
    """What a restore point is called: the change, not merely that one was made.

    A message composed of its parts (world/ui_text.py), so the World panel's
    history says it in the reader's language; its English is the name.
    """
    parts = []
    seasons = next((row["seasons"] for row in changed.values() if row.get("seasons")), None)
    if seasons:
        parts.append(Text("seasons {before} → {after}", before=_season_words(*seasons[0]),
                          after=_season_words(*seasons[1])))
    for name, row in changed.items():
        if row.get("seasons"):
            continue
        unit = UNITS.get(name, "")
        if name in CHANGES:
            step = float(row.get("change") or 0.0)
            if name == RAINFALL_CHANGE:
                step = round(step, 1)
            amount = f"{'+' if step >= 0 else '−'}{_number(abs(step))}{unit}"
            parts.append(Text("global temperature {change}", change=amount) if name == TEMPERATURE_CHANGE
                         else Text("global rainfall {change}", change=amount))
        else:
            setting = _SETTING_WORDS.get(name) or str(row['label']).lower()
            parts.append(Text("{setting} {before} → {after}", setting=setting,
                              before=_value_text(row['from'], unit), after=_value_text(row['to'], unit)))
    return Text("Climate: {changes}", changes=Joined(parts, ", "))


def apply_plan(world_dir: str, changes: Mapping[str, Any]) -> Dict[str, Any]:
    """What applying a compared change to this world writes, before it runs.

    Applying is a rebuild with the changed settings in the world's own
    config, the Erosion Lab's accept (world/world_update_job_runners.py), so
    nothing here touches the world; a change of the global rainfall or
    temperature alone keeps the terrain and starts at the climate
    (world/climate_rebuild.py). ValueError when nothing would change.
    """
    from .config import load_saved_config
    from .manifest import read_json

    from .disc_worlds import RING_CHANGES, disc_of, ring_changes

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    base_cfg, _migration = load_saved_config(saved)
    # A built disc's warmest ring and warm band (world/disc_worlds.py), moved
    # on its terrain like the rainfall and temperature.
    ring_names = set(RING_CHANGES) | {f"{name}_km" for name in RING_CHANGES}
    rings = {name: value for name, value in (changes or {}).items() if name in ring_names}
    fields, changed, rejected = requested_changes(
        base_cfg, {name: value for name, value in (changes or {}).items() if name not in ring_names})
    disc = None
    if rings:
        current = disc_of(world_dir)
        if current is None:
            raise ValueError("Only a disc world has a warm ring to move.")
        ring_fields, ring_changed, disc = ring_changes(current, rings)
        fields.update(ring_fields)
        changed.update(ring_changed)
    if rejected:
        raise ValueError("; ".join(f"{name}: {why}" for name, why in rejected.items()))
    if not fields:
        raise ValueError("Nothing was changed. Pick a parameter and a value.")
    if all(getattr(base_cfg, field, None) == value for field, value in fields.items()):
        raise ValueError("This world already has that climate setting.")
    return {"fields": fields, "changed": changed, "label": change_label(changed),
            **({"disc": disc} if disc is not None else {})}


#: Working grid for a comparison. Climate is re-solved twice, so this trades
#: a coarse answer now against an exact one in several minutes — and the
#: question a comparison asks is "which way and roughly how much".
COMPARE_WIDTH = 180
COMPARE_HEIGHT = 90


def _comparison_maps(first: np.ndarray, second: np.ndarray,
                     land: np.ndarray, field: str,
                     within: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Pictures of the two already-solved arrays, with shared colour scales.

    No field is stretched independently and the difference is computed before
    colour mapping. These preview pixels retain the comparison grid's extent.
    ``within`` keeps the scales to a disc world's disc, the cells it shows.
    """
    import base64
    import io
    from PIL import Image

    if first.shape != second.shape or first.shape != land.shape:
        raise ValueError("Climate comparison fields must share the terrain grid")
    if not np.isfinite(first).all() or not np.isfinite(second).all():
        return {"available": False,
                "note": Text("Map previews are unavailable because the solved fields contain missing or nonfinite values.")}
    difference = second - first
    shown = np.ones(first.shape, dtype=bool) if within is None else within
    low = float(min(first[shown].min(), second[shown].min()))
    high = float(max(first[shown].max(), second[shown].max()))
    maximum_change = float(np.max(np.abs(difference[shown])))
    absolute_colours = ([(40, 85, 163), (238, 231, 197), (177, 47, 53)]
                        if field == "temp_annual" else
                        [(242, 231, 187), (61, 159, 131), (32, 76, 131)])
    difference_colours = [(40, 98, 166), (244, 243, 239), (179, 56, 53)]
    # The same coastline locates both fields without substituting terrain for
    # climate. Mark only land-side cells; longitude wraps, latitude does not.
    coast = land & ((land != np.roll(land, 1, axis=1))
                    | (land != np.roll(land, -1, axis=1)))
    coast[1:] |= land[1:] & ~land[:-1]
    coast[:-1] |= land[:-1] & ~land[1:]

    def png(values, minimum, maximum, colours):
        normal = (np.clip((values - minimum) / (maximum - minimum), 0, 1)
                  if maximum > minimum else np.full(values.shape, 0.5))
        ramp = np.asarray(colours, dtype=float)
        position = normal * (len(ramp) - 1)
        lower = np.minimum(position.astype(int), len(ramp) - 2)
        blend = (position - lower)[..., None]
        rgb = np.rint(ramp[lower] * (1 - blend) + ramp[lower + 1] * blend).astype(np.uint8)
        rgb[coast] = (30, 36, 43)
        output = io.BytesIO()
        Image.fromarray(rgb).save(output, format="PNG")
        return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")

    return {
        "available": True, "width": int(first.shape[1]), "height": int(first.shape[0]),
        "projection": "equirectangular", "extent": [-180, -90, 180, 90],
        "unit": "°C" if field == "temp_annual" else "mm/year",
        "before_png": png(first, low, high, absolute_colours),
        "after_png": png(second, low, high, absolute_colours),
        "difference_png": png(difference, -maximum_change, maximum_change, difference_colours),
        "scale": {"min": low, "max": high,
                  "colours": ["#%02x%02x%02x" % colour for colour in absolute_colours]},
        "difference_scale": {"min": -maximum_change, "max": maximum_change,
                             "colours": ["#%02x%02x%02x" % colour for colour in difference_colours]},
        "note": Joined([
            Text("Current and scenario are solved on the same fixed terrain and share one colour scale. Difference is scenario minus current: blue decreases, red increases, pale means no change. Dark lines mark the same coastline."),
            Text("The whole disc is shown, its hub at the centre." if within is not None
                 else "North is up; the full globe runs from 180°W to 180°E.")]),
    }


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
    from .config import load_saved_config
    from .manifest import read_json
    from .sphere import Grid

    # A flat world's climate is its own, solved on its own sheet
    # (world/flat_lab.py).
    from .flat_library import is_flat_world
    if is_flat_world(world_dir):
        from .flat_lab import compare
        return compare(world_dir, changes)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    base_cfg, _migration = load_saved_config(saved)
    requested, changed, rejected = requested_changes(base_cfg, changes)
    if not requested:
        raise ValueError("Nothing comparable was changed. Comparable: "
                         + ", ".join(sorted([*COMPARABLE, TEMPERATURE_CHANGE])))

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

    from .low_memory import saved_worker_policy
    with saved_worker_policy(world_dir):
        before = Climate(grid, base_cfg, elevation, land).run()
        after = Climate(grid, changed_cfg, elevation, land).run()

    area = np.asarray(grid.cell_area_km2, dtype=float)
    # A disc world is compared on its disc alone: past its rim is sea the
    # disc never shows.
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    within = None
    if disc is not None:
        within = np.broadcast_to(np.asarray(grid.lat2d_deg) >= 90.0 - float(disc["rim_deg"]),
                                 area.shape)
        area = np.where(within, area, 0.0)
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
            **({"maps": _comparison_maps(first, second, land, key, within)}
               if key in ("temp_annual", "precip_annual") else {}),
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "changed": changed,
        "rejected": rejected,
        "resolution": {"width": width, "height": height},
        "comparisons": comparisons,
        "note": Text("Terrain is held fixed and taken from this world, so the "
                     "only difference between the two runs is what you changed. "
                     "Both are solved at {width}x{height}, which answers which "
                     "way and roughly how much — not a value to quote.",
                     width=width, height=height),
    }


# ---------------------------------------------------------------------------
# What a climate change did
# ---------------------------------------------------------------------------

#: The biome classes a review counts together (world/biomes.py BIOMES).
REVIEW_DESERT = ("hot_desert", "cold_desert", "sand_dunes")
REVIEW_FOREST = ("taiga", "temperate_forest", "temperate_rain", "monsoon_forest",
                 "tropical_rain", "swamp", "mangrove")
REVIEW_WETLAND = ("marsh", "swamp", "bog", "salt_marsh", "mangrove", "flooded_grassland")

#: The saved fields a review reads.
REVIEW_FIELDS = ("elevation", "land", "precip_annual", "temp_annual", "biome_id",
                 "is_river", "lake", "flat_inside")


def climate_measures(world_dir: str) -> Dict[str, Any]:
    """The world's climate and water as a review compares them, read from
    its saved fields: land rain and warmth, the shares of land under desert,
    forest, wetland, ice and lakes, the river channels, and a digest of the
    terrain so the review can say whether the ground moved.

    A region world and a disc are measured over the part they show
    (world/home_climate.py): on its own map, and under ``window`` from the
    planet's cells there, for a review whose other side has no built map."""
    import hashlib

    from .home_climate import window

    fields = _read_fields(world_dir, REVIEW_FIELDS)
    elevation = np.asarray(fields["elevation"])
    terrain = hashlib.sha256(np.ascontiguousarray(elevation).tobytes()).hexdigest()
    if "land" not in fields:
        fields["land"] = elevation > 0.0
    rows = np.arange(elevation.shape[0])
    latitude = np.deg2rad(90.0 - (rows + 0.5) * 180.0 / elevation.shape[0])
    area = np.broadcast_to(np.cos(latitude)[:, None], elevation.shape)
    if "flat_inside" in fields:
        # A flat world's cells are all one size, and the void is no world.
        area = np.asarray(fields["flat_inside"], dtype=float)
    shown = window(world_dir)
    if shown is None:
        return {**_measures(fields, area), "terrain": terrain}
    cells = shown.cells(elevation.shape)
    inside = {name: np.asarray(values)[cells] for name, values in fields.items()}
    over = _measures(inside, area[cells] if "flat_inside" in fields else np.ones(len(cells[0])))
    # Several points read one of the planet's cells: a channel counts once.
    river = np.zeros(elevation.shape, dtype=bool)
    river[cells] = True
    over["river_cells"] = int(np.count_nonzero(
        river & np.asarray(fields.get("is_river", river & False), dtype=bool)
        & np.asarray(fields["land"], dtype=bool)))
    out = {**over, "scope": shown.scope, "window": over, "terrain": terrain}
    own = shown.built([name for name in REVIEW_FIELDS if name not in ("elevation", "flat_inside")])
    if own is not None:
        out.update(_measures(own, np.ones(len(own["land"]))), on_map=True)
    return out


def _measures(fields: Mapping[str, np.ndarray], area: np.ndarray) -> Dict[str, Any]:
    """The measures of ``fields``, each cell counted by its ``area``."""
    from .biomes import BIOME_INDEX
    land = np.asarray(fields["land"], dtype=bool)
    land_area = float(area[land].sum())

    def share(mask) -> Optional[float]:
        if land_area <= 0.0:
            return None
        return round(float(area[np.asarray(mask, dtype=bool) & land].sum()) / land_area, 4)

    def land_mean(name) -> Optional[float]:
        if name not in fields or land_area <= 0.0:
            return None
        return round(float(np.average(np.asarray(fields[name], dtype=float)[land],
                                      weights=area[land])), 1)

    empty = np.zeros(land.shape, dtype=bool)
    biome = np.asarray(fields.get("biome_id", np.full(land.shape, -1)))

    def biomes(names) -> np.ndarray:
        return np.isin(biome, [BIOME_INDEX[name] for name in names if name in BIOME_INDEX])

    rain = fields.get("precip_annual")
    return {
        "planet_rain_mm": (None if rain is None or not float(area.sum()) else round(float(np.average(
            np.asarray(rain, dtype=float), weights=area)), 1)),
        "land_rain_mm": land_mean("precip_annual"),
        "land_temperature_c": land_mean("temp_annual"),
        "desert_share": share(biomes(REVIEW_DESERT)),
        "forest_share": share(biomes(REVIEW_FOREST)),
        "wetland_share": share(biomes(REVIEW_WETLAND)),
        "ice_share": share(biomes(("ice_cap",))),
        "lake_share": share(np.asarray(fields.get("lake", empty), dtype=bool)),
        "river_cells": int(np.count_nonzero(
            np.asarray(fields.get("is_river", empty), dtype=bool) & land)),
    }


#: The rows a review shows, in order: (key, label, unit).
REVIEW_ROWS = (
    ("planet_rain_mm", "Mean rainfall over the planet", "mm/year"),
    ("land_rain_mm", "Mean rainfall over land", "mm/year"),
    ("land_temperature_c", "Mean temperature over land", "°C"),
    ("desert_share", "Desert", "share of land"),
    ("forest_share", "Forest", "share of land"),
    ("wetland_share", "Wetland", "share of land"),
    ("ice_share", "Ice cap", "share of land"),
    ("lake_share", "Lakes", "share of land"),
    ("river_cells", "River channels", "cells"),
)


#: The first row's name on a world read over the part it shows.
REVIEW_OVER = {"region": "Mean rainfall over the region", "disc": "Mean rainfall over the disc"}


def climate_review(before: Mapping[str, Any], after: Mapping[str, Any], *,
                   label: str = "") -> Dict[str, Any]:
    """Before and after of a climate change, row by row, and whether the
    terrain stood still (``terrain_kept``)."""
    if before.get("on_map") != after.get("on_map"):
        # The region's own map was built on one side only: like is compared
        # with like, on the planet's cells there.
        before = {**before, **(before.get("window") or {})}
        after = {**after, **(after.get("window") or {})}
    over = REVIEW_OVER.get(str(after.get("scope")))
    rows = [{"key": key, "label": over if over and key == "planet_rain_mm" else text, "unit": unit,
             "before": before.get(key), "after": after.get(key)}
            for key, text, unit in REVIEW_ROWS
            if before.get(key) is not None and after.get(key) is not None]
    kept = bool(before.get("terrain")) and before.get("terrain") == after.get("terrain")
    return {"schema_version": 1, "label": label, "rows": rows, "terrain_kept": kept}
