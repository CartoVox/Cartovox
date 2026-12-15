"""Dated settlement, transport and political facts shared by Travel and Writing.

The Chronicle establishes facts through explicit state changes. A Living History
run is a preview until the author files it into the Chronicle; filing captures an
immutable snapshot so rerunning a scenario cannot silently rewrite a book.
Undated physical world data remains the basis of terrain and weather estimates.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from .manifest import atomic_write_json, load_json, shared_document

PREVIEW = "generated-history"
STATE_DIR = "history_states"
MAX_STATE_BYTES = 32 * 1024 * 1024
STATE_ACTIONS = {
    "found": "Settlement founded", "end": "Settlement ended",
    "rename": "Settlement renamed", "open": "Route opened",
    "close": "Route closed", "owner": "Territory owner",
}


def branch_id(value: Any) -> str:
    value = "canon" if value is None or value == "" else value
    if not isinstance(value, str) or len(value) > 100 or any(ord(c) < 32 for c in value):
        raise ValueError("Choose a valid history branch")
    return value


def scene_year(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        year = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Historical year must be a whole number") from error
    if isinstance(value, bool) or not np.isfinite(year) or int(year) != year or abs(year) > 1_000_000:
        raise ValueError("Historical year must be a whole number between -1000000 and 1000000")
    return int(year)


def state_changes(value: Any, *, strict: bool = False) -> list[dict]:
    """Bound explicit consequences; never infer a winner from event prose."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 20:
        if strict:
            raise ValueError("An event can hold at most 20 map state changes")
        return []
    rows = []
    for raw in value:
        valid = isinstance(raw, Mapping) and raw.get("action") in STATE_ACTIONS
        if not valid:
            if strict:
                raise ValueError("Choose a supported map state change")
            continue
        action = raw["action"]
        row = {"action": action}
        for key, limit in (("target_id", 160), ("name", 180), ("previous_name", 180), ("realm_id", 100), ("route_kind", 60)):
            text = raw.get(key) or ""
            if not isinstance(text, str) or len(text) > limit or any(ord(c) < 32 for c in text):
                if strict:
                    raise ValueError("Map state changes contain invalid text")
                text = ""
            row[key] = text.strip()
        if raw.get('route') is not None:
            try:
                row['route'] = _saved_route(raw['route'])
            except (ValueError, TypeError, KeyError):
                if strict:
                    raise ValueError('The saved historical route geometry is invalid') from None
        if ((action in ("end", "rename", "close") and not row["target_id"])
                or (action == "rename" and not row["name"])
                or (action == "owner" and not row["realm_id"])):
            if strict:
                raise ValueError("Choose the changed place, route, name or owner")
            continue
        rows.append(row)
    return rows


def _saved_route(raw):
    from .annotations import vertex
    from .line_geometry import split_longitude
    if not isinstance(raw, Mapping):
        raise ValueError('A route must be an object')
    geometry = raw.get('geometry') or {}
    kind = geometry.get('type')
    lines = geometry.get('coordinates')
    if kind == 'LineString':
        lines = [lines]
    if kind not in ('LineString', 'MultiLineString') or not isinstance(lines, list) or len(lines) > 100:
        raise ValueError('A route must contain lines')
    cleaned, total = [], 0
    for line in lines:
        if not isinstance(line, list) or len(line) < 2:
            raise ValueError('A route needs at least two vertices')
        total += len(line)
        if total > 20_000:
            raise ValueError('A route contains too many vertices')
        points = [vertex(point) for point in line]
        if not all(point is not None for point in points):
            raise ValueError('A route vertex is invalid')
        cleaned.extend(split_longitude(points))
    if not cleaned:
        raise ValueError('A route needs a nonzero line')
    properties = raw.get('properties') or {}
    if not isinstance(properties, Mapping):
        raise ValueError('A route must contain properties')
    saved = {key: str(properties.get(key) or '')[:180] for key in
             ('type', 'road_kind', 'route_class', 'name', 'source', 'origin', 'edit_id', 'source_fingerprint', 'direction')
             if key in properties}
    if 'reaches' in properties and isinstance(properties['reaches'], list):
        saved['reaches'] = [int(r) for r in properties['reaches'] if isinstance(r, (int, float)) and not isinstance(r, bool)]
    if 'endpoints' in properties:
        ends = properties['endpoints']
        if (not isinstance(ends, list) or len(ends) > 2
                or any(not isinstance(value, str) or len(value) > 160 for value in ends)):
            raise ValueError('Route endpoint identities are invalid')
        saved['endpoints'] = ends.copy()
    if 'length_km' in properties:
        length = properties['length_km']
        if type(length) not in (float, int) or not np.isfinite(length) or length < 0:
            raise ValueError('Route length is invalid')
        saved['length_km'] = length
    return {'id': str(raw.get('id') or properties.get('id') or '')[:160],
            'geometry': {'type': 'LineString' if len(cleaned) == 1 else 'MultiLineString',
                         'coordinates': cleaned[0] if len(cleaned) == 1 else cleaned},
            'properties': saved}


