"""Living History: press run, and centuries happen to your world.

This is the service the Studio routes call. It is opt-in: nothing about a
world changes until its author runs history, and a run never touches the
simulation. What a run writes, beside the world:

* ``history_run.json`` -- the run's **event log** (every event with its year,
  cause chain, geometry and the parcels it moved), the realms it knew, how
  each pin fared, the plausibility report, and what it was run on (the
  world's fingerprint, the pins' digest, span, tempo, variant). It is
  rebuildable: the same world, pins and settings give the same log.
* ``history_eras.json`` and ``history_parcels.npz`` -- derived from the log
  for the scrubber and the border tracer: parcel outlines, ownership
  keyframes, towns and roads by year.
* The **Chronicle** (``historical_map.json``): the run's notable events,
  filed into eras of a century, marked ``living_history`` so the Chronicle
  says where they came from. The author edits them like any Chronicle entry;
  an edited event becomes the author's and is kept, word for word, when the
  history is run again, and an event the author deleted stays deleted
  (``history_pins.json`` remembers it). Because they sit in the canon line,
  the Continuity Check's endings and renamings read them.

Author data -- pins, edits, deletions -- is never overwritten by a run. When
the world is rebuilt, its fingerprint changes and the run reads as stale until
it is run again; the re-run is deterministic and honours the same pins.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np

from . import history_events as ev
from .history_engine import (ENGINE_VERSION, SPAN_MAX, SPAN_MIN, TEMPO_LABELS, TEMPOS, Engine, RunParams)
from .history_eras import build_timeline, owners_at, realm_colour, realms_at, towns_at, trace_border
from .history_ground import build_ground, fingerprint, geometry, read_world
from .history_health import history_health
from .history_pins import KINDS as PIN_KINDS, load_pins, pins_digest, save_pins
from .manifest import atomic_write_json, read_json

RUN_FILE = "history_run.json"
ERAS_FILE = "history_eras.json"
PARCELS_FILE = "history_parcels.npz"
CHECKPOINT_FILE = os.path.join(".atlas-jobs", "history_checkpoint.json")
SCHEMA_VERSION = 1
#: Chronicle eras a run writes are this many years long.
ERA_YEARS = 100
LIVING_ERA_PREFIX = "era_living_"
LIVING_STATUS = "living_history"
#: Kinds kept in the Chronicle (the rest are causes, told inside other events).
CHRONICLE_MIN_PROMINENCE = 2


def _seed(world_dir: str, world: Mapping[str, Any]) -> int:
    from .manager import saved_world_seed
    seed = saved_world_seed(world_dir)
    if seed is None:
        seed = (world["summary"].get("planet") or {}).get("seed")
    if seed is None:
        raise ValueError("This world does not record its seed, so its history cannot be made reproducible.")
    return int(seed)


def _roads(world_dir: str, ground) -> List[Dict[str, Any]]:
    """The world's roads and sea lanes as chains of parcels."""
    from .history_ground import parcel_at
    try:
        from .lore_map import build_lore_overlay
        routes = build_lore_overlay(world_dir).get("routes") or []
    except Exception:  # noqa: BLE001 - a world without routes runs without them
        return []
    out = []
    for route in routes:
        if route.get("category") not in {"roads", "sea_lanes"}:
            continue
        chain: List[int] = []
        line = []
        for segment in route.get("segments") or []:
            for point in segment:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                parcel = parcel_at(ground, float(point[0]), float(point[1]))
                line.append([float(point[0]), float(point[1])])
                if parcel >= 0 and (not chain or chain[-1] != parcel):
                    chain.append(parcel)
        sea = route.get("category") == "sea_lanes"
        # Split the chain wherever two steps neither touch nor are harbours a
        # lane joins, so a road never claims to cross ground it does not.
        pieces: List[List[int]] = [[chain[0]]] if chain else []
        for p in chain[1:]:
            q = pieces[-1][-1]
            if p in ground.neighbours[q] or (sea and ground.port[p] and ground.port[q]):
                pieces[-1].append(p)
            else:
                pieces.append([p])
        for k, piece in enumerate(piece for piece in pieces if len(piece) >= 2):
            out.append({"id": f"{route.get('id')}#{k}", "name": route.get("name") or "an old road",
                        "parcels": piece, "line": line[:200], "kind": "sea_lane" if sea else "road"})
    return out


