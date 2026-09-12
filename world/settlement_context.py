"""Read-only settlement catalog and auditable design inputs from saved world cells."""
from __future__ import annotations
import hashlib
import math
import os
from pathlib import Path
from datetime import datetime, timezone
from .manifest import read_json
from .cell_data import open_cell_data
from .biomes import BIOME_NAMES

SEASONS = ('annual', 'midwinter', 'spring', 'midsummer', 'autumn')


def _json(folder, name, fallback):
    return read_json(os.path.join(folder, name), fallback)


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _records(folder):
    summary = _json(folder, 'world_summary.json', {})
    names = (summary.get('names') or {}).get('cities') or {}
    rows = []
    for group, prefix, tier in [('cradles', 'C', 'Capital'), ('secondary_centres', 's', 'Regional centre'), ('towns', 't', 'Town'), ('villages', 'v', 'Village'), ('settlements', 'u', 'Settlement')]:
        for index, site in enumerate(summary.get(group) or [], 1):
            if not isinstance(site, dict):
                continue
            key = f'{prefix}{index}'
            rows.append({**site, 'id': key, 'name': str(names.get(key) or site.get('name') or key), 'tier': tier, 'source_group': group})
    # Imported/generated point settlements not represented in summary groups.
    known = {(str(row['name']).casefold(), _number(row.get('lat')), _number(row.get('lon'))) for row in rows}
    for feature in (_json(folder, 'world_features.geojson', {}).get('features') or []):
        props, geometry = feature.get('properties') or {}, feature.get('geometry') or {}
        kind = str(props.get('type') or props.get('kind') or '').lower()
        coords = geometry.get('coordinates') or []
        if geometry.get('type') != 'Point' or len(coords) < 2 or not any(word in kind for word in ('capital', 'city', 'town', 'village', 'settlement', 'regional centre')):
            continue
        name = str(props.get('name') or 'Settlement')
        identity = (name.casefold(), _number(coords[1]), _number(coords[0]))
        if identity in known:
            continue
        known.add(identity)
        key = 'point_' + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
        rows.append({**props, 'id': key, 'name': name, 'lat': coords[1], 'lon': coords[0], 'tier': 'Village' if 'village' in kind else 'Settlement', 'source_group': 'world_features'})
    return summary, rows


def catalog(folder, *, query='', tier='', offset=0, limit=50):
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError('Use a nonnegative offset and page size from 1 to 100')
    summary, rows = _records(folder)
    result = [row for row in rows if (not tier or row['tier'] == tier) and query.casefold() in (row['name']+' '+row['id']+' '+row['tier']).casefold()]
    return {'version': 1, 'world_name': summary.get('world_name'), 'total': len(result), 'all_settlements': len(rows), 'offset': offset, 'limit': limit, 'settlements': [{key: row.get(key) for key in ('id', 'name', 'tier', 'lat', 'lon', 'biome', 'population', 'port')} for row in result[offset:offset+limit]]}


def _snapshot(folder):
    return {name: hashlib.sha256((Path(folder)/name).read_bytes()).hexdigest() if (Path(folder)/name).is_file() else None for name in ('world.json','world_summary.json','world_config.json','world_features.geojson','domestication.json')}


def layout_suggestion(seed, population, evidence):
    """Stable design variety, biased by regional evidence rather than city tier alone."""
    rough = (evidence.get('regional_relief_m') or 0) > 300
    river = bool(evidence.get('is_river'))
    options = [('organic','organic',6), ('twin','organic',3),
               ('elongated','roadside',4 if rough or river else 2),
               ('elongated','organic',5 if rough else 2),
               ('round','radial',1 if rough else 2),
               ('rectangular','grid',1 if rough else 3 if population>1000 else 1)]
    roll = int.from_bytes(hashlib.sha256(f'layout:{seed}'.encode()).digest()[:4],'big') / 2**32 * sum(v[2] for v in options)
    for shape, pattern, weight in options:
        roll -= weight
        if roll < 0:
            return shape, pattern
    return options[-1][:2]


