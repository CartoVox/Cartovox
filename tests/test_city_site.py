"""The city site (world/city_site.py) and the city shape suite (tests/fixtures/city-shapes/).

The field a world's place offers a city is measured against its sources (§4 of
docs/design/city-builder-v15.md): the water mask's IoU against the source mask
resampled to the city grid, and the field's mean over every source cell it covers
against that cell. The shape suite draws the eight shapes as author terrain and checks
every rule the field and a stand-in footprint can answer; the engine's own rules are
listed in each fixture's ``checks.engine`` for when the footprint lands.
"""
import base64
import gzip
import json
import math
import time

import numpy as np
import pytest

from city_node import run
from tests.professionalization_world import build_professionalization_world
from tests.test_region_maps import small_levels  # noqa: F401  (a fixture)
from world import city_site as cs


def frame_layer(grid, source, cell_m, half_m, heights, sea, lake=None, rivers=()):
    """A source on the city's own frame: cells of ``cell_m`` over ``±half_m``."""
    n = int(round(2 * half_m / cell_m))
    xs = -half_m + (np.arange(n) + .5) * cell_m
    X, Y = np.meshgrid(xs, xs)
    wet_sea = sea(X, Y)
    wet_lake = lake(X, Y) if lake else np.zeros_like(wet_sea)
    h = np.where(wet_sea & ~wet_lake, -12.0, heights(X, Y)).astype(np.float32)

    def locate(lat, lon):
        x, y = grid.to_frame(lat, lon)
        return (np.asarray(y) + half_m) / cell_m - .5, (np.asarray(x) + half_m) / cell_m - .5
    lines = []
    for river in rivers:
        lat, lon = grid.geo(np.array([p[0] for p in river['points']]), np.array([p[1] for p in river['points']]))
        lines.append({**river, 'points': list(zip(lat.tolist(), lon.tolist()))})
    return cs.Layer(source, cell_m, locate, h, wet_sea & ~wet_lake, wet_lake, rivers=lines)


def hills(X, Y):
    return 40 + 30 * np.sin(X / 700) * np.cos(Y / 900) + .004 * X


def coast(X, Y):
    return (Y > 1500 + 300 * np.sin(X / 500)) | (np.hypot(X - 1500, Y + 1500) < 400)


def ringed_lake(X, Y):
    d = np.hypot(X + 1200, Y + 800)
    return (d < 500) & (d >= 120)


RIVER = [{'id': 'r1', 'points': [(-3000, -2500), (-200, 0), (400, 1700)], 'discharge_m3s': 120, 'name': 'Test River'}]


def build(source_cell, city_cell=10, side=600, **kw):
    grid = cs.CityGrid(side, city_cell, 40.0, 10.0, 6371.0)
    world = frame_layer(grid, 'world', 50000, 60000, lambda X, Y: np.full(X.shape, 40.0), lambda X, Y: np.zeros(X.shape, bool))
    fine = frame_layer(grid, 'region:test', source_cell, 4000, hills, coast, ringed_lake, rivers=RIVER)
    return grid, cs.build_field(grid, [world, fine], seed=7, **kw)


