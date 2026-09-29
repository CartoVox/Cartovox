"""References in other projections, across the date line and warped through their control points."""
import base64
import copy
import io
import json
import math
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import map_reference as ref, reference_warp as warp, map_objects, map_documents as docs
from world import scene_projects as scenes, render_studio as rs
from test_map_reference import sample

NODE = shutil.which('node')
WEB = Path(__file__).resolve().parents[1] / 'web'


def node(script, value):
    result = subprocess.run(['node', '-e', "const assert=require('node:assert/strict'),warp=require(process.argv[1]+'/render-reference-warp.js'),"
                             "api=require(process.argv[1]+'/render-reference.js'),value=JSON.parse(process.argv[2]);" + script,
                             str(WEB), json.dumps(value)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout else None


needs_node = pytest.mark.skipif(not NODE, reason='node is required')


def drawn(projection, central=0.0, method='fit', lons=(-150, -60, 30, 120), lats=(-60, 0, 55),
          box=(-179.99, 179.99, -80, 80)):
    """A reference that really is a map in ``projection``: a 600-pixel image
    whose pixels are where that projection puts each place, with control
    points at a grid of known places read off the image."""
    lon0, lon1, lat0, lat1 = box
    corners = [warp.forward(projection, math.radians(warp.relative(lon, central)), math.radians(lat))
               for lon in (lon0, lon1, (lon0 + lon1) / 2) for lat in (lat0, lat1, 0)]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    # Whole pixels down, at the same scale as across: the image's own ratio is the calibration's.
    width, height = 600, max(8, math.ceil(600 * (bottom - top) / (right - left)))
    down = (right - left) * height / width
    points = []
    for lon in lons:
        for lat in lats:
            X, Y = warp.forward(projection, math.radians(warp.relative(lon, central)), math.radians(lat))
            points.append(dict(u=(X - left) / (right - left), v=(Y - top) / down, lat=lat, lon=lon))
    return (width, height), dict(version=2, method=method, projection=projection, central_lon=central, points=points)


def spec_for(size, calibration, picture=None):
    image = picture or Image.new('RGBA', size, (120, 140, 90, 255))
    out = io.BytesIO()
    image.save(out, format='PNG')
    value = dict(ref.DEFAULT, name='Scanned map', data=ref.PREFIX + base64.b64encode(out.getvalue()).decode(),
                 width=size[0], height=size[1], calibration=calibration)
    return value


@pytest.mark.parametrize('projection', warp.PROJECTIONS)
def test_every_projection_round_trips_and_is_straight_in_longitude(projection):
    for lat in (-84.5, -45, -10, 0, 12.5, 60, 84.9):
        for lon in (-179.5, -90, 0, 33.3, 179.9):
            x, y = warp.forward(projection, math.radians(lon), math.radians(lat))
            lam, phi = warp.inverse(projection, x, y)
            assert (math.degrees(lam), math.degrees(phi)) == (pytest.approx(lon, abs=1e-9), pytest.approx(lat, abs=1e-9))
    # x = λ·g(φ), y = h(φ): what lets a render compute a row once.
    g, h = warp.row(projection, math.radians(40))
    assert warp.forward(projection, 1.25, math.radians(40)) == (pytest.approx(warp.PLANE * 1.25 * g), pytest.approx(-warp.PLANE * h))


def test_known_projection_values():
    # Robinson's table at a row, Mollweide and Equal Earth at their poles.
    x, y = warp.forward('robinson', math.pi / 2, math.radians(45))
    assert (x / warp.PLANE, -y / warp.PLANE) == (pytest.approx(.8487 * .8962 * math.pi / 2), pytest.approx(1.3523 * .5571))
    assert -warp.forward('mollweide', 0, math.pi / 2)[1] / warp.PLANE == pytest.approx(math.sqrt(2))
    assert -warp.forward('equal-earth', 0, math.pi / 2)[1] / warp.PLANE == pytest.approx(1.3173627, abs=1e-6)
    assert warp.forward('mercator', 0, math.radians(86)) is None
    assert warp.inverse('mollweide', 3 * warp.PLANE, 0) is None  # outside the ellipse


@pytest.mark.parametrize('projection', warp.PROJECTIONS)
def test_a_map_in_its_own_projection_calibrates_with_no_miss(projection):
    size, calibration = drawn(projection)
    spec = spec_for(size, calibration)
    assert ref.clean(spec) == spec
    fit = ref.residuals(spec, calibration)
    assert fit['max_km'] < 1e-6 and len(fit['points']) == len(calibration['points'])
    m = warp.model(spec, calibration)
    for p in calibration['points']:
        u, v = warp.to_image(m, p['lon'], p['lat'])
        assert (u, v) == (pytest.approx(p['u'], abs=1e-9), pytest.approx(p['v'], abs=1e-9))
        lon, lat = warp.to_world(m, p['u'], p['v'])
        assert (lon, lat) == (pytest.approx(p['lon'], abs=1e-9), pytest.approx(p['lat'], abs=1e-9))


def test_the_same_map_read_as_plate_carree_misses_by_hundreds_of_km():
    size, calibration = drawn('mercator')
    spec = spec_for(size, calibration)
    wrong = dict(calibration, projection='plate-carree')
    assert ref.residuals(spec, wrong)['max_km'] > 500
    assert ref.residuals(spec, calibration)['max_km'] < 1e-6


def test_a_map_across_the_date_line_keeps_its_halves_together():
    # A Pacific map: 150°E to 150°W, centred on the date line.
    size, calibration = drawn('mercator', central=180, lons=(150, 165, -175, -160), lats=(-40, 0, 40),
                              box=(150, 210, -45, 45))
    spec = spec_for(size, calibration)
    assert ref.clean(spec) == spec and ref.residuals(spec, calibration)['max_km'] < 1e-6
    m = warp.model(spec, calibration)
    # The date line itself falls in the middle of the image, not at an edge.
    assert warp.to_image(m, 180, 0)[0] == pytest.approx(.5, abs=1e-9)
    assert warp.to_image(m, -179.999, 0)[0] == pytest.approx(.5, abs=1e-4)
    # Drawn on the sheet: both ends of the sheet show it, the middle does not.
    spec['export'], spec['opacity'] = True, 1
    image = np.asarray(ref.render(spec, 1000, 500, (1000, 500), (0, 0), {}))
    alpha = image[..., 3]
    assert alpha[250, 10] == 255 and alpha[250, 990] == 255 and alpha[250, 500] == 0
    # The plain calibration still refuses points 340 degrees apart.
    plain = dict(version=1, projection='plate-carree', points=[dict(u=.2, v=.5, lat=0, lon=170), dict(u=.8, v=.5, lat=0, lon=-170)])
    with pytest.raises(ValueError, match='date line'):
        ref.calibrated_transform(spec, plain)


def halton(i, base):
    out, f = 0.0, 1.0
    while i:
        f /= base
        out += f * (i % base)
        i //= base
    return out


def warped_points(n=6, bend=.04):
    """A hand-drawn map: the image is a Plate Carrée region bent by a smooth wobble."""
    points = []
    for i in range(n):
        u, v = .1 + .8 * halton(i + 1, 2), .1 + .8 * halton(i + 1, 3)
        lon = -60 + 120 * (u + bend * math.sin(3 * v))
        lat = 40 - 80 * (v + bend * math.cos(2 * u))
        points.append(dict(u=u, v=v, lat=lat, lon=lon))
    return points


def test_a_warp_passes_through_every_point_and_checks_each_against_the_others():
    calibration = dict(version=2, method='warp', projection='plate-carree', central_lon=0, points=warped_points(6))
    spec = spec_for((600, 400), calibration)
    assert ref.clean(spec) == spec
    m = warp.model(spec, calibration)
    for p in calibration['points']:
        assert warp.to_world(m, p['u'], p['v']) == (pytest.approx(p['lon'], abs=1e-7), pytest.approx(p['lat'], abs=1e-7))
        u, v = warp.to_image(m, p['lon'], p['lat'])
        assert (u, v) == (pytest.approx(p['u'], abs=1e-7), pytest.approx(p['v'], abs=1e-7))
    fit = ref.residuals(spec, calibration, 3000)
    # Leave one out: a smooth bend is predicted well, but not perfectly.
    assert all(d is not None and 0 < d < 400 for d in fit['points'])
    assert fit['max_km'] == max(fit['points']) and len(fit['predicted']) == 6
    # One landmark put in the wrong place stands out from the rest.
    bad = copy.deepcopy(calibration)
    bad['points'][2]['lat'] += 12
    worst = ref.residuals(spec, bad, 3000)
    assert worst['points'].index(worst['max_km']) == 2 and worst['max_km'] > 2 * sorted(worst['points'])[-2]
    # A fit of the same points cannot bend, so it misses where the warp does not.
    assert ref.residuals(spec, dict(calibration, method='fit'), 3000)['max_km'] > 0


@pytest.mark.parametrize('kind', ['three', 'too_many', 'line', 'same_image', 'same_world', 'meridian', 'projection',
                                  'method', 'mercator_pole', 'version', 'extra'])
def test_bad_calibrations_are_refused_in_both_runtimes(kind):
    calibration = dict(version=2, method='warp', projection='plate-carree', central_lon=0, points=warped_points(6))
    points = calibration['points']
    if kind == 'three':
        del points[3:]
    elif kind == 'too_many':
        points.extend(copy.deepcopy(points[0]) for _ in range(40))
    elif kind == 'line':
        for i, p in enumerate(points):
            p.update(u=.1 + .1 * i, v=.1 + .1 * i, lon=-50 + 10 * i, lat=40 - 10 * i)
    elif kind == 'same_image':
        points[1].update(u=points[0]['u'], v=points[0]['v'])
    elif kind == 'same_world':
        points[1].update(lat=points[0]['lat'], lon=points[0]['lon'])
    elif kind == 'meridian':
        calibration['central_lon'] = 181
    elif kind == 'projection':
        calibration['projection'] = 'gnomonic'
    elif kind == 'method':
        calibration['method'] = 'rubber'
    elif kind == 'mercator_pole':
        calibration['projection'] = 'mercator'
        points[0]['lat'] = 88
    elif kind == 'version':
        calibration['version'] = 3
    else:
        calibration['guess'] = True
    spec = spec_for((600, 400), calibration)
    with pytest.raises(ValueError):
        ref.clean(spec)
    if NODE:
        node('assert.throws(()=>api.validate(value));', spec)


@needs_node
@pytest.mark.parametrize('case', ['mercator', 'robinson', 'mollweide', 'equal-earth', 'sinusoidal', 'dateline', 'warp', 'warp_mercator'])
def test_python_and_browser_agree_to_1e_9(case):
    if case == 'dateline':
        size, calibration = drawn('plate-carree', central=175, lons=(150, 170, -170, -150), lats=(-30, 10, 50),
                                  box=(140, 220, -40, 60))
    elif case.startswith('warp'):
        size = (600, 400)
        calibration = dict(version=2, method='warp', projection='mercator' if case == 'warp_mercator' else 'plate-carree',
                           central_lon=10, points=warped_points(9))
    else:
        size, calibration = drawn(case)
        # Nudge one point so the least-squares misses are not all zero.
        calibration['points'][3]['lat'] += 1.5
    spec = spec_for(size, calibration)
    m = warp.model(spec, calibration)
    probes = [(lon, lat) for lon in (-170, -95.5, -20, 0, 44, 120, 179) for lat in (-70, -33, 0, 21, 65)]
    places = [(u, v) for u in (.05, .3, .5, .71, .95) for v in (.07, .5, .93)]
    expected = dict(
        image=[warp.to_image(m, lon, lat) for lon, lat in probes],
        world=[warp.to_world(m, u, v) for u, v in places],
        fit=ref.residuals(spec, calibration, 6371))
    got = node("""const m=warp.model(value.spec,value.spec.calibration);
    process.stdout.write(JSON.stringify({image:value.probes.map(([lon,lat])=>warp.toImage(m,lon,lat)),
      world:value.places.map(([u,v])=>warp.toWorld(m,u,v)),fit:api.residuals(value.spec,value.spec.calibration,6371),
      valid:api.validate(value.spec)===undefined}));""", dict(spec=spec, probes=probes, places=places))

    def same(a, b):
        if a is None or b is None:
            assert a is None and b is None
            return
        assert list(a) == pytest.approx(list(b), abs=1e-9)
    for a, b in zip(expected['image'], got['image']):
        same(a, b)
    for a, b in zip(expected['world'], got['world']):
        same(a, b)
    for a, b in zip(expected['fit']['points'], got['fit']['points']):
        assert (a is None) == (b is None) and (a is None or a == pytest.approx(b, abs=1e-9, rel=1e-9))
    assert expected['fit']['max_km'] == pytest.approx(got['fit']['max_km'], abs=1e-9, rel=1e-9)
    for a, b in zip(expected['fit']['predicted'], got['fit']['predicted']):
        same(a, b)


@needs_node
def test_the_browser_writes_the_plain_calibration_whenever_it_can():
    points = [dict(u=.25, v=.5, lat=0, lon=-45), dict(u=.75, v=.5, lat=0, lon=45)]
    got = node("""const spec={width:1200,height:600};process.stdout.write(JSON.stringify([
      api.calibration(value,{},spec),
      api.calibration(value,{projection:'mercator'},spec),
      api.calibration([{...value[0],lon:170},{...value[1],lon:-170}],{},spec),
      api.calibration(value,{method:'warp',central:12},spec),
      warp.centralMeridian([{lon:170},{lon:-170}]),
      api.calibration([{...value[0],lon:-110},{...value[1],lon:110}],{},spec)]));""", points)
    assert got[0] == dict(version=1, projection='plate-carree', points=points)
    assert got[1] == dict(version=2, method='fit', projection='mercator', central_lon=0, points=points)
    assert got[2]['version'] == 2 and abs(got[2]['central_lon']) == 180
    assert got[3]['central_lon'] == 12 and got[3]['method'] == 'warp'
    assert abs(got[4]) == 180
    # A whole-world map wider than half the world is still read from Greenwich, not turned over.
    assert got[5]['version'] == 2 and got[5]['central_lon'] == 0


def test_a_warped_render_matches_the_plain_drawing_of_the_same_place():
    """A Mercator picture of a coloured grid, calibrated as Mercator, lands
    on the sheet where a Plate Carrée drawing of the same grid does."""
    width, height = 720, 360
    size, calibration = drawn('mercator', lons=(-100, -30, 40, 110), box=(-120, 120, -70, 70))
    lon0, lon1, lat0, lat1 = -120, 120, -70, 70
    xs = [warp.forward('mercator', math.radians(lon), 0)[0] for lon in (lon0, lon1)]
    ys = [warp.forward('mercator', 0, math.radians(lat))[1] for lat in (lat1, lat0)]
    picture = Image.new('RGBA', size, (0, 0, 0, 0))
    pixels = picture.load()
    for j in range(size[1]):
        for i in range(size[0]):
            X = xs[0] + (i + .5) / size[0] * (xs[1] - xs[0])
            Y = ys[0] + (j + .5) / size[0] * (xs[1] - xs[0])  # square pixels, as drawn() reads them
            lam, phi = warp.inverse('mercator', X, Y)
            band = (int((math.degrees(lam) + 180) // 30) + int((math.degrees(phi) + 90) // 30)) % 2
            pixels[i, j] = (200, 60, 40, 255) if band else (40, 90, 200, 255)
    spec = spec_for(size, calibration, picture)
    spec.update(export=True, opacity=1)
    out = np.asarray(ref.render(spec, width, height, (width, height), (0, 0), {}))
    agree = total = 0
    for j in range(0, height, 3):
        for i in range(0, width, 3):
            lon, lat = (i + .5) / width * 360 - 180, 90 - (j + .5) / height * 180
            if not (lon0 + 2 < lon < lon1 - 2 and lat0 + 2 < lat < lat1 - 2):
                continue
            # Skip the grid lines themselves, where resampling blends colours.
            if min(abs(((lon + 180) % 30) - 15), abs(((lat + 90) % 30) - 15)) > 13:
                continue
            band = (int((lon + 180) // 30) + int((lat + 90) // 30)) % 2
            total += 1
            agree += (out[j, i, 0] > 120) == bool(band)
    assert total > 2000 and agree / total > .995
    # Outside the scanned region the sheet stays clear.
    assert out[5, 360, 3] == 0 and out[180, 5, 3] == 0


def test_a_warped_render_is_the_same_in_tiles_as_whole():
    calibration = dict(version=2, method='warp', projection='robinson', central_lon=-20, points=warped_points(7))
    picture = Image.new('RGBA', (300, 200), (0, 0, 0, 0))
    ImageDraw.Draw(picture).ellipse((20, 20, 280, 180), fill=(10, 120, 60, 255), outline=(0, 0, 0, 255), width=6)
    spec = spec_for((300, 200), calibration, picture)
    spec.update(export=True, opacity=.6)
    whole = np.asarray(ref.render(spec, 800, 400, (800, 400), (0, 0), {}))
    tiled = np.zeros_like(whole)
    cache = {}
    for y in range(0, 400, 128):
        for x in range(0, 800, 192):
            w, h = min(192, 800 - x), min(128, 400 - y)
            tiled[y:y + h, x:x + w] = np.asarray(ref.render(spec, 800, 400, (w, h), (x, y), cache))
    assert np.array_equal(whole, tiled) and whole[..., 3].max() == round(255 * .6)


def two(first, second):
    return dict(reference=first, extra_references=[second], objects=[], assets=[])


def test_several_references_draw_in_order_and_one_plain_reference_draws_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Two references')
    folder = scenes.resolve(scene['id'])
    red = dict(sample(64, 32), export=True, opacity=1, width_percent=60)
    blue_image = Image.new('RGBA', (32, 32), (20, 40, 220, 255))
    out = io.BytesIO()
    blue_image.save(out, format='PNG')
    blue = dict(ref.DEFAULT, name='Blue', data=ref.PREFIX + base64.b64encode(out.getvalue()).decode(), width=32, height=32,
                export=True, opacity=1, width_percent=20, locked=True)
    appearance = {'reference': red, 'objects': [], 'scene': {'space': 'local', 'canvas': 'square'}}
    plan = rs.plan(str(folder), resolution=512, layers=['objects'], appearance=appearance)
    tile = rs.tile_grid(512, 512, height=512)[0]
    one = rs.render_tile(None, plan, 'objects', tile)
    # The plain path is untouched: the same pixels as drawing the one reference alone.
    alone = np.asarray(ref.render(red, 512, 512, (512, 512), (0, 0), {}))
    assert np.array_equal(one, alone)
    appearance['extra_references'] = [blue]
    both = rs.render_tile(None, rs.plan(str(folder), resolution=512, layers=['objects'], appearance=appearance), 'objects', tile)
    assert tuple(both[256, 256][:3]) == (20, 40, 220)          # the second is drawn above the first
    assert np.array_equal(both[40:60, 40:60], one[40:60, 40:60])  # and the first still shows around it
    svg = ET.fromstring(map_objects.svg_document(dict(appearance, extra_references=[blue]), 512, 512))
    assert [node.attrib['id'] for node in svg.iter() if node.attrib.get('id', '').startswith('reference-map')] == ['reference-map', 'reference-map-2']
    # Hidden from export: only the other is drawn.
    appearance['extra_references'] = [dict(blue, export=False)]
    assert np.array_equal(rs.render_tile(None, rs.plan(str(folder), resolution=512, layers=['objects'], appearance=appearance), 'objects', tile), one)


def test_several_references_save_with_the_map_and_are_limited(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Reference stack')
    folder = scenes.resolve(scene['id'])
    value = docs.read_document(folder, 'composition')
    assert value['settings']['appearance']['extra_references'] == []
    first, second = sample(), dict(sample(40, 20), name='Second', locked=True)
    value['settings']['appearance'].update(reference=first, extra_references=[second])
    saved = docs.save_document(folder, value)
    assert len(list((folder / 'map_documents').glob('document-*.png'))) == 2
    again = docs.read_document(folder, 'composition', saved['revision'])['settings']['appearance']
    assert again['reference'] == first and again['extra_references'] == [second]
    restored = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    assert docs.read_document(scenes.resolve(restored['id']), 'composition')['settings']['appearance']['extra_references'] == [second]
    with pytest.raises(ValueError, match='at most 6'):
        ref.clean_list([sample()] * 6, first)
    with pytest.raises(ValueError, match='need a first'):
        ref.clean_list([sample()], None)
    with pytest.raises(ValueError):
        ref.clean(dict(sample(), locked='yes'))


@needs_node
def test_the_browser_validates_and_packs_several_references():
    first, second = sample(), dict(sample(40, 20), name='Second', locked=True)
    node("""assert.deepEqual(api.validateList([value.second],value.first),[value.second]);
    assert.throws(()=>api.validateList([value.second],null),/first one/);
    assert.throws(()=>api.validateList(Array(6).fill(value.second),value.first),/at most 6/);
    assert.throws(()=>api.validate({...value.second,locked:1}));
    const recipes=require(process.argv[1]+'/render-recipes.js');
    const store={recipes:[{settings:{appearance:{assets:[],reference:value.first,extra_references:[value.second,value.second]}}}],recent:[]};
    const packed=recipes.packStore(store);
    assert.equal(Object.keys(packed.art).length,2);
    assert.ok(!JSON.stringify(packed.store).includes('data:image/png'));
    assert.deepEqual(recipes.unpackStore(packed.store,packed.art),store);""", dict(first=first, second=second))


def test_a_warped_reference_exports_to_svg_already_drawn_on_the_sheet():
    size, calibration = drawn('mollweide')
    spec = spec_for(size, calibration)
    spec.update(export=True, opacity=.8)
    root = ET.fromstring(map_objects.svg_document(dict(reference=spec, objects=[], assets=[]), 1000, 500))
    image = root.find(".//*[@id='reference-map']")
    assert (image.attrib['x'], image.attrib['y'], image.attrib['width'], image.attrib['height']) == ('0', '0', '1000', '500')
    assert 'transform' not in image.attrib and image.attrib['opacity'] == '0.8'
    assert json.loads(root.find(".//*[@id='reference-geographic-calibration']").text) == calibration
    with Image.open(io.BytesIO(base64.b64decode(image.attrib['href'].split(',', 1)[1]))) as drawn_image:
        assert drawn_image.size == (1000, 500)
    # On a local scene the same reference keeps the placement it was calibrated from.
    local = ET.fromstring(map_objects.svg_document(dict(reference=spec, objects=[], assets=[], scene={'space': 'local'}), 1000, 500))
    assert local.find(".//*[@id='reference-map']").attrib['href'] == spec['data']


def test_a_fit_that_shrinks_the_map_to_a_point_is_refused_with_a_reason():
    # Four places laid mirror-wise: no scale and turn carries them, and the
    # best fit's scale is zero -- which used to divide by zero on the way back.
    points = [dict(u=.7, v=.5, lat=0, lon=20), dict(u=.3, v=.5, lat=0, lon=-20),
              dict(u=.5, v=.7, lat=20, lon=0), dict(u=.5, v=.3, lat=-20, lon=0)]
    calibration = dict(version=2, method='fit', projection='plate-carree', central_lon=0, points=points)
    with pytest.raises(ValueError, match='do not fit one scale and turn'):
        warp.model(dict(width=600, height=600), calibration)
    with pytest.raises(ValueError, match='do not fit one scale and turn'):
        ref.clean(spec_for((600, 600), calibration))
    # The same places laid the right way round still fit.
    for p in points:
        p['v'] = 1 - p['v']
    assert warp.model(dict(width=600, height=600), calibration)['scale'] > 0


@needs_node
def test_the_browser_refuses_the_mirrored_fit_the_server_refuses():
    points = [dict(u=.7, v=.5, lat=0, lon=20), dict(u=.3, v=.5, lat=0, lon=-20),
              dict(u=.5, v=.7, lat=20, lon=0), dict(u=.5, v=.3, lat=-20, lon=0)]
    calibration = dict(version=2, method='fit', projection='plate-carree', central_lon=0, points=points)
    node("assert.throws(()=>warp.model({width:600,height:600},value),/do not fit one scale and turn/);", calibration)
    for p in points:
        p['v'] = 1 - p['v']
    node("assert.ok(warp.model({width:600,height:600},value).scale>0);", calibration)
