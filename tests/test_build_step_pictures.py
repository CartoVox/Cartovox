"""Create's Build step pictures: the large preview is drawn at the screen's
pixels with the World map's coast, and each size's close-up looks at a
busy stretch of coast (world/preview.py)."""

import numpy as np

from world.config import CONFIG
from world.preview import DETAIL_SHARE, detail_focus, picture_scale, render_lit_relief
from world.sphere import Grid


def _island(width=48, height=24):
    grid = Grid(width, height, CONFIG.radius_km)
    land = np.zeros((height, width), dtype=bool)
    land[8:16, 10:30] = True
    elevation = np.where(land, 600.0, -3000.0).astype(np.float32)
    return grid, elevation, land


def test_a_large_preview_coast_is_no_staircase():
    """Read up from the cells, the coast was a run of 45-degree steps: down
    a straight run of cells every row met the sea at the same few columns.
    The World map's coast wanders between them, anti-aliased."""
    grid, elevation, land = _island()
    scale = 8
    pixels = np.asarray(render_lit_relief(grid, elevation, land, scale=scale)).astype(int)
    sea = pixels[2 * scale, 2 * scale]
    shore = [int(np.argmax(np.abs(pixels[y, 6 * scale:14 * scale] - sea).sum(axis=-1) > 40))
             for y in range(9 * scale, 15 * scale)]
    assert len(set(shore)) >= 4


def test_a_large_preview_is_drawn_for_the_screen_not_enlarged():
    assert picture_scale(720, 1583) * 720 >= 1583
    assert picture_scale(360, 1583) * 360 >= 1583


def test_the_close_up_looks_at_coast_below_the_snow():
    grid = Grid(96, 48, CONFIG.radius_km)
    land = np.zeros((48, 96), dtype=bool)
    elevation = np.full((48, 96), -3000.0, dtype=np.float32)
    # A snowy massif with a straight coast in the west, a ragged coast of
    # islands in the east.
    land[18:30, 6:30] = True
    elevation[18:30, 6:30] = 4200.0
    for row in range(16, 32, 2):
        for column in range(60, 84, 3):
            land[row, column] = True
            elevation[row, column] = 300.0
    fx, fy = detail_focus(grid, land, elevation)
    assert 60 / 96 <= fx <= 84 / 96
    assert 0.3 <= fy <= 0.7
    assert 0 < DETAIL_SHARE < 0.2