def _checkpoint_path(world_dir: str) -> str:
    return os.path.join(world_dir, CHECKPOINT_FILE)


def run_key(fp: str, digest: str, params: RunParams) -> str:
    return f"{ENGINE_VERSION}:{fp}:{digest}:{params.start_year}:{params.span}:{params.tempo}:{params.variant}"


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def run_history(world_dir: str, body: Mapping[str, Any], *,
                progress: Optional[Callable[[float, str], None]] = None,
                stop: Optional[Callable[[], bool]] = None,
                log: Optional[Callable[[str], None]] = None,
                resume: bool = True, write_chronicle: bool = True) -> Dict[str, Any]:
    """Run history over the saved world and write the log, the eras and the Chronicle."""
    params = RunParams.read(body)
    started = time.perf_counter()
    say = log or (lambda _line: None)
    tell = progress or (lambda _fraction, _label: None)
    tell(0.01, "Reading the saved world…")
    world = read_world(world_dir)
    seed = _seed(world_dir, world)
    tell(0.03, "Dividing the land into provinces…")
    ground = build_ground(world, seed)
    say(f"{ground.count} provinces on a {ground.shape[1]}×{ground.shape[0]} history grid")
    pins = load_pins(world_dir)["pins"]
    key = run_key(ground.fingerprint, pins_digest(pins), params)
    roads = _roads(world_dir, ground)
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    try:
        specs = specs_from_world_dir(world_dir)
    except Exception:  # noqa: BLE001 - no tongues: the catalogue's families name things
        specs = {}
    checkpoint_path = _checkpoint_path(world_dir)
    with installed_tongues(specs):
        engine = Engine(ground, seed, params, pins, roads)
        resumed_from = None
        if resume:
            saved = read_json(checkpoint_path, None)
            if isinstance(saved, Mapping) and saved.get("key") == key and isinstance(saved.get("state"), Mapping):
                try:
                    engine.restore(saved["state"])
                    resumed_from = engine.year
                    say(f"resuming from the checkpoint at year {engine.year}")
                except (ValueError, KeyError, TypeError):
                    engine = Engine(ground, seed, params, pins, roads)

        def report(done: int, total: int) -> None:
            year = params.start_year + done - 1
            if done % 5 == 0 or done == total:
                alive = sum(1 for r in range(len(engine.realms)) if engine.alive(r))
                tell(0.05 + 0.8 * done / total, f"Year {year}: {alive} realms, {len(engine.events)} events")

        def save_checkpoint(state: Dict[str, Any]) -> None:
            os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)
            atomic_write_json(checkpoint_path, {"key": key, "year": state["year"], "state": state}, compact=True)

        engine.run(progress=report, stop=stop, checkpoint=save_checkpoint)
        pins_out = engine.finish_pins()
    elapsed_engine = time.perf_counter() - started
    tell(0.88, "Writing the event log and the eras…")
    result = _write_outputs(world_dir, engine, ground, params, key, pins_out, seed, resumed_from)
    if write_chronicle:
        tell(0.95, "Filing the events in the Chronicle…")
        result["chronicle"] = apply_to_chronicle(world_dir)
    try:
        os.remove(checkpoint_path)
    except OSError:
        pass
    result["timings"] = {"engine_seconds": round(elapsed_engine, 2),
                         "total_seconds": round(time.perf_counter() - started, 2)}
    run = read_json(os.path.join(world_dir, RUN_FILE), {}) or {}
    run["timings"] = result["timings"]
    atomic_write_json(os.path.join(world_dir, RUN_FILE), run, compact=True)
    say(f"history written in {result['timings']['total_seconds']}s")
    return result


