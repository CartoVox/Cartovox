"""A world's cities, seen from the world (Delta V15, Workstream E).

A city document lives with its world at ``<world>/cities/<place_id>/``
(world/city_document.py). This module is the world's side of it:

- what the gazetteer, the maps and Scenes say about a place's city: its
  districts, their people and area, its walls, gates and bridges, and the
  named things in it (:func:`place_city`);
- whether the map was rebuilt or the place moved since the city read its
  ground, and reading the ground again when the author asks
  (:func:`ground_state`, :func:`refresh_ground`). Never silently: a rebuild
  only marks a city's ground as older than the map;
- following a rebuild that gives a town a new number: its city moves to the
  folder of the number the town has now (:func:`plan_moves`,
  :func:`apply_moves`, called by world/name_continuity.py).

Every count here is read from the document itself, so the dossier and the
city builder never disagree.
"""
from __future__ import annotations

import math
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional
from uuid import uuid4

from . import city_document as documents
from .manifest import load_manifest, read_json

#: How far the place may stand from where its city was sited and still be on its ground.
MOVED_M = 25.0


def _area_m2(ring: Any) -> float:
    if not isinstance(ring, list) or len(ring) < 3:
        return 0.0
    total = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        total += x0 * y1 - x1 * y0
    return abs(total) / 2


def _length_m(line: Any, closed: bool = True) -> float:
    if not isinstance(line, list) or len(line) < 2:
        return 0.0
    points = line + line[:1] if closed else line
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))


#: The ids the city site gives its water (world/city_site.py): ``sea-1``, ``river-2``.
SITE_WATER_ID = re.compile(r'(sea|lake|pond|river|canal)-\d+(\.\d+)?')
#: The ids the plan and the author's commands give squares and harbours
#: (web/cartovox-city-commands.js freshId, cartovox-city-plan.js harbours).
SQUARE_ID = re.compile(r'square-\d+')
HARBOUR_ID = re.compile(r'harbour-\d+')


def _feature_kind(feature_id: str, districts: Iterable[str], bridges: Iterable[str],
                  water: Iterable[str] = ()) -> str:
    """What a named feature is, from its id (web/cartovox-city-doc.js featureId)."""
    if feature_id in districts:
        return 'district'
    if feature_id in bridges:
        return 'bridge'
    # Water the world left unnamed, or the author drew, named by the city's tongue.
    if feature_id in water or SITE_WATER_ID.fullmatch(feature_id):
        return 'water'
    if SQUARE_ID.fullmatch(feature_id):
        return 'square'
    if HARBOUR_ID.fullmatch(feature_id):
        return 'quay'
    parts = feature_id.split(':')
    if len(parts) == 3:
        # A named block is a quarter: the blocks of one ward a whole town is
        # labelled by (web/cartovox-city-labels.js quarters).
        return {'street': 'street', 'building': 'landmark', 'prop': 'landmark', 'block': 'district',
                'lot': 'landmark', 'gate': 'gate', 'bridge': 'bridge', 'wall': 'wall'}.get(parts[1], parts[1])
    return 'landmark'


def city_folder(world_dir: str, place_id: str) -> Optional[Path]:
    try:
        return documents.folder_for(place_id, world_dir)
    except (FileNotFoundError, ValueError):
        return None


def _names(folder: Path) -> Dict[str, str]:
    path = folder / 'names.json'
    if not path.is_file():
        return {}
    data = read_json(str(path), {}) or {}
    names = data.get('names') if isinstance(data, Mapping) else None
    return {str(k): str(v) for k, v in (names or {}).items() if isinstance(v, str) and v.strip()}