def _dated_route(target, name, kind, coordinates):
    from .line_geometry import line_geometry
    from .route_kinds import RAIL_KINDS, RIVER_SERVICE_KINDS
    railway = kind in (*RAIL_KINDS, 'railway', 'steam', 'electric', 'maglev')
    sea = kind == 'sea_lane'
    river_service = kind in (*RIVER_SERVICE_KINDS, 'river_service')
    return {'id': target, 'geometry': line_geometry(coordinates),
            'properties': {'type': 'railway' if railway else 'Sea Lane' if sea else 'River Service' if river_service else 'road',
                           'name': name, 'road_kind': '' if railway or sea or river_service else kind or 'track',
                           'route_class': 'mainline' if kind == 'railway' else 'river_service' if river_service else kind or 'track'}}


def freeze_routes(world_dir, event):
    """An authored opening retains its alignment when the current map is edited."""
    event = copy.deepcopy(event)
    changes = state_changes(event.get('state_changes'), strict=True)
    features = transport_features(world_dir)
    names = {row['id']:row['name'] for row in _base_places(world_dir)} if any(row['action'] == 'rename' for row in changes) else {}
    for change in changes:
        if change['action'] == 'found' and not change.get('target_id'):
            point = event.get('geometry') or {}
            if point.get('type') != 'point' or len(point.get('coordinates') or []) != 2:
                raise ValueError('A new historical settlement needs a drawn point')
        if change['action'] == 'rename' and not change.get('previous_name'):
            change['previous_name'] = names.get(change.get('target_id', '').removeprefix('cities:'), '')
        if change['action'] == 'owner' and (event.get('geometry') or {}).get('type') != 'area':
            raise ValueError('A territory owner change needs a drawn area')
        if change['action'] != 'open' or change.get('route'):
            continue
        target = change.get('target_id') or f"history-{event.get('id')}"
        original = next((row for i,row in enumerate(features) if feature_id(row,i) == target), None)
        geometry = event.get('geometry') or {}
        if original is None and geometry.get('type') == 'line':
            original = _dated_route(target, change.get('name') or event.get('title'),
                                    change.get('route_kind'), geometry.get('coordinates'))
        if original is None:
            raise ValueError('A route opening needs a saved route or a drawn line')
        change['route'] = _saved_route(original)
    event['state_changes'] = changes
    return event


def _json(path: Path, *, optional=False) -> dict:
    try:
        stat = path.stat()
        if stat.st_size > MAX_STATE_BYTES:
            raise ValueError("Historical state is too large to read")
        data = shared_document(path, stat) if path.name == "world_lore.json" else load_json(path)
    except FileNotFoundError:
        if optional:
            return {}
        raise
    if not isinstance(data, dict):
        raise ValueError("Historical state must contain an object")
    return data


def transport_features(world_dir: str) -> list[dict]:
    from .transport_facts import saved_transport_features
    return saved_transport_features(world_dir)


def feature_id(row, index=0):
    props = row.get("properties") or {}
    return str(row.get("id") or props.get("id") or props.get("name") or f"route-{index}")