def _parcel_table(ground) -> List[Dict[str, Any]]:
    out = []
    for p in range(ground.count):
        out.append({"lon": round(float(ground.lon[p]), 3), "lat": round(float(ground.lat[p]), 3),
                    "area_km2": round(float(ground.area[p])), "capacity": round(float(ground.capacity[p])),
                    "precip_mm": round(float(ground.precip[p])), "rain_cv": round(float(ground.rain_cv[p]), 3),
                    "elevation": round(float(ground.elevation[p])), "rough": round(float(ground.rough[p]), 3),
                    "river": bool(ground.river[p]), "port": bool(ground.port[p]),
                    "suitability": None})
    return out


def _write_outputs(world_dir: str, engine: Engine, ground, params: RunParams, key: str,
                   pins_out: List[Dict[str, Any]], seed: int, resumed_from: Optional[int]) -> Dict[str, Any]:
    start, end = params.start_year, params.start_year + params.span - 1
    initial_owner = [int(v) for v in engine_initial_owner(engine, ground)]
    timeline = build_timeline(initial_owner, engine.changes, start, end)
    stats = dict(engine.stats)
    stats["owned_parcels"] = int(sum(1 for v in initial_owner if v >= 0))
    initial_realms = sum(1 for row in engine.realms if row.get("origin") == "world" and not row.get("too_small"))
    health = history_health(stats, engine.events, engine.realms, pins_out, span=params.span,
                            initial_realms=initial_realms)
    parcels = _parcel_table(ground)
    # Mean suitability per parcel, for the tracer's "poor ground" reading.
    suit = np.asarray(world_suitability(ground), float)
    for p, row in enumerate(parcels):
        row["suitability"] = round(float(suit[p]), 3)
    realms = []
    for index, realm in enumerate(engine.realms):
        capital = next((cap for year, r, cap in engine.capitals if r == index), realm["capital"])
        seat = engine.seat_town(capital) if capital is not None and capital >= 0 else None
        realms.append({
            "index": index, "id": realm["id"], "name": realm["name"], "colour": realm_colour(index),
            "founded": realm["founded"], "ended": realm["ended"], "origin": realm["origin"],
            "parent": realm["parent"], "family": realm["family"], "too_small": realm.get("too_small", False),
            "revived": realm.get("revived"),
            "capital_at_start": ({"name": seat["name"], "lon": seat["lon"], "lat": seat["lat"]} if seat else None),
        })
    towns = [{"id": t["id"], "name": t["names"][0][1], "names": t["names"], "lon": round(float(t["lon"]), 3),
              "lat": round(float(t["lat"]), 3), "tier": t["tier"], "founded": t["founded"], "ended": t["ended"],
              "origin": t["origin"], "history": t["history"]}
             for t in engine.towns if t["history"] or t["origin"] != "world"]
    roads = [{"name": r["name"], "year": r["year"], "line": r["line"], "kind": r["kind"]}
             for r in engine.roads if r["year"] is not None]
    run = {
        "schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION, "key": key,
        "fingerprint": ground.fingerprint, "pins_digest": key.split(":")[2], "seed": seed,
        "params": params.as_dict(), "ran_at": int(time.time()), "resumed_from": resumed_from,
        "radius_km": ground.radius_km, "step": ground.step, "shape": list(ground.shape),
        "land_km2": round(float(ground.area.sum())),
        "realms": realms, "events": engine.events, "pins": pins_out, "health": health, "stats": stats,
        "parcels": parcels,
    }
    atomic_write_json(os.path.join(world_dir, RUN_FILE), run, compact=True)
    eras = {
        "schema_version": SCHEMA_VERSION, "key": key, "fingerprint": ground.fingerprint,
        "start_year": start, "end_year": end, "geometry": geometry(ground),
        "centres": [[row["lon"], row["lat"], row["area_km2"]] for row in parcels],
        "realms": realms, "owners": timeline,
        "capitals": [[int(y), int(r), int(p)] for y, r, p in engine.capitals],
        "towns": towns, "roads": roads,
    }
    atomic_write_json(os.path.join(world_dir, ERAS_FILE), eras, compact=True)
    np.savez_compressed(os.path.join(world_dir, PARCELS_FILE), labels=ground.labels.astype(np.int16))
    counts = {}
    for row in engine.events:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {"key": key, "events": len(engine.events), "kinds": counts, "health": health, "pins": pins_out,
            "realms_alive": sum(1 for r in range(len(engine.realms)) if engine.alive(r)),
            "realms_total": len(engine.realms)}