def stats(header: Mapping[str, Any], names: Mapping[str, str]) -> Dict[str, Any]:
    """The city's figures as its document holds them."""
    plan = header.get('plan') or {}
    districts = plan.get('districts') or []
    painted = {str(d.get('id')): d for d in ((header.get('intent') or {}).get('districts') or [])
               if isinstance(d, Mapping)}
    placed = int((header.get('population') or {}).get('placed') or 0)
    buildings = sum(int((d.get('counts') or {}).get('buildings') or 0) for d in districts)
    rows = []
    for district in districts:
        did = str(district['id'])
        counts = district.get('counts') or {}
        people = district.get('people')
        estimated = not isinstance(people, (int, float))
        if estimated:
            # A district that does not count its own people holds the city's
            # in proportion to its houses.
            share = (int(counts.get('buildings') or 0) / buildings) if buildings else 1 / max(1, len(districts))
            people = round(placed * share)
        polygon = (painted.get(did) or {}).get('polygon')
        area = _area_m2(polygon) if polygon else None
        if area is None:
            box = district.get('bbox') or [0, 0, 0, 0]
            area = max(0.0, (box[2] - box[0]) * (box[3] - box[1])) if len(districts) > 1 else None
        rows.append({'id': did, 'name': names.get(did), 'type': district.get('type'),
                     'pattern': district.get('pattern'), 'people': int(people), 'people_estimated': estimated,
                     'buildings': int(counts.get('buildings') or 0), 'blocks': int(counts.get('blocks') or 0),
                     'streets': int(counts.get('streets') or 0),
                     'area_km2': None if area is None else round(area / 1e6, 3)})
    footprint = plan.get('footprint') or []
    area_km2 = round(sum(_area_m2(ring) for ring in footprint) / 1e6, 3) if footprint else None
    walls = [w for w in plan.get('walls') or [] if isinstance(w, Mapping)]
    gates = 0
    wall_m = 0.0
    for wall in walls:
        circuit = wall.get('circuit') or wall.get('ring') or wall.get('points')
        if isinstance(circuit, list):
            wall_m += _length_m(circuit)
        if isinstance(wall.get('gates'), list):
            gates += len(wall['gates'])
    gates += len([g for g in plan.get('gates') or [] if isinstance(g, Mapping)])
    bridges = [b for b in plan.get('bridges') or [] if isinstance(b, Mapping)]
    totals = header.get('stats') or {}
    return {
        'population': {'target': int((header.get('population') or {}).get('target') or 0), 'placed': placed},
        'districts': rows, 'area_km2': area_km2,
        'walls': {'circuits': len(walls), 'length_km': round(wall_m / 1000, 2) if walls else 0.0},
        'gates': gates, 'bridges': len(bridges), 'harbours': len(plan.get('harbours') or []),
        'buildings': int(totals.get('buildings') or buildings), 'streets': int(totals.get('streets') or 0),
        'blocks': int(totals.get('blocks') or 0),
    }


def named_features(header: Mapping[str, Any], names: Mapping[str, str]) -> List[Dict[str, str]]:
    """Every feature of the city the author or the names endpoint has named."""
    plan = header.get('plan') or {}
    districts = {str(d.get('id')) for d in plan.get('districts') or []}
    bridges = {str(b.get('id')) for b in plan.get('bridges') or [] if isinstance(b, Mapping)}
    edits = (header.get('intent') or {}).get('terrainEdits') or []
    water = {str(e.get('id')) for e in edits if isinstance(e, Mapping) and e.get('op') in ('water', 'river', 'canal')}
    return [{'id': fid, 'name': name, 'kind': _feature_kind(fid, districts, bridges, water)}
            for fid, name in sorted(names.items())]


