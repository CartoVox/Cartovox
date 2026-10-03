"""Authored transport keeps identity, kind and alignment across scale changes."""
import base64
import json
from uuid import uuid4

import numpy as np
import pytest

from world import regional_refinement as rr
from world import regional_refinement_places as places
from world.settlement_context import settlement_context
from tests.professionalization_world import build_professionalization_world
from tests.test_settlement_context import town_metres, add_features
from tests.test_settlement_inherited_geometry import generate, node


def route(category, kind, line, id='route'):
    return {'id': id, 'name': id, 'category': category, 'kind': kind,
            'endpoints': ['C1', 's1'], 'segments': [line]}


def test_route_crossing_window_between_vertices_and_date_line():
    routes = [route('railways', 'branch', [[-10, 0], [10, 0]], 'rail'),
              route('roads', 'causeway', [[0, -10], [0, 10]], 'causeway'),
              route('roads', 'footpath', [[-10, 8], [10, 8]], 'outside'),
              route('sea_lanes', 'sea_lane', [[-10, 0], [10, 0]], 'ship')]
    near = rr.roads_near({'routes': routes}, [-1, 1, -1, 1])
    assert {r['id'] for r in near} == {'rail', 'causeway'}
    assert near[0]['category'] == 'railways' and near[0]['kind'] == 'branch'
    dateline = route('railways', 'mainline', [[178, 0], [-178, 0]])
    assert rr.roads_near({'routes': [dateline]}, [-1, 1, 179, 181])
    assert not rr.roads_near({'routes': [dateline]}, [-1, 1, -1, 1])


def test_refined_railway_keeps_alignment_over_costly_ground_and_moved_town(monkeypatch):
    def must_not_reroute(*args):
        raise AssertionError('An authored railway must not use the road solver')
    monkeypatch.setattr(places, '_shortest_path', must_not_reroute)
    window = {'factor': 4, 'row0': 86, 'row1': 94, 'col0': 176, 'col1': 184, 'dlat': 1, 'dlon': 1}
    shape = (32, 32)
    line = [[-5, 1], [0, 2], [5, 1]]
    saved = {'id': 'rail', 'name': 'Rail', 'category': 'railways', 'kind': 'mainline',
             'lines': [line], 'endpoints': ['C1', 's1']}
    result = places.refine_roads([saved], window, np.full(shape, 5000.), np.ones(shape, bool),
        np.ones(shape, bool), np.zeros(shape, bool), 10., np.full(32, 10.),
        {'C1': {'lon': -2, 'lat': 0, 'from_lon': -5, 'from_lat': 1}})
    assert len(result) == 1
    rail = result[0]
    assert rail['id'] == 'rail' and rail['kind'] == 'mainline'
    assert rail['category'] == 'railways' and rail['world_line_kept'] is True
    assert rail['max_offset_km'] == 0 and [0., 2.] in rail['coordinates']
    assert [-2., 0.] not in rail['coordinates'], 'a nearby relocated town cannot pull the line'
    assert rail['from'] == 'rim' and rail['to'] == 'rim'


def feature(world, kind, line, id, type='Road', endpoints=()):
    at = town_metres(world)
    return {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [at(*p) for p in line]},
            'properties': {'type': type, 'route_class': kind, 'id': id, 'name': id, 'endpoints': list(endpoints)}}


@pytest.mark.parametrize('kind', ['royal', 'cart', 'pass', 'causeway', 'footpath', 'old'])
def test_kind_survives_town_evidence_recipe_drawing_and_export(tmp_path, kind):
    world = build_professionalization_world(tmp_path)
    add_features(world, [feature(world, kind, [(0, 0), (20000, 1000)], 'authored-road', endpoints=['C1', 's1'])])
    data = settlement_context(str(world), world.name, 'C1')
    records = [r for r in data['recipe']['settlement']['roadBearings'] if r.get('route_id') == 'authored-road']
    assert records and all(r['kind'] == kind for r in records)
    assert any(r['kind'] == kind for r in data['context']['evidence']['surroundings']['roads'])
    out = generate(data['recipe'], "{kinds:r.source.geojson.features.filter(f=>f.properties.route_id==='authored-road').map(f=>f.properties.class),svg:r.source.svg}")
    assert kind in out['kinds']
    if kind in ('footpath', 'old', 'pass'):
        assert 'stroke-dasharray' in out['svg']


def test_railway_uses_authored_line_no_spur_station_or_street_and_survives_backup(tmp_path, monkeypatch):
    from world import scene_projects as scenes, settlement_source as source
    from tests.test_settlement_source import picture
    world = build_professionalization_world(tmp_path)
    add_features(world, [feature(world, 'mainline', [(-20000, 200), (20000, 200)], 'rail', type='Railway'),
                         feature(world, 'branch', [(-20000, -9000), (20000, -9000)], 'nearby', type='Railway')])
    data = settlement_context(str(world), world.name, 'C1')
    report = data['context']['evidence']['surroundings']['roads']
    assert any(r['route_id'] == 'rail' and r['arrives'] == 'passes through' for r in report)
    assert any(r['route_id'] == 'nearby' and r['arrives'] == 'passes nearby' for r in report)
    out = generate(data['recipe'], "{source:r.source,features,box}")
    rails = [f for f in out['features'] if f['properties']['kind'] == 'railway']
    assert rails and all(f['properties']['route_id'] == 'rail' for f in rails)
    assert all(abs(p[1] - 200) < 1 for f in rails for p in f['geometry']['coordinates'])
    assert all(f['properties']['kind'] != 'station' for f in out['features'])
    assert not any(f['properties']['kind'] == 'road' and f['properties'].get('route_id') in ('rail', 'nearby') for f in out['features'])
    assert 'data-railway="mainline"' in out['source']['svg']
    # Reopening source redraws the same saved geometry, without regenerating it.
    scene = {'format':'cartovox-settlement-scene', 'version':1, 'name':'Rail town', 'recipe':data['recipe'],
             'bounds':dict(zip(('x','y','width','height'),out['box'])), 'features':out['features']}
    scene_path = tmp_path / 'saved-scene.json'
    scene_path.write_text(json.dumps(scene), encoding='utf-8')
    redraw = node("const {renderScene}=await import('./web/cartovox-settlement.js');const fs=await import('node:fs');"
                  + "console.log(JSON.stringify(renderScene(JSON.parse(fs.readFileSync("
                  + json.dumps(str(scene_path)) + ",'utf8')))));")
    assert 'data-railway="mainline"' in redraw
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path / 'library'))
    item = scenes.create('Rail town', settlement_source=out['source'], image=picture(), request_id=uuid4().hex)
    archive = scenes.export_backup(item['id'])
    restored = scenes.import_backup(base64.b64encode(archive).decode())
    assert source.read(scenes.resolve(restored['id'])) == out['source']