def engine_initial_owner(engine: Engine, ground) -> List[int]:
    value_to_index = {row["value"]: i for i, row in enumerate(ground.realms)}
    return [value_to_index.get(int(v), -1) for v in ground.initial_owner]


def world_suitability(ground) -> np.ndarray:
    # Capacity per km² back to a suitability-like 0..1 reading.
    from .history_ground import PEAK_DENSITY, SUITABILITY_FLOOR
    density = ground.capacity / np.maximum(ground.area, 1e-9)
    return np.clip((density / PEAK_DENSITY) ** (1 / 1.6) + SUITABILITY_FLOOR, 0.0, 1.0)


# ---------------------------------------------------------------------------
# The Chronicle
# ---------------------------------------------------------------------------

def chronicle_event(event: Mapping[str, Any]) -> Dict[str, Any]:
    from .historical_maps import EVENT_TYPES
    return {
        "id": "lh_" + event["id"], "type": event["type"], "title": event["title"],
        "description": ev.describe(event), "participants": event.get("participants") or [],
        "geometry": event.get("geometry") or {"type": "point", "coordinates": []},
        "colour": EVENT_TYPES[event["type"]]["colour"],
        # What lasts of a run's event is the political map of every later
        # year, which the Chronicle draws from the run itself; the event's
        # own mark shows in the years it happened.
        "persistent": False,
        "year": event["year"], "end_year": event.get("end_year") or event["year"] + 1,
        "ends": event.get("ends") or [], "renames": event.get("renames") or [],
        "source_event_id": event["id"], "canon_status": LIVING_STATUS,
        "measured_evidence": event.get("causes") or [],
    }


def _era_title(events: Sequence[Mapping[str, Any]], start: int, end: int) -> str:
    kinds = [row["kind"] for row in events]
    if not kinds:
        return f"Years {start}–{end}: quiet years"
    for kind, word in (("collapse", "breaking"), ("annexation", "conquest"), ("plague", "plague"),
                       ("secession", "secession"), ("conquest", "wars"), ("famine", "hunger"),
                       ("road", "roads"), ("town_founded", "settling")):
        if kind in kinds:
            if kind == "plague":
                plague = next(row for row in events if row["kind"] == "plague")
                return f"Years {start}–{end}: {plague['title']}"
            return f"Years {start}–{end}: the years of {word}"
    return f"Years {start}–{end}"