def _base_places(world_dir):
    from world.travel_inputs import travel_places
    return travel_places(world_dir)["places"]


def _parcel_labels(value):
    from .history_parcels import parcel_labels
    return parcel_labels(value)


def _snapshot_owners(snapshot, year):
    from .history_eras import owners_at
    from .history_parcels import MAX_HISTORY_PARCELS
    labels = _parcel_labels(snapshot['labels'])
    values = owners_at(snapshot['eras']['owners'], year)
    if (values.ndim != 1 or not values.size or values.size > MAX_HISTORY_PARCELS
            or labels.min() < -1 or labels.max() >= len(values)
            or values.min() < -1 or values.max() >= len(snapshot['eras']['realms'])):
        raise ValueError('Historical parcel ownership is invalid')
    return labels, values


def verified_state(world_dir: str, run: Mapping[str, Any] | None = None,
                   eras: Mapping[str, Any] | None = None, labels: Any = None) -> tuple[str, dict, bytes]:
    """The dated state an accepted run files, checked; nothing is written.

    Returns ``(key, data, encoded)``: the SHA-256 of the canonical bytes, the
    snapshot and those bytes. The run, its political timeline and its parcel
    labels default to the world's saved preview (``history_run.json``,
    ``history_eras.json``, ``history_parcels.npz``); a caller that verified a
    run of its own (ES-1's trade run) passes them in. Every check
    :func:`capture_run` made is made here: one key and fingerprint for run and
    timeline, the current engine, the world's current data, owners at both
    ends and the saved-state limit.
    """
    root = Path(world_dir)
    run = _json(root / "history_run.json") if run is None else run
    eras = _json(root / "history_eras.json") if eras is None else eras
    if run.get("key") != eras.get("key") or run.get("fingerprint") != eras.get("fingerprint"):
        raise ValueError("The history run and political timeline disagree; rerun history first")
    from .history_engine import ENGINE_VERSION
    if run.get("engine_version") != ENGINE_VERSION or eras.get("engine_version") != ENGINE_VERSION:
        raise ValueError("The history model changed; rerun history before accepting it")
    from .history_ground import saved_fingerprint
    if saved_fingerprint(world_dir) != eras.get("fingerprint"):
        raise ValueError("The history run uses older world data; rerun history before accepting it")
    if labels is None:
        with np.load(root / "history_parcels.npz", allow_pickle=False) as archive:
            labels = _parcel_labels(archive["labels"])
    else:
        labels = _parcel_labels(labels)
    from .history_parcels import encode_labels
    data = {"schema_version": 2, "run_key": run["key"], "fingerprint": eras["fingerprint"],
            "eras": {key: eras[key] for key in ("start_year", "end_year", "owners", "realms", "towns", "roads")},
            "labels": encode_labels(labels), "places": _base_places(world_dir),
            "routes": transport_features(world_dir)}
    # Accepting a run preserves its assumptions and numerical food proof even
    # when the next preview replaces history_run.json. Author edits are separate.
    if run.get('model'):
        data['model'] = run['model']
    if (run.get('stats') or {}).get('food_budget'):
        proof_keys = ('id', 'kind', 'year', 'end_year', 'food_balance', 'affected_parcels',
                      'deaths', 'deaths_share', 'deaths_share_basis', 'deaths_by_year', 'moved_people',
                      'source_parcels', 'destination_parcel', 'receiving_surplus_before', 'food_unit')
        data['food_evidence'] = {'units': 'person_year',
            'annual_ledgers': run['stats']['food_budget'],
            'events': [{key: event[key] for key in proof_keys if key in event}
                       for event in run.get('events', []) if event.get('kind') in ('famine', 'lean_year', 'hunger', 'migration')]}
    _snapshot_owners(data, eras['start_year'])
    _snapshot_owners(data, eras['end_year'])
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_STATE_BYTES:
        raise ValueError("The accepted history state exceeds the saved-state limit")
    return hashlib.sha256(encoded).hexdigest(), data, encoded


