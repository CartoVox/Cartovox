"""Screen-resolution drawings of a saved sheet, including its physical edges."""
import hashlib
import json

import numpy as np
from PIL import Image

from world import map_tiles
from world.flat_world import VOID_RGB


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
    smooth, _ = draw(source(str(tmp_path), map_tiles.revision(str(tmp_path), 'flat_relief')), bounds)
    baseline = np.asarray(Image.open(io.BytesIO(smooth)))
    difference = np.abs(right.astype(int) - baseline.astype(int))
    assert difference[32:-32, 32:-32].mean() > 1