def apply_to_chronicle(world_dir: str) -> Dict[str, Any]:
    """File the run's notable events into the canon Chronicle, keeping every author edit."""
    from .historical_maps import load_historical_map, save_historical_map, update_historical_map

    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    if not isinstance(run, Mapping):
        raise FileNotFoundError("This world has no history run yet")
    pins_doc = load_pins(world_dir)
    data = load_historical_map(world_dir, branch="canon")
    active_branch = (read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}).get("active_branch_id")
    eras = data["eras"]
    present = {event["id"] for era in eras for event in era.get("events") or []}
    previous: set = set()
    old_run = read_json(os.path.join(world_dir, "history_chronicle_ids.json"), None)
    # Events of the last run the author deleted from the Chronicle stay deleted.
    if isinstance(old_run, Mapping):
        previous |= set(old_run.get("ids") or [])
    dismissed = set(pins_doc["dismissed"]) | {item for item in previous if item not in present}
    kept_author: Dict[str, Dict[str, Any]] = {}
    other_eras = []
    for era in eras:
        if not str(era.get("id") or "").startswith(LIVING_ERA_PREFIX):
            other_eras.append(era)
            continue
        for event in era.get("events") or []:
            if event.get("canon_status") != LIVING_STATUS:
                kept_author[event["id"]] = event
    params = run["params"]
    start, end = int(params["start_year"]), int(params["start_year"]) + int(params["span"]) - 1
    notable = [row for row in run["events"] if row.get("prominence", 0) >= CHRONICLE_MIN_PROMINENCE]
    new_eras = []
    written: List[str] = []
    placed_author = set()
    order_base = len(other_eras)
    for k, era_start in enumerate(range(start, end + 1, ERA_YEARS)):
        era_end = min(end, era_start + ERA_YEARS - 1)
        mine = [row for row in notable if era_start <= row["year"] <= era_end]
        events = []
        for row in mine:
            cid = "lh_" + row["id"]
            if cid in dismissed:
                continue
            if cid in kept_author:
                events.append(kept_author[cid])
                placed_author.add(cid)
            else:
                events.append(chronicle_event(row))
            written.append(cid)
        for cid, event in kept_author.items():
            year = event.get("year")
            if cid not in placed_author and isinstance(year, int) and era_start <= year <= era_end:
                events.append(event)
                placed_author.add(cid)
        events = events[:400]
        new_eras.append({
            "id": f"{LIVING_ERA_PREFIX}{era_start}", "title": _era_title(mine, era_start, era_end),
            "year_label": f"{era_start}–{era_end}", "start_year": era_start, "end_year": era_end + 1,
            "summary": (f"Generated by Living History ({TEMPO_LABELS.get(params['tempo'], params['tempo'])} tempo): "
                        f"{len(mine)} events from the world's own pressures. Edit any of them; your edits stay "
                        "when history is run again."),
            "order": order_base + k, "events": events,
        })
    # An author's event whose years this run no longer covers keeps an era of its own.
    leftovers = [event for cid, event in kept_author.items() if cid not in placed_author]
    if leftovers:
        new_eras.append({"id": f"{LIVING_ERA_PREFIX}kept", "title": "Kept from an earlier history run",
                         "year_label": "Earlier run", "summary": "Events you edited in an earlier run, kept as written.",
                         "order": order_base + len(new_eras), "events": leftovers[:400]})
    merged = dict(data)
    merged["branch_id"] = "canon"
    merged["eras"] = other_eras + new_eras
    merged["active_era_id"] = new_eras[0]["id"] if new_eras else data.get("active_era_id")
    from .historical_state import capture_run
    # Older imported runs may contain only their event log. Keep that log
    # usable, but never substitute the newest preview for missing past state.
    try:
        merged["state_key"] = capture_run(world_dir)
    except FileNotFoundError:
        merged["state_key"] = None
    save_historical_map(world_dir, merged)
    if active_branch and active_branch != "canon":
        try:
            update_historical_map(world_dir, {"action": "activate_branch", "branch_id": active_branch})
        except (KeyError, ValueError):
            pass
    if dismissed != set(pins_doc["dismissed"]):
        save_pins(world_dir, pins_doc["pins"], dismissed=sorted(dismissed))
    atomic_write_json(os.path.join(world_dir, "history_chronicle_ids.json"), {"ids": sorted(written)})
    return {"eras": len(new_eras), "events": len(written), "kept_author_edits": len(placed_author),
            "dismissed": len(dismissed), "state_key": merged.get("state_key"),
            "state_note": "Accepted dated map state saved." if merged.get("state_key") else
                          "Events saved; this older run has no complete dated map state."}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _realm_ids(world_dir: str) -> Dict[str, str]:
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    return {str(row["id"]): str(row.get("name") or row["id"]) for row in lore.get("realms") or []
            if isinstance(row, Mapping) and row.get("id")}