def store_state(world_dir: str, key: str, data: Mapping[str, Any]) -> str:
    """Save a :func:`verified_state` under its key, once; returns the key."""
    path = Path(world_dir) / STATE_DIR / f"{key}.json"
    if not path.is_file():
        path.parent.mkdir(exist_ok=True)
        atomic_write_json(str(path), data, compact=True)
    return key


def capture_run(world_dir: str) -> str:
    """Capture the explicitly accepted run before changing the Chronicle."""
    key, data, _encoded = verified_state(world_dir)
    return store_state(world_dir, key, data)


def choices(world_dir: str) -> list[dict]:
    from .historical_maps import _lines
    try:
        raw = _json(Path(world_dir) / "historical_map.json", optional=True)
    except (OSError, ValueError, UnicodeError):
        return [{'id':'canon', 'title':'Canon (Chronicle unavailable)', 'basis':'unavailable'}]
    lines, _ = _lines(raw)
    rows = [{"id": line["id"], "title": line["title"], "basis": "canon" if line["id"] == "canon" else "alternate"}
            for line in lines]
    if (Path(world_dir) / "history_run.json").is_file():
        rows.append({"id": PREVIEW, "title": "Generated history preview", "basis": "generated_preview"})
    return rows


def map_targets(world_dir: str, *, saved_line=None) -> dict:
    """Friendly stable targets for the Chronicle's explicit consequences."""
    from .travel_inputs import place_names
    lore = _json(Path(world_dir) / "world_lore.json", optional=True)
    catalog = {"settlements": place_names(world_dir),
               "routes": {feature_id(row,i):(row.get("properties") or {}).get("name") or feature_id(row,i)
                          for i,row in enumerate(transport_features(world_dir))},
               "realms": {row["id"]:row.get("name") or row["id"]
                          for row in lore.get("realms") or [] if row.get("id")}}
    path = Path(world_dir) / 'historical_map.json'
    if saved_line is None:
        from .historical_maps import _lines
        raw = _json(path, optional=True)
        lines, _ = _lines(raw)
        line = next((row for row in lines if row['id'] == raw.get('active_branch_id')), lines[0])
    else:
        # Keep the picker's size limit when the panel already read the saved line.
        if path.stat().st_size > MAX_STATE_BYTES:
            raise ValueError("Historical state is too large to read")
        line = saved_line
    key = line.get('state_key')
    if key and re.fullmatch(r'[a-f0-9]{64}', key):
        try:
            eras = _json(Path(world_dir) / STATE_DIR / f'{key}.json')['eras']
            for family, category in (('towns','settlements'), ('realms','realms')):
                catalog[category].update({row['id']:row['name'] for row in eras[family]})
            catalog['routes'].update({f'history-road-{i}':row['name'] for i,row in enumerate(eras['roads'])})
        except (OSError, ValueError, KeyError, TypeError):
            pass  # The dated-state reader reports a damaged accepted snapshot.
    for era in line['eras']:
        for event in era['events']:
            if not _accepted(event):
                continue
            for change in state_changes(event.get('state_changes')):
                if change['action'] not in ('found','rename','open'):
                    continue
                category = 'routes' if change['action'] == 'open' else 'settlements'
                target = change.get('target_id') or f"history-{event['id']}"
                catalog[category][target.removeprefix('cities:')] = change.get('name') or event['title']
    return {category:[{'id':pid,'title':title} for pid,title in values.items()]
            for category,values in catalog.items()}


def _accepted(event):
    return event.get("canon_status") not in ("generated_proposal", "generated_suggestion")



#: The run's town ranks as the rest of the application names them.
_TIER_LABELS = {0: "Capital", 1: "Regional centre", 2: "Town"}


def _tier_in(town, label, year):
    """A town's rank in ``year``: a town the run grew is a regional centre
    only from the year it grew, and a rank number is given its name."""
    grew = [when for when, kind, _text in town.get("history") or []
            if kind == "grown" and when is not None]
    if grew:
        return "Regional centre" if min(grew) <= year else "Town"
    if isinstance(label, str) and label:
        return label
    return _TIER_LABELS.get(town.get("tier"), "Town") if isinstance(town.get("tier"), int) else "Town"