def settlement_context(folder, world_id, settlement_id, season='annual'):
    if season not in SEASONS:
        raise ValueError('Choose an available season')
    snapshot=_snapshot(folder)
    summary, rows = _records(folder)
    site = next((row for row in rows if row['id'] == settlement_id), None)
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
            row, col = math.floor((90-lat)/180*height), math.floor(((lon+180)%360)/360*width)
        row, col = int(row), int(col)
        if not 0 <= row < height or not 0 <= col < width:
            raise ValueError('The settlement cell is outside the saved grid')
        lat = lat if lat is not None else 90-(row+.5)*180/height
        lon = lon if lon is not None else -180+(col+.5)*360/width
        radius = _number(config.get('radius_km')) or 6371
        north_km = math.pi*radius/height
        east_km = max(.001, 2*math.pi*radius/width*math.cos(math.radians(lat)))
        def sample(key, y=row, x=col):
            if key not in data.files or data[key].ndim != 2:
                return None
            h, w = data[key].shape
            return _number(data[key][min(h-1, max(0, int(y/height*h))), int(x/width*w)%w])
        keys = ['elevation', 'temp_annual', 'temp_warmest', 'temp_coldest', 'precip_annual', 'canopy', 'farming_potential', 'soil_fertility', 'soil_rockiness', 'is_river', 'lake', 'flow_angle_rad', 'channel_width_m', 'farming_origin']
        evidence = {key: sample(key) for key in keys}
        evidence['land'] = bool(sample('land'))
        for key in keys:
            if evidence[key] is None:
                missing.append(key)
        seasonal_key = 'temp_annual' if season == 'annual' else f'season_{season}_temperature'
        evidence['season_temperature_c'] = sample(seasonal_key)
        if evidence['season_temperature_c'] is None and seasonal_key not in missing:missing.append(seasonal_key)
        evidence['season_temperature_field'] = seasonal_key if evidence['season_temperature_c'] is not None else None
        biome_id = sample('biome_id')
        evidence['biome'] = BIOME_NAMES[int(biome_id)] if biome_id is not None and 0 <= int(biome_id) < len(BIOME_NAMES) else site.get('biome')
        patch = [sample('elevation', max(0, min(height-1, row+dy)), (col+dx)%width) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        finite_patch = [v for v in patch if v is not None]
        evidence['regional_relief_m'] = max(finite_patch)-min(finite_patch) if finite_patch else None
        if all(patch[i] is not None for i in (1,3,5,7)):
            east = (patch[5]-patch[3])/(east_km*2000)
            south = (patch[7]-patch[1])/(north_km*2000)
            evidence['uphill_angle_rad'] = math.atan2(south, east) if abs(east)+abs(south)>1e-9 else None
        water = []
        for dy in range(-2,3):
            for dx in range(-2,3):
                y,x=max(0,min(height-1,row+dy)),(col+dx)%width
                land,lake=sample('land',y,x),sample('lake',y,x)
                if land == 0 or lake == 1:
                    water.append({'kind':'lake' if lake == 1 else 'ocean','cell_distance_km':round(math.hypot(dx*east_km,dy*north_km),3),'bearing_deg':round(math.degrees(math.atan2(dx*east_km,-dy*north_km))%360,2)})
        evidence['nearest_water_cell'] = min(water,key=lambda r:r['cell_distance_km']) if water else None
        evidence['grid_cell_km'] = {'north_south':round(north_km,3),'east_west':round(east_km,3)}
        digest = data.key[1].hex()
    roads=[]
    for feature in _json(folder,'world_features.geojson',{}).get('features',[]):
        props,geometry=feature.get('properties') or {},feature.get('geometry') or {}
        kind=str(props.get('type') or props.get('kind') or '').lower()
        if geometry.get('type')!='LineString' or not any(word in kind for word in ('road','trail','route')) or any(word in kind for word in ('sea','ship')):
            continue
        coords=geometry.get('coordinates') or []
        if len(coords)<2:continue
        points=[((((float(p[0])-lon+180)%360)-180)*math.pi*radius/180*math.cos(math.radians(lat)),(lat-float(p[1]))*math.pi*radius/180) for p in coords]
        nearest=min(range(len(points)),key=lambda i:math.hypot(*points[i]))
        if math.hypot(*points[nearest])>math.hypot(north_km,east_km)*.8:continue
        for i in (nearest-1,nearest+1):
            if not 0<=i<len(points):continue
            x,y=points[i];bearing=round(math.degrees(math.atan2(x,-y))%360,1)
            if math.hypot(x,y)<.001 or any(abs((r['bearing_deg']-bearing+180)%360-180)<5 for r in roads):continue
            roads.append({'bearing_deg':bearing,'kind':'trail' if 'trail' in kind else 'main','route_id':str(props.get('id') or props.get('name') or 'regional-route')[:120]})
            if len(roads)>=16:break
        if len(roads)>=16:break
    evidence['regional_approaches']=roads
    crops = _json(folder,'domestication.json',{})
    centres = crops.get('centres') or []
    origin = evidence.get('farming_origin')
    centre = centres[int(origin)] if origin is not None and 0 <= int(origin) < len(centres) else None
    crop_names = {str(c.get('id')):str(c.get('name') or c.get('id')) for c in crops.get('crops',[]) if isinstance(c,dict)}
    evidence['regional_crop_tradition'] = [crop_names.get(str(c),str(c)) for c in (centre or {}).get('founder_crops',[])][:64]
    biome = str(evidence.get('biome') or '').lower()
    landscape = 'tundra' if any(k in biome for k in ('tundra','boreal','polar','ice','alpine')) else 'desert' if 'desert' in biome else 'tropical' if any(k in biome for k in ('tropical','rainforest','mangrove')) else 'steppe' if any(k in biome for k in ('steppe','savanna','grassland')) else 'temperate'
    population = _number(site.get('population'))
    population_source = 'saved settlement population' if population is not None and population>0 else 'design estimate from settlement tier'
    if population is None or population<=0:
        population = {'Capital':12000,'Regional centre':3000,'Town':800,'Village':250}.get(site['tier'],600)
    if population>200000:population_source += '; capped at the 200,000-person local planner limit'
    population = max(1,min(200000,int(population)))
    annual = evidence['temp_annual']
    temp = evidence['season_temperature_c'] if evidence['season_temperature_c'] is not None else annual
    farm = evidence['farming_potential']
    farming_source = 'saved farming potential'
    if farm is None:
        farming_source = 'design estimate from climate; no saved farming potential'
        rain = evidence['precip_annual']
        farm = max(0,min(1,(rain if rain is not None else 600)/1000)) * (.2 if annual is not None and annual<0 else .75)
    soil_factor = (0.55+0.45*max(0,min(1,evidence['soil_fertility']))) if evidence['soil_fertility'] is not None else 1
    rock_factor = (1-0.7*max(0,min(1,evidence['soil_rockiness']))) if evidence['soil_rockiness'] is not None else 1
    farm *= soil_factor*rock_factor
    farming_source += '; local design scaled by available soil fertility, rockiness and regional relief'
    canopy = evidence['canopy']
    forest = max(0,min(1,canopy)) if canopy is not None else (.65 if 'forest' in biome else .12)
    relief = evidence['regional_relief_m'] or 0
    seed = int.from_bytes(hashlib.sha256(f"{config.get('seed',0)}:{settlement_id}".encode()).digest()[:4],'big')%2147483648
    shape, layout = layout_suggestion(seed, population, evidence)
    design = {'forest_fraction':forest,'farm_fraction':max(0,min(1,farm))*(.45 if relief>500 else 1), 'farming_basis':farming_source,'layout_basis':'Seeded local design; rough terrain and river evidence favour elongated growth, while planned grids remain one option','orientation_rad':(evidence.get('uphill_angle_rad') or 0)+math.pi/2 if relief>300 else 0,'season_temperature_c':temp,'crop_candidates':evidence['regional_crop_tradition'],'illustrate_river':False}
    context = {'version':1,'source':{'world_id':world_id,'world_name':manifest.get('name') or summary.get('world_name'),'world_created_at':manifest.get('created_at'),'revision':manifest.get('active_revision'),'settlement_id':settlement_id,'settlement_name':site['name'],'row':row,'col':col,'lat':lat,'lon':lon,'archive_sha256':digest,'captured_at':datetime.now(timezone.utc).isoformat()},'season':season,'evidence':evidence,'missing_fields':missing,'design':design,'population_basis':population_source,'scope':'Saved regional grid evidence; local street positions, crop planting and shore outlines are design choices, not a site survey.'}
    recipe = {'version':1,'engine':'auto','seed':seed,'layout':layout,'shape':shape,'worldContext':context,'settlement':{'name':site['name'][:80],'population':population,'biome':landscape,'walls':site['tier'] in ('Capital','Regional centre'),'temple':True,'capital':site['tier']=='Capital','citadel':site['tier']=='Capital','plaza':True,'trade':bool(site.get('port')),'port':False,'roadBearings':roads}}
    if evidence['elevation'] is not None:recipe['settlement']['elevation']=evidence['elevation']
    if temp is not None:recipe['settlement']['temperature']=temp
    if _snapshot(folder)!=snapshot:raise ValueError('The world metadata changed during sampling. Review it again.')
    context['source']['metadata_sha256']=hashlib.sha256(repr(sorted(snapshot.items())).encode()).hexdigest()
    return {'version':1,'settlement':{key:site.get(key) for key in ('id','name','tier')},'context':context,'recipe':recipe}
