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

import base64
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional
from uuid import uuid4

from . import city_document as documents
from .manifest import load_manifest, read_json
from .windows_safe import atomic_write_text

#: How far the place may stand from where its city was sited and still be on its ground.
MOVED_M = 25.0


def settlement_area_targets(world_dir: str) -> dict[str, float]:
    """Optional city footprints kept with the author's settlement edits."""
    edits = read_json(os.path.join(world_dir, 'lore_overrides.json'), {}) or {}
    settlements = edits.get('settlements') if isinstance(edits, dict) else None
    if not isinstance(settlements, dict):
        return {}
    targets = {}
    for key, row in settlements.items():
        value = row.get('target_area_km2') if isinstance(row, dict) else None
        if type(value) in (int, float) and 0 < value <= sys.float_info.max:
            targets[key] = value
    return targets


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
SITE_WATER_ID = re.compile(r'(sea|lake|pond|river|canal|salt)-\d+(\.\d+)?')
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


def is_quarter(district: Mapping[str, Any]) -> bool:
    """Whether a plan's district is one of the city's quarters: the main-road
    network (type ``network``) and a placed square or green (``place``) are not."""
    return isinstance(district, Mapping) and district.get('type') != 'network' and not district.get('place')


def stats(header: Mapping[str, Any], names: Mapping[str, str]) -> Dict[str, Any]:
    """The city's figures as its document holds them."""
    plan = header.get('plan') or {}
    # The city's quarters as the builder counts them (web/cartovox-city.js stats):
    # not the main-road network every plan carries as a district of its own, nor a
    # square or green the author placed as one.
    districts = [d for d in plan.get('districts') or [] if is_quarter(d)]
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
        polygon = (painted.get(did) or {}).get('polygon') or district.get('boundary')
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
    target = ((header.get('recipe') or {}).get('settlement') or {}).get('targetAreaKm2')
    area_facts = {}
    if isinstance(target, (int, float)) and target > 0:
        area_km2 = plan.get('area_km2', area_km2)
        area_facts = {'target_area_km2': target,
                      'density_per_km2': placed / area_km2 if area_km2 else None}
    # A citadel's curtain (web/cartovox-city-citadel.js) is its castle's, not a circuit.
    walls = [w for w in plan.get('walls') or [] if isinstance(w, Mapping) and not w.get('citadel')]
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
        'districts': rows, 'area_km2': area_km2, **area_facts,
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
    # Where the place was recorded when the city was sited: a river town's site
    # stands on its drawn river, off that centre.
    lonlat = site.get('recorded_lonlat') or site.get('lonlat') or [None, None]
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


#: The lore a city's growth writes (web/cartovox-city-growth-view.js growthEntries).
GROWTH_KINDS = ('began', 'stage', 'walls', 'burnt')


def growth_lore(header: Mapping[str, Any], names: Mapping[str, str]) -> List[Dict[str, Any]]:
    """How the city grew, as its plan records it (``plan.growth.entries``), each entry's
    quarter named from the city's own names (in its tongue), earliest first. A quarter is
    named only in a city of several quarters: a town planned whole is one."""
    growth = ((header.get('plan') or {}).get('growth') or {})
    rows = growth.get('entries') if isinstance(growth, Mapping) else None
    quarters = [d for d in (header.get('plan') or {}).get('districts') or [] if is_quarter(d)]
    out = []
    for row in rows or []:
        if not isinstance(row, Mapping) or row.get('kind') not in GROWTH_KINDS:
            continue
        year = row.get('year')
        district = str(row.get('district') or '')
        out.append({'kind': row['kind'], 'stage': int(row.get('stage') or 0),
                    'year': int(year) if isinstance(year, (int, float)) and not isinstance(year, bool) else None,
                    'name': str(row.get('name') or '')[:80], 'nucleus': str(row.get('nucleus') or '')[:20],
                    'planned': bool(row.get('planned')), 'title': str(row.get('title') or '')[:180],
                    'district': district or None,
                    'quarter': names.get(district) if district and len(quarters) > 1 else None})
    return out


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
        'kept_people': [p['name'] for row in header.get('author', {}).get('buildings', {}).values()
                        for p in row.get('occupants', {}).values() if p['keep'] and p.get('name')],
        'named': named_features(header, names), 'ground': {**ground_state(world_dir, header, _place_record(world_dir, place_id)),
                                                           'previous': _ground_kept(folder, header) is not None},
        'growth': growth_lore(header, names),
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