class HistoricalState:
    def __init__(self, world_dir: str, year=None, branch="canon", *, places=None):
        self.world_dir = world_dir
        invalid = None
        try:
            self.year, self.branch = scene_year(year), branch_id(branch)
        except ValueError as error:
            self.year, self.branch, invalid = year, str(branch), error
        self.places = {}
        self.routes, self.realm_names = [], {}
        self._realm_lore = {}
        self.snapshot, self.effects = None, []
        self._grids = {}
        self.metadata = {"year": self.year, "branch_id": self.branch, "branch_title": self.branch,
                         "status": "unknown", "basis": "canon", "politics": "unknown",
                         "settlements": "unknown", "transport": "unknown", "ignored_proposals": 0,
                         "note": "No dated state has been established for this year.",
                         "physical_basis": "Terrain, climate, weather, resources and supply estimates use the saved physical world; they are not a reconstruction of past conditions."}
        try:
            if invalid:
                raise invalid
            self.places = {row['id']:{**copy.deepcopy(row),'presence':'unknown','name_basis':'unknown'}
                           for row in (places if places is not None else _base_places(world_dir))}
            if self.year is None:
                self.metadata.update(status="current", basis="current_world", branch_title="Current world",
                                     politics="current", settlements="current", transport="current",
                                     note="No year selected; using the current saved world.")
                return
            self._load()
        except (OSError, ValueError, KeyError, TypeError, IndexError, UnicodeError) as error:
            self.metadata.update(status="unavailable", note=str(error) or "Historical state is unavailable.")
            self.snapshot, self.effects, self.routes = None, [], []

    def _load(self):
        from .historical_maps import _lines
        root = Path(self.world_dir)
        raw = _json(root / "historical_map.json", optional=True)
        # Validate the ownership catalog before declaring dated evidence
        # readable. A late failure in realm_grid must not escape as a broken
        # scene or travel response after reporting partial/known coverage.
        self._realm_lore = _json(root / "world_lore.json", optional=True)
        lines, skipped = _lines(raw)
        if skipped:
            raise ValueError("Some Chronicle records are damaged; repair them before checking historical state")
        if self.branch == PREVIEW:
            run, eras = _json(root / "history_run.json"), _json(root / "history_eras.json")
            if run.get("key") != eras.get("key") or run.get('fingerprint') != eras.get('fingerprint'):
                raise ValueError("The generated run and timeline disagree")
            from .history_engine import ENGINE_VERSION
            if run.get("engine_version") != ENGINE_VERSION or eras.get("engine_version") != ENGINE_VERSION:
                raise ValueError("The history model changed; rerun history to update this preview")
            with np.load(root / "history_parcels.npz", allow_pickle=False) as data:
                from .history_parcels import encode_labels
                labels = encode_labels(data["labels"])
            self.snapshot = {"fingerprint": eras["fingerprint"], "eras": eras, "labels": labels,
                             "places": list(self.places.values()), "routes": transport_features(self.world_dir)}
            self.metadata.update(basis="generated_preview", branch_title="Generated history preview", state_source='generated_living_history')
            line = {"eras": []}
        else:
            line = next((row for row in lines if row["id"] == self.branch), None)
            if line is None:
                raise ValueError("This scene's history branch no longer exists; choose a branch")
            self.metadata.update(branch_title=line["title"], basis="canon" if self.branch == "canon" else "alternate")
            key = line.get("state_key")
            if key:
                if not re.fullmatch(r"[a-f0-9]{64}", key):
                    raise ValueError("The accepted history snapshot reference is invalid")
                from .historical_cache import accepted_snapshot
                self.snapshot = accepted_snapshot(root / STATE_DIR / f"{key}.json", key)
                self.metadata["state_key"] = key
                self.metadata['state_source'] = 'accepted_living_history'
        if self.snapshot:
            from .history_ground import saved_fingerprint
            if saved_fingerprint(self.world_dir) != self.snapshot.get("fingerprint"):
                raise ValueError("The historical state belongs to older world data; review and accept a fresh run")
            eras = self.snapshot["eras"]
            if not eras["start_year"] <= self.year <= eras["end_year"]:
                self.snapshot = None
                self.metadata["note"] = "This year lies outside the saved history run; only explicit Chronicle changes are known."
            else:
                _snapshot_owners(self.snapshot, self.year)
                self._snapshot_places(eras)
                self.routes = copy.deepcopy(self.snapshot["routes"])
                self.realm_names = {index: row["name"] for index, row in enumerate(eras["realms"])}
                for index, road in enumerate(eras["roads"]):
                    if road.get("year") is not None and road["year"] <= self.year:
                        self.routes.append(_dated_route(f"history-road-{index}", road["name"],
                                                        road.get("kind"), road["line"]))
                self.metadata.update(status="known", politics="known", settlements="known", transport="known",
                    note="Accepted history state at the end of the selected year; initial world settlements and routes are the run's starting state." if self.branch != PREVIEW else
                    "Generated scenario at the end of the selected year; this preview is not author canon.")
        events = []
        for era in line["eras"]:
            for order, event in enumerate(era["events"]):
                if not _accepted(event):
                    self.metadata["ignored_proposals"] += 1
                    continue
                start = event.get("year") if event.get("year") is not None else era.get("start_year")
                if start is not None:
                    events.append((start, len(events), event))
        # Unwind future name changes before replaying the established past.
        for start, _order, event in sorted(events, reverse=True, key=lambda item: (item[0], item[1])):
            if self.year >= start:
                continue
            for rename in event.get('renames') or []:
                for row in self.places.values():
                    if row['name'].casefold() == rename['to'].casefold():
                        row.update(name=rename['from'], name_basis='known')
            for change in state_changes(event.get('state_changes')):
                if change['action'] == 'rename' and change.get('previous_name'):
                    row = self.place(change.get('target_id', ''))
                    if row:
                        row.update(name=change['previous_name'], name_basis='known')
        for start, _order, event in sorted(events, key=lambda item: (item[0], item[1])):
            self._event(start, event)
        if self.effects and self.metadata["status"] == "unknown":
            self.metadata.update(status="partial", note="Only explicit Chronicle changes are known; unrecorded past borders, settlements and routes remain unknown.")

    def _snapshot_places(self, eras):
        self.places = {row["id"]: {**copy.deepcopy(row), "presence": "present", "name_basis": "known"}
                       for row in self.snapshot["places"]}
        for town in eras["towns"]:
            pid = str(town["id"])
            previous = self.places.get(pid, {})
            name = town["name"]
            for when, renamed in town.get("names") or []:
                if when is None or when <= self.year:
                    name = renamed
            present = not ((town.get("founded") is not None and town["founded"] > self.year)
                           or (town.get("ended") is not None and town["ended"] <= self.year))
            self.places[pid] = {**previous, "id": pid, "name": name, "lat": town["lat"], "lon": town["lon"],
                                "tier": _tier_in(town, previous.get("tier"), self.year), "kind": "settlement",
                                "presence": "present" if present else "absent", "name_basis": "known",
                                "modes": previous.get("modes", ["foot", "horse", "caravan", "wagon", "courier", "march"])}

    def _event(self, start, event):
        changes = state_changes(event.get("state_changes"))
        # Existing Chronicle endings and names are explicit authored facts too.
        for name in event.get("ends") or []:
            changes.extend({"action": "end", "target_id": pid} for pid, row in self.places.items()
                           if row["name"].casefold() == name.casefold())
        for rename in event.get("renames") or []:
            for pid, row in self.places.items():
                if row["name"].casefold() in (rename["from"].casefold(), rename["to"].casefold()):
                    if self.year >= start:
                        changes.append({"action": "rename", "target_id": pid, "name": rename["to"]})
        until = event.get("end_year")
        for change in changes:
            action = change["action"]
            target = change.get("target_id") or f"history-{event['id']}"
            if target.startswith("cities:"):
                target = target.split(":", 1)[1]
            if action == 'found' and target not in self.places:
                point = event['geometry']
                if point['type'] == 'point' and len(point['coordinates']) == 2:
                    lon, lat = point['coordinates']
                    self.places[target] = {'id':target,'name':change.get('name') or event['title'],
                        'lat':lat,'lon':lon,'kind':'settlement','tier':'Town','name_basis':'known','presence':'absent',
                        'modes':['foot','horse','caravan','wagon','courier','march']}
            if action == "found" and self.year < start and target in self.places:
                self.places[target]["presence"] = "absent"
                self.effects.append((event, change))
                continue
            if self.year < start or (until is not None and self.year >= until):
                continue
            self.effects.append((event, change))
            if action in ("found", "end", "rename"):
                row = self.places.get(target)
                point = event["geometry"]
                if row is None and action == "found" and point["type"] == "point" and len(point["coordinates"]) == 2:
                    lon, lat = point["coordinates"]
                    row = self.places[target] = {"id": target, "name": change.get("name") or event["title"],
                        "lat": lat, "lon": lon, "kind": "settlement", "tier": "Town", "name_basis": "known",
                        "modes": ["foot", "horse", "caravan", "wagon", "courier", "march"]}
                if row is not None:
                    if action == "rename":
                        row.update(name=change["name"], name_basis="known")
                    else:
                        row["presence"] = "present" if action == "found" else "absent"
                self.metadata["settlements"] = "partial" if not self.snapshot else "known"
            elif action in ("open", "close"):
                self.routes = [row for i, row in enumerate(self.routes) if feature_id(row, i) != target]
                if action == "open":
                    original = change.get('route') or next((row for i, row in enumerate(transport_features(self.world_dir)) if feature_id(row, i) == target), None)
                    if original is None and event["geometry"]["type"] == "line" and len(event["geometry"]["coordinates"]) >= 2:
                        original = _dated_route(target, change.get("name") or event["title"],
                                                change.get("route_kind"), event["geometry"]["coordinates"])
                    if original:
                        self.routes.append(copy.deepcopy(original))
                self.metadata["transport"] = "partial" if not self.snapshot else "known"
            elif action == "owner":
                self.metadata["politics"] = "partial" if not self.snapshot else "known"

    def realm_grid(self, height: int, width: int) -> tuple[np.ndarray, np.ndarray]:
        if (height, width) in self._grids:
            return self._grids[height, width]
        owners = np.full((height, width), -1, np.int32)
        known = np.zeros((height, width), bool)
        if self.snapshot:
            labels, values = _snapshot_owners(self.snapshot, self.year)
            sampled = labels[np.minimum(((np.arange(height) + .5) * labels.shape[0] / height).astype(int), labels.shape[0] - 1)[:, None],
                             np.minimum(((np.arange(width) + .5) * labels.shape[1] / width).astype(int), labels.shape[1] - 1)[None, :]]
            if sampled.min() < -1 or sampled.max() >= len(values):
                raise ValueError("Historical parcel ownership is invalid")
            valid = sampled >= 0
            owners[valid], known[valid] = values[sampled[valid]], True
        realm_ids = {row.get("id"): index for index, row in enumerate((self.snapshot or {}).get("eras", {}).get("realms", []))}
        for realm in self._realm_lore.get("realms") or []:
            if realm.get('id'):
                owner = (realm.get('provenance') or {}).get('realm_owner_id')
                numeric_id = f'C{int(owner)+1}' if isinstance(owner,(int,float)) and owner >= 0 else None
                index = realm_ids.get(realm['id'], realm_ids.get(numeric_id))
                if index is None:
                    index = len(self.realm_names)
                    self.realm_names[index] = realm.get('name') or realm['id']
                realm_ids[realm['id']] = index
                if numeric_id:
                    realm_ids[numeric_id] = index
        for event, change in self.effects:
            if change["action"] != "owner":
                continue
            geometry = event["geometry"]
            if geometry["type"] != "area" or len(geometry["coordinates"]) < 3:
                continue
            rid = change.get("realm_id", "").removeprefix("realms:")
            if rid not in realm_ids and rid != "unclaimed":
                continue
            mask = _polygon(geometry["coordinates"], height, width)
            owners[mask], known[mask] = realm_ids.get(rid, -1), True
        self._grids[height, width] = owners, known
        return owners, known

    def place(self, place_id: str):
        return self.places.get(str(place_id).removeprefix("cities:"))

    def kept(self, key, make):
        """What a reader makes of this state, made once for as long as the
        state is kept: a book's Checks keep one state a year for the report
        (world/travel.py RoutingContext), and each of its journeys listed
        the year's towns again. Readers only read it."""
        held = self.__dict__.setdefault("_kept", {})
        if key not in held:
            held[key] = make()
        return held[key]

    def entries(self) -> list[dict]:
        return [{"id": f"cities:{row['id']}", "kind": "cities", "kind_label": "Historical settlement",
                 "name": row["name"], "lat": row["lat"], "lon": row["lon"], "aliases": []}
                for row in self.places.values()]

    def place_facts(self, place_id: str) -> dict:
        row = self.place(place_id)
        if row is None:
            return {"presence": "unknown", "realm": None, "realm_known": False}
        result = {key: row.get(key) for key in ("id", "name", "presence", "name_basis")}
        if not hasattr(self, "_routing_shape"):
            with np.load(Path(self.world_dir) / "world_data.npz", allow_pickle=False) as data:
                h, w = data["land"].shape
            self._routing_shape = h, w
        h, w = self._routing_shape
        owners, known = self.realm_grid(h, w)
        r = int(np.clip((90 - row["lat"]) / 180 * h, 0, h - 1))
        c = int((row["lon"] + 180) / 360 * w) % w
        result.update(realm=self.realm_names.get(int(owners[r, c])), realm_known=bool(known[r, c]))
        return result


