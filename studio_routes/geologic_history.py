"""Deep Time geological-history reads, previews, runs, and era selection."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping, Sequence
import dataclasses
from dataclasses import dataclass
import io
import math
import os
import re
from typing import Any, Literal
import urllib.parse
import uuid

from PIL import Image

from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse, RouteResponse, query_value,
)
from world.config import LIMITS
from world.manifest import read_json
from world.ui_text import Text, error_body


Query = Mapping[str, Sequence[str]]
Context = Mapping[str, Callable[..., Any]]
HISTORIES_DIRNAME = ".geologic-history"


@dataclass(frozen=True)
class HistoryRoute:
    method: Literal["GET", "POST"]
    pattern: str
    expression: re.Pattern[str]
    adapter: Callable[..., RouteResponse]


def histories_dir(worlds_root: str) -> str:
    """Resolved per call, like every other CartoVox data path."""
    return os.path.join(worlds_root, HISTORIES_DIRNAME)


def history_dir(worlds_root: str, history_id: str) -> str:
    """Resolve an opaque history id without permitting path traversal."""
    clean = str(history_id or "")
    if not clean.startswith("history_") or not clean.replace("_", "").isalnum():
        raise ValueError("invalid geological history id")
    return os.path.join(histories_dir(worlds_root), clean)


def valid_history_manifest(manifest: Any) -> bool:
    """The read/publication boundary accepts only safe saved row shapes."""
    if not isinstance(manifest, Mapping) or manifest.get("kind") != "geologic-cycle-history":
        return False
    if not isinstance(manifest.get("config", {}), Mapping):
        return False
    selected = manifest.get("selected_foundation")
    if selected is not None and not isinstance(selected, Mapping):
        return False
    snapshots = manifest.get("snapshots", [])
    return isinstance(snapshots, list) and all(isinstance(row, Mapping) for row in snapshots)


def history_response(history_id: str,
                     manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Add frame URLs and timeline annotations to a durable history manifest."""
    from world.geologic_timeline import public_timeline_events

    public = dict(manifest)
    public.setdefault("climate_forcing", {
        "illumination_mode": (manifest.get("config") or {}).get("illumination_mode", "rotating"),
        "fixed_illumination_supported": False,
        "scope": "Rotating terrestrial thermal-history proxy; cached history does not qualify permanent-illumination climate."})
    public["id"] = history_id
    config = manifest.get("config") or {}
    if "obliquity_mean_deg" in config:
        # The orbit its climate cycles ran on, for the Deep Time panel to
        # set beside the world's own (world/orbit.py deep_time_orbit_reading).
        from world.orbit import deep_time_orbit_reading
        public["orbit_run"] = deep_time_orbit_reading(config)
    public["snapshots"] = []
    for snapshot in manifest.get("snapshots") or []:
        row = dict(snapshot)
        if row.get("frame"):
            filename = os.path.basename(str(row["frame"]))
            row["frame_url"] = (
                f"/api/geologic-history/{urllib.parse.quote(history_id)}/frame/"
                f"{urllib.parse.quote(filename)}")
        public["snapshots"].append(row)
    public["timeline_events"] = public_timeline_events(public["snapshots"])
    return public


def list_geologic_histories(worlds_root: str) -> list[dict[str, Any]]:
    root = histories_dir(worlds_root)
    if not os.path.isdir(root):
        return []
    rows = []
    for history_id in sorted(os.listdir(root), reverse=True):
        try:
            directory = history_dir(worlds_root, history_id)
        except ValueError:
            continue
        manifest = read_json(os.path.join(directory, "history.json"), {})
        if not valid_history_manifest(manifest):
            continue
        config = manifest.get("config") or {}
        selected = manifest.get("selected_foundation") or {}
        rows.append({
            "id": history_id,
            "seed": config.get("seed"),
            "duration_myr": config.get("duration_myr"),
            "lookahead_myr": config.get("lookahead_myr") or 0.0,
            "height": config.get("height"),
            "n_plates": config.get("n_plates"),
            "painted_plates": bool(config.get("plate_mask")) and not manifest.get("aged_from"),
            "aged_from": str((manifest.get("aged_from") or {}).get("world_name") or "") or None,
            "snapshot_count": len(manifest.get("snapshots") or []),
            "selected_age_myr": selected.get("selected_age_myr"),
            "modified_at": os.path.getmtime(
                os.path.join(directory, "history.json")),
        })
    return sorted(rows, key=lambda row: row["modified_at"], reverse=True)