@pytest.mark.parametrize('source_cell', [40, 400])
def test_a_finer_source_is_resampled_to_the_city_grid_with_its_water_and_its_means(source_cell):
    grid, built = build(source_cell)
    fidelity = built['fidelity']
    assert fidelity['finest_source'] == 'region:test'
    # §4: water mask IoU >= 0.97 against the source resampled to the city grid.
    assert fidelity['water_iou'] >= .97, fidelity
    # §4: the field's mean over each dry source cell is within 1 m of the cell.
    conservation = fidelity['conservation']
    assert conservation['cells'] > 100
    assert conservation['max_abs_m'] <= 1.0, conservation
    assert conservation['after_water_within_1m_share'] >= .98, conservation
    kinds = sorted(body['kind'] for body in built['water'])
    assert kinds.count('sea') >= 1 and kinds.count('lake') == 1 and kinds.count('river') == 1
    lake = next(b for b in built['water'] if b['kind'] == 'lake')
    if source_cell <= 40:
        # The lake's island (240 m across, finer than a 400 m source holds) is a
        # keyhole cut: one ring, and the island's middle is dry.
        mask = cs.rasterise([np.array(lake['polygon'])], grid.side, grid.origin, grid.cell)
        col, row = int((-1200 - grid.origin[0]) / grid.cell), int((-800 - grid.origin[1]) / grid.cell)
        assert not mask[row, col] and mask[row, col + 30]
    river = next(b for b in built['water'] if b['kind'] == 'river')
    assert river['name'] == 'Test River' and river['width_m'] == pytest.approx(4 * math.sqrt(120), abs=.1)
    # The channel is cut and its level never rises downstream.
    heights = built['height']
    line = np.array(river['centreline'])
    cols = np.clip(((line[:, 0] - grid.origin[0]) / grid.cell).astype(int), 0, grid.side - 1)
    rows = np.clip(((line[:, 1] - grid.origin[1]) / grid.cell).astype(int), 0, grid.side - 1)
    bed = heights[rows, cols]
    assert np.all(np.diff(np.minimum.accumulate(bed)) <= 1e-6)
    assert river['depth_m'] > 0


def test_a_coarse_source_gets_drawn_relief_that_keeps_its_cell_means():
    grid, built = build(1700, side=600)
    detail = [p for p in built['provenance'] if p.get('source') == 'drawn']
    assert detail and detail[0]['conserved_to'] == 'source cell means'
    assert built['fidelity']['conservation']['max_abs_m'] <= 1.0
    # Drawn relief: the ground varies inside a source cell rather than ramping across it.
    assert float(np.std(np.diff(built['height'], axis=1))) > .05


@pytest.mark.parametrize('seed', [3, 7, 23])
def test_drawn_relief_on_rough_world_ground_has_no_preferred_direction(seed):
    """A rough world cell's drawn relief once followed the sheet's axes: every noise
    lattice lay square to the sheet and met at the place, so faint ridges ran up and
    across. Heights less a broad blur (the drawn part) must hold no straight line along
    either axis, and their slopes must point every way alike."""
    import cv2
    grid = cs.CityGrid(400, 5.0, 40.0, 10.0, 6371.0)
    rng = np.random.default_rng(seed)
    world = frame_layer(grid, 'world', 50000, 125000, lambda X, Y: rng.normal(800, 400, X.shape),
                        lambda X, Y: np.zeros(X.shape, bool))
    height = cs.build_field(grid, [world], seed=seed)['height'].astype(np.float32)
    drawn = height - cv2.GaussianBlur(height, (0, 0), grid.side / 16)
    # A line along an axis is a column (or row) whose mean slope across it stands out;
    # direction-free ground keeps every column's mean near the median.
    across = np.abs(np.diff(drawn, axis=1)).mean(axis=0)
    down = np.abs(np.diff(drawn, axis=0)).mean(axis=1)
    profile = np.concatenate([across / np.median(across), down / np.median(down)])
    assert np.percentile(profile, 1) > .6 and profile.std() < .17, (np.percentile(profile, 1), profile.std())
    # Slope directions folded to a quarter turn: no peak at the axes.
    gy, gx = np.gradient(drawn.astype(np.float64))
    folded = np.degrees(np.arctan2(gy, gx)) % 90
    hist, _ = np.histogram(folded, bins=12, range=(0, 90), weights=np.hypot(gx, gy))
    hist = hist / hist.mean()
    assert (hist[0] + hist[-1]) / 2 < 1.05, hist.round(2)
    # The same world and place give the same ground.
    again = cs.build_field(grid, [world], seed=seed)['height']
    assert np.array_equal(again, height)