def ground_state(world_dir: str, header: Mapping[str, Any], place: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Whether the map changed under the city since it read its ground.

    ``{stale, reasons, read_revision, map_revision}``. Reading it again is
    the author's choice (:func:`refresh_ground`); nothing here changes the city.
    """
    source = ((header.get('recipe') or {}).get('worldContext') or {}).get('source') or {}
    refreshed = (header.get('world_ground') or {}) if isinstance(header.get('world_ground'), Mapping) else {}
    read_revision = refreshed.get('revision') or source.get('revision')
    manifest = load_manifest(world_dir) or {}
    now = manifest.get('active_revision')
    reasons = []
    if read_revision and now and read_revision != now:
        reasons.append('rebuilt')
    site = (header.get('frame') or {}).get('site') or {}
    lonlat = site.get('lonlat') or [None, None]
    if place and all(isinstance(v, (int, float)) for v in (*lonlat, place.get('lat'), place.get('lon'))):
        radius = float((read_json(os.path.join(world_dir, 'world_config.json'), {}) or {}).get('radius_km') or 6371)
        k = math.pi * radius * 1000 / 180
        east = ((float(place['lon']) - lonlat[0] + 180) % 360 - 180) * k * math.cos(math.radians(float(place['lat'])))
        north = (float(place['lat']) - lonlat[1]) * k
        if math.hypot(east, north) > MOVED_M:
            reasons.append('moved')
    return {'stale': bool(reasons), 'reasons': reasons, 'read_revision': read_revision, 'map_revision': now}


def _place_record(world_dir: str, place_id: str) -> Optional[Dict[str, Any]]:
    from .settlement_context import _places
    _summary, rows = _places(world_dir)
    return next((row for row in rows if row.get('id') == place_id), None)


def place_city(world_dir: str, place_id: str) -> Optional[Dict[str, Any]]:
    """The city a world keeps for a place, as the gazetteer and the maps show it; None without one."""
    folder = city_folder(world_dir, place_id)
    if folder is None:
        return None
    header = documents.read_header(folder)
    names = _names(folder)
    site = (header.get('frame') or {}).get('site') or {}
    return {
        'id': header['id'], 'name': header['name'], 'revision': header['revision'],
        'place_id': place_id, 'region_id': site.get('region_id'), 'level': site.get('level'),
        'lonlat': site.get('lonlat'), 'extent': (header.get('frame') or {}).get('extent'),
        'culture': header.get('culture'), 'stats': stats(header, names),
        'named': named_features(header, names), 'ground': ground_state(world_dir, header, _place_record(world_dir, place_id)),
        'updated_at': (folder / 'city.json').stat().st_mtime,
    }


def cities_index(world_dir: str) -> List[Dict[str, Any]]:
    """Every city the world keeps, with what the maps need to place it."""
    out = []
    for row in documents.listing(world_dir):
        place_id = row.get('place_id') or row['id']
        folder = city_folder(world_dir, row['id'])
        if folder is None:
            continue
        try:
            header = documents.read_header(folder)
        except (OSError, ValueError):
            continue
        site = (header.get('frame') or {}).get('site') or {}
        out.append({'id': row['id'], 'place_id': place_id, 'name': header['name'],
                    'revision': header['revision'], 'lonlat': site.get('lonlat'),
                    'region_id': site.get('region_id'), 'extent': header['frame']['extent'],
                    'districts': [{'id': d['id'], 'revision': d['revision']} for d in header['plan']['districts']]})
    return out


def index_stamp(world_dir: str) -> tuple:
    """What changes when a city is saved, renamed or trashed: for caches keyed on the world."""
    root = documents.world_root(world_dir)
    if not root.is_dir():
        return ()
    rows = []
    for folder in sorted(root.iterdir()):
        if folder.name.startswith('.') or not folder.is_dir():
            continue
        for name in ('city.json', 'names.json'):
            try:
                st = (folder / name).stat()
            except OSError:
                continue
            rows.append((folder.name, name, st.st_mtime_ns, st.st_size))
    return tuple(rows)


# ---------------------------------------------------------------------------
# Reading the ground again
# ---------------------------------------------------------------------------

def refresh_ground(world_dir: str, world_id: str, place_id: str, *, region: Optional[str] = None) -> Dict[str, Any]:
    """Read the city's ground from the map as it is now, keeping its grid, districts and names.

    The terrain is read at the city's own cells and extent, so every
    district stays where it is; the author replans a district in the city
    builder to follow the new ground.
    """
    from .city_site import city_site
    folder = city_folder(world_dir, place_id)
    if folder is None:
        raise FileNotFoundError('This place has no city yet')
    header = documents.read_header(folder)
    terrain = header['terrain']
    site_region = region if region is not None else ((header['frame'].get('site') or {}).get('region_id'))
    side = max(terrain['cols'], terrain['rows'])
    answer = city_site(world_dir, world_id, place_id, extent_m=side * terrain['cell_m'],
                       cell_m=terrain['cell_m'], region=site_region or None)
    fresh = answer['terrain']
    updated = dict(header)
    updated['terrain'] = {**terrain, 'cell_m': fresh['cell_m'], 'origin': fresh['origin'],
                          'cols': fresh['cols'], 'rows': fresh['rows'], 'provenance': fresh['provenance']}
    updated['frame'] = {**header['frame'], 'site': {**(header['frame'].get('site') or {}), **answer['site']}}
    manifest = load_manifest(world_dir) or {}
    updated['world_ground'] = {'revision': manifest.get('active_revision'), 'read_at': int(time.time())}
    water = {'format': 'cartovox-city-water', 'version': 1, 'bodies': fresh.get('water') or [],
             'cliffs': fresh.get('cliffs') or []}
    saved = documents.save(place_id, {'document': updated, 'base_revision': header['revision'],
                                      'terrain': {'height': fresh['height']['data'], 'water': water}},
                           world_dir=world_dir)
    return {'document': saved, 'ground': ground_state(world_dir, saved, _place_record(world_dir, place_id))}


# ---------------------------------------------------------------------------
# Following a rebuild
# ---------------------------------------------------------------------------

def plan_moves(world_dir: str, fate: Any, name_of: Any = None) -> List[Dict[str, Any]]:
    """What a rebuild does to each of the world's cities.

    ``fate(place_id)`` answers ``("keep" | "move" | "release", id now)``
    (world/name_continuity.Fates.of for settlements); ``name_of(place_id)``
    the place's name before the rebuild. Only planned here; the folders move
    after the rebuild commits (:func:`apply_moves`).
    """
    root = documents.world_root(world_dir)
    if not root.is_dir():
        return []
    out = []
    for folder in sorted(root.iterdir()):
        if folder.name.startswith('.') or not (folder / 'city.json').is_file():
            continue
        what, now = fate(folder.name)
        was_name = name_of(folder.name) if name_of else None
        if what == 'move' and now and now != folder.name:
            out.append({'was': folder.name, 'now': now, 'fate': 'move', 'name_was': was_name})
        elif what == 'release':
            out.append({'was': folder.name, 'now': None, 'fate': 'release', 'name_was': was_name})
        else:
            out.append({'was': folder.name, 'now': folder.name, 'fate': 'keep', 'name_was': was_name})
    return out


def apply_moves(world_dir: str, moves: Iterable[Mapping[str, Any]],
                names: Optional[Mapping[str, str]] = None) -> Dict[str, List[str]]:
    """Move each city to its place's number now; a city whose place went is kept aside.

    Two steps under the world's document lock, so a pair of towns that
    swapped numbers swap cities. A city of a place the rebuild did not find
    goes to ``cities/.released/``, where it stays for the author, and is
    never written over. ``names`` (id now -> the place's name now) renames a
    city still called by its town's previous name; one the author renamed
    keeps its own.
    """
    from .document_lock import document_lock
    from .windows_safe import rename_path
    moves = [dict(m) for m in moves]
    report: Dict[str, List[str]] = {'moved': [], 'released': [], 'renamed': []}
    if not moves:
        return report
    root = documents.world_root(world_dir)
    landed = []
    with document_lock(Path(world_dir)):
        staged = []
        for move in moves:
            source = root / move['was']
            if move['fate'] == 'keep' or not (source / 'city.json').is_file():
                if move['fate'] == 'keep':
                    landed.append(move)
                continue
            hold = root / f'.moving-{uuid4().hex[:12]}'
            rename_path(source, hold)
            staged.append((move, hold))
        for move, hold in staged:
            if move['fate'] == 'move' and not (root / move['now']).exists():
                rename_path(hold, root / move['now'])
                report['moved'].append(f"{move['was']} → {move['now']}")
                landed.append(move)
            else:
                aside = root / '.released'
                aside.mkdir(exist_ok=True)
                rename_path(hold, aside / f"{move['was']}-{int(time.time())}-{uuid4().hex[:6]}")
                report['released'].append(move['was'])
    for move in landed:
        folder = root / move['now']
        try:
            header = documents.read_header(folder)
        except (OSError, ValueError):
            continue
        updated = dict(header)
        site = dict(header['frame'].get('site') or {})
        changed = site.get('place_id') != move['now']
        site['place_id'] = move['now']
        updated['frame'] = {**header['frame'], 'site': site}
        new_name = (names or {}).get(move['now'])
        if new_name and move.get('name_was') and header['name'] == move['name_was'] and new_name != header['name']:
            updated['name'] = str(new_name)[:80]
            report['renamed'].append(f"{header['name']} → {updated['name']}")
            changed = True
        if changed:
            documents.save(move['now'], {'document': updated, 'base_revision': header['revision']},
                           world_dir=world_dir)
    return report