#: The size a city reads as on the maps, by the people it holds: the city builder's
#: presets (web/city-editor.js: village 800, town 8,000, city 60,000, great city
#: 250,000, metropolis 1,000,000), divided between them.
SIZE_CLASSES = ((200_000, 'metropolis'), (20_000, 'city'), (2_000, 'town'), (0, 'village'))
#: The most points a footprint or wall line keeps for the maps.
MAP_POINTS = 240
#: A quarter's outline keeps fewer: a metropolis has hundreds of them.
QUARTER_POINTS = 40
#: Past this many quarters the maps draw the built area and its streets, not each quarter.
MAP_QUARTERS = 600
#: The plan's main roads (web/cartovox-city-arterials.js) as the maps rank them; the
#: country roads past the gates (``trail``) are the world's own roads there.
STREET_RANKS = {'royal': 'high', 'high': 'high', 'main': 'main', 'avenue': 'main'}
_MARKS: Dict[tuple, Dict[str, Dict[str, Any]]] = {}


def size_class(people: int) -> str:
    """'metropolis', 'city', 'town' or 'village', by the people a city holds."""
    return next(name for floor, name in SIZE_CLASSES if int(people or 0) >= floor)


def _thinned(line: List[Any], most: int = MAP_POINTS) -> List[List[float]]:
    points = [p for p in line if isinstance(p, (list, tuple)) and len(p) >= 2]
    step = max(1, math.ceil(len(points) / most))
    kept = points[::step]
    # An open line keeps its end, so a street still reaches its gate.
    if points and kept[-1] is not points[-1]:
        kept.append(points[-1])
    return [[float(p[0]), float(p[1])] for p in kept]


def frame_lonlat(points: Iterable, lonlat: Iterable, north_rad: float, radius_km: float) -> List[List[float]]:
    """City frame metres (x east, y south of the town, turned ``north_rad`` from true
    north, world/city_site.py) as [lon, lat] on the world's sphere, on the tangent
    plane at the town: what the maps draw a city's outline and walls with."""
    lon0, lat0 = (float(v) for v in lonlat)
    k = math.pi * float(radius_km) * 1000 / 180
    coslat = max(.05, math.cos(math.radians(lat0)))
    s, c = math.sin(north_rad), math.cos(north_rad)
    out = []
    for x, y in points:
        up = -y
        north, east = x * s + up * c, x * c - up * s
        out.append([round(lon0 + east / (k * coslat), 6), round(lat0 + north / k, 6)])
    return out


def _wall_lines(plan: Mapping[str, Any]) -> List[List[Any]]:
    """The standing walls of a plan as lines (a circuit closed on itself)."""
    lines = []
    for wall in plan.get('walls') or []:
        if not isinstance(wall, Mapping) or wall.get('demolished'):
            continue
        if isinstance(wall.get('runs'), list):
            lines += [run for run in wall['runs'] if isinstance(run, list) and len(run) >= 2]
            continue
        circuit = wall.get('ring') or wall.get('circuit') or wall.get('points') or wall.get('polygon')
        if isinstance(circuit, list) and len(circuit) >= 2:
            lines.append(circuit + circuit[:1] if wall.get('closed', True) else circuit)
    return lines