def test_a_fifteen_kilometre_site_at_ten_metres_is_built_in_time():
    """§6B acceptance: city-site at 15 km x 15 km and 10 m in <= 2 s (CI ceiling 1.5x)."""
    grid = cs.CityGrid(1500, 10, 40.0, 10.0, 6371.0)
    world = frame_layer(grid, 'world', 40000, 80000, lambda X, Y: 100 + X / 200, lambda X, Y: Y > 3000 + 0 * X)
    fine = frame_layer(grid, 'region:test', 40, 8000, hills, coast, ringed_lake, rivers=RIVER)
    start = time.perf_counter()
    built = cs.build_field(grid, [world, fine], seed=3)
    assert time.perf_counter() - start <= 3.0
    assert built['fidelity']['water_iou'] >= .97


def test_traced_water_rasterises_back_to_its_mask_with_islands_and_saddles():
    rng = np.random.default_rng(4)
    v = rng.normal(size=(60, 80))
    v = (v + np.roll(v, 1, 0) + np.roll(v, 1, 1)) / 3
    polygons = cs.water_polygons(np.where(v > 0, 1.0, -1.0), tolerance=0)
    # Cell units have centres at whole numbers; the grid's corner is at -0.5.
    mask = np.zeros((80, 80), bool)
    mask[:60] = cs.rasterise(polygons, 80, (-.5, -.5), 1.0)[:60]
    assert (mask[:60] == (v > 0)).all()


def test_the_world_city_site_is_real_ground_with_the_recipes_shore(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    world = build_professionalization_world(tmp_path)
    from world.kept_answers import KEPT_DIR

    def saved():
        # Its answer is kept beside it (world/kept_answers.py), a cache.
        return {p.relative_to(world): p.read_bytes() for p in world.rglob('*')
                if p.is_file() and p.relative_to(world).parts[0] != KEPT_DIR}
    before = saved()
    answer = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site',
                                       query={'cell_m': ['10'], 'extent_m': ['3000']}, worlds_root=str(tmp_path))
    assert answer.status == 200, answer.body
    site = answer.body
    assert site['format'] == 'cartovox-city-site' and site['site']['level'] == 'world'
    terrain = site['terrain']
    heights = np.frombuffer(gzip.decompress(base64.b64decode(terrain['height']['data'])), '<i2')
    assert heights.size == terrain['cols'] * terrain['rows'] == 300 * 300
    assert len(set(heights.tolist())) > 50, 'drawn relief, not one height'
    # Westhaven is a port the recipe puts on its shore: the sea is on the sheet, on
    # the side the recipe says, and the market is dry.
    seas = [b for b in terrain['water'] if b['kind'] == 'sea']
    assert seas
    assert site['recipe']['waterSystem']['surface'] == 'coast'
    xs = [p[0] for b in seas for p in b['polygon']]
    bearing = site['recipe']['waterSystem']['bearingDeg']
    assert (min(xs) < -100) if 180 < bearing < 360 else (max(xs) > 100)
    assert site['fidelity']['water_iou'] >= .97
    assert any(p['source'] == 'recipe' for p in terrain['provenance'])
    # The same answer twice, and a read: the world is untouched.
    again = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site',
                                      query={'cell_m': ['10'], 'extent_m': ['3000']}, worlds_root=str(tmp_path)).body
    assert again['terrain'] == terrain
    assert before == saved()
    # The browser reads the same field and agrees on which cells are wet.
    decoded = run(f"""
const site={json.dumps(site)};
const field=await terrain.fieldFromSite(site);
const water=field.waterGrid();
let wet=0;for(const v of water)if(v>=0)wet++;
out({{cols:field.cols,wet,centreWet:field.isWet([0,0]),h:field.heightAt([0,0])}});
""")
    assert decoded['cols'] == 300 and not decoded['centreWet']
    assert abs(decoded['wet'] - site['fidelity']['water_cells']) <= 0.002 * 300 * 300


