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
from .history_engine import (ENGINE_VERSION, ERA_YEARS as ENGINE_ERA_YEARS, LAND_BASIS, SPAN_MAX, SPAN_MIN, TEMPO_LABELS, TEMPOS, Engine,
                             RunParams)
from .history_eras import build_timeline, owners_at, realm_colour, realms_at, towns_at, trace_border
from .history_ground import (FINGERPRINT_VERSION, build_ground, fingerprint, geometry, read_world, saved_fingerprint,
                             within_rim)
from .history_health import history_health
from .history_years import ERA_FIELDS, PIN_FIELDS, settle, written
from .history_pins import KINDS as PIN_KINDS, load_pins, pins_digest, save_pins
from .manifest import atomic_write_json, read_json

RUN_FILE = "history_run.json"
ERAS_FILE = "history_eras.json"
PARCELS_FILE = "history_parcels.npz"
CHECKPOINT_FILE = os.path.join(".atlas-jobs", "history_checkpoint.json")
SCHEMA_VERSION = 1
#: Chronicle eras a run writes are this many years long: the engine's own
#: eras of technology and livelihood.
ERA_YEARS = ENGINE_ERA_YEARS
LIVING_ERA_PREFIX = "era_living_"
LIVING_STATUS = "living_history"
#: Kinds kept in the Chronicle (the rest are causes, told inside other events).
CHRONICLE_MIN_PROMINENCE = 2


def _roads(world_dir: str, ground, routes=None) -> List[Dict[str, Any]]:
    """The same recorded routes that establish the ground's contact graph."""
    from .history_transport import project_routes
    if routes is None:
        from .history_ground import history_routes
        routes = history_routes(world_dir)
    return project_routes(ground, routes)[0]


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
    """Run history over the saved world and write the log, the eras and the Chronicle.

    A flat world's history is measured on its sheet (world/planar_grid.py
    ``measuring``): straight distances, cells of one size, and the east and
    west edges joined only on a torus (world/history_ground.py)."""
    from .planar_grid import current_sheet, measuring, sheet_of
    sheet = sheet_of(world_dir) if current_sheet() is None else None
    if sheet is not None:
        with measuring(sheet):
            return run_history(world_dir, body, progress=progress, stop=stop, log=log,
                               resume=resume, write_chronicle=write_chronicle)
    params = RunParams.read(body)
    started = time.perf_counter()
    say = log or (lambda _line: None)
    tell = progress or (lambda _fraction, _label: None)
    tell(0.01, "Reading the saved world…")
    world = read_world(world_dir)
    seed = world["seed"]
    if seed is None:
        raise ValueError("This world does not record its seed, so its history cannot be made reproducible.")
    seed = int(seed)
    tell(0.03, "Dividing the land into provinces…")
    from .disc_worlds import disc_of
    disc = disc_of(world_dir)
    if disc is not None:
        saved_inputs = fingerprint(world)
        world = within_rim(world, disc)
    ground = build_ground(world, seed)
    if disc is not None:
        # The run is dated by the world as saved, which is what tells it stale.
        ground.fingerprint, ground.disc = saved_inputs, disc
    from .history_wild import measure
    measure(world, ground)
    say(f"{ground.count} provinces on a {ground.shape[1]}×{ground.shape[0]} history grid")
    pins = load_pins(world_dir)["pins"]
    key = run_key(ground.fingerprint, pins_digest(pins), params)
    roads = ground.recorded_routes
    from .names import installed_tongues
    specs = world["tongue_specs"]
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
                    "food_capacity": round(float(ground.food_capacity[p])),
                    "precip_mm": round(float(ground.precip[p])), "rain_cv": round(float(ground.rain_cv[p]), 3),
                    "elevation": round(float(ground.elevation[p])), "rough": round(float(ground.rough[p]), 3),
                    "river": bool(ground.river[p]), "port": bool(ground.port[p]),
                    "fisheries": round(float(getattr(ground, "fish", np.zeros(ground.count))[p])),
                    "herds": round(float(getattr(ground, "herds", np.zeros(ground.count))[p])),
                    "foraging": round(float(getattr(ground, "forage", np.zeros(ground.count))[p])),
                    "suitability": None})
    return out


