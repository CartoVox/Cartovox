"""A stamp made on the World map takes its own shape on a continent's or a
region's fine cells (world/continent_sculpt.py ``world_stamps``), not the
smooth change of the world's cells it was laid on."""

import json
import math

import numpy as np
import pytest

from world import sculpt_stamp
from world.continent_sculpt import (FOOTPRINT, WORLD_DETAIL, edit_params, held_world_stamps,
                                    keeps_footprint, lay_on, world_detail, world_stamps)
from world.frames import LAEAFrame
from world.override import apply_elevation_nudges
from world.sphere import Grid

RADIUS = 6371.0


def _stamp(shape="tepui", blend="add", lat=10.0, lon=20.0, **extra):
    return {"mode": "stroke", "tool": "stamp", "path": [{"lat": lat, "lon": lon}],
            "radius_km": 30.0, "delta_m": 600.0, "bearing_deg": 20.0, "hardness": 0.8,
            "strength": 1.0, "stamp_shape": shape, "stamp_blend": blend, **extra}


def _write(world, nudges):
    world.mkdir(parents=True, exist_ok=True)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": nudges}))


def test_only_the_world_maps_own_stamps_are_laid_at_detail(tmp_path):
    grid = Grid(360, 180, RADIUS)
    fold = {**_stamp("volcano"), "mode": "fold",
            "made_on": {"map": "region", "number": 1, "level": "standard", "detail_km": 0.1},
            "fold": {"grid": [180, 360], "cells": [], "delta_m": []}}
    _write(tmp_path, [_stamp("tepui"), _stamp("cenote", "replace", lat=12.0, radius_km=300.0),
                      {**_stamp("mesa"), "enabled": False}, fold,
                      {"mode": "stroke", "tool": "raise", "path": [{"lat": 1.0, "lon": 2.0}],
                       "radius_km": 50.0, "delta_m": 100.0}])
    found = world_stamps(str(tmp_path), grid, np.full((180, 360), 300.0))
    assert [op["stamp_shape"] for op in found] == ["tepui", "cenote"]
    assert all(world_detail(op) and op[WORLD_DETAIL] for op in found)
    # A levelled stamp carries the level the world laid it on, for every tile.
    assert "base_m" not in found[0] and math.isfinite(found[1]["base_m"])
    assert world_stamps(str(tmp_path / "none"), grid, np.zeros((180, 360))) == []


def test_the_level_is_read_back_off_the_world_that_holds_the_stamp():
    grid = Grid(720, 360, RADIUS)
    ground = 420.0 + 0.0 * grid.lat2d
    op = {**_stamp("mesa", "replace", radius_km=120.0), "id": "edit_a"}
    stamped = apply_elevation_nudges(grid, ground.copy(), [op])
    assert float(np.max(stamped)) > 900.0
    params = edit_params(op, RADIUS)
    from world.continent_sculpt import _world_level
    assert _world_level(grid, params, stamped) == pytest.approx(420.0, abs=2.0)


class _Window:
    """A window of fine cells on a frame, every cell reached."""

    def __init__(self, frame):
        self.frame = frame
        self.row0, self.row1, self.col0, self.col1 = 0, frame.h, 0, frame.w
        self.cell_km = frame.cell_km
        self.lat = np.nan_to_num(frame.lat_deg)
        self.lon = np.nan_to_num(frame.lon_deg)
        self.reached = np.ones(self.lat.shape, dtype=bool)


class _Crop:
    """The map above: blocks of ``factor`` fine cells a side, taking a
    stroke's mean back flat (no smooth spread)."""

    def __init__(self, window, factor):
        self.factor = factor
        self.shape = (window.frame.h // factor, window.frame.w // factor)
        self._row = np.arange(window.frame.h)[:, None] // factor + 0 * np.arange(window.frame.w)
        self._col = np.arange(window.frame.w)[None, :] // factor + 0 * np.arange(
            window.frame.h)[:, None]

    def cell_of(self, lat, lon):
        return self._row, self._col