def test_js_and_python_trace_the_same_water():
    rng = np.random.default_rng(9)
    v = rng.normal(size=(50, 70))
    v = (v + np.roll(v, 1, 0) + np.roll(v, 1, 1) + np.roll(v, 2, 1)) / 4
    values = np.where(v > 0, 1.0, -1.0)
    rings = cs.water_polygons(values, tolerance=0)
    py = cs.rasterise([np.column_stack([r[:, 0] * 10 + 5, r[:, 1] * 10 + 5]) for r in rings], 70, (0.0, 0.0), 10.0)[:50]
    js = run(f"""
const edit=await import('./web/cartovox-city-terrain-edit.js');
const values=Float32Array.from({json.dumps(values.ravel().tolist())});
const rings=edit.traceWater(values,70,50,[0,0],10,{{tolerance:0}});
const mask=new Uint8Array(70*50);
for(const ring of rings){{const inside=terrain.scanRing(ring,70,50,0,0,10);for(let i=0;i<mask.length;i++)mask[i]^=inside[i];}}
out(Array.from(mask));
""")
    assert (np.array(js).reshape(50, 70) == (values > 0)).all()
    assert (py == (values > 0)).all()


SHAPES = ['peninsula', 'delta', 'valley', 'crescent-bay', 'island', 'confluence', 'cliff-harbour', 'lake-causeway']


def test_the_shape_suite_has_eight_shapes_with_their_rules():
    from pathlib import Path
    root = Path(__file__).resolve().parent / 'fixtures' / 'city-shapes'
    assert sorted(p.stem for p in root.glob('*.json')) == sorted(SHAPES)
    for name in SHAPES:
        fixture = json.loads((root / f'{name}.json').read_text())
        assert fixture['format'] == 'cartovox-city-shape' and fixture['populations'] == [50000, 300000]
        assert fixture['checks']['field'] and fixture['checks']['engine']


@pytest.mark.parametrize('name', SHAPES)
def test_a_shape_draws_its_terrain_and_passes_the_field_rules(name):
    result = run(f"""
const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
const fixture=shapes.load({json.dumps(name)}),field=shapes.field(fixture);
const own=shapes.checkField(fixture,field),stand=[];
for(const people of fixture.populations){{
 const fp=shapes.standInFootprint(field,fixture.centre,people);
 stand.push({{people,...shapes.checkFootprint(fixture,field,fp.mask,{{people,bridges:fp.bridges}})}});
}}
out({{own,stand}});
""")
    assert result['own']['failures'] == [], result['own']
    # §4: authored water IoU >= 0.995 against the drawn shapes.
    assert result['own']['metrics']['authored_water_iou'] >= .995
    for row in result['stand']:
        assert row['failures'] == [], row


def test_a_town_on_a_region_map_is_sited_on_the_regions_ground(tmp_path, small_levels):  # noqa: F811
    """The region map holding a world town is found without being named, its ground
    and water read on the region's cells; named in the link, the same region is read."""
    from tests.test_region_peoples import _settled_world
    world, rid = _settled_world(tmp_path)
    start = time.perf_counter()
    found = cs.city_site(str(world), world.name, 't1', extent_m=3000, cell_m=10)
    seconds = time.perf_counter() - start
    assert found['site']['level'] == 'region' and found['site']['region_id'] == rid
    sources = [p['source'] for p in found['terrain']['provenance'] if p['layer'] == 'height']
    assert sources[0] == 'world' and 'region:standard' in sources
    assert found['fidelity']['finest_source'] == 'region:standard'
    assert found['site']['source_cell_m'] < 2000
    assert found['fidelity']['water_iou'] is None or found['fidelity']['water_iou'] >= .97
    named = cs.city_site(str(world), world.name, 't1', extent_m=3000, cell_m=10, region=f'{rid}:standard')
    # Named, the town stands where the region map's own record of it does.
    assert named['site']['region_id'] == f'{rid}:standard' and named['fidelity']['finest_source'] == 'region:standard'
    # A newly marked town has no generated place record on this region.
    # Its own coordinates select the fine cell without snapping to a town or river.
    from world.override import add_story_pin
    town = add_story_pin(str(world), {'id': 'edit_town_regiontest', 'name': 'Newport', 'kind': 'Town',
                                     'lat': 2.1, 'lon': 179.25, 'town_site': True})
    marked = cs.city_site(str(world), world.name, town['id'], extent_m=3000, cell_m=10, region=f'{rid}:standard')
    assert marked['site']['lonlat'] == [town['lon'], town['lat']]
    assert marked['fidelity']['finest_source'] == 'region:standard'
    assert seconds < 20


