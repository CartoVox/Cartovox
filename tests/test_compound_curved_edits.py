"""Split, Remove, Boolean and clipping copies of curved compound rings."""
import copy
import json
import math
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from world import map_clips, map_curves, map_objects, render_studio as rs
from test_render_studio import world
from test_map_objects import item
from test_boolean_shapes import rect
from test_compound_booleans import validate_js, module_call
from test_compound_ring_handles import run, curved

ROOT = Path(__file__).resolve().parents[1]


def ring(radius, count, clockwise=False):
    points = [[radius*math.cos(2*math.pi*i/count), radius*math.sin(2*math.pi*i/count)] for i in range(count)]
    return points[::-1] if clockwise else points


def donut(count=8, **values):
    """A smoothed shell with a smoothed hole: every ring is curved."""
    value = item(kind='polygon', points=[], rings=[ring(.8, count), ring(.3, count, True)], **values)
    result = run(value, 'api.curveRing(value,0);api.curveRing(value,1);')
    assert not result['error']
    return result['value']


def cubic(c, t):
    c = np.asarray(c, dtype=float)
    u = 1-t
    return u**3*c[0]+3*u*u*t*c[1]+3*u*t*t*c[2]+t**3*c[3]


def segment(value, k, i):
    r, h = value['rings'][k], value['ring_handles'][k]
    j = (i+1) % len(r)
    return [r[i], h[i][1], h[j][0], r[j]]


def readers_agree(value):
    assert map_objects.clean_objects([value]) == validate_js([value])['result'] == [value]


def clip_geometry(value, height=750):
    script = ("const c=require('./web/render-clips.js'),t=require('./web/render-transforms.js'),v=JSON.parse(process.argv[1]);"
              f"try{{console.log(JSON.stringify({{result:c.geometryOf(v,()=>[],t.toSheet,{height},null)}}));}}catch(e){{console.log(JSON.stringify({{error:e.message}}));}}")
    return json.loads(subprocess.run(['node', '-e', script, json.dumps(value)], cwd=ROOT, capture_output=True, text=True, check=True).stdout)


def distance_to_polyline(points, polyline, closed=True):
    a = np.asarray(polyline, dtype=float)
    b = np.roll(a, -1, axis=0) if closed else a[1:]
    a = a if closed else a[:-1]
    d = b-a
    result = []
    for p in np.asarray(points, dtype=float):
        t = np.clip(((p-a)*d).sum(1)/np.maximum((d*d).sum(1), 1e-300), 0, 1)
        result.append(np.min(np.hypot(*(a+d*t[:, None]-p).T)))
    return np.asarray(result)


@pytest.mark.parametrize('k,index', [(0, 0), (0, 7), (1, 3)])
def test_curved_split_is_exact_de_casteljau_and_remove_restores_it(k, index):
    before = donut(angle=31, aspect=1.3, flip=True, shear_x=12)
    result = run(before, f'api.splitRing(value,{k},{index});')
    assert not result['error']
    split = result['value']
    n = len(before['rings'][k])
    assert len(split['rings'][k]) == len(split['ring_handles'][k]) == n+1
    # Both halves trace the original segment exactly.
    original = segment(before, k, index)
    for t in np.linspace(0, 1, 33):
        np.testing.assert_allclose(cubic(segment(split, k, index), t), cubic(original, t/2), atol=1e-15)
        np.testing.assert_allclose(cubic(segment(split, k, index+1), t), cubic(original, .5+t/2), atol=1e-15)
    other = 1-k
    assert split['rings'][other] == before['rings'][other] and split['ring_handles'][other] == before['ring_handles'][other]
    readers_agree(split)
    restored = run(split, f'api.removeRingAnchor(value,{k},{index+1});')
    assert not restored['error'] and restored['value']['rings'] == before['rings']
    np.testing.assert_allclose(restored['value']['ring_handles'][k], before['ring_handles'][k], atol=1e-15)