def _settlement_names(world_dir: str) -> Dict[str, str]:
    from .provinces import settlements
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    return {row["id"]: row["name"] for row in settlements(summary)}


def history_status(world_dir: str) -> Dict[str, Any]:
    """What the Chronicle's Run History panel shows: the last run, its health, the pins."""
    from .history_pins import describe
    pins_doc = load_pins(world_dir)
    realms = _realm_ids(world_dir)
    towns = _settlement_names(world_dir)
    pins = [{**pin, "text": describe(pin, realms, towns)} for pin in pins_doc["pins"]]
    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    out: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "has_run": False, "pins": pins,
        "pin_kinds": [{"id": key, **value, "needs": list(value["needs"])} for key, value in PIN_KINDS.items()],
        "tempos": [{"id": key, "label": TEMPO_LABELS[key], "scale": value} for key, value in TEMPOS.items()],
        "span": {"min": SPAN_MIN, "max": SPAN_MAX, "default": 400},
        "realms": [{"id": key, "name": value} for key, value in realms.items()],
        "settlements": [{"id": key, "name": value} for key, value in sorted(towns.items(), key=lambda kv: kv[1])],
    }
    if not isinstance(run, Mapping):
        return out
    stale = []
    try:
        current = fingerprint(read_world(world_dir))
        if current != run.get("fingerprint"):
            stale.append("world")
    except (OSError, ValueError, KeyError):
        stale.append("world")
    if pins_digest(pins_doc["pins"]) != run.get("pins_digest"):
        stale.append("pins")
    kinds: Dict[str, int] = {}
    for row in run.get("events") or []:
        kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
    out.update({
        "has_run": True, "params": run.get("params"), "ran_at": run.get("ran_at"),
        "stale": stale, "health": run.get("health"), "pin_outcomes": run.get("pins") or [],
        "event_count": len(run.get("events") or []), "kinds": kinds, "timings": run.get("timings"),
        "realms_total": len(run.get("realms") or []),
        "realms_alive": sum(1 for row in run.get("realms") or [] if row.get("ended") is None
                            and not row.get("too_small")),
    })
    return out


def history_eras(world_dir: str) -> Dict[str, Any]:
    eras = read_json(os.path.join(world_dir, ERAS_FILE), None)
    if not isinstance(eras, Mapping):
        raise FileNotFoundError("Run history first")
    return dict(eras)


def political_map(world_dir: str, year: int) -> Dict[str, Any]:
    """The realms, towns and roads standing at the end of ``year``."""
    eras = history_eras(world_dir)
    run = read_json(os.path.join(world_dir, RUN_FILE), {}) or {}
    owner = owners_at(eras["owners"], int(year))
    areas = np.asarray([row[2] for row in eras["centres"]], float)
    return {"year": int(year), "owners": owner.tolist(),
            "realms": realms_at(eras["realms"], owner, areas, float(run.get("land_km2") or areas.sum())),
            "towns": towns_at(eras["towns"], int(year)),
            "roads": [row for row in eras["roads"] if row["year"] is not None and row["year"] <= year]}


def why_border(world_dir: str, lon: float, lat: float, year: int) -> Dict[str, Any]:
    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    eras = read_json(os.path.join(world_dir, ERAS_FILE), None)
    if not isinstance(run, Mapping) or not isinstance(eras, Mapping):
        raise FileNotFoundError("Run history first")
    with np.load(os.path.join(world_dir, PARCELS_FILE), allow_pickle=False) as data:
        labels = np.asarray(data["labels"], np.int32)
    return trace_border(world_dir, run, eras, labels, float(lon), float(lat), int(year))


def save_pins_request(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    pins = body.get("pins")
    if not isinstance(pins, list):
        raise ValueError("Send the whole list of pins as `pins`")
    realms = set(_realm_ids(world_dir))
    towns = set(_settlement_names(world_dir))
    save_pins(world_dir, pins, realms=realms, settlements=towns)
    return history_status(world_dir)
