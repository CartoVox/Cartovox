"""Render Studio's drawn coast, light and kept previews (1.0 polish wave 4A).

A sheet draws its coast where the land's smoothed sign crosses zero, along
the world's fractal edge (world/coastline.py), never past a saved cell's
centre; the fill, the ink and the vector coast are that one line. A preview
is kept per world until the world or the composition changes.
"""

from __future__ import annotations

import os

import numpy as np

from world import coastline
from world import render_studio as rs
from test_render_studio import COLUMNS, ROWS, world  # noqa: F401  (fixture)


def _whole(world, width, layers=("land", "coastline")):
    plan = rs.plan(world, resolution=width, layers=list(layers))
    tile = {"x": 0, "y": 0, "width": width, "height": width // 2}
    return plan, tile


def test_every_saved_cell_centre_is_drawn_on_its_own_side(world):
    source = rs.Source(world)
    cells = rs.land_heights(source) > 0.0
    for per_cell in (4, 16):
        width = COLUMNS * per_cell
        plan, tile = _whole(world, width)
        land = rs._Window(source, plan, tile, None).land
        # Cell (r, c)'s centre falls in pixel (r + .5, c + .5) * per_cell.
        centre = per_cell // 2
        assert np.array_equal(land[centre::per_cell, centre::per_cell], cells)


def test_the_fill_edge_is_anti_aliased_along_the_drawn_coast(world):
    source = rs.Source(world)
    plan, tile = _whole(world, COLUMNS * 8)
    window = rs._Window(source, plan, tile, None)
    cover = window.land_cover
    partial = (cover > 0.02) & (cover < 0.98)
    # Partly covered pixels sit on the line, not scattered across the land.
    assert partial.any()
    assert np.all(np.abs(rs.edge_distance(window.coast)[partial]) < 1.0)


def test_the_coast_gains_a_fractal_edge_only_once_it_can_show(world):
    source = rs.Source(world)
    parts = rs.coast_parts(source)
    box, size = (0.0, 0.0, float(COLUMNS), float(ROWS)), (COLUMNS, ROWS)
    plain = rs.sample_continuous(parts.sign, box, size).astype(np.float32)
    assert np.array_equal(rs.read_sign(parts.sign, box, size, COLUMNS, 1.0), plain)
    assert coastline.fractal_shows(16.0)
    size = (COLUMNS * 16, ROWS * 16)
    assert not np.array_equal(rs.read_sign(parts.sign, box, size, COLUMNS, 16.0),
                              rs.sample_continuous(parts.sign, box, size).astype(np.float32))


def test_the_vector_coast_is_traced_finer_for_a_larger_sheet(world):
    source = rs.Source(world)
    on_cells = rs.coast_polylines(source, {})
    plan, _tile = _whole(world, COLUMNS * 16)
    on_sheet = rs.coast_polylines(source, {}, plan)
    assert sum(map(len, on_sheet)) > 3 * sum(map(len, on_cells))
    # Both in cell units on the grid's own lattice.
    for lines in (on_cells, on_sheet):
        points = np.concatenate(lines)
        assert points[:, 0].min() >= -1 and points[:, 0].max() <= COLUMNS
        assert points[:, 1].min() >= -1 and points[:, 1].max() <= ROWS


def test_relief_is_lit_without_a_cliff_at_the_coast(world):
    source = rs.Source(world)
    plan, tile = _whole(world, COLUMNS * 8, layers=("relief",))
    window = rs._Window(source, plan, tile, None)
    light = window.light()
    near = np.abs(rs.edge_distance(window.coast)) < 2.0
    # Each side lit on its own heights: the coast is no darker than inland.
    assert light[near].mean() > light[~near & window.land].mean() - 0.05


def test_a_preview_is_kept_by_the_world_until_the_world_changes(world, tmp_path):
    first = rs.preview(world, str(tmp_path / "a.png"), width=512, layers=["ocean", "land"])
    key = rs.preview_key(world, rs.plan(world, resolution=512, layers=["ocean", "land"]))
    rs.preview(world, str(tmp_path / "b.png"), width=512, layers=["ocean", "land"])
    assert (tmp_path / "a.png").read_bytes() == (tmp_path / "b.png").read_bytes()
    assert first["width"] == 512
    # Any file of the world rewritten names a new picture.
    note = os.path.join(world, "notes-for-the-test.txt")
    with open(note, "w", encoding="utf-8") as handle:
        handle.write("changed")
    try:
        assert rs.preview_key(world, rs.plan(world, resolution=512, layers=["ocean", "land"])) != key
    finally:
        os.remove(note)


def test_a_swatch_is_drawn_at_its_own_narrower_width(world, tmp_path):
    drawn = rs.preview(world, str(tmp_path / "s.png"), width=1024, resolution=512,
                       layers=["ocean", "land"])
    assert drawn["width"] == 512
    named = rs.preview(world, str(tmp_path / "n.png"), width=1024, resolution="4k",
                       layers=["ocean", "land"])
    assert named["width"] == 1024
