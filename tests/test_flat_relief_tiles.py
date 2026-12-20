"""Screen-resolution drawings of a saved sheet, including its physical edges."""
import hashlib
import json

import numpy as np
import pytest
from PIL import Image

from world import map_tiles
from world.flat_world import VOID_RGB


@pytest.fixture(autouse=True)
def _exact_tile_pixels(monkeypatch):
    """Tiles compared pixel for pixel are kept losslessly here (the app
    keeps lossy WebP, world/map_tiles.py WEBP_QUALITY)."""
    from world import map_tiles as tiles
    monkeypatch.setattr(tiles, "WEBP_QUALITY", None)


def _sheet(folder, edge):
    rows, cols = 16, 32
    y, x = np.mgrid[:rows, :cols]
    land = np.ones((rows, cols), bool)
    inside = land.copy()
    inside[:3, :3] = False
    elevation = (1200 + 300 * np.sin(x / 3) + 180 * np.cos(y / 2)).astype('f')
    np.savez(folder / 'world_data.npz', elevation=elevation, flat_inside=inside,
             land=land, lake=~land)
    for name, data in {
        'world_config': {'world_shape': 'flat', 'flat_edge': edge,
                         'flat_width_km': 3200, 'flat_height_km': 1600},
        'flat_world': {'edge': edge, 'grid': {'width': cols, 'height': rows}},
        'atlas_source': {'hydrology': {'river_reaches': [
            {'path': [8*cols+30, 8*cols+31, 9*cols, 9*cols+1], 'stream_order': 2}]}},
    }.items():
        (folder / f'{name}.json').write_text(json.dumps(data))


def test_ring_tile_curves_cross_the_seam_without_crossing_the_sheet(tmp_path):
    _sheet(tmp_path, 'ring')
    before = {p: hashlib.sha256(p.read_bytes()).digest() for p in tmp_path.iterdir()}
    cap = map_tiles.capability('sheet', str(tmp_path), 'flat_relief')
    assert cap['bundle'] and cap['vector_geography']
    for x in range(4):
        path = map_tiles.render_tile(str(tmp_path), 'flat_relief', 1, x, 1, geography=True)
        rivers = [p for p in json.loads(path.read_text())['paths'] if p['kind'] == 'rivers']
        assert bool(rivers) == (x in (0, 3))
        assert all('Q' in river['d'] for river in rivers)
    assert all(hashlib.sha256(p.read_bytes()).digest() == digest for p, digest in before.items())


def test_sheet_has_detail_within_cells_and_identical_bleed_across_tiles(tmp_path, monkeypatch):
    _sheet(tmp_path, 'sea')
    def tile(x):
        return np.asarray(Image.open(map_tiles.render_tile(str(tmp_path), 'flat_relief', 1, x, 0)))
    left, right = tile(0), tile(1)
    assert np.all(left[10, 10] == VOID_RGB)
    np.testing.assert_array_equal(left[:, -4:], right[:, :4])
    monkeypatch.setattr(map_tiles, '_fine_relief', lambda *args, **kwargs: None)
    # Draw the same area from a fresh cache, with the procedural relief removed.
    from world.flat_relief_tiles import draw, source
    import io
    bounds = map_tiles.tile_bounds(1, 1, 0)
    smooth, _ = draw(source(str(tmp_path)), bounds)
    baseline = np.asarray(Image.open(io.BytesIO(smooth)))
    difference = np.abs(right.astype(int) - baseline.astype(int))
    assert difference[32:-32, 32:-32].mean() > 1