def _write_outputs(world_dir: str, engine: Engine, ground, params: RunParams, key: str,
                   pins_out: List[Dict[str, Any]], seed: int, resumed_from: Optional[int]) -> Dict[str, Any]:
    from .history_food import MODEL as FOOD_MODEL
    from .history_reach import MODEL as REACH_MODEL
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
    # A world realm is the colour it is on every map, the author's where
    # chosen (world/nations.py); a realm the run founds takes its own number.
    from .nations import author_colours
    author = author_colours(world_dir)
    # The engine's first realms are the world's, in the ground's order.
    world_values = [int(row["value"]) for row in ground.realms]
    for index, realm in enumerate(engine.realms):
        first = next(((year, cap) for year, r, cap in engine.capitals if r == index), None)
        capital = first[1] if first else realm["capital"]
        # The capital as it stood when the realm began, not as the run ended:
        # a capital sacked in year 105 was still the capital in year 0.
        began = first[0] if first else (realm["founded"] if realm["founded"] is not None
                                         else engine.params.start_year)
        seat = (engine.seat_town_at(capital, began)
                if capital is not None and capital >= 0 else None)
        value = (world_values[index] if realm.get("origin") == "world"
                 and index < len(world_values) else None)
        realms.append({
            "index": index, "id": realm["id"], "name": realm["name"],
            "colour": realm_colour(index if value is None else value, author),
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
        "fingerprint_version": FINGERPRINT_VERSION,
        "fingerprint": ground.fingerprint, "pins_digest": key.split(":")[2], "seed": seed,
        "params": params.as_dict(), "ran_at": int(time.time()), "resumed_from": resumed_from,
        "radius_km": ground.radius_km, "step": ground.step, "shape": list(ground.shape),
        "land_km2": round(float(ground.area.sum())),
        "land_basis": LAND_BASIS,
        "model": {"version": ENGINE_VERSION,
                  "scope": "A speculative history from the saved world's starting conditions. Population, harvests, revenue and military strength are scenario estimates, not measured quantities or regiment counts.",
                  "transport": ground.transport_evidence,
                  "ground": ground.evidence,
                  "food": FOOD_MODEL,
                  "population": engine.population_evidence,
                  "reach": REACH_MODEL,
                  "politics": [{key: row.get(key) for key in
                      ("id", "name", "allies", "rivals", "disputes", "political_sources")}
                      for row in ground.realms]},
        "realms": realms, "events": engine.events, "pins": pins_out, "health": health, "stats": stats,
        "parcels": parcels,
        "food": {"units": "person_year", "stage": "annual food step, before growth, migration and conflict",
                 "last_year": {key: value.tolist() for key, value in engine.last_food.items()
                               if isinstance(value, np.ndarray)},
                 "last_realm_balances": [{"realm_id": realm['id'], **realm['food_balance']}
                                         for realm in engine.realms if realm.get('food_balance')]},
    }
    atomic_write_json(os.path.join(world_dir, RUN_FILE), run, compact=True)
    eras = {
        "schema_version": SCHEMA_VERSION, "engine_version": ENGINE_VERSION,
        "key": key, "fingerprint": ground.fingerprint,
        "fingerprint_version": FINGERPRINT_VERSION,
        "start_year": start, "end_year": end, "geometry": geometry(ground),
        "centres": [[row["lon"], row["lat"], row["area_km2"]] for row in parcels],
        "realms": realms, "owners": timeline,
        "capitals": [[int(y), int(r), int(p)] for y, r, p in engine.capitals],
        "towns": towns, "roads": roads,
    }
    atomic_write_json(os.path.join(world_dir, ERAS_FILE), eras, compact=True)
    np.savez_compressed(os.path.join(world_dir, PARCELS_FILE), labels=ground.labels.astype(np.int32))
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
    return np.asarray(ground.suitability, float)


# ---------------------------------------------------------------------------
# The Chronicle
# ---------------------------------------------------------------------------

def chronicle_event(event: Mapping[str, Any]) -> Dict[str, Any]:
    from .historical_maps import EVENT_TYPES
    from .history_years import EVENT_FIELDS, KEY
    dated = {"title": event[KEY]["title"]} if "title" in (event.get(KEY) or {}) else {}
    return settle({
        **({KEY: dated} if dated else {}),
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
        # The earlier events its causes name: the famine that opened a realm
        # to war, the lost war that divided it.
        "led_from": list(dict.fromkeys("lh_" + str(cited) for row in event.get("causes") or []
                                       for cited in row.get("events") or []))[:12],
    }, EVENT_FIELDS)


def chronicle_rows(events: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """The run's events the Chronicle tells: the notable ones, and the lesser
    events they name as a cause (a succession crisis that divided a realm
    before a war took it), so every cause a told event cites can be read."""
    told = [row for row in events if row.get("prominence", 0) >= CHRONICLE_MIN_PROMINENCE]
    cited = {str(item) for row in told for cause in row.get("causes") or [] for item in cause.get("events") or []}
    return [row for row in events if row.get("prominence", 0) >= CHRONICLE_MIN_PROMINENCE or row["id"] in cited]


#: A realm "rises" in an era when its wars won it at least this share of the land.
RISE_SHARE = 0.005
#: A plague names its era when it killed at least this share of the world's people.
GREAT_MORTALITY = 0.05
#: Realms named at most in each line of an era's summary.
ERA_NAMES = 3


def _listed(items: Sequence[str]) -> str:
    """"A", "A and B", "A, B and C", or "A, B, C and 2 more"."""
    items = list(items)
    shown = items[:ERA_NAMES]
    more = len(items) - len(shown)
    if more:
        return ", ".join(shown) + f" and {more} more"
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _span(row: Mapping[str, Any]) -> str:
    last = int(row.get("end_year") or row["year"] + 1) - 1
    return ev.dated_span(row["year"], max(int(row["year"]), last))


def untold_era_summary(tempo: str, count: int) -> str:
    """What an era with no story to tell says: where it came from, and how
    many events the run filed in it ("1 event", not "1 events")."""
    if not count:
        return (f"Generated by Living History ({TEMPO_LABELS.get(tempo, tempo)} tempo): "
                "nothing of note happened in these years.")
    noun = "event" if count == 1 else "events"
    return (f"Generated by Living History ({TEMPO_LABELS.get(tempo, tempo)} tempo): "
            f"{count} {noun} from the world's own pressures. Edit any of them; your edits stay "
            "when history is run again.")


def era_story(events: Sequence[Mapping[str, Any]], run: Mapping[str, Any], start: int,
              end: int) -> Dict[str, Any]:
    """What an era of a run was: who rose, who fell, what broke away, the plagues and famines.

    ``events`` are all the run's events of the era, told or not. Returns the
    candidate titles, best first (the caller keeps eras' titles distinct),
    and the summary's sentences, their years marked (world/history_years.py). Read only from the run's own log and realms.
    """
    realms = {row["id"]: row for row in run.get("realms") or []}
    name = lambda rid: realms.get(rid, {}).get("name") or str(rid)  # noqa: E731
    area = [float(row.get("area_km2") or 0.0) for row in run.get("parcels") or []]
    land = float(run.get("land_km2") or 0.0) or sum(area) or 1.0

    def taken_km2(row: Mapping[str, Any]) -> float:
        return sum(area[int(item[0])] for item in row.get("parcels") or []
                   if 0 <= int(item[0]) < len(area))

    won: Dict[str, List[float]] = {}
    swallowed: Dict[str, List[str]] = {}
    for row in events:
        if row["kind"] in ("conquest", "annexation") and row.get("winner") in realms:
            tally = won.setdefault(row["winner"], [0.0, 0])
            tally[0] += taken_km2(row)
            tally[1] += 1
            if row["kind"] == "annexation" and row.get("loser") in realms:
                swallowed.setdefault(row["winner"], []).append(name(row["loser"]))
    rising = sorted(((km, wars, rid) for rid, (km, wars) in won.items() if km >= RISE_SHARE * land),
                    key=lambda item: (-item[0], item[2]))
    fallen = []
    for rid, realm in realms.items():
        ended = realm.get("ended")
        if ended is None or not start <= int(ended) <= end or realm.get("too_small"):
            continue
        ending = next((row for row in events if row["kind"] == "annexation" and row.get("loser") == rid
                       and int(row["year"]) == int(ended)), None)
        fallen.append((-(taken_km2(ending) if ending else 0.0), int(ended), name(rid),
                       name(ending["winner"]) if ending and ending.get("winner") in realms else None))
    fallen.sort()
    risen = sorted((int(realm["founded"]), realm["name"], name(realm.get("parent")))
                   for realm in realms.values()
                   if realm.get("founded") is not None and start <= int(realm["founded"]) <= end
                   and realm.get("parent") and not realm.get("too_small"))
    broken: Dict[str, int] = {}
    for _, _, parent in risen:
        broken[parent] = broken.get(parent, 0) + 1
    plagues = sorted((row for row in events if row["kind"] == "plague"),
                     key=lambda row: (-float(row.get("deaths") or 0.0), int(row["year"])))
    famines = [row for row in events if row["kind"] == "famine"]
    stats = run.get("stats") or {}
    people = dict(zip(stats.get("year") or [], stats.get("population") or []))

    def mortality(row: Mapping[str, Any]) -> float:
        return float(row.get("deaths") or 0.0) / max(float(people.get(row["year"]) or 0.0), 1.0)

    lines: List[str] = []
    # A great mortality names its era; a lesser plague only an era that has nothing else.
    titles: List[str] = [row["title"] for row in plagues if mortality(row) >= GREAT_MORTALITY]
    for km, wars, rid in rising[:2]:
        titles.append(f"the rise of {name(rid)}")
        line = (f"{name(rid)} won {ev.km2(km)} in {wars} war{'s' if wars != 1 else ''}")
        if swallowed.get(rid):
            line += f", swallowing {_listed(swallowed[rid])}"
        lines.append(line + ".")
    if fallen:
        titles.append(f"the fall of {fallen[0][2]}")
        lines.append("Fell: " + _listed([f"{realm} ({f'to {winner}, ' if winner else ''}{ev.dated(year)})"
                                          for _, year, realm, winner in fallen]) + ".")
    for parent, count in sorted(broken.items(), key=lambda item: (-item[1], item[0])):
        if count >= 2:
            titles.append(f"the breaking of {parent}")
        break
    if risen:
        lines.append("Broke away: " + _listed([f"{realm} from {parent} ({ev.dated(year)})" for year, realm, parent in risen]) + ".")
    for row in plagues:
        lines.append(f"{row['title']} ({_span(row)}): {written(row, 'consequence') or 'a plague'}".rstrip(".") + ".")
    if famines:
        worst = max(famines, key=lambda row: (float(row.get("deaths") or 0.0), -int(row["year"])))
        killed = f"killed {ev.people(float(worst.get('deaths') or 0.0))}."
        lines.append(f"{worst['title']} ({_span(worst)}) {killed}" if len(famines) == 1 else
                     f"{len(famines)} famines; the worst, {worst['title'][0].lower()}{worst['title'][1:]} "
                     f"({_span(worst)}), {killed}")
    titles += [row["title"] for row in plagues if mortality(row) < GREAT_MORTALITY]
    kinds = {row["kind"] for row in events}
    for kind, word in (("collapse", "breaking"), ("annexation", "conquest"), ("secession", "secession"),
                       ("conquest", "wars"), ("famine", "hunger"), ("road", "roads"),
                       ("town_founded", "settling")):
        if kind in kinds:
            titles.append(f"the years of {word}")
    titles.append("quiet years" if not events else "")
    return {"titles": titles, "lines": lines}


def _era_title(story: Mapping[str, Any], start: int, end: int, used: set) -> str:
    """The era's title: its first candidate no earlier era has taken."""
    for title in story["titles"]:
        heading = f"Years {start}–{end}: {title}" if title else f"Years {start}–{end}"
        if title not in used:
            used.add(title)
            return heading
    return f"Years {start}–{end}"


def merge_run_events(data: Mapping[str, Any], run: Mapping[str, Any], pins_doc: Mapping[str, Any],
                     old_ids: Any = None, *, era_prefix: str = LIVING_ERA_PREFIX) -> Dict[str, Any]:
    """The canon Chronicle ``data`` with the run's notable events merged in; writes nothing.

    Every author edit is kept: an event the author changed stays as written,
    in the era of its year or in a kept era of its own, and an event of the
    last run (``old_ids``, its saved ``{"ids": [...]}``) the author deleted
    stays deleted. Eras whose ids do not start with ``era_prefix`` are other
    histories and stay as they are. Returns ``merged`` (the Chronicle to
    save), ``written`` (the event ids filed), ``dismissed`` (every dismissed
    id) and ``kept`` (the author edits placed).
    """
    eras = data["eras"]
    present = {event["id"] for era in eras for event in era.get("events") or []}
    previous: set = set()
    # Events of the last run the author deleted from the Chronicle stay deleted.
    if isinstance(old_ids, Mapping):
        previous |= set(old_ids.get("ids") or [])
    dismissed = set(pins_doc["dismissed"]) | {item for item in previous if item not in present}
    kept_author: Dict[str, Dict[str, Any]] = {}
    other_eras = []
    for era in eras:
        if not str(era.get("id") or "").startswith(era_prefix):
            other_eras.append(era)
            continue
        for event in era.get("events") or []:
            if event.get("canon_status") != LIVING_STATUS:
                kept_author[event["id"]] = event
    params = run["params"]
    start, end = int(params["start_year"]), int(params["start_year"]) + int(params["span"]) - 1
    notable = chronicle_rows(run["events"])
    new_eras = []
    written: List[str] = []
    placed_author = set()
    order_base = len(other_eras)
    used_titles: set = set()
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
        story = era_story([row for row in run["events"] if era_start <= row["year"] <= era_end],
                          run, era_start, era_end)
        new_eras.append(settle({
            "id": f"{era_prefix}{era_start}", "title": _era_title(story, era_start, era_end, used_titles),
            "year_label": f"{era_start}–{era_end}", "start_year": era_start, "end_year": era_end + 1,
            # The era's story; an era with none to tell says where it came from.
            "summary": " ".join(story["lines"]) or untold_era_summary(params["tempo"], len(mine)),
            "order": order_base + k, "events": events,
        }, ERA_FIELDS))
    # An author's event whose years this run no longer covers keeps an era of its own.
    leftovers = [event for cid, event in kept_author.items() if cid not in placed_author]
    if leftovers:
        new_eras.append({"id": f"{era_prefix}kept", "title": "Kept from an earlier history run",
                         "year_label": "Earlier run", "summary": "Events you edited in an earlier run, kept as written.",
                         "order": order_base + len(new_eras), "events": leftovers[:400]})
    merged = dict(data)
    merged["branch_id"] = "canon"
    merged["eras"] = other_eras + new_eras
    merged["active_era_id"] = new_eras[0]["id"] if new_eras else data.get("active_era_id")
    return {"merged": merged, "written": written, "dismissed": dismissed, "kept": placed_author,
            "eras": len(new_eras)}


def file_verified_run(world_dir: str, run: Mapping[str, Any], state: Any = None, *,
                      era_prefix: str = LIVING_ERA_PREFIX,
                      ids_file: str = "history_chronicle_ids.json") -> Dict[str, Any]:
    """File a run already verified into the canon Chronicle, keeping every author edit.

    ``state`` is :func:`world.historical_state.verified_state`'s
    ``(key, data, encoded)`` for the run, or None for an older run that has
    only its event log. Both the ordinary accept (:func:`apply_to_chronicle`)
    and ES-1's publication (world/publication_journal.py, on its private copy
    of the world) file through here.
    """
    from .historical_maps import load_historical_map, save_historical_map, update_historical_map
    from .historical_state import store_state

    pins_doc = load_pins(world_dir)
    data = load_historical_map(world_dir, branch="canon")
    active_branch = (read_json(os.path.join(world_dir, "historical_map.json"), {}) or {}).get("active_branch_id")
    old_run = read_json(os.path.join(world_dir, ids_file), None)
    merge = merge_run_events(data, run, pins_doc, old_run, era_prefix=era_prefix)
    merged, written, dismissed = merge["merged"], merge["written"], merge["dismissed"]
    # Older imported runs may contain only their event log. Keep that log
    # usable, but never substitute the newest preview for missing past state.
    merged["state_key"] = store_state(world_dir, state[0], state[1]) if state is not None else None
    save_historical_map(world_dir, merged)
    if active_branch and active_branch != "canon":
        try:
            update_historical_map(world_dir, {"action": "activate_branch", "branch_id": active_branch})
        except (KeyError, ValueError):
            pass
    if dismissed != set(pins_doc["dismissed"]):
        save_pins(world_dir, pins_doc["pins"], dismissed=sorted(dismissed))
    atomic_write_json(os.path.join(world_dir, ids_file), {"ids": sorted(written)})
    return {"eras": merge["eras"], "events": len(written), "kept_author_edits": len(merge["kept"]),
            "dismissed": len(dismissed), "state_key": merged.get("state_key"),
            "state_note": "Accepted dated map state saved." if merged.get("state_key") else
                          "Events saved; this older run has no complete dated map state."}


def apply_to_chronicle(world_dir: str) -> Dict[str, Any]:
    """File the run's notable events into the canon Chronicle, keeping every author edit."""
    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    if not isinstance(run, Mapping):
        raise FileNotFoundError("This world has no history run yet")
    from .historical_state import verified_state
    try:
        state = verified_state(world_dir)
    except FileNotFoundError:
        state = None
    return file_verified_run(world_dir, run, state)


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
    pins = [settle({**pin, "text": describe(pin, realms, towns)}, PIN_FIELDS) for pin in pins_doc["pins"]]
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
    if run.get("engine_version") != ENGINE_VERSION:
        stale.append("model")
    try:
        current = saved_fingerprint(world_dir)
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
        "stale": stale, "health": run.get("health"), "model": run.get("model"), "pin_outcomes": run.get("pins") or [],
        "food_balance": ((run.get("stats") or {}).get("food_budget") or [None])[-1],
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
            "share_basis": LAND_BASIS,
            "towns": towns_at(eras["towns"], int(year)),
            "roads": [row for row in eras["roads"] if row["year"] is not None and row["year"] <= year]}


def why_border(world_dir: str, lon: float, lat: float, year: int) -> Dict[str, Any]:
    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    eras = read_json(os.path.join(world_dir, ERAS_FILE), None)
    if not isinstance(run, Mapping) or not isinstance(eras, Mapping):
        raise FileNotFoundError("Run history first")
    with np.load(os.path.join(world_dir, PARCELS_FILE), allow_pickle=False) as data:
        labels = np.asarray(data["labels"], np.int32)
    try:
        current = (run.get("fingerprint_version") == FINGERPRINT_VERSION
                   and run.get("fingerprint") == saved_fingerprint(world_dir))
    except (OSError, ValueError, KeyError):
        current = False
    return trace_border(world_dir, run, eras, labels, float(lon), float(lat), int(year), geography_current=current)


def save_pins_request(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    pins = body.get("pins")
    if not isinstance(pins, list):
        raise ValueError("Send the whole list of pins as `pins`")
    realms = set(_realm_ids(world_dir))
    towns = set(_settlement_names(world_dir))
    save_pins(world_dir, pins, realms=realms, settlements=towns)
    return history_status(world_dir)