def test_the_city_site_reads_the_place_as_a_city_so_a_fort_is_its_garrison_town(tmp_path, monkeypatch):
    """settlement_context(for_city=True): a fort opens as a walled town, not the castle alone."""
    from world import settlement_context as sc
    original, seen = sc.settlement_context, []

    def recording(*args, **kwargs):
        seen.append(kwargs.get('for_city'))
        return original(*args, **kwargs)

    monkeypatch.setattr(sc, 'settlement_context', recording)
    world = build_professionalization_world(tmp_path)
    cs.city_site(str(world), world.name, 'C1', extent_m=2000, cell_m=10)
    assert seen == [True]


def test_a_river_towns_city_is_sited_on_its_drawn_river(tmp_path):
    """The map draws the town's river meandering across its cell, its nearest bend 3.4 km
    east of the cell's centre: the city stands on that line, and is still on its place."""
    from settlement_world_fixtures import inland_site
    from tests.test_settlement_context import add_features, river_reach
    from world import city_world
    from world.settlement_context import _places
    world = build_professionalization_world(tmp_path)
    row, col = inland_site(world)
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    fields['is_river'][row, col] = True
    np.savez_compressed(path, **fields)
    bend = [(4600 - 1200 * math.cos(2 * math.pi * y / 8000), y) for y in range(-30000, 30001, 100)]
    add_features(world, [river_reach(world, bend, discharge=150)])
    site = cs.city_site(str(world), world.name, 'C1', extent_m=3000, cell_m=10)
    rivers = [b for b in site['terrain']['water'] if b['kind'] == 'river']
    assert len(rivers) == 1 and min(math.hypot(*p) for p in rivers[0]['centreline']) < 150
    recorded = site['site']['recorded_lonlat']
    assert site['site']['lonlat'][0] > recorded[0], 'east of the recorded centre'
    place = next(row for row in _places(str(world))[1] if row['id'] == 'C1')
    assert [place['lon'], place['lat']] == recorded
    assert 'moved' not in city_world.ground_state(str(world), {'frame': {'site': site['site']}}, place)['reasons']


def test_a_coarse_sources_straight_coast_is_drawn_straight_not_as_its_cells_staircase():
    # A straight shallow coast on 2 km source cells, across a 14 km sheet: plain
    # bilinear resampling put it on a staircase of the cells, treads a kilometre long.
    grid = cs.CityGrid(700, 20, 40.0, 10.0, 6371.0)
    world = frame_layer(grid, 'world', 50000, 60000, lambda X, Y: np.full(X.shape, 40.0),
                        lambda X, Y: np.zeros(X.shape, bool))
    cell, slope = 2000, .32
    coarse = frame_layer(grid, 'region:test', cell, 12000, lambda X, Y: 30 + 0 * X, lambda X, Y: Y > slope * X + 900)
    built = cs.build_field(grid, [world, coarse], seed=7)
    points = np.vstack([np.array(b['polygon']) for b in built['water'] if b['kind'] == 'sea'])
    points = points[(np.abs(points[:, 0]) < 6000) & (np.abs(points[:, 1]) < 6000)]
    off = (points[:, 1] - slope * points[:, 0] - 900) / math.hypot(1, slope)
    off = off[np.abs(off) < cell]
    assert len(off) > 50
    assert off.max() - off.min() < .45 * cell and off.std() < .12 * cell, (off.max() - off.min(), off.std())
    fidelity = built['fidelity']
    assert fidelity['water_iou'] >= .97 and fidelity['water_iou_bilinear'] >= .9, fidelity