def test_narrow_sheet_uses_screen_sized_tile_rows_even_when_turned(tmp_path):
    from pathlib import Path
    import subprocess
    from world.flat_relief_tiles import level_offsets

    (tmp_path / 'flat_world.json').write_text(json.dumps({'grid': {'width': 224, 'height': 14}}))
    offsets = level_offsets(str(tmp_path))
    js = Path(__file__).parents[1] / 'web' / 'map-tiles.js'
    batch = json.loads(subprocess.check_output(['node', '-e', """
      const {visibleTiles} = require(process.argv[1]);
      const plate = {left: -7000, top: 0, width: 16000, height: 1000};
      const viewport = {left: 0, top: 0, width: 1400, height: 900};
      console.log(JSON.stringify(visibleTiles({plate, viewport, centre: 178, latitude: 75,
        levelOffsets: JSON.parse(process.argv[2])})));
    """, str(js), json.dumps(offsets)]))
    assert batch['width'] >= 16000 and batch['height'] >= 1000
    assert batch['width'] / batch['height'] == 16
    assert len(batch['tiles']) <= 16
    for tile in batch['tiles']:
        bounds = map_tiles.tile_bounds(batch['level'], tile['x'], tile['y'], offsets)
        np.testing.assert_allclose((bounds['x'] / batch['width'], bounds['y'] / batch['height']),
                                   ((tile['left'] + 178/360) % 1, (tile['top'] - 75/180) % 1),
                                   atol=1e-10)


def test_torus_relief_and_bleed_match_across_the_north_south_join(tmp_path):
    _sheet(tmp_path, 'torus')
    north, south = [np.asarray(Image.open(map_tiles.render_tile(
        str(tmp_path), 'flat_relief', 1, 2, y))) for y in (0, 1)]
    np.testing.assert_array_equal(south[-4:], north[:4])


def test_earlier_sheet_traces_its_saved_receivers_without_a_reach_file(tmp_path):
    _sheet(tmp_path, 'sea')
    (tmp_path / 'atlas_source.json').unlink()
    path = tmp_path / 'world_data.npz'
    with np.load(path) as archive:
        fields = dict(archive)
    river = np.zeros_like(fields['land'])
    river[8, 12:15] = True
    receiver = np.full(river.shape, -1, dtype=int)
    receiver[river] = np.flatnonzero(river) + 1
    np.savez(path, **fields, is_river=river, channel_receiver=receiver)
    assert map_tiles.capability('legacy', str(tmp_path), 'flat_relief')['bundle']
    tile = map_tiles.render_tile(str(tmp_path), 'flat_relief', 1, 1, 1, geography=True)
    assert any('Q' in p['d'] for p in json.loads(tile.read_text())['paths'] if p['kind'] == 'rivers')


@pytest.mark.parametrize("edge", ["ring", "torus"])
def test_sheet_tiles_repaint_the_ground_and_water_and_drop_hidden_rivers(tmp_path, edge):
    from world.presentation import save_presentation
    _sheet(tmp_path, edge)
    archive = tmp_path / "world_data.npz"
    with np.load(archive) as data:
        fields = dict(data)
    fields["land"][:6] = False
    fields["elevation"][:6] *= -1
    np.savez(archive, **fields)

    def tile(**look):
        save_presentation(str(tmp_path), look)
        args = str(tmp_path), "flat_relief", 0, 0, 0
        img = np.asarray(Image.open(map_tiles.render_tile(*args)))
        paths = json.loads(map_tiles.render_tile(*args, geography=True).read_text())["paths"]
        return img, {path["kind"] for path in paths}

    original, paths = tile(rivers=True)
    assert "rivers" in paths and "ripples" not in paths
    dusk, _ = tile(map_style="dusk")
    assert not np.array_equal(original[-80:], dusk[-80:])
    tinted, _ = tile(planet_palette="red_leaf")
    assert not np.array_equal(dusk[-80:], tinted[-80:])
    plain, _ = tile(shallows="flat")
    assert not np.array_equal(tinted[70:130], plain[70:130])
    assert np.unique(plain[70:130, 160:380].reshape(-1, 3), axis=0).shape[0] == 1
    _, paths = tile(shallows="ripples", rivers=False)
    assert "ripples" in paths and "rivers" not in paths
    restored, paths = tile(map_style="natural", planet_palette="earth", shallows="glow", rivers=True)
    np.testing.assert_array_equal(original, restored)
    assert "rivers" in paths and "ripples" not in paths


