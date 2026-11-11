"""A town built from a saved world keeps the world's river where it runs and meets its roads.

Delta V6 tester findings: Settlement Studio reported water at 0 km while the world's river
ran 3.37 km east of the town's recorded centre, drew a river of its own through the town,
and its roads met the regional network nowhere, the nearest gap about 54 km.
"""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.professionalization_world import build_professionalization_world
from tests.test_settlement_context import add_features, river_reach, town_metres
from settlement_world_fixtures import inland_site, south_coast
from world.settlement_context import settlement_context

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def node(code):
    if not NODE:
        pytest.skip('Node is required for the settlement engine')
    proc = subprocess.run([NODE, '--input-type=module', '-e', code], cwd=ROOT, text=True, capture_output=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def generate(recipe, extract):
    return node("const {generate}=await import('./web/cartovox-settlement.js');const r=generate("
                + json.dumps(recipe) + ");const features=r.semantic.features;"
                + "const box=r.source.svg.match(/viewBox=\"([^\"]+)\"/)[1].split(' ').map(Number);"
                + "console.log(JSON.stringify(" + extract + "));")


def gap(p, line):
    best = math.inf
    for a, b in zip(line, line[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def test_course_frame_and_path_exit():
    out = node("""
const {courseFrame}=await import('./web/cartovox-settlement-site.js');
const {pathExit}=await import('./web/cartovox-settlement.js');
const f=courseFrame([[-5000,300],[5000,300]]);
const bend=courseFrame([[-5000,0],[0,0],[0,5000]]);
console.log(JSON.stringify({offset:f.offset,on:f.map(250,0),across:f.map(0,-300),angle:f.angle(0),
 corner:bend.map(0,0),before:bend.map(-1000,0),after:bend.map(1000,0),
 exit:pathExit([[0,0],[-5000,-1000]],1000),spur:pathExit([[0,-9000]],1000),stays:pathExit([[0,0],[100,100]],1000)}));""")
    # The town's centre stands 300 m north of an eastward course: to the left of the flow
    # as drawn, so a negative offset; the frame maps local x along the course.
    assert out['offset'] == -300 and out['on'] == [250, 300] and out['across'] == [0, 0]
    assert abs(out['angle']) < 1e-12
    assert out['corner'] == [0, 0] and out['before'] == [-1000, 0] and out['after'] == [0, 1000]
    assert out['exit'] == [-1000, -200] and out['spur'] == [0, -1000] and out['stays'] is None


def test_a_river_beyond_the_sheet_is_reported_at_its_true_distance_and_not_drawn(tmp_path):
    world = build_professionalization_world(tmp_path)
    inland_site(world)
    add_features(world, [river_reach(world, [(3400, -30000), (3400, 30000)], discharge=150)])
    far = settlement_context(str(world), world.name, 'C1')
    report = far['context']['evidence']['surroundings']['river']
    assert report['distance_km'] == 3.4 and report['direction'] == 'east' and report['on_sheet'] is False
    assert far['context']['evidence']['nearest_surface_water']['river']['distance_km'] == 3.4
    water = far['recipe']['waterSystem']
    assert water['surface'] == 'none' and 'course' not in water
    assert 'Nearest river 3.4 km east: beyond the sheet, so not drawn on it.' in water['notes']
    rivers = generate(far['recipe'], "features.filter(f=>f.properties.water_kind==='river').length")
    assert rivers == 0, 'no river invented through the middle'


def test_a_river_town_stands_on_its_drawn_meandering_river(tmp_path):
    # The world records the town in a river cell, and the map draws that river meandering
    # across the cell: its nearest bend 3.4 km east of the cell's centre, beyond the sheet.
    # The town stands on that line, on its own bank, and its sheet draws the river there.
    import numpy as np
    world = build_professionalization_world(tmp_path)
    row, col = inland_site(world)
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    fields['is_river'][row, col] = True
    np.savez_compressed(path, **fields)
    bend = [(4600 - 1200 * math.cos(2 * math.pi * y / 8000), y) for y in range(-30000, 30001, 100)]
    add_features(world, [river_reach(world, bend, discharge=150)])
    result = settlement_context(str(world), world.name, 'C1')
    evidence, water = result['context']['evidence'], result['recipe']['waterSystem']
    bank = 4 * 150 ** .5 / 2
    moved = evidence['centre_on_river']
    assert abs(moved['moved_m'] - (3400 - bank)) < 2 and moved['bearing_deg'] == 90
    source = result['context']['source']
    assert (source['lat'], source['lon']) != (moved['recorded_lat'], moved['recorded_lon'])
    report = evidence['surroundings']['river']
    assert report['on_sheet'] and abs(report['distance_km'] * 1000 - bank) < 10
    assert water['surface'] == 'river' and abs(water['bearingDeg'] - 180) < 3, 'along the bend, downstream south'
    assert gap((0, 0), water['course']) < bank + 2, 'the course runs past the town at its bank'
    out = generate(result['recipe'], "features.filter(f=>f.properties.water_kind==='river').map(f=>f.properties)")
    assert len(out) == 1 and out[0]['source_basis'] == 'world course'
    assert out[0]['distance_m'] < bank + 2


def test_a_river_on_the_sheet_runs_along_the_worlds_own_course(tmp_path):
    world = build_professionalization_world(tmp_path)
    inland_site(world)
    add_features(world, [river_reach(world, [(400, -30000), (400, 30000)], discharge=150)])
    near = settlement_context(str(world), world.name, 'C1')
    water = near['recipe']['waterSystem']
    assert water['surface'] == 'river' and water['bearingDeg'] == 180
    assert all(abs(x - 400) < 1 for x, _y in water['course'])
    out = generate(near['recipe'], "{box,rivers:features.filter(f=>f.properties.water_kind==='river').map(f=>({ring:f.geometry.coordinates[0],w:f.properties.width_m,basis:f.properties.source_basis}))}")
    assert len(out['rivers']) == 1 and out['rivers'][0]['basis'] == 'world course'
    x0, y0, w, h = out['box']
    river = out['rivers'][0]
    banks = [abs(p[0] - 400) - river['w'] / 2 for p in river['ring'] if x0 <= p[0] <= x0 + w and y0 <= p[1] <= y0 + h]
    assert banks and max(banks) < 100, 'the channel bends about the world line, never far from it'
    assert sorted(banks)[len(banks) // 2] < 60


def test_a_port_whose_coast_is_26_km_off_keeps_its_harbour_on_the_coasts_side(tmp_path):
    # The world draws a coast between cell centres, often tens of kilometres from a port's
    # recorded centre. The port keeps its sea and harbour, drawn toward the real coast.
    world = build_professionalization_world(tmp_path)
    # Sea one cell south; ground at 10 m meets a sea floor at -297 m 26 km south of the town.
    south_coast(world)
    summary = json.loads((world / 'world_summary.json').read_text())
    summary.setdefault('names', {})['ocean_sites'] = [{'row': 13, 'col': 8, 'name': 'Gull Bay'}]
    (world / 'world_summary.json').write_text(json.dumps(summary))
    result = settlement_context(str(world), world.name, 'C1')
    assert result['recipe']['waterSystem']['waterName'] == 'Gull Bay', 'the bay is found on the world grid'
    report = result['context']['evidence']['surroundings']['coast']
    assert report['kept'] and report['direction'] == 'south' and abs(report['distance_km'] - 26) < .5
    water = result['recipe']['waterSystem']
    assert water['surface'] == 'coast' and abs(water['bearingDeg'] - 180) < 1 and 'shoreDistanceM' not in water
    assert result['recipe']['settlement']['port'] is True
    out = generate(result['recipe'], "{sea:features.filter(f=>f.properties.water_kind==='coast').map(f=>f.geometry.coordinates[0]),piers:features.filter(f=>f.properties.role==='pier').map(f=>f.geometry.coordinates[0])}")
    assert out['sea'] and out['piers'], 'the port keeps its sea and harbour'
    mean = lambda ring, k: sum(p[k] for p in ring) / len(ring)
    assert all(mean(ring, 1) > abs(mean(ring, 0)) for ring in out['sea']), 'the sea lies south'
    assert all(mean(pier, 1) > 0 for pier in out['piers']), 'the piers run out on the south side'


def test_a_world_road_ending_at_the_town_leaves_it_where_the_world_road_runs(tmp_path):
    world = build_professionalization_world(tmp_path)
    inland_site(world)
    path = world / 'world_features.geojson'
    saved = json.loads(path.read_text())
    at = town_metres(world)
    # The saved end is the coarse route grid's block centre, 53 km north-west of the town.
    saved['features'] = [f for f in saved['features'] if (f.get('geometry') or {}).get('type') != 'LineString'] + [{
        'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [at(-37500, -37500), at(-137500, -37500)]},
        'properties': {'id': 'road_1', 'type': 'Road', 'name': 'Westhaven–Eastmere road', 'endpoints': ['C1', 's1']}}]
    path.write_text(json.dumps(saved))
    result = settlement_context(str(world), world.name, 'C1')
    report = result['context']['evidence']['surroundings']['roads']
    assert report[0]['arrives'] == 'ends here' and abs(report[0]['joined_gap_km'] - 53.0) < .2
    roads = [r for r in result['recipe']['settlement']['roadBearings'] if r.get('basis') == 'world road']
    assert len(roads) == 1 and roads[0]['path'][0] == [0.0, 0.0]
    out = generate(result['recipe'], "{box,roads:features.filter(f=>f.properties.kind==='road'&&f.properties.route_id==='road_1').map(f=>({points:f.geometry.coordinates,path:'path' in f.properties}))}")
    x0, y0, w, _h = out['box']
    assert len(out['roads']) == 1 and not out['roads'][0]['path'], 'the line is not copied onto the feature'
    end = max((out['roads'][0]['points'][0], out['roads'][0]['points'][-1]), key=lambda p: math.hypot(*p))
    # The town's road leaves the sheet on the world's road, at the sheet's edge.
    assert gap(end, [(0, 0), (-137500, -37500)]) < 1
    assert abs(max(abs(end[0]), abs(end[1])) - (-x0) * .99 / 1.0) < (-x0) * .05


def test_a_port_the_world_records_keeps_its_harbour_however_far_its_coast(tmp_path):
    # The world records Eastmere as a (sea) port, but no sea cell touches its own: the sea
    # is three cells west. It keeps its sea and harbour, drawn toward that coast.
    import numpy as np
    world = build_professionalization_world(tmp_path)
    inland_site(world, 's1', keep_port=True)
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    fields['land'][12, 25] = False
    fields['elevation'][12, 25] = -500
    np.savez_compressed(path, **fields)
    result = settlement_context(str(world), world.name, 's1')
    assert result['context']['evidence']['shore'] is None, 'no sea touches the town'
    report = result['context']['evidence']['surroundings']['coast']
    assert report['kept'] and report['direction'] == 'west'
    assert result['recipe']['waterSystem']['surface'] == 'coast' and abs(result['recipe']['waterSystem']['bearingDeg'] - 270) < 1
    assert result['recipe']['settlement']['port'] is True
    out = generate(result['recipe'], "{docks:features.filter(f=>f.properties.kind==='dock').map(f=>f.geometry.coordinates[0])}")
    assert out['docks'] and all(sum(p[0] for p in ring) < 0 for ring in out['docks']), 'the harbour is on the west side'


def test_a_river_port_keeps_its_river_and_builds_its_quays_there(tmp_path):
    # Westhaven is recorded as a river port. With the same sea three cells west it is still
    # a river town: its river is drawn on its own course and its docks are on the river.
    import numpy as np
    world = build_professionalization_world(tmp_path)
    inland_site(world, keep_port=True)
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    fields['land'][12, 5] = False
    fields['elevation'][12, 5] = -500
    np.savez_compressed(path, **fields)
    inland = settlement_context(str(world), world.name, 'C1')
    assert inland['recipe']['waterSystem']['surface'] == 'none' and not inland['recipe']['settlement']['port'], \
        'a river port takes no sea, and with no river on its sheet builds no harbour'
    add_features(world, [river_reach(world, [(400, -30000), (400, 30000)], discharge=150)])
    result = settlement_context(str(world), world.name, 'C1')
    water = result['recipe']['waterSystem']
    assert water['surface'] == 'river' and all(abs(x - 400) < 1 for x, _y in water['course'])
    assert result['recipe']['settlement']['port'] is True
    out = generate(result['recipe'], "{sea:features.filter(f=>f.properties.water_kind==='coast').length,docks:features.filter(f=>f.properties.kind==='dock').map(f=>f.geometry.coordinates[0])}")
    assert out['sea'] == 0 and out['docks'], 'quays on the river, no sea'
    assert all(abs(sum(p[0] for p in ring) / len(ring) - 400) < 200 for ring in out['docks']), 'the docks stand at the river'