def _block_mean(field, f):
    h, w = field.shape
    return np.repeat(np.repeat(field.reshape(h // f, f, w // f, f).mean(axis=(1, 3)), f, 0), f, 1)


def test_the_world_cells_change_is_held_out_and_the_stamp_keeps_its_footprint():
    grid = Grid(720, 360, RADIUS)
    ground = 420.0 + 0.0 * grid.lat2d
    op = {**_stamp("tepui", radius_km=120.0), "id": "edit_a", WORLD_DETAIL: True}
    stamped = apply_elevation_nudges(grid, ground.copy(), [op])
    held, marked = held_world_stamps([op], grid, stamped, 0.0)
    # Exactly what the world's own arithmetic laid on its cells.
    np.testing.assert_allclose(held, stamped - ground, atol=1e-9)
    assert keeps_footprint(marked[0]) and marked[0]["lay"] == FOOTPRINT
    # One that would carry a world cell across the sea keeps its mean there.
    low = apply_elevation_nudges(grid, (-200.0 + 0.0 * grid.lat2d), [op])
    held, marked = held_world_stamps([op], grid, low, 0.0)
    assert not np.any(held) and not keeps_footprint(marked[0])


@pytest.mark.parametrize("shape", ["tepui", "karst_towers", "cenote"])
@pytest.mark.parametrize("whole", [True, False])
def test_a_world_stamp_on_fine_cells_is_its_own_shape(shape, whole):
    frame = LAEAFrame(10.0, 20.0, 0.25, 320, 320, RADIUS)
    window, crop = _Window(frame), None
    crop = _Crop(window, 16)
    rng = np.random.default_rng(5)
    z = 300.0 + rng.normal(0.0, 5.0, window.lat.shape)
    op = {**_stamp(shape), WORLD_DETAIL: True}
    if whole:
        op["lay"] = FOOTPRINT
    laid = {}
    out = lay_on(z, window, crop, [op], RADIUS, laid=laid)
    # The stamp's own arithmetic on the fine cells.
    params = edit_params(op, RADIUS)
    xyz = np.stack([np.cos(np.radians(window.lat)) * np.cos(np.radians(window.lon)),
                    np.cos(np.radians(window.lat)) * np.sin(np.radians(window.lon)),
                    np.sin(np.radians(window.lat))], axis=-1)
    u, v = sculpt_stamp.frame(params, xyz, RADIUS)
    w = sculpt_stamp.edge_weights(params, u, v)
    shaped = w * params["strength"] * params["delta_m"] * np.where(
        w > 0.0, sculpt_stamp.value(params, np.where(w > 0.0, u, 0.0),
                                    np.where(w > 0.0, v, 0.0)), 0.0)
    assert np.abs(shaped).max() > 100.0
    if whole:
        # Laid whole on ground read without it: the means are then kept to
        # the coarser cells' own plus the stamp's mean over them.
        np.testing.assert_allclose(out - z, shaped, atol=1e-6)
        np.testing.assert_allclose(laid["change"], shaped, atol=1e-6)
        return
    np.testing.assert_allclose(out - z, shaped - _block_mean(shaped, 16), atol=1e-6)
    # Each cell of the map above keeps its mean.
    np.testing.assert_allclose(_block_mean(out, 16), _block_mean(z, 16), atol=1e-6)


def test_a_cell_the_stamp_does_not_reach_keeps_its_height():
    frame = LAEAFrame(10.0, 21.0, 0.25, 64, 64, RADIUS)
    window = _Window(frame)
    z = np.full(window.lat.shape, 300.0)
    out = lay_on(z, window, _Crop(window, 16), [{**_stamp("tepui"), WORLD_DETAIL: True}],
                 RADIUS)
    assert out is z or np.array_equal(out, z)
    assert math.isfinite(float(out.sum()))
