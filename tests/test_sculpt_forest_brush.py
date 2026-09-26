"""The Forest and Clearing brushes paint where trees grow, not where the
ground is.

The tester asked for forest generation "in the world brief and also in
sculpt if it makes sense". The brief half is ``forest_cover``; the brushes
are ordinary stroke records that ride the pending list, undo and the rebuild,
and become a per-cell multiplier on ``forest_cover`` that ``classify`` reads.
They never move a cell of elevation, so the live terrain shows nothing and
the trees appear in Quick look and after Apply.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pytest

from test_forest_cover import FOREST, _world as _biome_world
from world.biomes import BIOME_INDEX, classify
from world.config import CONFIG, apply_dict_overrides
from world.override import apply_elevation_nudges
from world.sculpt_stroke import (
    CLEARING_FLOOR, FOREST_GAIN, apply_stroke, combine_woodland, stroke_mask,
    woodland_from_strokes,
)
from world.sphere import Grid


def _stroke(tool, lon=0.0, **extra):
    """A meridional stroke down the 48 x 24 biome world at ``lon``."""
    op = {"id": f"edit_{tool}", "mode": "stroke", "tool": tool, "radius_km": 1500,
          "hardness": 0.5, "strength": 1.0, "enabled": True,
          "path": [{"lat": -40, "lon": lon}, {"lat": 40, "lon": lon}]}
    op.update(extra)
    return op


def test_the_woodland_field_rises_under_a_forest_and_falls_under_a_clearing():
    grid = Grid(48, 24, 6371.0)
    assert woodland_from_strokes(grid, []) is None
    assert woodland_from_strokes(grid, [dict(_stroke("raise"), delta_m=300)]) is None

    forest = woodland_from_strokes(grid, [_stroke("forest")])
    clearing = woodland_from_strokes(grid, [_stroke("clearing")])
    under = stroke_mask(grid, _stroke("forest"))
    assert forest.shape == (24, 48) and under.any()
    assert forest[under].max() == pytest.approx(FOREST_GAIN)
    assert clearing[under].min() == pytest.approx(CLEARING_FLOOR)
    assert np.all(forest[~under] == 1.0) and np.all(clearing[~under] == 1.0)
    assert np.all(forest >= 1.0) and np.all(clearing <= 1.0)

    # Half strength goes half way; strokes compose in record order; a
    # disabled record and one aimed at the sea do nothing.
    half = woodland_from_strokes(grid, [_stroke("forest", strength=0.5)])
    assert half[under].max() == pytest.approx(1.0 + (FOREST_GAIN - 1.0) * 0.5)
    both = woodland_from_strokes(grid, [_stroke("forest"), _stroke("clearing")])
    assert np.allclose(both, forest * clearing)
    assert woodland_from_strokes(grid, [_stroke("forest", enabled=False)]) is None
    assert woodland_from_strokes(grid, [_stroke("forest", affect="sea")]) is None
    assert combine_woodland(None, None) is None
    assert np.allclose(combine_woodland(None, forest, clearing), both)


def test_a_forest_stroke_raises_forest_and_canopy_and_the_deserts_stay():
    grid, elev, land, climate, hydro = _biome_world()
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
    before, canopy_before, _ = classify(grid, cfg, elev, land, climate, hydro)
    # The stroke runs down the steppe of the rainfall ramp (aridity 0.5 to
    # 1 lies between 146 W and 101 W): dry enough to be open, not desert.
    forest = _stroke("forest", lon=-120.0)
    field = woodland_from_strokes(grid, [forest])
    after, canopy_after, _ = classify(grid, cfg, elev, land, climate, hydro,
                                      woodland=field)
    forested = np.isin(after, FOREST)
    assert forested.mean() > np.isin(before, FOREST).mean()
    assert canopy_after.mean() > canopy_before.mean()
    desert = np.isin(before, [BIOME_INDEX[key] for key in
                              ("hot_desert", "cold_desert", "polar_desert")])
    assert desert.any()
    assert np.array_equal(after[desert], before[desert]), "deserts are never touched"
    # Cells the stroke never reached are exactly as they were.
    untouched = ~stroke_mask(grid, forest)
    assert np.array_equal(after[untouched], before[untouched])

    # A clearing through forest the climate only just carries opens it.
    cleared, canopy_cleared, _ = classify(
        grid, cfg, elev, land, climate, hydro,
        woodland=woodland_from_strokes(grid, [_stroke("clearing", lon=20.0)]))
    assert np.isin(cleared, FOREST).mean() < np.isin(before, FOREST).mean()
    assert canopy_cleared.mean() < canopy_before.mean()


def test_forest_and_clearing_move_no_ground():
    grid = Grid(48, 24, 6371.0)
    rng = np.random.default_rng(3)
    elevation = rng.normal(0.0, 500.0, size=(24, 48))
    out = elevation.copy()
    apply_stroke(grid, out, _stroke("forest"))
    apply_stroke(grid, out, _stroke("clearing", keep_coast=True, affect="land"))
    assert np.array_equal(out, elevation)
    rebuilt = apply_elevation_nudges(
        grid, elevation.copy(), [_stroke("forest"), _stroke("clearing")])
    assert np.array_equal(rebuilt, elevation)
    # And yet the mask names the footprint, so a partial rebuild knows the
    # biomes there are the ones that change.
    assert stroke_mask(grid, _stroke("forest")).any()


def test_quick_look_shows_the_painted_forest(tmp_path):
    from world import quick_look as ql
    height, width = 72, 144
    rows, cols = np.mgrid[0:height, 0:width]
    elevation = np.full((height, width), -3500.0)
    continent = ((rows - 36) / 18.0) ** 2 + ((cols - 72) / 40.0) ** 2 < 1.0
    elevation[continent] = 300.0
    np.savez_compressed(os.path.join(tmp_path, "world_data.npz"),
                        elevation=elevation.astype(np.float32))
    with open(os.path.join(tmp_path, "world_config.json"), "w") as handle:
        json.dump({"radius_km": 6100.0, "width": width, "height": height}, handle)
    forest = _stroke("forest", radius_km=900,
                     path=[{"lat": -25.0, "lon": 0.0}, {"lat": 25.0, "lon": 0.0}])
    nothing = ql.quick_look(str(tmp_path), "w", [], width=72)
    look = ql.quick_look(str(tmp_path), "w", [forest], width=72)
    assert look["operation_count"] == 1
    assert look["before"] == nothing["before"]
    assert look["after"] != look["before"], "the trees show in the picture"
    assert look["changes"]["land_km2_change"] == 0, "no ground moved"
    cleared = ql.quick_look(str(tmp_path), "w", [forest, _stroke("clearing", radius_km=900,
                            path=forest["path"])], width=72)
    assert cleared["after"] != look["after"]
