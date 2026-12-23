"""Read-only settlement catalog and auditable design inputs from saved world cells."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import re

from . import settlement_surroundings as surroundings
from .biomes import BIOME_NAMES
from .cell_data import open_cell_data
from .planar_grid import current_sheet
from .civilization import settlement_too_cold, settlement_too_dry, too_cold_by_seasons
from .decision_maps import (GROWING_FIELDS, GROWING_OPTIONAL_FIELDS, GROWING_WINDOW_THRESHOLD,
                            OASIS_MIN_YIELD_M3_DAY, OASIS_WATER_TABLE_M,
                            growing_scores_at, season_weights_for, well_yield_m3_day)
from .hydrology import CHANNEL_MORPHOLOGY_IDS, CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES
from .manifest import read_json, read_shared_json
from .regions import km_per_degree

CHANNEL_FORMS = {value: key for key, value in CHANNEL_MORPHOLOGY_IDS.items()}

SEASONS = ('annual', 'midwinter', 'spring', 'midsummer', 'autumn')
#: Cells either side of the town searched for the world's coastline and lake shores.
SHORE_WINDOW_CELLS = 4
#: A port in a river cell with the sea further than this is a river port.
RIVER_PORT_COAST_KM = 60.0
SETTLEMENT_READING_VERSION = 2
#: Residents a settlement is planned for when the world saved none, by tier
#: (a design estimate, not a census); the Satellite look's town lights read it too.
DESIGN_POPULATION = {'Capital': 12000, 'Regional centre': 3000, 'Town': 800, 'Village': 250, 'Fort': 120}
DESIGN_POPULATION_DEFAULT = 600
#: The most people a plan holds (owner decision D2 for the city builder).
MAX_POPULATION = 2_000_000


def _json(folder, name, fallback):
    return read_json(os.path.join(folder, name), fallback)


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _records(folder, features=None):
    # The shared, frozen parse (read_shared_json): every row below is a copy.
    summary = read_shared_json(os.path.join(folder, 'world_summary.json'), {})
    from .nations import settlement_roles
    registry = summary.get('names') or {}
    names = registry.get('cities') or {}
    roles = settlement_roles(registry)
    rows = []
    for group, prefix, tier in [('cradles', 'C', 'Capital'), ('secondary_centres', 's', 'Regional centre'), ('towns', 't', 'Town'), ('villages', 'v', 'Village'), ('settlements', 'u', 'Settlement')]:
        for index, site in enumerate(summary.get(group) or [], 1):
            if not isinstance(site, dict):
                continue
            key = f'{prefix}{index}'
            rows.append({**site, 'id': key, 'name': str(names.get(key) or site.get('name') or key), 'tier': roles.get(key, tier), 'source_group': group})
    # Imported/generated point settlements not represented in summary groups.
    # The export writes the same places at its own coordinate precision, so
    # a place is known by its id, or by its name within a hundredth of a
    # degree -- exact float equality let every capital in twice.
    def _near(value):
        number = _number(value)
        return None if number is None else round(number, 2)
    known_ids = {str(row['id']) for row in rows}
    known = {(str(row['name']).casefold(), _near(row.get('lat')), _near(row.get('lon'))) for row in rows}
    if features is None:
        features = _json(folder, 'world_features.geojson', {})
    for feature in (features.get('features') or []):
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        kind = str(props.get('type') or props.get('kind') or '').lower()
        coords = geometry.get('coordinates') or []
        if geometry.get('type') != 'Point' or len(coords) < 2 or not any(word in kind for word in ('capital', 'city', 'town', 'village', 'settlement', 'regional centre')):
            continue
        name = str(props.get('name') or 'Settlement')
        identity = (name.casefold(), _near(coords[1]), _near(coords[0]))
        if str(props.get('id') or '') in known_ids or identity in known:
            continue
        known.add(identity)
        key = 'point_' + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
        rows.append({**props, 'id': key, 'name': name, 'lat': coords[1], 'lon': coords[0], 'tier': 'Village' if 'village' in kind else 'Settlement', 'source_group': 'world_features'})
    for pin in (_json(folder, 'overrides.json', {}) or {}).get('custom_pois') or []:
        if isinstance(pin, dict) and pin.get('town_site') and pin.get('enabled', True):
            rows.append({**pin, 'tier': 'Town', 'source_group': 'author_sites'})
    return summary, rows


def settlement_records(folder):
    """The summary and every catalogued settlement row, as :func:`catalog` lists them."""
    return _records(folder)


#: Words in a world feature's kind that make it a stronghold rather than a town.
FORT_WORDS = ('fort', 'fortress', 'castle', 'keep', 'citadel', 'stronghold')


def _places(folder):
    """The settlement rows and, after them, the world's strongholds as tier 'Fort'.

    A held pass is the fort that holds it (``Settlements.find_passes``), saved by its
    cell; an imported or drawn point whose kind names a fort, castle, keep or citadel
    is one too. Settlement Studio plans a fort with its castle planner. They are kept
    out of :func:`settlement_records`, which the world's own readers count towns by.
    """
    # The world's features are read once for the towns and the forts.
    features = _json(folder, 'world_features.geojson', {})
    summary, rows = _records(folder, features)
    forts = []
    from .held_passes import pass_names
    config = _json(folder, 'world_config.json', {})
    named_passes = pass_names(summary, (int(config.get('height') or 0), int(config.get('width') or 0))
                              if isinstance(config, dict) else (0, 0))
    for index, item in enumerate(summary.get('passes') or [], 1):
        if not isinstance(item, dict) or _number(item.get('row')) is None or _number(item.get('col')) is None:
            continue
        name = named_passes[index - 1] or f'Pass {index}'
        forts.append({**item, 'id': f'f{index}', 'name': name, 'tier': 'Fort', 'source_group': 'passes'})
    town_words = ('capital', 'city', 'town', 'village', 'settlement', 'regional centre')
    for feature in (features.get('features') or []):
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        kind = str(props.get('type') or props.get('kind') or '').lower()
        coords = geometry.get('coordinates') or []
        if (geometry.get('type') != 'Point' or len(coords) < 2 or any(word in kind for word in town_words)
                or not any(word in kind for word in FORT_WORDS)):
            continue
        name = str(props.get('name') or 'Fort')
        identity = (name.casefold(), round(float(coords[1]), 2), round(float(coords[0]), 2))
        key = 'fort_' + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
        forts.append({**props, 'id': key, 'name': name, 'lat': coords[1], 'lon': coords[0], 'tier': 'Fort', 'source_group': 'world_features'})
    return summary, rows + forts


#: A region map's place classes (world/region_peoples.py) as settlement tiers.
REGION_TIERS = {'capital': 'Capital', 'city': 'Regional centre', 'town': 'Town', 'village': 'Village',
                'hamlet': 'Village', 'castle': 'Fort'}


def _region_rows(folder, region):
    """A region map's settlements and castles as catalogue rows, or None when
    ``region`` names no region map (a child map's id, or nothing)."""
    from .region_gazetteer import parse_region
    from .region_peoples import read
    chosen = parse_region(region) if region else None
    if chosen is None:
        return None
    record = read(folder, *chosen)
    return [{'id': p['id'], 'name': p['name'], 'tier': REGION_TIERS[p['class']], 'lat': p['lat'], 'lon': p['lon'],
             'population': p['population'], 'port': p['port'], 'kind': f"{p['class']} on a region map",
             'source_group': 'region'} for p in record['places']]


def catalog(folder, *, query='', tier='', offset=0, limit=50, region=None):
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError('Use a nonnegative offset and page size from 1 to 100')
    summary, rows = _places(folder)
    # Opened from a region map: its own towns, villages, hamlets and castles.
    region_rows = _region_rows(folder, region)
    if region_rows is not None:
        rows = region_rows
    result = [row for row in rows if (not tier or row['tier'] == tier) and query.casefold() in (row['name']+' '+row['id']+' '+row['tier']).casefold()]
    return {'version': 1, 'world_name': summary.get('world_name'), 'total': len(result), 'all_settlements': len(rows), 'offset': offset, 'limit': limit, 'settlements': [{key: row.get(key) for key in ('id', 'name', 'tier', 'lat', 'lon', 'biome', 'population', 'port')} for row in result[offset:offset+limit]]}


def _snapshot(folder):
    return {name: hashlib.sha256((Path(folder)/name).read_bytes()).hexdigest() if (Path(folder)/name).is_file() else None for name in ('world.json','world_summary.json','world_config.json','world_features.geojson','domestication.json','aquifers.json')}


def _aquifer_at(report, identity):
    if identity is None or identity < 0:
        return None
    candidates = {str(int(identity)), f'aq_{int(identity):04d}'}
    return next((row for row in report.get('aquifers') or []
                 if isinstance(row, dict) and str(row.get('id')) in candidates), None)


def _local_river_width(evidence):
    """Bankfull width of the reach beside the town, from its mean discharge.

    The saved channel width is the largest channel anywhere in a world cell of twenty-odd
    kilometres, sized on peak flow; drawn beside a village it made rivers several times
    wider than the town. Downstream hydraulic geometry (Leopold and Maddock) gives about
    4 Q^0.5 metres on mean flow: 40 m at 100 m3/s, 125 m at 1,000, 280 m at 5,000. The
    sheet then keeps it within the town's own scale (web/cartovox-settlement-site.js).
    """
    discharge = evidence.get('discharge_mean_m3s')
    if discharge is not None and discharge > 0:
        width = 4.0 * math.sqrt(discharge)
    else:
        width = (evidence.get('channel_width_m') or 16) * .5
    return round(max(3, min(400, width)), 2)


def _drains(summary, row, col, height, width, receiver, north_km, east_km):
    """The described built ground's drains under a town (world/built_ground.py), from
    its own cell or one of the eight around it, as the gazetteer reads them: what
    they overflow by, and the river a culvert carries under the town and which way
    it runs (the town cell's channel receiver). None off built ground."""
    near = {r * width + (col + dc) % width for r in (row - 1, row, row + 1) if 0 <= r < height for dc in (-1, 0, 1)}
    area = next((a for a in summary.get('built_ground') or []
                 if isinstance(a, dict) and near & set(a.get('cells') or ())), None)
    if area is None:
        return None
    names = (summary.get('names') or {}).get('rivers') or {}
    river = next((str(names[key]) for key in (area.get('rivers') or []) + (area.get('drained_rivers') or [])
                  if names.get(key)), None)
    bearing = None
    if receiver is not None and receiver >= 0:
        dy, dx = int(receiver) // width - row, int(receiver) % width - col
        dx = (dx + width // 2) % width - width // 2
        if dx or dy:
            bearing = round(math.degrees(math.atan2(dx * east_km, -dy * north_km)) % 360, 2)
    return {'overflow_m3s': _number(area.get('overflow_m3s')) or 0.0,
            'capacity_m3s': _number(area.get('capacity_m3s')),
            'area_km2': _number(area.get('area_km2')),
            'overflow_seasons': [str(v) for v in area.get('overflow_seasons') or []],
            'culvert': bool(area.get('culverts')) and bearing is not None,
            'culvert_bearing_deg': bearing, 'river_name': river}


def _river_name(summary, features, lat, lon, reach_km, start=None, radius_km=6371):
    """The world's own name for the river a town stands on, or None.

    Each saved reach names the river its water runs in (``river_id``), as generation
    traced it: above a lake the river crosses as below it (world/river_courses). The
    town's reach is followed downstream, and at every confluence it must be the larger
    of the streams that meet there: a tributary is not the river it joins, and a brook
    beside a village was otherwise labelled with the name of the great river it ends in.
    """
    names = (summary.get('names') or {}).get('rivers') or {}
    if not names or lat is None or lon is None:
        return None
    coslat = max(.05, math.cos(math.radians(lat)))
    degree_km = km_per_degree(radius_km)
    reaches = {}
    for feature in features:
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        if props.get('type') != 'River Reach':
            continue
        try:
            key = int(str(props.get('id', '')).rsplit('_', 1)[-1])
        except ValueError:
            continue
        coords = geometry.get('coordinates') or []
        if geometry.get('type') == 'MultiLineString':
            coords = [p for part in coords for p in part]
        if coords:
            reaches[key] = (props, coords)

    def km(p):
        sheet = current_sheet()
        if sheet is not None:
            return sheet.km(lat, lon, p[1], p[0])
        return math.hypot(((p[0] - lon + 180) % 360 - 180) * degree_km * coslat, (p[1] - lat) * degree_km)

    near = [(max(_number(props.get('mean_discharge_m3s')) or 0, 0), key) for key, (props, coords) in reaches.items()
            if min(km(p) for p in coords) <= reach_km]
    if not near and start not in reaches:
        return None
    # At a confluence the main stem is the stream carrying the most water. Two threads of
    # one channel that part and rejoin carry the same flow (and differ in stream order),
    # so a reach is a tributary only where another carries clearly more.
    flow = lambda key: _number(reaches[key][0].get('mean_discharge_m3s')) or 0
    # The reach the sheet draws, where it is known; else the biggest one near the town.
    current = start if start in reaches else max(near)[1]
    for _ in range(len(reaches) + 1):
        down = reaches[current][0].get('downstream_reach')
        if down is None or int(down) < 0 or int(down) not in reaches:
            break
        siblings = [int(k) for k in reaches[int(down)][0].get('upstream_reaches') or [] if int(k) in reaches]
        if siblings and flow(current) < .98 * max(flow(k) for k in siblings):
            return None
        current = int(down)
    river_id = reaches[current][0].get('river_id')
    name = names.get(river_id) if isinstance(river_id, str) else None
    return {'name': name, 'id': river_id} if name else None


def _lake_name(summary, features, lake_id):
    """The world's name for the lake with this id: the one that says it is it, or, in a
    save whose named lakes do not say, the one as large as the lake's node."""
    if lake_id is None or lake_id < 0:
        return None
    sites = (summary.get('names') or {}).get('lake_sites') or []
    if any(site.get('lake_id') is not None for site in sites):
        # Each named lake says which it is; another as large is another lake.
        return next((str(site['name']) for site in sites
                     if site.get('lake_id') == int(lake_id) and site.get('name')), None)
    node = next((f.get('properties') or {} for f in features
                 if (f.get('properties') or {}).get('id') == f'lake_{int(lake_id)}'), None)
    area = _number((node or {}).get('area_km2'))
    if not area:
        return None
    best = min(sites, key=lambda s: abs((_number(s.get('area_km2')) or 0) - area), default=None)
    if best and abs((_number(best.get('area_km2')) or 0) - area) <= area * .05 and best.get('name'):
        return str(best['name'])
    return None


def _sea_name(summary, row, col, height, width, cell_km, reach_cells=3):
    """The name of a named bay, gulf or sound within a few cells of the town, or None."""
    best = None
    for site in (summary.get('names') or {}).get('ocean_sites') or []:
        r, c = _number(site.get('row')), _number(site.get('col'))
        if r is None or c is None or not site.get('name'):
            continue
        cells = math.hypot(r - row, ((c - col + width / 2) % width) - width / 2)
        if cells <= reach_cells and (best is None or cells < best[0]):
            best = (cells, str(site['name']))
    return best[1] if best else None


def shore_note(kind, near):
    """'Coast 26 km south of the recorded centre; drawn on the south shore'."""
    km = near['distance_km']
    return (f"{kind.capitalize()} {km:.{1 if km < 10 else 0}f} km {near['direction']} of the recorded centre; "
            f"drawn on the {near['direction']} shore")


def _sheet_water(surroundings):
    """The one surface water the town's sheet is built beside: the shore the world records
    the town on, else a river, lake or coast the world draws within the sheet's reach
    (river first, as the planner takes one), else none."""
    for kind in ('lake', 'coast'):
        if (surroundings.get(kind) or {}).get('recorded'):
            return kind
    for kind in ('river', 'lake', 'coast'):
        if (surroundings.get(kind) or {}).get('on_sheet'):
            return kind
    return 'none'


def _water_design(population, evidence, aquifer, surroundings=None):
    """Turn regional water evidence into explicit, reviewable local assumptions.

    The surface water is placed where the world draws it (world/settlement_surroundings.py):
    a river along its own course, a lake or sea shore at its own distance and bearing from
    the town's recorded centre. Water beyond the sheet is reported, never drawn closer.
    """
    surroundings = surroundings or {}
    surface = _sheet_water(surroundings)
    river = surface == 'river'
    near = surroundings.get(surface) or {}
    bearing = (near['flow_bearing_deg'] if river else
               near['bearing_deg'] if surface in ('lake', 'coast') else
               (evidence.get('nearest_water_cell') or {}).get('bearing_deg', 180))
    rainfall = evidence.get('precip_annual')
    runoff = evidence.get('runoff_annual_mm')
    temperature = evidence.get('season_temperature_c')
    groundwater_depth = evidence.get('depth_to_water_m')
    groundwater_storage = evidence.get('groundwater_storage_mm')
    has_aquifer = evidence.get('aquifer_id') is not None and evidence.get('aquifer_id') >= 0
    has_groundwater = has_aquifer or (
        groundwater_depth is not None and groundwater_storage is not None
        and groundwater_storage > 5 and groundwater_depth >= 0)
    yield_m3_day = _number((aquifer or {}).get('estimated_well_yield_m3_day'))
    renewable = (aquifer or {}).get('renewable')
    confined = _number((aquifer or {}).get('confined_share')) or 0
    wet_climate = ((runoff is not None and runoff >= 120) or
                   (rainfall is not None and rainfall >= 550))
    frozen = temperature is not None and temperature < -4
    # A pond is a place's water where it has no river or lake of its own: one village
    # pond, two for a bigger place. A river town needs none, and gets none.
    pond_count = ((1 if population <= 1000 else 2)
                  if wet_climate and not frozen and surface == 'none' else 0)
    pond_kind = 'pond'
    if not pond_count and surface == 'none' and population >= 120 and rainfall is not None and rainfall >= 150:
        pond_count, pond_kind = min(3, max(1, math.ceil(population / 4000))), 'reservoir'
    spring_count = 0
    relief = evidence.get('regional_relief_m') or 0
    # Water comes out at an oasis: a table within the oasis line over rock that
    # yields a well (decision_maps.groundwater_sources), however flat the ground.
    thickness = evidence.get('aquifer_thickness_m')
    at_oasis = (groundwater_depth is not None and thickness is not None
                and 0 <= groundwater_depth <= OASIS_WATER_TABLE_M
                and float(well_yield_m3_day(thickness)) >= OASIS_MIN_YIELD_M3_DAY)
    if has_groundwater and groundwater_depth is not None and groundwater_depth <= 35 and (relief >= 120 or confined >= .35 or at_oasis):
        spring_count = min(6, max(1, math.ceil(population / 5000)))
    demand = round(population * 90 / 1000, 2)
    if has_groundwater:
        usable_yield = max(20, min(yield_m3_day or 120, 350))
        well_count = min(24, max(1, math.ceil(demand / usable_yield)))
    else:
        well_count = 0
    cistern_count = 0
    if surface == 'none' and not spring_count:
        cistern_count = min(20, max(1, math.ceil(population / (1800 if rainfall and rainfall >= 300 else 700))))
    form = evidence.get('channel_morphology')
    floodplain = evidence.get('floodplain_width_km')
    notes = ['Street-scale water positions are authored from regional cells, not surveyed banks or well logs.']
    if renewable is False:
        notes.append('The saved aquifer is fossil or weakly recharged; extraction may not be sustainable.')
    off_sheet = [f"{kind} {row['distance_km']:.{1 if row['distance_km'] < 10 else 0}f} km {row['direction']}"
                 for kind in ('river', 'lake', 'coast')
                 if (row := surroundings.get(kind)) and not row.get('on_sheet')]
    if surface == 'none' and off_sheet:
        notes.append('Nearest ' + ', '.join(off_sheet) + ': beyond the sheet, so not drawn on it.')
    elif surface == 'none':
        notes.append('No river or lake is recorded in the settlement cell; nearby regional water is reported but not moved onto the local map.')
    if near.get('kept'):
        notes.append(shore_note(surface, near) + '.')
    width_evidence = ({**evidence, 'discharge_mean_m3s': near['discharge_m3s']}
                      if river and near.get('discharge_m3s') else evidence)
    placed = ({'course': near['course']} if river and near.get('course') else
              {'shoreDistanceM': near['distance_m']} if surface in ('lake', 'coast') and not near.get('kept') else {})
    return {
        'version': 1, 'basis': 'world-evidence', 'surface': surface,
        'bearingDeg': round(bearing, 2),
        **placed,
        'riverWidthM': _local_river_width(width_evidence),
        'riverRegime': evidence.get('river_regime') or 'none',
        # The reach's own form and floodplain shape the banks the sheet draws.
        'riverForm': form if river and form in ('confined', 'wandering', 'meandering', 'braided', 'anastomosing') else 'unknown',
        'floodplainWidthM': (round(floodplain * 1000, 1) if river and floodplain else None),
        # A braided reach on a sand bed draws sand bars, not gravel.
        **({'riverBed': 'sand'} if river and form == 'braided' and evidence.get('channel_bed_id') == 2 else {}),
        'lakeRegime': evidence.get('lake_regime') or 'none',
        # The world's name for this water (web/cartovox-settlement-site.js labels it with
        # this and nothing else); None where the world has not named it.
        'waterName': (str(evidence['water_name'])[:80] if evidence.get('water_name') and surface != 'none' else None),
        'pondCount': pond_count, 'pondKind': pond_kind,
        'springCount': spring_count, 'wellCount': well_count,
        'cisternCount': cistern_count, 'showAquifer': has_groundwater,
        'aquiferId': evidence.get('aquifer_id'),
        'aquiferName': (aquifer or {}).get('name') or (aquifer or {}).get('id'),
        'groundwaterDepthM': groundwater_depth,
        'groundwaterYieldM3Day': yield_m3_day,
        'renewable': renewable, 'dailyLitresPerPerson': 90,
        'notes': notes,
    }


def _neighbour_roads(rows, site, lat, lon, radius, existing, want=3, grid=None):
    """Bearings toward the nearest other settlements, as the town's own roads out."""
    if lat is None or lon is None:
        return []
    coslat = max(.05, math.cos(math.radians(lat)))
    found = []
    for row in rows:
        if row is site or row.get('id') == site.get('id'):
            continue
        rlat, rlon = _number(row.get("lat")), _number(row.get("lon"))
        if (rlat is None or rlon is None) and grid and _number(row.get("row")) is not None and _number(row.get("col")) is not None:
            rlat, rlon = 90 - (float(row["row"]) + .5) * 180 / grid[0], -180 + (float(row["col"]) + .5) * 360 / grid[1]
        if rlat is None or rlon is None:
            continue
        east = ((rlon - lon + 180) % 360 - 180) * math.pi * radius / 180 * coslat
        north = (rlat - lat) * math.pi * radius / 180
        if current_sheet() is not None:
            east, north = (float(value) for value in current_sheet().offsets(lat, lon, rlat, rlon))
        km = math.hypot(east, north)
        if km < 1:
            continue
        found.append((km, round(math.degrees(math.atan2(east, north)) % 360, 1), row))
    found.sort(key=lambda item: (item[0], str(item[2].get('id', ''))))
    taken = [float(r['bearing_deg']) for r in existing]
    out = []
    for km, bearing, row in found:
        if len(out) + len(existing) >= want:
            break
        # Two roads leaving within 40 degrees of each other would run as one.
        if any(abs((bearing - other + 180) % 360 - 180) < 40 for other in taken):
            continue
        taken.append(bearing)
        out.append({'bearing_deg': bearing, 'kind': 'main' if len(out) < 2 else 'local',
                    'route_id': f"toward-{row.get('id')}"[:120], 'toward': str(row.get('name') or row.get('id'))[:80],
                    'distance_km': round(km, 1), 'basis': 'nearest settlement'})
    return out


#: A town grown where the world's roads meet grew in the build
#: (world/settlement_population.py grow_at_crossroads): its saved population is the
#: grown one, and its saved ``crossroads`` reading says by how much. A place saved
#: without one did not grow.
NO_CROSSROADS = {'roads': 0, 'road_weight': 0.0, 'river_crossing': False, 'growth': 0.0}


# The block planner's own plans (web/cartovox-settlement-plan.js ARCHETYPES), weighted
# by what the world says of the site. The first of each pair is the footprint bias the
# form offers beside it; the second is the plan itself.
def layout_suggestion(seed, population, evidence, surface=None):
    """Stable design variety, biased by regional evidence rather than city tier alone.

    `surface` is the water the sheet is built beside (river, lake, coast or none); given,
    it decides, since a river two cells off is not the town's river. Without it the cell's
    own evidence is read.
    """
    rough = (evidence.get('regional_relief_m') or 0) > 300
    if surface is not None:
        river, lake = surface == 'river', surface == 'lake'
        shore = {'lake': 'lake', 'coast': 'ocean'}.get(surface)
        waterside = surface != 'none'
    else:
        river = bool(evidence.get('is_river'))
        lake = bool(evidence.get('lake'))
        near_ocean = (evidence.get('nearest_surface_water') or {}).get('ocean') or {}
        shore = (evidence.get('shore') or {}).get('kind') if not river else None
        waterside = river or lake or bool(shore) or near_ocean.get('cell_distance_km') == 0
    small = population <= 1000
    # A street village is a small place; a town on a river is a bridge town, its main
    # street crossing the water; a hilltop plan belongs on relief, and a ring town is big.
    hamlet = population <= 400
    options = [('organic','organic',6), ('clustered','crossroads',(5 if river else 4) if not hamlet else 2),
               ('twin','twin',1 if not hamlet else .3), ('elongated','linear',(4 if rough or river else 2) if hamlet else 1),
               ('hillside','hilltop',(6 if rough else .5) if not hamlet else 0),
               ('waterside','crossroads' if (river or lake) and not hamlet else 'linear' if (river or lake) else 'organic',4 if waterside else 1),
               ('clustered','green',4 if small else 1), ('organic','radial',3 if population > 2000 else .5 if not hamlet else 0)]
    # A town on a shore is a harbour town: a waterfront street, rows of plots running
    # back from it, lanes down to the water.
    if shore:
        options.append(('waterside','harbour',(3 if hamlet else 8) if shore == 'ocean' else (2 if hamlet else 5)))
    if population >= 1000 and not waterside and not rough:
        options.append(('rectangular', 'grid', 5))
    if river and population >= 2500:
        options.append(('twin', 'twin', 6))
    if population >= 12000 and not rough:
        options.append(('organic','boroughs',6 if not shore else 2))
    roll = int.from_bytes(hashlib.sha256(f'layout:{seed}'.encode()).digest()[:4],'big') / 2**32 * sum(v[2] for v in options)
    for shape, pattern, weight in options:
        roll -= weight
        if roll < 0:
            return shape, pattern
    return options[-1][:2]


def _refined_ground(folder, region_id, settlement_id):
    """The ground at a town's refined site on one child map, or None.

    None unless the child map exists, its refinement is fresh and the town
    is on it: the town is then planned from the world's cell, as before.
    """
    from .regional_projects import load_regional_projects
    from world.regional_refinement import refined_site_ground
    projects = load_regional_projects(folder, decorate=False)['projects']
    project = next((row for row in projects if row['id'] == str(region_id)), None)
    if project is None:
        return None
    ground = refined_site_ground(folder, project, settlement_id)
    if ground is None:
        return None
    return {**ground, 'child_map_id': project['id'], 'child_map': project['title'],
            'transport': (project.get('refinement') or {}).get('roads') or []}


def _named_rivers(around, named):
    """The world's river at the town, by its name, as the city builder lays it.

    Named whether or not the sheet is built beside it: a river 18 km off is
    still the river the town's roads cross on their way out."""
    river = around.get('river')
    if not river:
        return []
    return [{'name': (named or {}).get('name'), 'feature_id': (named or {}).get('id'),
             'distance_km': river.get('distance_km'), 'bearing_deg': river.get('bearing_deg'),
             'flow_bearing_deg': river.get('flow_bearing_deg'), 'discharge_m3s': river.get('discharge_m3s'),
             'on_sheet': bool(river.get('on_sheet'))}]


#: How far a faith's seat reaches its abbeys and priories: about a day's ride.
FAITH_SEAT_REACH_KM = 35


def faith_seat_near(lore, rows, lat, lon, radius_km=6371, reach_km=FAITH_SEAT_REACH_KM):
    """The nearest faith seat within ``reach_km`` of (lat, lon): the settlement a
    religion of the lore names as its sacred site (or centre), as
    {'faith', 'seat', 'distance_km'}; None when no religion's seat is that near."""
    if lat is None or lon is None:
        return None
    places = {}
    for row in rows or []:
        name = str(row.get('name') or '').strip().casefold()
        if name and _number(row.get('lat')) is not None and _number(row.get('lon')) is not None:
            places.setdefault(name, row)
    best = None
    for religion in (lore or {}).get('religions') or []:
        if not isinstance(religion, dict):
            continue
        site = str(religion.get('sacred_site') or religion.get('centre') or '').strip()
        row = places.get(site.casefold()) if site else None
        if row is None:
            continue
        p1, p2 = math.radians(lat), math.radians(_number(row['lat']))
        dp, dl = p2 - p1, math.radians(_number(row['lon']) - lon)
        h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        km = 2 * radius_km * math.asin(min(1, math.sqrt(h)))
        if current_sheet() is not None:
            km = current_sheet().km(lat, lon, _number(row['lat']), _number(row['lon']))
        if km <= reach_km and (best is None or km < best['distance_km']):
            name = str(religion.get('name') or '')
            best = {'faith': '' if name.startswith('Faith question for ') else name[:80],
                    'seat': str(row.get('name'))[:80], 'distance_km': round(km, 1)}
    return best


#: A town this size was walled whatever its history (a market town of a few thousand
#: was walled only where it had been fought over).
WALLED_TOWN_POPULATION = 5000
#: The smallest place its history can wall: below it a village keeps a hedge and a ditch.
WALLED_HISTORY_POPULATION = 1000
#: What in a place's history says it was fought over.
_WAR = re.compile(r"\b(war|wars|battle|siege|besieged|sack|sacked|raid|raided|raiders|invaded|invasion|conquest|conquered|stormed|burned|burnt|captured|fell)\b", re.IGNORECASE)


def _walled(folder, site, population, capital, lonlat, radius_km):
    """Whether a place is planned with a town wall: a realm's capital, a town of
    WALLED_TOWN_POPULATION or more, or a town its history says was fought over (a war
    or a battle at it, a siege, a sack, a raid). Before, the walls went by tier alone,
    so every regional centre of three thousand was walled and a town of six thousand
    was not."""
    if capital or population >= WALLED_TOWN_POPULATION:
        return True
    if population < WALLED_HISTORY_POPULATION:
        return False
    from .city_chronicle import place_chronicle
    try:
        events = place_chronicle(folder, str(site['id']), str(site.get('name') or ''), lonlat, radius_km)['events']
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return any(row['kind'] in ('war', 'sacked', 'battle', 'siege', 'raid') or _WAR.search(row['title'] or '') for row in events)


def _city_architecture(culture):
    """Use a named tradition, else keep one building tradition per people.

    Prefer traditions speaking the local tongue. A realm's generated identity
    is stable even if its capital moves or the author renames the town.
    Modern and neon cities are explicit choices only.
    """
    from .looks import ready
    traditions = ready()['cultures']
    for field in ('culture_id', 'culture', 'people'):
        name = str(culture.get(field) or '').casefold()
        for key, entry in traditions.items():
            if name in (key, entry['label'].casefold()):
                return key
    identity = culture.get('culture_id') or culture.get('people') or culture.get('realm_id')
    if not identity:
        return None
    kinds = sorted(key for key in traditions if key not in ('modern', 'neon'))
    choices = [key for key in kinds if traditions[key]['tongue_hint'] == culture.get('tongue_id')] or kinds
    digest = hashlib.sha256(str(identity).encode()).digest()
    return choices[int.from_bytes(digest[:4], 'big') % len(choices)]


def settlement_context(folder, world_id, settlement_id, season='annual', region=None, *, for_city=False):
    """The recipe a settlement plans from, with the evidence it was read from.

    ``for_city`` is the city builder's reading (world/city_site.py): a fort
    opens as its garrison town, walled round its citadel, because the city
    engine plans streets and districts and leaves a castle alone to
    Settlement Studio.
    """
    if season not in SEASONS:
        raise ValueError('Choose an available season')
    from .planar_grid import measuring, sheet_of
    sheet = sheet_of(folder) if current_sheet() is None else None
    if sheet is not None:
        # A flat world's town is read on its sheet: every distance below is
        # straight across it.
        with measuring(sheet):
            return settlement_context(folder, world_id, settlement_id, season, region,
                                      for_city=for_city)
    snapshot=_snapshot(folder)
    summary, rows = _places(folder)
    site = next((row for row in rows if row['id'] == settlement_id), None)
    # Opened from a region map (world/region_peoples.py): the place stands on
    # the region's fine ground, and a place of the region's own is planned
    # from its record there.
    from .region_gazetteer import parse_region, settlement_ground
    region_map = parse_region(region) if region else None
    region_ground = settlement_ground(folder, *region_map, settlement_id,
                                      author_site=site if site and site.get('town_site') else None) if region_map else None
    if region_map and region_ground is None:
        raise ValueError('This settlement is not on that region map')
    if region_ground is not None:
        place = region_ground['site']
        # The world's own town keeps its record, with the people its card on
        # the region map gives it.
        site = ({**site, 'population': place['population']} if site is not None else
                {'id': place['id'], 'name': place['name'], 'tier': REGION_TIERS[place['class']],
                 'lat': place['lat'], 'lon': place['lon'], 'population': place['population'],
                 'port': place['port'], 'kind': f"{place['class']} on a region map", 'source_group': 'region',
                 'crossroads': place.get('crossroads'), 'ground_population': place.get('ground_population')})
    if site is None:
        raise ValueError('This settlement no longer exists in the selected world')
    manifest = _json(folder, 'world.json', {})
    config = _json(folder, 'world_config.json', {})
    evidence, missing = {}, []
    with open_cell_data(os.path.join(folder, 'world_data.npz')) as data:
        if 'land' not in data.files:
            raise ValueError('The world has no saved land grid')
        height, width = data['land'].shape
        lat, lon = _number(site.get('lat')), _number(site.get('lon'))
        row, col = _number(site.get('row')), _number(site.get('col'))
        if row is None or col is None:
            if lat is None or lon is None:
                raise ValueError('This settlement has no usable saved location')
            row, col = min(height - 1, math.floor((90-lat)/180*height)), math.floor(((lon+180)%360)/360*width)
        row, col = int(row), int(col)
        if not 0 <= row < height or not 0 <= col < width:
            raise ValueError('The settlement cell is outside the saved grid')
        lat = lat if lat is not None else 90-(row+.5)*180/height
        lon = lon if lon is not None else -180+(col+.5)*360/width
        radius = _number(config.get('radius_km')) or 6371
        north_km = math.pi*radius/height
        east_km = max(.001, 2*math.pi*radius/width*math.cos(math.radians(lat)))
        if current_sheet() is not None:
            # A flat world's sheet: square cells, its equivalent radius the
            # one whose pi * r / h is the cell (world/planar_grid.py).
            north_km, east_km = current_sheet().dy_km(height), current_sheet().dx_km(width)
            radius = north_km * height / math.pi
        def sample(key, y=row, x=col):
            if key not in data.files or data[key].ndim != 2:
                return None
            h, w = data[key].shape
            # Integer arithmetic: int(786/1440*1440) is 785, and the float form read the
            # neighbouring cell for about one place in nine (t79 in Hanahara read the sea).
            return _number(data[key][min(h-1, max(0, int(y)*h//height)), (int(x)*w//width) % w])
        keys = ['elevation', 'temp_annual', 'temp_warmest', 'temp_coldest', 'precip_annual', 'canopy', 'farming_potential', 'soil_fertility', 'soil_rockiness', 'is_river', 'lake', 'lake_id', 'lake_depth_m', 'lake_regime_id', 'lake_outlet', 'flow_angle_rad', 'channel_width_m', 'channel_depth_m', 'floodplain_width_km', 'stream_order', 'channel_regime_id', 'channel_morphology_id', 'channel_bed_id', 'discharge_mean_m3s', 'discharge_min_m3s', 'discharge_peak_m3s', 'runoff_annual_mm', 'groundwater_storage_mm', 'substrate_permeability', 'aquifer_id', 'depth_to_water_m', 'aquifer_thickness_m', 'farming_origin']
        evidence = {key: sample(key) for key in keys}
        evidence['land'] = bool(sample('land'))
        for key in keys:
            if evidence[key] is None:
                missing.append(key)
        seasonal_key = 'temp_annual' if season == 'annual' else f'season_{season}_temperature'
        evidence['season_temperature_c'] = sample(seasonal_key)
        if season != 'annual' and evidence['season_temperature_c'] is not None:
            # The seasons' one shared reading at the town's cell, not its
            # frame box's mean.
            from .seasonal_temperature import season_temperature_at
            at_cell = season_temperature_at(data, season, row, col)
            if at_cell is not None:
                evidence['season_temperature_c'] = round(float(at_cell), 2)
        if evidence['season_temperature_c'] is None and seasonal_key not in missing:missing.append(seasonal_key)
        evidence['season_temperature_field'] = seasonal_key if evidence['season_temperature_c'] is not None else None
        discharge_key = f'discharge_{season}_m3s' if season != 'annual' else 'discharge_mean_m3s'
        runoff_key = f'runoff_{season}_mm' if season != 'annual' else 'runoff_annual_mm'
        evidence['season_discharge_m3s'] = sample(discharge_key)
        evidence['season_runoff_mm'] = sample(runoff_key)
        evidence['season_discharge_field'] = discharge_key if evidence['season_discharge_m3s'] is not None else None
        evidence['season_runoff_field'] = runoff_key if evidence['season_runoff_mm'] is not None else None
        biome_id = sample('biome_id')
        evidence['biome'] = BIOME_NAMES[int(biome_id)] if biome_id is not None and 0 <= int(biome_id) < len(BIOME_NAMES) else site.get('biome')
        # How well fields grow here: the Agricultural calendar's four seasonal
        # scores at this cell. The saved 'farming_potential' is the wild founder-crop
        # package a first farming people could start from, not this.
        evidence['growing_season_scores'] = evidence['growing_best'] = evidence['growing_windows'] = None
        evidence['irrigated'] = evidence['irrigation_credit'] = None
        if all(key in data.files for key in GROWING_FIELDS) and evidence['land']:
            # Whole fields from the pinned archive: the seasons are grown to the grid
            # the way the map grows them, which a single tile cannot do.
            grown = growing_scores_at({key: data.saved[key] for key in GROWING_FIELDS + GROWING_OPTIONAL_FIELDS
                                       if key in data.files}, [row], [col],
                                      radius_km=radius, season_weights=season_weights_for(folder),
                                      if_watered=True)
            scores = grown['scores'][:, 0]
            evidence['growing_season_scores'] = {name: round(float(value), 3) for name, value in zip(SEASONS[1:], scores)}
            evidence['growing_best'] = round(float(scores.max()), 3)
            evidence['growing_windows'] = int((scores >= GROWING_WINDOW_THRESHOLD).sum())
            # A reliable river, fresh lake, oasis or spring within reach waters
            # its fields; a flooding river half (decision_maps.irrigation_credit).
            evidence['irrigated'] = bool(grown['irrigated'][0])
            evidence['irrigation_credit'] = round(float(grown['irrigation_credit'][0]), 2)
        else:
            missing.append('growing_season_scores')
        patch = [sample('elevation', max(0, min(height-1, row+dy)), (col+dx)%width) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        finite_patch = [v for v in patch if v is not None]
        evidence['regional_relief_m'] = max(finite_patch)-min(finite_patch) if finite_patch else None
        if all(patch[i] is not None for i in (1,3,5,7)):
            east = (patch[5]-patch[3])/(east_km*2000)
            south = (patch[7]-patch[1])/(north_km*2000)
            evidence['uphill_angle_rad'] = math.atan2(south, east) if abs(east)+abs(south)>1e-9 else None
        water, touching = [], []
        for dy in range(-6,7):
            for dx in range(-6,7):
                if not 0 <= row+dy < height:
                    continue
                y,x=row+dy,(col+dx)%width
                land,lake,river=sample('land',y,x),sample('lake',y,x),sample('is_river',y,x)
                kind = 'lake' if lake == 1 else 'ocean' if land == 0 else 'river' if river == 1 else None
                if kind:
                    item = {'kind':kind,'cell_distance_km':round(math.hypot(dx*east_km,dy*north_km),3),'bearing_deg':round(math.degrees(math.atan2(dx*east_km,-dy*north_km))%360,2)}
                    water.append(item)
                    if kind in ('lake','ocean') and abs(dx) <= 1 and abs(dy) <= 1:
                        touching.append(item)
        evidence['nearest_water_cell'] = min(water,key=lambda r:r['cell_distance_km']) if water else None
        nearest = {kind:min((item for item in water if item['kind']==kind),key=lambda item:item['cell_distance_km'],default=None) for kind in ('river','lake','ocean')}
        evidence['nearest_surface_water'] = {kind:value for kind,value in nearest.items() if value is not None}
        # The town's own shore: a lake or sea cell touching its cell (the eight neighbours).
        evidence['shore'] = min(touching,key=lambda item:(item['kind']!='lake',item['cell_distance_km'],item['bearing_deg'])) if touching else None
        shore_lake_id = None
        if evidence['shore'] and evidence['shore']['kind']=='lake':
            a=math.radians(evidence['shore']['bearing_deg']);dy,dx=round(-math.cos(a)*evidence['shore']['cell_distance_km']/north_km),round(math.sin(a)*evidence['shore']['cell_distance_km']/east_km)
            shore_lake_id = sample('lake_id',max(0,min(height-1,row+dy)),(col+dx)%width)
        elif evidence['lake']:
            shore_lake_id = evidence.get('lake_id')
        evidence['river_regime'] = CHANNEL_REGIME_NAMES.get(int(evidence['channel_regime_id'] or 0), 'none')
        evidence['channel_morphology'] = CHANNEL_FORMS.get(int(evidence['channel_morphology_id'] or 0), 'none')
        evidence['lake_regime'] = LAKE_REGIME_NAMES.get(int(evidence['lake_regime_id'] or 0), 'none')
        evidence['grid_cell_km'] = {'north_south':round(north_km,3),'east_west':round(east_km,3)}
        # The coast the dossier, Find places and Travel give this town, on the
        # world's cells. The plan reads the world's coastline more finely and
        # may draw the shore some way off: the same coast, seen closer.
        from .coast_reading import coast_reading
        evidence['world_coast'] = coast_reading(site, north_km)
        # Built ground the author described: its drains, and what they cannot carry
        # (web/cartovox-settlement-overflow.js routes that along the streets).
        drains = _drains(summary, row, col, height, width, sample('channel_receiver'), north_km, east_km)
        if drains is not None:
            evidence['drains'] = drains
        # The shores as the world draws them: the sea where the ground crosses sea level
        # between cell centres (the vector export's coastline), a lake at the midpoint of
        # its mask (its lake outline). A window of cells round the town is enough.
        span = range(-SHORE_WINDOW_CELLS, SHORE_WINDOW_CELLS + 1)
        cells = [[(max(0, min(height-1, row+dy)), (col+dx) % width) for dx in span] for dy in span]
        def field(read):
            return [[read(y, x) for y, x in line] for line in cells]
        def coast_height(y, x):
            land = sample('land', y, x)
            if land is None:
                return None
            height = sample('elevation', y, x)
            # Render Studio traces the saved zero-elevation contour. Preserve
            # real fractional heights, rather than shifting low coasts with a
            # one-metre floor. Missing/zero/sign-inconsistent legacy heights
            # still use the existing mask-based fallback.
            if height is not None and ((height > 0 and land) or (height < 0 and not land)):
                return height
            return 1.0 if land else -1.0
        sea = field(coast_height)
        lakes = field(lambda y, x: sample('lake', y, x))
        digest = data.key[1].hex()
    refined = region_ground or (_refined_ground(folder, region, settlement_id) if region else None)
    if refined:
        # Opened from a refined child map (a county lens): the town stands on
        # its refined site, and its height, climate, biome, relief and river
        # are read from that finer ground rather than the world's cell.
        lat, lon = refined['lat'], refined['lon']
        shift = None
        if refined['temp_annual'] is not None and evidence.get('temp_annual') is not None:
            shift = refined['temp_annual'] - evidence['temp_annual']
        for key, value in (('elevation', refined['elevation']), ('temp_annual', refined['temp_annual']),
                           ('precip_annual', refined['precip_annual'])):
            if value is not None:
                evidence[key] = round(value, 3)
        if shift is not None and evidence.get('season_temperature_c') is not None:
            evidence['season_temperature_c'] = round(evidence['season_temperature_c'] + shift, 3)
        if refined['biome_id'] is not None and 0 <= refined['biome_id'] < len(BIOME_NAMES):
            evidence['biome'] = BIOME_NAMES[refined['biome_id']]
        if refined['relief_m'] is not None:
            evidence['regional_relief_m'] = refined['relief_m']
        evidence['uphill_angle_rad'] = refined['uphill_angle_rad']
        evidence['is_river'] = 1.0 if refined['beside_river'] else evidence.get('is_river')
        evidence['grid_cell_km'] = {'north_south': refined['fine_cell_km'],
                                    'east_west': refined['fine_cell_east_km']}
        evidence['refined_ground'] = {'child_map_id': refined['child_map_id'], 'child_map': refined['child_map'],
                                      'factor': refined['factor'], 'fine_cell_km': refined['fine_cell_km'],
                                      'relief_reach_km': refined['relief_reach_km']}
    features=_json(folder,'world_features.geojson',{}).get('features',[])
    if refined and refined.get('rivers') is not None:
        # A region map's own rivers round the town replace the world's reaches.
        features = [feature for feature in features
                    if (feature.get('properties') or {}).get('type') != 'River Reach'] + refined['rivers']
    # A realm's capital is the lore's, wherever it is seated: most realms sit in
    # a regional centre or a town, and their capital was built as a town with
    # no citadel while its realm, its guard and its province called it capital.
    from .provinces import capitals
    capital = site['tier'] == 'Capital' or settlement_id in capitals(_json(folder, 'world_lore.json', {}) or {}, summary)
    population = _number(site.get('population'))
    population_source = ('saved settlement population' if population is not None and population>0 else
                         'design estimate for a realm capital' if capital else 'design estimate from settlement tier')
    if population is None or population<=0:
        population = DESIGN_POPULATION.get('Capital' if capital else site['tier'], DESIGN_POPULATION_DEFAULT)
    if population>MAX_POPULATION:population_source += '; capped at the 2,000,000-person planner limit'
    population = max(1,min(MAX_POPULATION,int(population)))
    # Where the world's water and roads run, measured from the town's recorded centre
    # (world/settlement_surroundings.py). The sheet is built beside water only where the
    # world draws it within the sheet's reach; the rest is reported at its true distance.
    reach_m = surroundings.sheet_reach_m(population)
    cell_m = math.hypot(north_km, east_km) * 1000
    project = surroundings.projector(lat, lon, radius)
    ground_cell = evidence['grid_cell_km']
    find_river = lambda: surroundings.river_course(
        features, project, search_m=max(cell_m, 30000), clip_m=max(3000, reach_m * 3),
        cell=(ground_cell['east_west'] * 500, ground_cell['north_south'] * 500))
    river = find_river()
    # A river town stands on its river as the map draws it. The world records a town by
    # its cell, and the drawn course swings across the cell (world/river_course.py), so
    # a town planned from the cell's centre stood kilometres off its own river, or had
    # none on its sheet. Where the drawn line crosses the town's cell, the town's centre
    # moves to that line's nearest point there, stopping on its own bank (half the
    # channel's width short); the plans clear the channel off the market from there.
    onto = river.get('in_cell') if river and evidence.get('is_river') else None
    bank = _local_river_width({'discharge_mean_m3s': river.get('discharge_m3s')}) / 2 if onto else 0
    if onto and not site.get('town_site') and math.hypot(*onto) > bank + 1:
        step = (math.hypot(*onto) - bank) / math.hypot(*onto)
        moved = (onto[0] * step, onto[1] * step)
        evidence['centre_on_river'] = {'moved_m': round(math.hypot(*moved), 1), 'bearing_deg': surroundings.bearing(*moved),
                                       'recorded_lat': lat, 'recorded_lon': lon}
        lat, lon = surroundings.unproject(lat, lon, radius, moved)
        project = surroundings.projector(lat, lon, radius)
        river = find_river()
    # The shores as the world draws them, measured from where the town stands.
    centre = (SHORE_WINDOW_CELLS, SHORE_WINDOW_CELLS)
    if 'centre_on_river' in evidence:
        x, y = moved
        centre = (SHORE_WINDOW_CELLS + y / (north_km * 1000), SHORE_WINDOW_CELLS + x / (east_km * 1000))
    shores = {'coast': surroundings.shore(sea, 0.0, east_m=east_km*1000, north_m=north_km*1000, centre=centre),
              'lake': (surroundings.shore(lakes, .5, east_m=east_km*1000, north_m=north_km*1000, centre=centre, water_below=False)
                       if all(v is not None for line in lakes for v in line) else None)}
    around = {'sheet_reach_km': round(reach_m / 1000, 2)}
    for kind, near in (('river', river), ('lake', shores['lake']), ('coast', shores['coast'])):
        if near is None:
            continue
        # A river is on the sheet when its banks are; a shore when the water's edge is.
        bank_width = _local_river_width({'discharge_mean_m3s': near.get('discharge_m3s')}) if kind == 'river' else 0
        on_sheet = near['distance_m'] - bank_width / 2 <= reach_m
        around[kind] = {**near, 'distance_km': round(near['distance_m'] / 1000, 2),
                        'direction': surroundings.direction(near['bearing_deg']), 'on_sheet': bool(on_sheet)}
    # A town the world records on a shore (its own cell a lake, or a sea or lake cell
    # beside it, and no river in its cell) keeps that shore, and a port its harbour. The
    # world draws a coast or a lake between cell centres, often a cell or more from the
    # town's recorded centre, but it is a shore town all the same: the shore is drawn at
    # the town's own distance, on the side where the world's shore really lies, and the
    # report keeps the true distance. A river-cell town follows its river, as before.
    shore_kind = (evidence.get('shore') or {}).get('kind')
    recorded = (None if evidence.get('is_river') else
                'lake' if evidence.get('lake') or shore_kind == 'lake' else
                'coast' if shore_kind == 'ocean' else None)
    # A town the world records as a port (its settlement record says port or harbour)
    # keeps its sea and harbour, whatever the cells round it say: drawn toward the
    # world's nearest real coastline, or its lake where it has no sea in reach.
    # A river port is a port on its river, not on the sea: one whose kind says so, or a
    # port in a river cell with the sea more than RIVER_PORT_COAST_KM away (the world marks
    # ports up to 160 km inland). It keeps its river on the river's own course and builds
    # its quays there, where the river reaches the sheet; only sea ports take the sea.
    kind_text = str(site.get('kind') or '')
    is_port = bool(site.get('port')) or bool(re.search(r'\b(port|harbou?r)\b', kind_text, re.I))
    nearby = evidence.get('nearest_surface_water') or {}
    coast_km = ((around.get('coast') or {}).get('distance_km') or (nearby.get('ocean') or {}).get('cell_distance_km')
                or _number(site.get('coast_distance_km')) or math.inf)
    river_port = is_port and (bool(re.search(r'\briver[\s-]+port\b', kind_text, re.I))
                              or (bool(evidence.get('is_river')) and coast_km > RIVER_PORT_COAST_KM))
    if is_port and not river_port:
        recorded = 'lake' if not around.get('coast') and not nearby.get('ocean') and (around.get('lake') or nearby.get('lake')) else 'coast'
    if recorded:
        near = around.get(recorded)
        cell = (evidence.get('nearest_surface_water') or {}).get('ocean' if recorded == 'coast' else 'lake')
        if near is None and cell:
            # No shore traced in the window round the town: the nearest such cell says which way.
            near = {'distance_m': cell['cell_distance_km'] * 1000, 'bearing_deg': cell['bearing_deg'],
                    'distance_km': cell['cell_distance_km'], 'direction': surroundings.direction(cell['bearing_deg']),
                    'on_sheet': False}
        if near is None and is_port and not river_port:
            # No sea within a hundred-odd kilometres: the harbour still faces the way the
            # world's record measures its coast, and the report says the side is unknown.
            far_km = _number(site.get('coast_distance_km')) or 0
            near = {'distance_m': far_km * 1000, 'bearing_deg': 180.0, 'distance_km': round(far_km, 2),
                    'direction': 'south', 'on_sheet': False, 'side_unknown': True}
        if near is not None:
            around[recorded] = {**near, 'recorded': True, 'kept': not near['on_sheet'], 'on_sheet': True}
    evidence['surroundings'] ={key: ({k: v for k, v in value.items() if k not in ('course', 'in_cell')} if isinstance(value, dict) else value)
                                for key, value in around.items()}
    # What the studio reports as nearby water: the world's own lines, not cell centres.
    for kind in ('river', 'lake'):
        if kind in around:
            evidence['nearest_surface_water'][kind] = {**(evidence['nearest_surface_water'].get(kind) or {'kind': kind}),
                                                       'distance_km': around[kind]['distance_km'],
                                                       'bearing_deg': around[kind]['bearing_deg']}
    if 'coast' in around:
        evidence['nearest_surface_water']['ocean'] = {**(evidence['nearest_surface_water'].get('ocean') or {'kind': 'ocean'}),
                                                      'distance_km': around['coast']['distance_km'],
                                                      'bearing_deg': around['coast']['bearing_deg']}
    surface = _sheet_water(around)
    # The water's own name, where the world gives it one: the named river the town's reach
    # is the main stem of, the named lake, or a named bay within a few cells. Otherwise it
    # has none; a flow regime ("perennial river") is not a name.
    if surface == 'river':
        named = _river_name(summary, features, lat, lon, math.hypot(north_km, east_km) * .75, start=river.get('reach'), radius_km=radius)
        evidence['water_name'], evidence['water_feature_id'] = (named['name'], named['id']) if named else (None, None)
    elif surface == 'lake':
        evidence['water_name'] = _lake_name(summary, features, shore_lake_id)
    elif surface == 'coast':
        evidence['water_name'] = _sea_name(summary, row, col, height, width, north_km)
    # The world's roads at this town. A road's saved line ends where the route solver's
    # coarse grid left it, up to a cell and a half from the place it names; that end is
    # joined to the town's centre, and the town's roads leave the way the world's arrive.
    if region_ground:
        # A region map's roads are the region's own network: the world's
        # coarse roads through it give way to them.
        features = [feature for feature in features
                    if not re.search(r'road|trail', str((feature.get('properties') or {}).get('type') or ''), re.I)]
    if refined and refined['transport']:
        transport = refined['transport']
        ids = {str(road['id']) for road in transport}
        features = [feature for feature in features
                    if str((feature.get('properties') or {}).get('id')) not in ids]
        features += [{'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': road['coordinates']},
                      'properties': {'id': road['id'], 'name': road.get('name'),
                                     'type': 'Railway' if road.get('category') == 'railways' else 'Road',
                                     'route_class': road.get('kind'), 'endpoints': road.get('endpoints') or []}}
                     for road in transport]
    roads, road_report = surroundings.world_roads(features, project, settlement_id=settlement_id,
                                                  reach_m=reach_m, near_m=cell_m * .8)
    evidence['surroundings']['roads'] = road_report
    evidence['regional_approaches']=roads
    street_roads = [road for road in roads if road.get('route_type') != 'railway']
    # Few saved worlds draw a road to every town, and a town with no road out of it is
    # not a town. Where the world records fewer than two, the town's own roads run toward
    # its nearest neighbours: real places on the saved map, so the approach a traveller
    # arrives by points somewhere. They are marked as neighbour roads, not world routes.
    local_roads = _neighbour_roads(rows, site, lat, lon, radius, street_roads,
                                   want=(4 if site["tier"] == "Capital" else 3), grid=(height, width)) if len(street_roads) < 2 else []
    # Beside a river the road runs along its valley as well.
    if surface == 'river' and len(street_roads) + len(local_roads) < 4:
        for turn in (0, 180):
            bearing = round((river['flow_bearing_deg'] + turn) % 360, 1)
            if any(abs((bearing - float(r['bearing_deg']) + 180) % 360 - 180) < 40 for r in street_roads + local_roads):
                continue
            local_roads.append({'bearing_deg': bearing, 'kind': 'main' if len(local_roads) < 2 else 'local',
                                'route_id': 'river-valley-' + ('down' if turn == 0 else 'up'), 'basis': 'river valley'})
    # A single road runs on through the town rather than ending in its market.
    if len(street_roads) + len(local_roads) == 1:
        only = (street_roads + local_roads)[0]
        local_roads.append({'bearing_deg': round((float(only['bearing_deg']) + 180) % 360, 1), 'kind': 'main',
                            'route_id': 'through-road', 'basis': 'through road'})
    evidence['neighbour_approaches'] = local_roads
    # A town where the world's highways meet, or where one crosses its river, grew for it
    # when the world was built: its saved figure is the grown one, planned as it stands,
    # and denser at its crossing by the share it grew (grow_at_crossroads).
    crossroads = site.get('crossroads') if isinstance(site.get('crossroads'), dict) else NO_CROSSROADS
    if ((_number(crossroads.get('growth')) or 0) > 0 and population_source.startswith('saved settlement population')
            and (_number(site.get('ground_population')) or math.inf) < population):
        from .settlement_population import crossroads_basis
        population_source += crossroads_basis(crossroads)
    crops = _json(folder,'domestication.json',{})
    centres = crops.get('centres') or []
    origin = evidence.get('farming_origin')
    centre = centres[int(origin)] if origin is not None and 0 <= int(origin) < len(centres) else None
    crop_names = {str(c.get('id')):str(c.get('name') or c.get('id')) for c in crops.get('crops',[]) if isinstance(c,dict)}
    evidence['regional_crop_tradition'] = [crop_names.get(str(c),str(c)) for c in (centre or {}).get('founder_crops',[])][:64]
    biome = str(evidence.get('biome') or '').lower()
    landscape = 'tundra' if any(k in biome for k in ('tundra','boreal','polar','ice','alpine')) else 'desert' if 'desert' in biome else 'tropical' if any(k in biome for k in ('tropical','rainforest','mangrove')) else 'steppe' if any(k in biome for k in ('steppe','savanna','grassland','prairie')) else 'temperate'
    annual = evidence['temp_annual']
    # A town whose year is below freezing is a cold one, whatever forest or
    # grass its biome names: a -2.6 °C region town opened as "temperate".
    if landscape in ('temperate', 'steppe') and annual is not None and annual < 0:
        landscape = 'tundra'
    temp = evidence['season_temperature_c'] if evidence['season_temperature_c'] is not None else annual
    # How well its fields grow, which sizes them: the Agricultural calendar's best
    # season here (it weighs soil, drainage, rock and slope already). The saved
    # 'farming_potential' is the wild crop package, as the dossier calls it: what a first
    # farming people could domesticate here, not a harvest; sizing fields from it gave
    # towns in good farmland a 5% potential. A town too cold to ripen a crop (its kind,
    # its warmest month, tundra, polar desert or ice underfoot, or seasons too cold
    # where they are wet enough) draws no fields, as its city plan and its market say:
    # the verdict its record keeps, read on its world cell. On a refined child map the
    # refined site's biome is drawn but does not decide this: its finer relief can put
    # the site a few tenths of a degree across the polar line from its world cell
    # (Dim Star t119: refined tundra at 9.96 C on a 10.34 C cell), and the town's kind
    # and market farm.
    if settlement_too_cold(site, evidence.get('temp_warmest')):
        farm = 0
        farming_source = ('too cold to ripen a crop: the seasons wet enough to grow in are under 10 °C, '
                          'so the Agricultural calendar has no growing window here: no fields'
                          if too_cold_by_seasons(site, evidence.get('temp_warmest')) else
                          'too cold to ripen a crop (no month reaches 10 °C, or tundra, polar desert or ice): no fields')
    elif settlement_too_dry(site):
        farm = 0
        farming_source = ('too dry to ripen a crop, with no river, lake, oasis or spring within reach to water fields, '
                          'so the Agricultural calendar has no growing window here: no fields')
    elif evidence['growing_best'] is not None:
        farm = evidence['growing_best']
        farming_source = (f"best seasonal growing score here, {round(evidence['growing_best'] * 100)}% "
                          f"({evidence['growing_windows']} of 4 seasons viable"
                          + ("; fields watered from a river, lake, oasis or spring within reach"
                             if evidence.get('irrigated') else
                             "; fields flood-farmed from a river in its wet season"
                             if (evidence.get('irrigation_credit') or 0) > 0 else "")
                          + "; the Agricultural calendar's reading)")
    else:
        farming_source = 'design estimate from climate, soil fertility and rockiness; no saved growing seasons'
        rain = evidence['precip_annual']
        farm = max(0,min(1,(rain if rain is not None else 600)/1000)) * (.2 if annual is not None and annual<0 else .75)
        soil_factor = (0.55+0.45*max(0,min(1,evidence['soil_fertility']))) if evidence['soil_fertility'] is not None else 1
        rock_factor = (1-0.7*max(0,min(1,evidence['soil_rockiness']))) if evidence['soil_rockiness'] is not None else 1
        farm *= soil_factor*rock_factor
    farming_source += '; local design scaled by regional relief'
    canopy = evidence['canopy']
    forest = max(0,min(1,canopy)) if canopy is not None else (.65 if 'forest' in biome else .12)
    relief = evidence['regional_relief_m'] or 0
    seed = int.from_bytes(hashlib.sha256(f"{config.get('seed',0)}:{settlement_id}".encode()).digest()[:4],'big')%2147483648
    shape, layout = layout_suggestion(seed, population, evidence, surface=surface)
    aquifer = _aquifer_at(_json(folder, 'aquifers.json', {}), evidence.get('aquifer_id'))
    evidence['aquifer'] = ({key:aquifer.get(key) for key in ('id','name','depth_to_water_m','saturated_thickness_m','annual_recharge_km3','renewable','confined_share','productivity','estimated_well_yield_m3_day','supports_arid_settlement')} if aquifer else None)
    design = {'forest_fraction':forest,'farm_fraction':max(0,min(1,farm))*(.45 if relief>500 else 1), 'farming_basis':farming_source,'layout_basis':'Seeded local design; rough terrain and river evidence favour elongated growth, while planned grids remain one option','orientation_rad':(evidence.get('uphill_angle_rad') or 0)+math.pi/2 if relief>300 else 0,'season_temperature_c':temp,'crop_candidates':evidence['regional_crop_tradition']}
    context = {'version':1,'source':{'reading_version':SETTLEMENT_READING_VERSION,'world_id':world_id,'world_name':manifest.get('name') or summary.get('world_name'),'world_created_at':manifest.get('created_at'),'revision':manifest.get('active_revision'),'settlement_id':settlement_id,'settlement_name':site['name'],'row':row,'col':col,'lat':lat,'lon':lon,'archive_sha256':digest,'captured_at':datetime.now(timezone.utc).isoformat()},'season':season,'evidence':evidence,'missing_fields':missing,'design':design,'population_basis':population_source,'crossroads':crossroads,'scope':(f"Region map ground ({refined['fine_cell_km']} km cells) for height, climate, relief, rivers and roads; other evidence from the world grid" if region_ground else f"Refined child-map ground ({refined['fine_cell_km']} km cells) for height, climate, biome, relief and river; other evidence from the world grid" if refined else 'Saved regional grid evidence')+'; local street positions, crop planting and shore outlines are design choices, not a site survey.'}
    recipe = {'version':1,'engine':'auto','seed':seed,'layout':layout,'shape':shape,'worldContext':context,'waterSystem':_water_design(population,evidence,aquifer,around),'settlement':{'name':site['name'][:80],'population':population,'biome':landscape,'walls':_walled(folder, site, population, capital, (lon, lat), radius),'temple':True,'capital':capital,'citadel':capital,'plaza':True,'trade':bool(site.get('port')),'port':is_port and (surface in ('coast','lake') or river_port and surface=='river'),'roadBearings':roads+local_roads}}
    from .city_world import settlement_area_targets
    target_area = settlement_area_targets(folder).get(settlement_id)
    if target_area is not None:
        recipe['settlement']['targetAreaKm2'] = design['target_area_km2'] = target_area
    # What the town's market credits it with making (the lore's Markets, world/markets.py,
    # as its Services and townsfolk sheet reads them): the plan gives those trades their
    # quarters, tanyards where hides come to market, smithies where metal is worked.
    from .town_services import market_of, saved_roster
    town_lore = _json(folder, 'world_lore.json', {}) or {}
    _market, goods = market_of(town_lore, settlement_id)
    roster = saved_roster(town_lore, settlement_id) if not region else None
    if roster:
        context['town_roster'] = roster
    if goods:
        recipe['settlement']['goods'] = [str(good) for good in goods][:64]
    # A seaport's harbour: a larger one for a capital or a regional centre.
    if recipe['settlement']['port']:recipe['settlement']['harbourSize']='large' if capital or site['tier'] in ('Capital','Regional centre') else 'small'
    # A fort, castle or keep in the world is drawn by the castle planner: the castle alone,
    # on its spur where the ground is steep, its household and garrison the population.
    if site['tier'] == 'Fort' and for_city:
        recipe['settlement'].update(walls=True, citadel=True, plaza=True, trade=False)
    elif site['tier'] == 'Fort':
        recipe['engine'] = 'castle'
        recipe['castle'] = {'style': 'spur' if relief > 300 else 'auto', 'moat': 'auto', 'town': False}
        recipe['settlement'].update(walls=False, temple=False, plaza=False, trade=False, capital=False, citadel=False, port=False)
        recipe['settlement'].pop('harbourSize', None)
    # Who lives here and what they speak, so the city's streets, quarters and gates
    # are named in the town's own tongue (world/city_names.py), and its world rivers
    # by the names the world gives them.
    from .city_names import place_culture
    culture = place_culture(folder, settlement_id, region=region, site=site)
    context['culture'] = culture
    # A faith's seat within a day's ride: a village near one has its abbey
    # (web/cartovox-city-fill.js).
    seat = faith_seat_near(_json(folder, 'world_lore.json', {}) or {}, rows, lat, lon, radius)
    if seat:
        context['faith_seat'] = seat
    tradition = _city_architecture(culture) if for_city else None
    if tradition or culture.get('people'):
        recipe['settlement']['culture'] = tradition or culture['people'][:80]
    named_river = (_river_name(summary, features, lat, lon, math.hypot(north_km, east_km) * .75, start=river.get('reach'), radius_km=radius)
                   if river else None)
    context['rivers'] = _named_rivers(around, named_river)
    # What the world's history says of the place (world/city_chronicle.py): the city
    # builder dates the city's eras by its founding and lists the Chronicle's events in them.
    if for_city:
        from .city_chronicle import place_chronicle
        recorded = (_number(site.get('lon')), _number(site.get('lat')))
        history = place_chronicle(folder, settlement_id, site['name'],
                                  recorded if None not in recorded else None, radius_km=radius)
        if history['founded'] is not None or history['standing_by'] is not None or history['events']:
            context['chronicle'] = history
    if evidence['elevation'] is not None:recipe['settlement']['elevation']=evidence['elevation']
    if temp is not None:recipe['settlement']['temperature']=temp
    if _snapshot(folder)!=snapshot:raise ValueError('The world metadata changed during sampling. Review it again.')
    context['source']['metadata_sha256']=hashlib.sha256(repr(sorted(snapshot.items())).encode()).hexdigest()
    return {'version':1,'settlement':{key:site.get(key) for key in ('id','name','tier')},'context':context,'recipe':recipe}