# ---------------------------------------------------------------------------
# GET adapters
# ---------------------------------------------------------------------------

def get_histories(worlds_root: str, _query: Query,
                  _params: Mapping[str, str], _body: Mapping[str, Any]) -> JsonResponse:
    return JsonResponse({"histories": list_geologic_histories(worlds_root)})


def get_initial_continent(_worlds_root: str, query: Query,
                          _params: Mapping[str, str],
                          _body: Mapping[str, Any]) -> BinaryResponse:
    from world.geologic_history import (CycleConfig,
                                        render_initial_continent_preview)

    seed = max(-2147483648, min(
        2147483647, int(query_value(query, "seed", "60613") or "60613")))
    height = max(48, min(
        180, int(query_value(query, "height", "180") or "180")))
    continent_fraction = max(0.08, min(
        0.65, float(query_value(query, "continental_fraction", "0.36")
                    or "0.36")))
    cfg = dataclasses.replace(
        CycleConfig(), seed=seed, width=height * 2, height=height,
        continental_fraction=continent_fraction)
    body = render_initial_continent_preview(cfg)
    return BinaryResponse(
        body, "image/png", body_etag=True,
        cache_control="private, max-age=300")


def get_history(worlds_root: str, _query: Query, params: Mapping[str, str],
                _body: Mapping[str, Any]) -> JsonResponse:
    try:
        history_id = urllib.parse.unquote(params["history_id"])
        directory = history_dir(worlds_root, history_id)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    manifest = read_json(os.path.join(directory, "history.json"), {})
    if valid_history_manifest(manifest):
        # The cycle's story names its supercontinents (web/deep-time-viewer.js).
        from world.geologic_history_eras import cycle_supercontinents
        return JsonResponse({**history_response(history_id, manifest),
                             "supercontinents": cycle_supercontinents(directory)})
    return JsonResponse(error_body(Text("Geological history not found")), 404)


def get_history_frame(worlds_root: str, _query: Query,
                      params: Mapping[str, str],
                      _body: Mapping[str, Any]) -> RouteResponse:
    from world.geologic_history import ensure_saved_history_frame

    try:
        history_id = urllib.parse.unquote(params["history_id"])
        directory = history_dir(worlds_root, history_id)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    raw_name = urllib.parse.unquote(params["path"])
    filename = os.path.basename(raw_name)
    if filename != raw_name:
        return JsonResponse(error_body(Text("Invalid frame path")), 400)
    frame_path = os.path.join(directory, "frames", filename)
    try:
        frame_path = ensure_saved_history_frame(directory, filename)
    except (FileNotFoundError, OSError, ValueError, KeyError):
        # Histories created by very early prototypes may not retain every
        # numeric layer. Their original frame remains usable.
        pass
    return FileResponse(frame_path)


def _history_era_index(worlds_root: str, params: Mapping[str, str]):
    history_id = urllib.parse.unquote(params["history_id"])
    directory = history_dir(worlds_root, history_id)
    if not os.path.isdir(directory):
        raise FileNotFoundError("Geological history not found")
    return directory, int(params["index"])