def _main_streets(plan: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The plan's main streets as ``{rank, line}``: its high roads and the ring roads
    inside its walls, in frame metres."""
    out = []
    for edge in (plan.get('arterials') or {}).get('edges') or []:
        rank = STREET_RANKS.get(str(edge.get('class') or '')) if isinstance(edge, Mapping) else None
        line = edge.get('points') if rank else None
        if isinstance(line, list) and len(line) >= 2:
            out.append({'rank': rank, 'line': line})
    return out


def _dock_lines(plan: Mapping[str, Any]) -> List[List[Any]]:
    """The harbours' moles, quays and piers as lines (cartovox-city-plan.js harbours)."""
    lines = []
    for harbour in plan.get('harbours') or []:
        if not isinstance(harbour, Mapping):
            continue
        for key in ('moles', 'quays', 'piers'):
            lines += [line for line in harbour.get(key) or [] if isinstance(line, list) and len(line) >= 2]
    return lines


def _bridge_lines(plan: Mapping[str, Any]) -> List[List[Any]]:
    """Each bridge from bank to bank."""
    return [[b['a'], b['b']] for b in plan.get('bridges') or []
            if isinstance(b, Mapping) and isinstance(b.get('a'), list) and isinstance(b.get('b'), list)]


def map_drawing(header: Mapping[str, Any], names: Mapping[str, str], radius_km: float) -> Dict[str, Any]:
    """What the maps draw of one city at fine zoom, in [lon, lat] on the world's
    sphere: its built ``footprint``, standing ``walls``, ``streets`` (``{rank, line}``),
    ``quarters`` (``{id, type, name, ring}``; left out past :data:`MAP_QUARTERS`),
    ``docks`` and ``bridges``, with the ``figures`` the dossier gives (:func:`stats`),
    so the map and the dossier say one thing. Empty without a site on the world."""
    plan = header.get('plan') or {}
    site = (header.get('frame') or {}).get('site') or {}
    lonlat = site.get('lonlat')
    if not (isinstance(lonlat, list) and len(lonlat) == 2 and all(isinstance(v, (int, float)) for v in lonlat)):
        return {}
    turn = float(site.get('north_rad') or 0.0)

    def placed(line, most=MAP_POINTS):
        return frame_lonlat(_thinned(line, most), lonlat, turn, radius_km)

    figures = stats(header, names)
    quarters = [d for d in plan.get('districts') or [] if is_quarter(d)]
    drawn = []
    if len(quarters) <= MAP_QUARTERS:
        painted = {str(d.get('id')): d.get('polygon') for d in ((header.get('intent') or {}).get('districts') or [])
                   if isinstance(d, Mapping)}
        for district in quarters:
            ring = painted.get(str(district['id'])) or district.get('boundary')
            if isinstance(ring, list) and len(ring) >= 3:
                drawn.append({'id': str(district['id']), 'type': str(district.get('type') or 'town'),
                              'name': names.get(str(district['id'])), 'ring': placed(ring, QUARTER_POINTS)})
    walls = figures['walls']
    return {
        'footprint': [placed(ring) for ring in plan.get('footprint') or [] if isinstance(ring, list) and len(ring) >= 3],
        'walls': [placed(line) for line in _wall_lines(plan)],
        'streets': [{'rank': row['rank'], 'line': placed(row['line'])} for row in _main_streets(plan)],
        'quarters': drawn,
        'docks': [placed(line) for line in _dock_lines(plan)],
        'bridges': [placed(line) for line in _bridge_lines(plan)],
        'figures': {'people': figures['population']['placed'], 'quarters': len(figures['districts']),
                    'area_km2': figures['area_km2'], 'wall_circuits': walls['circuits'],
                    'wall_km': walls['length_km'], 'gates': figures['gates'], 'bridges': figures['bridges'],
                    'harbours': figures['harbours']},
    }


def map_marks(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """What the maps draw of each city the author built, by place id: its ``name``,
    the ``people`` it holds and the ``size`` they make it (:func:`size_class`), and,
    where its site is known, what :func:`map_drawing` gives (its built footprint,
    walls, main streets, quarters, docks and bridges as [lon, lat] lines, and its
    figures) and, for a city sited off the place's recorded centre (a river
    town on its drawn river), the ``centre`` [lon, lat] its dot is drawn at. A sketch (ground drawn, nothing planned) is not on the maps yet.
    Read once for each state of the world's cities (:func:`index_stamp`)."""
    key = (os.path.realpath(world_dir), index_stamp(world_dir))
    if key in _MARKS:
        return _MARKS[key]
    radius = float((read_json(os.path.join(world_dir, 'world_config.json'), {}) or {}).get('radius_km') or 6371)
    marks: Dict[str, Dict[str, Any]] = {}
    for row in documents.listing(world_dir):
        place_id = row.get('place_id') or row['id']
        folder = city_folder(world_dir, row['id'])
        if folder is None:
            continue
        try:
            header = documents.read_header(folder)
        except (OSError, ValueError):
            continue
        plan = header.get('plan') or {}
        if not plan.get('districts'):
            continue
        people = int((header.get('population') or {}).get('placed') or 0)
        mark: Dict[str, Any] = {'name': header['name'], 'people': people, 'size': size_class(people)}
        site = (header.get('frame') or {}).get('site') or {}
        drawing = map_drawing(header, _names(folder), radius)
        if drawing:
            mark.update(drawing)
            # A river town's city stands on its drawn river, off the place's recorded
            # centre (world/settlement_context.py): its dot is drawn at the plan's
            # centre, its market, where the city is. The place itself does not move.
            if site.get('recorded_lonlat'):
                lonlat = site['lonlat']
                mark['centre'] = [round(float(lonlat[0]), 6), round(float(lonlat[1]), 6)]
        marks[str(place_id)] = mark
    _MARKS.clear()
    _MARKS[key] = marks
    return marks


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

#: The ground a city stood on before it was read again, for :func:`restore_ground`.
PREVIOUS_GROUND = 'previous-ground.json'


def _ground_kept(folder: Path, header: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The ground before the last reading, while the city has not been saved since."""
    kept = read_json(str(folder / PREVIOUS_GROUND), None)
    return kept if isinstance(kept, dict) and kept.get('revision') == header['revision'] else None


def restore_ground(world_dir: str, place_id: str) -> Dict[str, Any]:
    """Put back the ground the city stood on before :func:`refresh_ground`."""
    folder = city_folder(world_dir, place_id)
    if folder is None:
        raise FileNotFoundError('This place has no city yet')
    header = documents.read_header(folder)
    kept = _ground_kept(folder, header)
    if kept is None:
        raise ValueError('The city was changed after its ground was read again')
    updated = {**header, 'terrain': kept['terrain'], 'frame': kept['frame']}
    updated.pop('world_ground', None)
    if kept.get('world_ground'):
        updated['world_ground'] = kept['world_ground']
    saved = documents.save(place_id, {'document': updated, 'base_revision': header['revision'],
                                      'terrain': {'height': kept['height'], 'water': kept['water']}},
                           world_dir=world_dir)
    (folder / PREVIOUS_GROUND).unlink(missing_ok=True)
    return {'document': saved, 'ground': ground_state(world_dir, saved, _place_record(world_dir, place_id))}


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
    # Where the place was recorded comes with the new site or not at all: kept from
    # the old one, the city read as moved for ever after.
    site = {k: v for k, v in (header['frame'].get('site') or {}).items() if k != 'recorded_lonlat'}
    updated['frame'] = {**header['frame'], 'site': {**site, **answer['site']}}
    manifest = load_manifest(world_dir) or {}
    updated['world_ground'] = {'revision': manifest.get('active_revision'), 'read_at': int(time.time())}
    water = {'format': 'cartovox-city-water', 'version': 1, 'bodies': fresh.get('water') or [],
             'cliffs': fresh.get('cliffs') or []}
    before = {'terrain': terrain, 'frame': header['frame'], 'world_ground': header.get('world_ground'),
              'height': base64.b64encode(documents.read_terrain(folder)).decode('ascii'),
              'water': documents.read(folder)['water']}
    saved = documents.save(place_id, {'document': updated, 'base_revision': header['revision'],
                                      'terrain': {'height': fresh['height']['data'], 'water': water}},
                           world_dir=world_dir)
    atomic_write_text(folder / PREVIOUS_GROUND, json.dumps({'revision': saved['revision'], **before}))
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