@pytest.mark.parametrize('atlas', [False, True])
def test_grain_keeps_the_same_fine_heights_under_one_light(tmp_path, monkeypatch, atlas):
    from world import flat_relief_tiles as sheet

    _sheet(tmp_path, 'ring')
    src = sheet.source(str(tmp_path))
    src.atlas = sheet._atlas_sheet(src, src.base_land) if atlas else None
    bounds = dict(x=256, y=0, width=1024, height=512)
    gradient = sheet.relief_light.drawing_gradient
    noise = map_tiles._fine_relief
    heights = []

    def record(field):
        heights.append(field.copy())
        return gradient(field)

    def grain(src, start, end, x, y, scale, inland):
        return np.full(inland.shape, 1300, 'f'), (inland > 0).astype('f')

    monkeypatch.setattr(sheet.relief_light, 'drawing_gradient', record)
    for slope in (lambda *args: None, grain):
        monkeypatch.setattr(sheet, '_slope_window', slope)
        for detail in (noise, lambda *args, **kwargs: None):
            monkeypatch.setattr(map_tiles, '_fine_relief', detail)
            sheet.draw(src, bounds)
    plain, smooth, bent, broad = heights
    assert np.std(plain - smooth) > 1
    assert np.std(broad - smooth) > 100
    np.testing.assert_allclose(bent - broad, plain - smooth, atol=.001)


@pytest.mark.parametrize('atlas', [False, True])
def test_grain_wraps_without_a_tile_join_or_repainting_water(tmp_path, monkeypatch, atlas):
    from io import BytesIO
    from world import flat_relief_tiles as sheet, world_slope_detail as slope

    _sheet(tmp_path, 'ring')
    y, x = np.mgrid[:16, :32]
    h = 900 + 300 * np.cos(x * np.pi / 16) + 100 * np.sin(y)
    land = y >= 4
    lake = (abs(x - 3) <= 1) & (abs(y - 8) <= 1)
    np.savez(tmp_path / 'world_data.npz', elevation=np.where(land, h, -400),
             flat_inside=np.ones_like(land), land=land, lake=lake)
    src = sheet.source(str(tmp_path))
    src.atlas = sheet._atlas_sheet(src, land) if atlas else None
    # A sparse tier whose height and footprint both cross the ring seam.
    yy, xx = np.mgrid[:64, :128]
    known = (xx < 36) | (xx >= 96)
    path = str(tmp_path / 'grain.npz')
    slope._write_world_chunk(path, 0, 64, 0, 128, np.full_like(xx, 1700, dtype='f'),
                             yy >= 16, ~known, np.zeros_like(known), known, [])
    state = dict(levels=[dict(per=4, tiles=[dict(path=path, bounds=[0, 64, 0, 128])])],
                 grid=dict(wraps=True, width=32, height=16, cell_km=100))
    monkeypatch.setattr(slope, 'state', lambda _: state)

    def draw(left):
        tile, meta = sheet.draw(src, dict(x=left, y=0, width=1024, height=512))
        return np.asarray(Image.open(BytesIO(tile))), meta['paths']

    plain, lines = draw(0)
    src.world_slope = state
    right, revised = draw(0)
    left, _ = draw(512)
    assert lines == revised
    assert not np.array_equal(plain, right)
    np.testing.assert_array_equal(plain[20:120], right[20:120])  # sea
    np.testing.assert_array_equal(plain[243:310, 76:150], right[243:310, 76:150])  # lake
    bleed = 2 * map_tiles.BLEED
    np.testing.assert_array_equal(left[:, -bleed:], right[:, :bleed])
    np.testing.assert_array_equal(right[:, -bleed:], left[:, :bleed])
