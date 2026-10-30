"""Sculpting both ways (docs/continent-maps.md, C9): a stroke painted on a
continent folds back into the world as its mean over each world cell, the
continent keeps its fine shape on the tiles it reaches, edits apply in the
order they were made, and taking an edit away gives both maps their bytes
back."""

import json

import numpy as np
import pytest

from test_continent_generation import _saved_world, small_tiles  # noqa: F401 (fixture)
from world import continent_generation as gen
from world import continent_sculpt as cs
from world import continent_tiles as ct
from world import continents as cn
from world.sphere import Grid

RADIUS = 6100.0


def _stroke(lat, lon, tool="raise", **extra):
    return {"tool": tool, "path": [{"lat": lat, "lon": lon},
                                   {"lat": lat - 3.0, "lon": lon + 4.0}],
            "radius_km": 60.0, "hardness": 0.3, "strength": 1.0, "delta_m": 400.0, **extra}


def _world_cell_means(world, number, field):
    """Each world cell's mean of the continent's stored ``field``, and which
    world cells the stored cells cover whole."""
    cf = cn.frame_continent(str(world), number)
    owner = gen.tile_owner(str(world), number)
    grid = Grid(144, 72, RADIUS)
    lat, lon = np.nan_to_num(cf.frame.lat_deg), np.nan_to_num(cf.frame.lon_deg)
    cell = cs.world_cells(grid, lat, lon)
    stored = owner >= 0
    n = grid.w * grid.h
    count = np.bincount(cell[stored], minlength=n)
    total = np.bincount(cell[stored], weights=field[stored].astype(float), minlength=n)
    whole = (count == np.bincount(cell.ravel(), minlength=n)) & (count > 0)
    return total / np.maximum(count, 1), whole


def _apply_to_world(world, records):
    """What a world rebuild does with the edit list, for this saved world:
    its heights take each record's fold in turn, and the list is saved."""
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    z = arrays["elevation"].astype(np.float64)
    grid = Grid(144, 72, RADIUS)
    for record in records:
        cs.apply_fold(grid, z, record)
    arrays["elevation"] = z.astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **arrays)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": list(records)}))


def _digests(record):
    return {t["id"]: (t["digest"], t.get("water_digest"))
            for t in record["levels"]["standard"]["tiles"]}


def test_a_continent_stroke_folds_back_as_its_mean_and_keeps_its_shape(tmp_path, small_tiles):
    world = tmp_path / "world_c9"
    _saved_world(tmp_path, "world_c9")
    first = gen.generate(str(world), 1, workers=1)
    before = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    with np.load(world / "world_data.npz") as data:
        world_before = data["elevation"].astype(float)

    folded = cs.fold(str(world), 1, _stroke(8.0, 168.0, delta_m=40.0))
    record = folded["record"]
    assert record["mode"] == "fold" and record["made_on"]["number"] == 1
    assert record["made_on"]["detail_km"] == pytest.approx(cn.frame_continent(str(world), 1)
                                                           .frame.cell_km, abs=1e-3)
    assert cs.validate_fold(record)["tool"] == "raise"
    # The fold is the fine change's mean over every world cell's fine cells.
    preview = folded["preview"]
    change = np.frombuffer(__import__("base64").b64decode(preview["delta_f32"]), "<f4") \
        .reshape(preview["rows"], preview["cols"]).astype(float)
    cf = cn.frame_continent(str(world), 1)
    full = np.zeros(cf.frame.shape)
    full[preview["row0"]:preview["row0"] + preview["rows"],
         preview["col0"]:preview["col0"] + preview["cols"]] = change
    grid = Grid(144, 72, RADIUS)
    lat, lon = cf.frame.lat_deg, cf.frame.lon_deg
    reached = np.isfinite(lat) & np.isfinite(lon)
    cell = cs.world_cells(grid, np.nan_to_num(lat), np.nan_to_num(lon))
    count = np.bincount(cell[reached], minlength=grid.size if hasattr(grid, "size") else 144 * 72)
    mean = np.bincount(cell[reached], weights=full[reached], minlength=count.size) \
        / np.maximum(count, 1)
    folded_mean = np.zeros(count.size)
    folded_mean[record["fold"]["cells"]] = record["fold"]["delta_m"]
    assert np.abs(folded_mean - mean).max() <= 0.0006
    assert 0 < len(record["fold"]["cells"]) < 40
    assert change.max() == pytest.approx(40.0, rel=0.02)
    # Conservation of the fold: what the world gains is what the fine
    # ground gains, cell for cell and in total.
    area = np.bincount(cell[reached], minlength=count.size).astype(float)
    assert np.sum(folded_mean * area) == pytest.approx(full[reached].sum(), rel=1e-4)

    # The world takes the fold; the continent is out of date and comes back
    # with only the tiles the stroke reaches built again.
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    assert cn.continent_record(str(world), 1)["status"] == "out_of_date"
    second = gen.generate(str(world), 1, workers=1)
    measured = second["generation"]["measured"]
    tiles = len(second["levels"]["standard"]["tiles"])
    assert 0 < measured["tiles_built"] < tiles
    assert measured["tiles_kept"] == tiles - measured["tiles_built"]
    unchanged = [k for k, v in _digests(first).items() if _digests(second)[k][0] == v[0]]
    # A kept tile is the same bytes (a rebuilt one whose stored cells the
    # stroke misses can be too).
    assert len(unchanged) >= measured["tiles_kept"]
    after = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    # Rule 1 both ways: every whole world cell's fine mean is the world's.
    with np.load(world / "world_data.npz") as data:
        world_after = data["elevation"].astype(float).ravel()
        world_land = data["land"].ravel()
    means, whole = _world_cell_means(world, 1, after)
    on_land = whole & world_land
    assert np.abs(means[on_land] - world_after[on_land]).max() < 0.02
    # The world rose by the stroke's mean where it reached.
    rose = world_after - world_before.ravel()
    assert np.allclose(rose[record["fold"]["cells"]], record["fold"]["delta_m"], atol=1e-3)
    # The fine shape is on the continent: the ground under the stroke's
    # path rose by far more than the world cell's mean.
    gained = after - before
    peak = np.unravel_index(np.argmax(np.where(np.isfinite(full), full, -1)), full.shape)
    assert gained[peak] > 20.0
    assert np.corrcoef(gained[full > 1.0], full[full > 1.0])[0, 1] > 0.7

    # The same list gives the same ground: built afresh from this world and
    # its edits, the continent is the bytes the update made.
    gen.delete(str(world), 1)
    afresh = gen.generate(str(world), 1, workers=1)
    assert _digests(afresh) == _digests(second)
    assert afresh["generation"]["scales"] == second["generation"]["scales"]

    # Undo: the edit taken away, the world as it was; both maps get their
    # bytes back.
    _apply_to_world(world, [])
    np.savez_compressed(world / "world_data.npz", **{
        **{name: np.asarray(v) for name, v in np.load(world / "world_data.npz").items()},
        "elevation": world_before.astype(np.float32)})
    cn._ANALYSES.clear()
    third = gen.generate(str(world), 1, workers=1)
    assert _digests(third) == _digests(first)
    assert third["generation"]["reaches"]["digest"] == first["generation"]["reaches"]["digest"]