def get_history_era(worlds_root: str, query: Query,
                    params: Mapping[str, str],
                    _body: Mapping[str, Any]) -> JsonResponse:
    """One era's plates and motions, and what lies at ``x``/``y`` if asked."""
    from world.geologic_history_eras import era_summary

    try:
        directory, index = _history_era_index(worlds_root, params)
        x = query_value(query, "x", "")
        y = query_value(query, "y", "")
        probe = (float(x), float(y)) if x and y else (None, None)
        if probe[0] is not None and not all(
                math.isfinite(value) and 0.0 <= value <= 1.0 for value in probe):
            return JsonResponse({"error": "x and y are fractions of the map, 0 to 1"}, 400)
        return JsonResponse(era_summary(directory, index, *probe))
    except FileNotFoundError:
        return JsonResponse(error_body(Text("Geological history not found")), 404)
    except IndexError as exc:
        return JsonResponse(error_body(exc), 404)
    except (ValueError, KeyError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_history_lineage(worlds_root: str, query: Query, params: Mapping[str, str],
                        _body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_lineage import continent_lineage

    try:
        directory, index = _history_era_index(worlds_root, params)
        x, y = (float(query_value(query, coordinate, "nan")) for coordinate in ("x", "y"))
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError(Text("Choose a point inside the Deep Time map."))
        return JsonResponse(continent_lineage(directory, index, x, y))
    except FileNotFoundError:
        return JsonResponse(error_body(Text("Geological history not found")), 404)
    except IndexError as exc:
        return JsonResponse(error_body(exc), 404)
    except (ValueError, KeyError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_history_era_view(worlds_root: str, _query: Query,
                         params: Mapping[str, str],
                         _body: Mapping[str, Any]) -> RouteResponse:
    """The era drawn as rock age, height or plates, frame-sized."""
    from world.geologic_history_eras import ensure_era_view

    try:
        directory, index = _history_era_index(worlds_root, params)
        return FileResponse(ensure_era_view(directory, index, params["view"]))
    except FileNotFoundError:
        return JsonResponse(error_body(Text("Geological history not found")), 404)
    except IndexError as exc:
        return JsonResponse(error_body(exc), 404)
    except (ValueError, KeyError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_history_booklet(worlds_root: str, query: Query,
                        params: Mapping[str, str],
                        _body: Mapping[str, Any]) -> RouteResponse:
    """The history as a short illustrated booklet to print (world/history_booklet.py)."""
    from world.history_booklet import booklet_pdf
    from world.ui_text import language

    try:
        history_id = urllib.parse.unquote(params["history_id"])
        directory = history_dir(worlds_root, history_id)
        if not os.path.isdir(directory):
            raise FileNotFoundError(history_id)
        body = booklet_pdf(directory, paper=query_value(query, "paper", "a4"),
                           language=language(query_value(query, "lang", "en")),
                           title=query_value(query, "title", ""))
        return BinaryResponse(body, "application/pdf", cache_control="no-store")
    except FileNotFoundError:
        return JsonResponse(error_body(Text("Geological history not found")), 404)
    except (ValueError, KeyError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_unknown_history_route(_worlds_root: str, _query: Query,
                              _params: Mapping[str, str],
                              _body: Mapping[str, Any]) -> JsonResponse:
    return JsonResponse(error_body(Text("Geological history route not found")), 404)


# ---------------------------------------------------------------------------
# POST adapters
# ---------------------------------------------------------------------------

PLATE_MASK_FILENAME = "initial_plates.png"


def _drawing_bytes(data: Any, what: str) -> bytes | None:
    """The PNG behind a data URL the editor sent, checked, or None."""
    if not data:
        return None
    if not isinstance(data, str) or "," not in data:
        raise ValueError(f"{what} is not a valid image")
    header, encoded = data.split(",", 1)
    if header != "data:image/png;base64":
        raise ValueError(f"{what} must be a PNG")
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError(f"{what} is too large")
    with Image.open(io.BytesIO(raw)) as image:
        image.verify()
    return raw


def _plate_hints(body: Mapping[str, Any]) -> tuple:
    """Plates the author placed, each with an optional compass heading
    (-1 leaves its motion to the breakup plan)."""
    raw_hints = body.get("plate_hints") or []
    if not isinstance(raw_hints, list):
        raise ValueError("placed plates must be a list")
    hints = []
    for raw in raw_hints:
        if not isinstance(raw, Mapping):
            raise ValueError("a placed plate must be an object")
        heading = raw.get("heading", -1)
        hints.append((float(raw["lat"]), float(raw["lon"]),
                      -1.0 if heading is None else float(heading)))
    return tuple(hints)


def _painted_config(cfg: Any, plate_mask: Any) -> Any:
    """A painted run has as many plates as were painted, whatever the
    Major plates field says, and records where the painting came from."""
    from world.geologic_history import painted_plate_count

    count = painted_plate_count(plate_mask)
    if count < 2:
        raise ValueError(
            "Paint at least two plates, or clear the plates so the run "
            "seeds its own.")
    return dataclasses.replace(
        cfg, n_plates=count, plate_mask=PLATE_MASK_FILENAME).validate()


def _plate_speed_config(cfg: Any, plate_mask: Any, body: Mapping[str, Any]) -> Any:
    """Bounded starting speeds use the painting's original swatch numbers."""
    raw = body.get("plate_initial_speeds", [])
    if not isinstance(raw, list) or len(raw) > 80:
        raise ValueError("starting plate speeds must be a list of at most 80 plates")
    speeds = []
    for row in raw:
        if not isinstance(row, Mapping) or set(row) != {"plate", "speed_deg_myr"}:
            raise ValueError("a starting plate speed needs only plate and speed_deg_myr")
        speeds.append((row["plate"], row["speed_deg_myr"]))
    cfg = dataclasses.replace(cfg, plate_initial_speeds=tuple(speeds)).validate()
    if speeds:
        import numpy as np
        numbers = set(int(number) for number in np.unique(plate_mask) if number > 0)
        for number, _speed in speeds:
            if number not in numbers:
                raise ValueError(f"Plate {number} has a starting speed but is not painted")
    return cfg


def post_initial_plates(_worlds_root: str, _query: Query,
                        _params: Mapping[str, str],
                        body: Mapping[str, Any]) -> JsonResponse:
    """The plate map a run would start from, for the editor's Show plates.

    Takes the same drawing and settings as a run so the mosaic shown is the
    one the run would lay -- the crust drawing decides where continental
    plates are seeded -- and, with a painting given, shows which plate the
    unpainted ground joins.
    """
    from world.geologic_history import (
        CycleConfig, initial_plate_preview, load_initial_mask,
        load_plate_mask)

    try:
        seed = int(body.get("seed", 60613))
        height = max(48, min(180, int(body.get("height", 120))))
        plates = max(3, min(36, int(body.get("n_plates", 12))))
        continent_fraction = max(
            0.08, min(0.65, float(body.get("continental_fraction", 0.36))))
        cfg = dataclasses.replace(
            CycleConfig(), seed=seed, width=height * 2, height=height,
            n_plates=plates, continental_fraction=continent_fraction,
            plate_hints=_plate_hints(body)).validate()
        initial_mask = None
        raw = _drawing_bytes(body.get("initial_mask"), "initial continent drawing")
        if raw:
            initial_mask = load_initial_mask(
                io.BytesIO(raw), cfg.width, cfg.height)
        plate_mask = None
        raw = _drawing_bytes(body.get("plate_mask"), "plate drawing")
        if raw:
            plate_mask = load_plate_mask(io.BytesIO(raw), cfg.width, cfg.height)
            cfg = _painted_config(cfg, plate_mask)
        cfg = _plate_speed_config(cfg, plate_mask, body)
        return JsonResponse(initial_plate_preview(cfg, initial_mask, plate_mask))
    except Exception as exc:
        return JsonResponse(error_body(exc), 400)


#: The world settings a Deep Time run's climate cycles read, each held to
#: its own range (world/config.py LIMITS).
PLANET_ORBIT_SETTINGS = (
    "axial_tilt_deg", "orbital_eccentricity", "precession_period_years",
    "apsidal_precession_period_years", "obliquity_cycle_amplitude_deg",
    "obliquity_cycle_period_years")


def _planet_orbit(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in PLANET_ORBIT_SETTINGS:
        value = raw.get(name)
        if value is None or isinstance(value, bool):
            continue
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{name} must be a finite number")
        low, high = LIMITS[name]
        out[name] = max(low, min(high, number))
    out["chaotic_obliquity"] = raw.get("chaotic_obliquity") is True
    out["exomoon_enabled"] = raw.get("exomoon_enabled") is True
    return out


def _history_cost(body, cfg, *, previous=0, shorter=(), heights=(), source_cells=0):
    from studio_routes.job_costs import precheck
    from world.job_costs import cost, history_work, machine_room

    def at(width: int, height: int, duration: float) -> tuple[int, float]:
        return history_work(width, height, duration, cfg.step_myr, cfg.snapshot_interval_myr,
                            previous=previous, source_cells=source_cells)

    peak, seconds = at(cfg.width, cfg.height, cfg.duration_myr)
    smaller = [(Text("Choose {years} million years.", years=int(years)),
                at(cfg.width, cfg.height, previous + years)[0])
               for years in shorter if years < cfg.duration_myr - previous]
    smaller.extend((Text("Choose Standard resolution."), at(2 * height, height, cfg.duration_myr)[0])
                   for height in heights if height < cfg.height)
    forecast = cost(peak, seconds, room=machine_room(reclaim=False), smaller=smaller,
                    fallback=Text("Choose a shorter cycle or free some memory."))
    return precheck(body, forecast)


def post_history_run(worlds_root: str, _query: Query,
                     _params: Mapping[str, str],
                     body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_history import (
        CycleConfig, load_initial_mask, load_plate_mask, with_tectonic_tempo)
    from world.geologic_history_jobs import HistorySpec, launch_history

    try:
        illumination = str(body.get("illumination_mode") or "rotating")
        if illumination not in ("rotating", "fixed"):
            raise ValueError("Permanent day/night is either on or off; this run asked for neither.")
        substellar_lat = max(-90.0, min(90.0, float(body.get("substellar_lat_deg", 0.0))))
        substellar_lon = max(-180.0, min(180.0, float(body.get("substellar_lon_deg", 0.0))))
        seed = int(body.get("seed", 60613))
        height = max(48, min(180, int(body.get("height", 120))))
        duration = max(100.0, min(1000.0, float(body.get("duration_myr", 420))))
        # Time past the present, on top of the past. The past keeps its own
        # tempo -- breakup and convergence are timed from `duration` below --
        # and the extension simply lets the cycle carry on closing.
        lookahead = max(0.0, min(400.0, float(body.get("lookahead_myr", 0))))
        total = duration + lookahead
        step = max(2.0, min(15.0, float(body.get("step_myr", 5))))
        snapshot_interval = max(
            step, min(100.0, float(body.get("snapshot_interval_myr", 20))))
        if total / step > 400:
            raise ValueError("This run requests too many geological time steps")
        if total / snapshot_interval > 80:
            raise ValueError("This run requests too many timeline snapshots")
        plates = max(3, min(36, int(body.get("n_plates", 12))))
        continent_fraction = max(
            0.08, min(0.65, float(body.get("continental_fraction", 0.36))))
        # The finished world's own ranges: a red dwarf's habitable world
        # (TRAPPIST-1, 0.00055 Suns at 0.03 AU) must not be clamped hot.
        star_luminosity = max(
            LIMITS["star_luminosity_solar"][0],
            min(LIMITS["star_luminosity_solar"][1],
                float(body.get("star_luminosity_solar", 1.0))))
        orbital_distance = max(
            LIMITS["orbital_distance_au"][0],
            min(LIMITS["orbital_distance_au"][1],
                float(body.get("orbital_distance_au", 1.0))))
        cfg = dataclasses.replace(
            CycleConfig(), seed=seed, width=height * 2, height=height,
            duration_myr=total, lookahead_myr=lookahead, step_myr=step,
            snapshot_interval_myr=snapshot_interval, n_plates=plates,
            continental_fraction=continent_fraction,
            star_luminosity_solar=star_luminosity,
            orbital_distance_au=orbital_distance,
            milankovitch_enabled=bool(
                body.get("milankovitch_enabled", True)),
            breakup_end_myr=duration * 0.36,
            convergence_start_myr=duration * 0.46)
        if illumination == "fixed":
            cfg = dataclasses.replace(
                cfg, illumination_mode="fixed", substellar_lat_deg=substellar_lat,
                substellar_lon_deg=substellar_lon)
        planet = body.get("planet_orbit")
        if isinstance(planet, Mapping):
            # The world's own tilt, eccentricity, wobble and tilt swing drive
            # the climate cycles (world/orbit.py deep_time_orbit_terms).
            from world.orbit import deep_time_orbit_terms
            cfg = dataclasses.replace(cfg, **deep_time_orbit_terms(_planet_orbit(planet)))
        cfg = with_tectonic_tempo(
            cfg, str(body.get("tectonic_tempo", "measured")))
        host = body.get("giant_host")
        if isinstance(host, Mapping):
            # A moon of a giant planet: its host's tide, light, eclipses,
            # day and tilt (world/exomoon.py), round the star and orbit
            # this run asked for.
            from world.exomoon import deep_time_terms
            cfg = dataclasses.replace(cfg, **deep_time_terms({
                **host, "exomoon_enabled": True,
                "star_luminosity_solar": star_luminosity,
                "orbital_distance_au": orbital_distance}))
        feedback_model = str(body.get("feedback_model") or "ice_isostasy_v1").strip()
        hints = _plate_hints(body)
        cfg = dataclasses.replace(
            cfg, feedback_model=feedback_model,
            plate_hints=tuple(hints)).validate()

        checked = _history_cost(body, cfg, heights=(120,),
                                shorter=(800, 600, 420, 300) if not lookahead else ())
        if checked is not None:
            return checked
        history_id = f"history_{uuid.uuid4().hex[:12]}"
        initial_mask = None
        initial_raw = _drawing_bytes(body.get("initial_mask"), "initial continent drawing")
        if initial_raw:
            initial_mask = load_initial_mask(io.BytesIO(initial_raw), cfg.width, cfg.height)
        plate_mask = None
        plate_raw = _drawing_bytes(body.get("plate_mask"), "plate drawing")
        if plate_raw:
            plate_mask = load_plate_mask(io.BytesIO(plate_raw), cfg.width, cfg.height)
            cfg = _painted_config(cfg, plate_mask)
        cfg = _plate_speed_config(cfg, plate_mask, body)
        requested = body.get("selected_age_myr")
        age = None if requested is None else float(requested)
        if age is not None and not math.isfinite(age):
            raise ValueError("selected geological age must be finite")
        result, status = launch_history(HistorySpec(
            history_id, worlds_root, cfg, initial_mask, plate_mask,
            initial_raw, plate_raw, age, str(body.get("tectonic_tempo", "measured"))))
        return JsonResponse(result, status)
    except Exception as exc:  # the historical route reported every failure
        return JsonResponse(error_body(exc), 400)


def post_history_continue(worlds_root: str, _query: Query,
                          params: Mapping[str, str], body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_checkpoint import load_checkpoint
    from world.geologic_history_jobs import HistorySpec, launch_history
    try:
        source_id = params["history_id"]
        directory = history_dir(worlds_root, source_id)
        # Read the small manifest before opening the checkpoint's arrays.
        from types import SimpleNamespace
        from world.geologic_checkpoint import JSON_FILE
        manifest = read_json(os.path.join(directory, "history.json"), {})
        if not valid_history_manifest(manifest) or not manifest.get("snapshots"):
            raise ValueError("The checkpoint does not match this history's terminal era and configuration")
        if not os.path.isfile(os.path.join(directory, JSON_FILE)):
            raise ValueError("This history has no continuation checkpoint. Start a new cycle to enable continuation.")
        cfg = SimpleNamespace(**manifest["config"])
        previous = float(manifest["snapshots"][-1]["age_myr"])
        extra = float(body.get("extra_myr", 100))
        target = previous + extra

        def valid_extension(years: float) -> bool:
            return (math.isfinite(years) and 0 < years <= 400
                    and (previous + years) / cfg.step_myr <= 400
                    and (previous + years) / cfg.snapshot_interval_myr <= 80
                    and all(abs(years / d - round(years / d)) <= 1e-7 for d in
                            (cfg.step_myr, cfg.snapshot_interval_myr)))

        if not valid_extension(extra):
            raise ValueError(Text("Continue in whole snapshot and step intervals up to 400 million years, within 400 steps and 80 eras."))
        cfg.duration_myr = target
        checked = _history_cost(body, cfg, previous=previous,
                                shorter=tuple(y for y in (200, 100) if valid_extension(y)))
        if checked is not None:
            return checked

        # Validate compatibility before starting a worker; no request values can
        # replace the saved seed, forcing, geometry or plate state.
        cycle, history = load_checkpoint(directory)
        from world.geologic_history import _config_dict
        import json
        expected_config = json.loads(json.dumps(_config_dict(history.config)))
        if previous != cycle.state.time_myr or manifest["config"] != expected_config:
            raise ValueError("The checkpoint does not match this history's terminal era and configuration")
        selected = manifest.get("selected_foundation") or {}
        result, status = launch_history(HistorySpec(
            f"history_{uuid.uuid4().hex[:12]}", worlds_root, history.config,
            selected_age_myr=selected.get("selected_age_myr"),
            source_history_id=source_id, extra_myr=extra))
        return JsonResponse(result, status)
    except Exception as exc:
        return JsonResponse(error_body(exc), 400)


def get_world_sources(worlds_root: str, _query: Query,
                      _params: Mapping[str, str], _body: Mapping[str, Any]) -> JsonResponse:
    """The built worlds Age my world can start from, each saying whether it
    can (world/geologic_from_world.py: globes only for now)."""
    from world.geologic_from_world import DURATIONS, world_source
    rows = []
    try:
        names = os.listdir(worlds_root)
    except OSError:
        names = []
    for name in names:
        folder = os.path.join(worlds_root, name)
        if name.startswith(".") or not (os.path.isfile(os.path.join(folder, "world_config.json"))
                                        and os.path.isfile(os.path.join(folder, "world_data.npz"))):
            continue
        rows.append(world_source(folder, name))
    rows.sort(key=lambda row: (not row["supported"], row["name"].casefold()))
    return JsonResponse({"worlds": rows, "durations_myr": list(DURATIONS)})


def post_history_from_world(worlds_root: str, _query: Query,
                            _params: Mapping[str, str], body: Mapping[str, Any]) -> JsonResponse:
    """Age my world: a new history whose first era is a built globe, run
    100 to 400 million years forward. The world is only read."""
    from studio_routes.request import resolve_world_directory
    from world.geologic_from_world import (
        DEFAULT_HEIGHT, history_config, require_globe, source_record)
    from world.geologic_history_jobs import HistorySpec, launch_history
    try:
        world_id = str(body.get("world_id") or "")
        world_dir, problem = resolve_world_directory(worlds_root, world_id)
        if problem is not None:
            return JsonResponse(problem.body, problem.status)
        require_globe(world_dir, world_id)
        extra = float(body.get("extra_myr", 100))
        cfg = history_config(world_dir, extra_myr=extra,
                             height=int(body.get("height", DEFAULT_HEIGHT)),
                             tempo=str(body.get("tectonic_tempo") or "measured"))
        from world.regions import world_grid

        grid = world_grid(world_dir)
        checked = _history_cost(body, cfg, shorter=(300, 200, 100),
                                source_cells=grid[0] * grid[1] if grid else 0)
        if checked is not None:
            return checked
        result, status = launch_history(HistorySpec(
            f"history_{uuid.uuid4().hex[:12]}", worlds_root, cfg,
            # The future the author asked for is the era kept to begin with.
            selected_age_myr=float(cfg.duration_myr),
            tectonic_tempo=str(body.get("tectonic_tempo") or "measured"),
            source_world_dir=world_dir,
            aged_from=source_record(world_id, world_dir, extra)))
        return JsonResponse(result, status)
    except Exception as exc:
        return JsonResponse(error_body(exc), 400)


def get_history_job(worlds_root: str, _query: Query, params: Mapping[str, str],
                    _body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_history_jobs import history_job_status
    try:
        result = history_job_status(worlds_root, urllib.parse.unquote(params["history_id"]))
        return JsonResponse(result, 404 if result["status"] == "missing" else 200)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def post_history_cancel(worlds_root: str, _query: Query, params: Mapping[str, str],
                        _body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_history_jobs import cancel_history
    try:
        result, status = cancel_history(worlds_root, urllib.parse.unquote(params["history_id"]))
        return JsonResponse(result, status)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def post_history_select(worlds_root: str, _query: Query,
                        params: Mapping[str, str],
                        body: Mapping[str, Any]) -> JsonResponse:
    from world.geologic_history import select_saved_foundation

    try:
        history_id = urllib.parse.unquote(params["history_id"])
        directory = history_dir(worlds_root, history_id)
        if not os.path.isdir(directory):
            return JsonResponse(error_body(Text("Geological history not found")), 404)
        foundation = select_saved_foundation(
            directory, body.get("age_myr", 0))
        manifest = read_json(os.path.join(directory, "history.json"), {})
        return JsonResponse({
            "foundation": foundation,
            "history": history_response(history_id, manifest),
        })
    except Exception as exc:
        return JsonResponse(error_body(exc), 400)


def _route(method: Literal["GET", "POST"], pattern: str, expression: str,
           adapter: Callable[..., RouteResponse]) -> HistoryRoute:
    return HistoryRoute(method, pattern, re.compile(expression), adapter)


HISTORY_ROUTES = (
    _route("GET", "/api/geologic-histories", r"^/api/geologic-histories$",
           get_histories),
    _route("GET", "/api/geologic-history/initial-continent",
           r"^/api/geologic-history/initial-continent$",
           get_initial_continent),
    _route("GET", "/api/geologic-history/world-sources",
           r"^/api/geologic-history/world-sources$", get_world_sources),
    _route("GET", "/api/geologic-history/{history_id}/job",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/job$", get_history_job),
    _route("POST", "/api/geologic-history/{history_id}/cancel",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/cancel$", post_history_cancel),
    _route("GET", "/api/geologic-history/{history_id}",
           r"^/api/geologic-history/(?P<history_id>[^/]+)$", get_history),
    _route("GET", "/api/geologic-history/{history_id}/frame/{path}",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/frame/(?P<path>[^/]+)$",
           get_history_frame),
    _route("GET", "/api/geologic-history/{history_id}/era/{index}",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/era/(?P<index>[0-9]{1,4})$",
           get_history_era),
    _route("GET", "/api/geologic-history/{history_id}/era/{index}/lineage",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/era/(?P<index>[0-9]{1,4})/lineage$",
           get_history_lineage),
    _route("GET", "/api/geologic-history/{history_id}/era/{index}/view/{view}",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/era/(?P<index>[0-9]{1,4})/view/(?P<view>[a-z-]+)$",
           get_history_era_view),
    _route("GET", "/api/geologic-history/{history_id}/booklet",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/booklet$",
           get_history_booklet),
    _route("POST", "/api/geologic-history/initial-plates",
           r"^/api/geologic-history/initial-plates$", post_initial_plates),
    _route("POST", "/api/geologic-history/run",
           r"^/api/geologic-history/run$", post_history_run),
    _route("POST", "/api/geologic-history/from-world",
           r"^/api/geologic-history/from-world$", post_history_from_world),
    _route("POST", "/api/geologic-history/{history_id}/continue",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/continue$",
           post_history_continue),
    _route("POST", "/api/geologic-history/{history_id}/select",
           r"^/api/geologic-history/(?P<history_id>[^/]+)/select$",
           post_history_select),
)


def dispatch_history_route(
    method: str,
    path: str,
    *,
    worlds_root: str,
    query: Query | None = None,
    body: Mapping[str, Any] | None = None,
) -> RouteResponse | None:
    """Dispatch a geological-history route, or return None."""

    for route in HISTORY_ROUTES:
        if route.method != method:
            continue
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        return route.adapter(
            worlds_root, query or {}, match.groupdict(), body or {})
    if method == "GET" and path.startswith("/api/geologic-history/"):
        # The historical dispatcher answered every other shape under this
        # prefix with a governed 404 rather than falling through to static
        # file lookup.
        parts = path.strip("/").split("/")
        if len(parts) < 3:
            return JsonResponse(error_body(Text("Geological history not found")), 404)
        try:
            history_dir(worlds_root, urllib.parse.unquote(parts[2]))
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
        return get_unknown_history_route(worlds_root, {}, {}, {})
    if method == "POST" and path.startswith("/api/geologic-history/") and (
            path.endswith("/select")):
        return JsonResponse(error_body(Text("Invalid geological history route")), 404)
    return None