def test_a_rivers_valley_sides_fall_with_its_level_without_steps():
    # A drawn reach on a coarse world's ground: its level fell in steps at the vertices
    # where the ground dipped, and every step ran out across both valley sides along
    # the bisector there, a straight ridge through the hill shading and the fields.
    grid = cs.CityGrid(400, 5.0, 40.0, 10.0, 6371.0)
    X, Y = np.meshgrid(grid.centres, grid.centres)
    ground = (100 - .008 * X + 3 * np.sin(X / 60) * np.cos(Y / 80)).astype(np.float32)
    line = cs._resample(np.array([[-1100., -400], [0, 0], [300, 500], [1100, 700]]), 120)
    width = 40.0
    carved, _depth, _line = cs.carve_river(ground.copy(), grid, line, width, procedural=True)
    off = np.full(X.shape, np.inf)
    for a, b in zip(line[:-1], line[1:]):
        ab = b - a
        u = np.clip(((X - a[0]) * ab[0] + (Y - a[1]) * ab[1]) / (ab @ ab), 0, 1)
        off = np.minimum(off, np.hypot(X - a[0] - u * ab[0], Y - a[1] - u * ab[1]))
    # The valley sides: ground the river cut, clear of its channel and banks.
    sides = (carved < ground - .01) & (off > width / 2 + 15)
    assert sides.sum() > 5000
    across = np.abs(np.diff(carved, axis=1))[sides[:, 1:] & sides[:, :-1]]
    down = np.abs(np.diff(carved, axis=0))[sides[1:] & sides[:-1]]
    # A side at 1 in 14 rises 0.35 m a cell; a step was 2 m and more.
    assert max(across.max(), down.max()) < .6, (across.max(), down.max())


def test_a_salt_pan_is_a_salt_flat_and_a_salt_pan_lake_is_one_too():
    grid = cs.CityGrid(600, 10, 40.0, 10.0, 6371.0)
    world = frame_layer(grid, 'world', 50000, 60000, lambda X, Y: np.full(X.shape, 40.0), lambda X, Y: np.zeros(X.shape, bool))
    fine = frame_layer(grid, 'region:test', 40, 4000, hills, coast, ringed_lake)
    n = int(round(2 * 4000 / 40))
    xs = -4000 + (np.arange(n) + .5) * 40
    X, Y = np.meshgrid(xs, xs)
    fine.salt = (np.hypot(X - 900, Y + 600) < 450).astype(np.float32)
    built = cs.build_field(grid, [world, fine], seed=7)
    kinds = [b['kind'] for b in built['water']]
    # The world's salt pan is drawn as a salt flat beside the town, its crust dead level
    # and dry (not lowered under a lake's rim), and the lake stays a lake.
    assert 'salt' in kinds and 'lake' in kinds, kinds
    flat = next(b for b in built['water'] if b['kind'] == 'salt')
    inside = cs.rasterise([np.array(flat['polygon'])], grid.side, grid.origin, grid.cell)
    assert inside.sum() > 1000 and np.ptp(built['height'][inside]) < .01 and flat['level_m'] > 0
    # By a seasonal salt pan's recipe, the lake is a salt flat too.
    again = cs.build_field(grid, [world, fine], seed=7, salt_lakes=True)
    assert 'lake' not in [b['kind'] for b in again['water']]
    assert sum(b['kind'] == 'salt' for b in again['water']) >= 2


def test_shared_sampling_strips_match_full_bilinear_weights_at_the_edges():
    rng = np.random.default_rng(518)
    rows, cols = rng.uniform(-2, 13, (2, 191, 159))
    fields = [rng.normal(size=(9, 11)).astype('f4'), rng.random((9, 11)) > .5]
    r, c = rows.astype('f4').clip(0, 8), cols.astype('f4').clip(0, 10)
    y, x = r.astype('int64').clip(0, 7), c.astype('int64').clip(0, 9)
    dy, dx = r - y, c - x
    for src, sampled in zip(fields, cs._remap_many(fields, rows, cols)):
        top = src[y, x] * (1 - dx) + src[y, x + 1] * dx
        bottom = src[y + 1, x] * (1 - dx) + src[y + 1, x + 1] * dx
        np.testing.assert_array_equal(sampled, (top * (1 - dy) + bottom * dy).astype('f4'))