def _polygon(points, height, width):
    """Ray crossing with progressive longitude unwrapping and polar closure.

    Ordinary edges follow the shorter seam crossing. Explicit full-turn edges
    and rectangles reaching a pole retain their stated longitude width. A ring
    with a net turn closes through the pole in its hemisphere rather than
    folding its last edge back across the entire map.
    """
    points = [(float(x), float(y)) for x, y in points]
    if len(points) > 1 and points[-1] == points[0]:
        points = points[:-1]
    if len(points) < 3:
        return np.zeros((height, width), bool)
    polar_rectangle = (len(points) == 4 and len({x for x, _ in points}) == 2
                       and len({y for _, y in points}) == 2
                       and any(abs(y) == 90 for _, y in points))
    poly = [points[0]]
    for previous, point in zip(points, points[1:] + points[:1]):
        delta = point[0] - previous[0]
        if not polar_rectangle and not np.isclose(abs(delta), 360):
            delta = (delta + 180) % 360 - 180
        poly.append((poly[-1][0] + delta, point[1]))
    winding = poly[-1][0] - poly[0][0]
    if abs(winding) >= 359.999:
        pole = 90.0 if np.mean([y for _, y in points]) >= 0 else -90.0
        poly.extend([(poly[-1][0], pole), (poly[0][0], pole), poly[0]])
    x = (np.arange(width) + .5) / width * 360 - 180
    y = 90 - (np.arange(height) + .5) / height * 180
    xx, yy = np.meshgrid(x, y)
    mask = np.zeros((height, width), bool)
    lo, hi = min(x for x, _ in poly), max(x for x, _ in poly)
    for shift in range(int(np.floor((lo - 180) / 360)), int(np.ceil((hi + 180) / 360)) + 1):
        inside = np.zeros_like(mask)
        shifted = xx + 360 * shift
        for (x0, y0), (x1, y1) in zip(poly, poly[1:]):
            if y0 == y1:
                continue
            inside ^= ((y0 > yy) != (y1 > yy)) & (shifted < (x1 - x0) * (yy - y0) / (y1 - y0) + x0)
        mask |= inside
    return mask