def test_straight_ring_in_a_curved_compound_splits_at_its_midpoint_and_links_follow():
    value = curved()
    value['ring_linked_handles'] = [[], [True, False, False, True], [], []]
    straight = run(value, 'api.splitRing(value,2,1);')['value']
    p, q = value['rings'][2][1], value['rings'][2][2]
    assert straight['rings'][2][2] == [x+(y-x)*.5 for x, y in zip(p, q)] and straight['ring_handles'][2] == []
    readers_agree(straight)
    linked = run(value, 'api.splitRing(value,1,3);')['value']
    assert linked['ring_linked_handles'][1] == [True, False, False, True, False]
    removed = run(linked, 'api.removeRingAnchor(value,1,0);')['value']
    assert removed['ring_linked_handles'][1] == [False, False, True, False]
    readers_agree(removed)


def test_removing_a_curved_anchor_fits_one_cubic_close_to_the_two_it_replaces():
    for count, worst in [(8, .01), (12, .003)]:
        before = donut(count)
        result = run(before, 'api.removeRingAnchor(value,0,2);')
        assert not result['error']
        after = result['value']
        assert after['rings'][0] == before['rings'][0][:2]+before['rings'][0][3:]
        readers_agree(after)
        replaced = np.concatenate([[cubic(segment(before, 0, i), t) for t in np.linspace(0, 1, 65)] for i in (1, 2)])
        fitted = [cubic(segment(after, 0, 1), t) for t in np.linspace(0, 1, 513)]
        assert distance_to_polyline(replaced, fitted, closed=False).max() < worst
        # The neighbours keep their tangent directions.
        for anchor, side, old in [(1, 1, 1), (2, 0, 3)]:
            a = np.subtract(after['ring_handles'][0][anchor][side], after['rings'][0][anchor])
            b = np.subtract(before['ring_handles'][0][old][side], before['rings'][0][old])
            assert a[0]*b[1]-a[1]*b[0] == pytest.approx(0, abs=1e-12) and a @ b > 0


def test_curved_split_and_remove_keep_size_topology_and_budget_refusals():
    triangle = item(kind='polygon', points=[], rings=[ring(.8, 3)])
    triangle = run(triangle, 'api.curveRing(value,0);')['value']
    result = run(triangle, 'api.removeRingAnchor(value,0,0);')
    assert 'three anchors' in result['error'] and result['value'] == triangle
    # A shell corner removed across its island is refused, nothing changed.
    value = curved()
    result = run(value, 'api.removeRingAnchor(value,0,1);')
    assert 'cannot cross or touch' in result['error'] and result['value'] == value
    full = item(kind='polygon', points=[], rings=[ring(.9, 64)])
    full = run(full, 'api.curveRing(value,0);')['value']
    result = run(full, 'api.splitRing(value,0,0);')
    assert '64' in result['error'] and result['value'] == full
    for action in ['splitRing', 'removeRingAnchor']:
        result = run(full, f'api.{action}(value,1,0);')
        assert 'existing ring anchor' in result['error'] and result['value'] == full