def test_edits_lay_on_in_the_order_they_were_made(tmp_path, small_tiles):
    world = tmp_path / "world_order"
    _saved_world(tmp_path, "world_order")
    gen.generate(str(world), 1, workers=1)
    raised = cs.fold(str(world), 1, _stroke(8.0, 168.0))["record"]
    flat = cs.fold(str(world), 1, _stroke(8.0, 168.0, tool="flatten", target_m=200.0,
                                           strength=0.9))["record"]
    cf = cn.frame_continent(str(world), 1)
    crop = ct.WorldCrop(72, 144, RADIUS, 0, 72, 0, 144, {})

    def reach(window, order):
        return cs.reaching(order, cf.frame, window.row0, window.row1, window.col0,
                           window.col1, RADIUS)

    windows = [ct.TileWindow(cf.frame, cf.factor, tile, cf.reach_km) for tile in cf.tiles]
    window = next(w for w in windows if len(reach(w, [raised, flat])) == 2)
    z = np.full(window.shape, 500.0) + np.arange(window.shape[1])[None, :]
    one = cs.lay_on(z, window, crop, reach(window, [raised, flat]), RADIUS)
    other = cs.lay_on(z, window, crop, reach(window, [flat, raised]), RADIUS)
    assert np.any(one != z)
    # Raise then flatten is flat ground; flatten then raise is a ridge: the
    # list's order is the order the ground takes them in.
    assert not np.allclose(one, other)
    by_hand = z.copy()
    for op in (raised, flat):
        params = cs.stroke_params({**op, "mode": "stroke"}, RADIUS)
        by_hand = cs.stroke_ground(params, by_hand, window.lat, window.lon, window.cell_km,
                                   reached=window.reached)
    # What is laid on is that change less its mean over each world cell.
    row, col = crop.cell_of(window.lat, window.lon)
    block = (row * 144 + col).ravel()
    count = np.bincount(block, minlength=144 * 72)
    mean = np.bincount(block, weights=(by_hand - z).ravel(), minlength=144 * 72) \
        / np.maximum(count, 1)
    assert np.allclose(one - z, (by_hand - z) - mean[block].reshape(z.shape), atol=1e-6)
    # Each world cell keeps its mean whatever is laid on it.
    row, col = crop.cell_of(window.lat, window.lon)
    block = (row * 144 + col).ravel()
    for laid in (one, other):
        diff = np.bincount(block, weights=(laid - z).ravel(), minlength=144 * 72)
        assert np.abs(diff).max() < 1e-6


def test_a_fold_on_another_grid_paints_the_stroke_and_bad_folds_are_refused():
    grid = Grid(144, 72, RADIUS)
    record = {"mode": "fold", **_stroke(10.0, 20.0),
              "made_on": {"map": "continent", "number": 1, "detail_km": 17.0},
              "fold": {"grid": [36, 72], "cells": [5, 9], "delta_m": [1.5, 2.0]}}
    assert cs.validate_fold(record)["tool"] == "raise"
    z = np.zeros((72, 144))
    cs.apply_fold(grid, z, record)
    # Not the grid it was folded on: the stroke itself, painted on the world.
    assert 100.0 < z.max() <= 400.0 and np.count_nonzero(z) >= 1
    same = {**record, "fold": {"grid": [72, 144], "cells": [5, 9], "delta_m": [1.5, 2.0]}}
    z = np.zeros((72, 144))
    cs.apply_fold(grid, z, same)
    assert z.ravel()[5] == 1.5 and z.ravel()[9] == 2.0 and np.count_nonzero(z) == 2
    for broken in ({**same, "fold": {**same["fold"], "cells": [9, 5]}},
                   {**same, "fold": {**same["fold"], "delta_m": [1.0]}},
                   {**same, "made_on": {"map": "elsewhere"}},
                   {**same, "tool": "forest"}):
        with pytest.raises(ValueError):
            cs.validate_fold(broken)