def test_flattening_stays_on_the_curve_within_a_quarter_unit_and_straight_handles_stay_one_edge():
    value = donut(angle=17, shear_y=-9)
    script = ("const c=require('./web/render-curves.js'),t=require('./web/render-transforms.js'),v=JSON.parse(process.argv[1]);"
              "const at=p=>{const q=t.toSheet(v,p,750);return [q.x,q.y];};"
              "console.log(JSON.stringify({flat:c.flattenRings(v.rings,v.ring_handles,at),rings:v.rings.map(r=>r.map(at)),handles:v.ring_handles.map(h=>h.map(p=>p.map(at)))}));")
    out = json.loads(subprocess.run(['node', '-e', script, json.dumps(value)], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    for flat, points, handles in zip(out['flat'], out['rings'], out['handles']):
        # The renderer's own cubic, traced far finer than the tolerance.
        dense = map_curves.flatten(points, handles, True, tolerance=1e-4)
        assert flat[0] == points[0] and len(flat) < 256
        assert distance_to_polyline(flat, dense).max() < 1e-3
        assert distance_to_polyline(dense, flat).max() <= .25
    square = [[0, 0], [100, 0], [100, 100], [0, 100]]
    collapsed = module_call('render-curves.js', 'flatten', square, [[p, p] for p in square], True)['result']
    assert collapsed == square+[square[0]]


def test_boolean_of_a_curved_compound_is_straight_edged_and_both_readers_agree():
    value = donut(size=30)
    other = item(id='cut', kind='polygon', size=30, x=70, points=rect(-1, -1, 2, 2))
    result = module_call('render-curves.js', 'booleanObjects', [value, other], 'subtract', 750)
    assert not result.get('error'), result
    shapes = result['result']
    assert len(shapes) == 1 and not shapes[0].get('ring_handles') and shapes[0]['handles'] == []
    assert len(shapes[0]['rings']) == 2 and all(len(r) > 20 for r in shapes[0]['rings'])
    readers_agree(shapes[0])
    # Intersection with a square inside the hole is empty, as it is for straight rings.
    hole = item(id='hole', kind='polygon', size=3, x=50, points=rect(-1, -1, 2, 2))
    assert 'empty' in module_call('render-curves.js', 'booleanObjects', [value, hole], 'intersection', 750)['error']


def test_clipping_copy_of_a_curved_compound_is_straight_and_validated_by_both_readers():
    value = donut(size=30, angle=17)
    result = clip_geometry(value)
    assert not result.get('error'), result
    rings = result['result']['rings']
    assert len(rings) == 2 and all(20 < len(r) <= 256 for r in rings)
    mask = {'id': 'window', 'name': 'Curved window', **result['result']}
    assert map_clips.clean_clip_masks([mask]) == module_call('render-clips.js', 'validate', [mask])['result'] == [mask]
    straight = item(kind='polygon', points=[], rings=[rect(-.9, -.9, 1.8, 1.8), rect(-.3, -.3, .6, .6)], size=30)
    expected = [[[p['x']/10, p['y']*100/750] for p in (module_call('render-transforms.js', 'toSheet', straight, q, 750)['result'] for q in r)]
                for r in straight['rings']]
    assert clip_geometry(straight)['result'] == {'rings': expected}
    # A ring that would need more than 256 straight points is refused plainly.
    script = ("const c=require('./web/render-curves.js'),v=JSON.parse(process.argv[1]);"
              "try{c.flattenRings(v.rings,v.ring_handles,p=>[p[0]*1e5,p[1]*1e5]);}catch(e){console.log(JSON.stringify(e.message));}")
    message = json.loads(subprocess.run(['node', '-e', script, json.dumps(value)], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    assert message.startswith("Tracing ring 1's curves as straight edges needs more than 256 points.")


def test_split_curve_renders_as_before_and_its_svg_gains_one_cubic(world, tmp_path):
    before = donut(size=30, fill='#ff0000', stroke='#ff0000', opacity=.4, angle=17, shear_x=8)
    after = run(before, 'api.splitRing(value,0,3);')['value']
    first = rs.render(world, str(tmp_path/'before'), resolution=512, layers=['objects'], appearance={'objects': [before]})
    second = rs.render(world, str(tmp_path/'after'), resolution=512, layers=['objects'], appearance={'objects': [after]})
    a = np.asarray(rs.flatten(first, str(tmp_path/'before')), dtype=int)
    b = np.asarray(rs.flatten(second, str(tmp_path/'after')), dtype=int)
    # The renderer halves the same curve the same way: identical pixels.
    np.testing.assert_array_equal(a, b)
    count = [ET.parse(tmp_path/name/'objects.svg').findall('.//{http://www.w3.org/2000/svg}path')[0].get('d').count('C ') for name in ['before', 'after']]
    assert count == [16, 17]
