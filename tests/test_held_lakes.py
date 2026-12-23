"""A world's lakes come back with its own heightmap (world/held_lakes.py):
the ground alone let a warmer new sky dry them out."""
from base64 import b64encode
import io

import numpy as np
from PIL import Image
import pytest

from studio_routes.jobs import _terrain_upload
from world import flat_climate, flat_sun, heightmap, held_lakes
from world import flat_hydrology as fh
from world.config import PlanetConfig
from world.import_workshop import apply_operations, inspect, read_source
from world.planar_grid import PlanarGrid

W, H = 60, 40


def _ground():
    """A plain sloping east with a wide basin, dry in its eastern half."""
    z = 200.0 + 6.0 * np.arange(W)[None, :] * np.ones((H, 1))
    z[:, :4] = -1500.0
    z[12:26, 30:50] = 150.0 + 4.0 * np.arange(20)[None, :]
    return z


def _levels():
    levels = np.full((H, W), np.nan)
    levels[12:26, 30:40] = 189.0
    return levels


@pytest.fixture
def world(tmp_path):
    """A saved flat world whose basin holds a lake in its lower half."""
    folder = tmp_path / "old"
    folder.mkdir()
    z, levels = _ground(), _levels()
    lake = np.isfinite(levels)
    np.savez(folder / "world_data.npz", elevation=z.astype(np.float32), land=z > 0, lake=lake,
             lake_depth_m=np.where(lake, levels - z, 0.0).astype(np.float32),
             lake_regime_id=np.where(lake, 1, 0).astype(np.int8))
    return str(folder)


def _png(world):
    return open(heightmap.export_heightmap(world)["path"], "rb").read()


def _without_lakes(data):
    """The heightmap as it was written before it carried its lakes."""
    from PIL.PngImagePlugin import PngInfo
    image, info, out = Image.open(io.BytesIO(data)), PngInfo(), io.BytesIO()
    image.load()
    for key, value in image.text.items():
        if key != held_lakes.KEY:
            info.add_text(key, value)
    image.save(out, format="PNG", pnginfo=info)
    return out.getvalue()


def _built(data, folder):
    """The water of a flat world built on an import of ``data`` under a sky
    that dries closed basins out."""
    folder.mkdir()
    upload = {"data_url": "data:image/png;base64," + b64encode(data).decode(), "name": "h.png",
              "interpretation": {"confirmed": True, "kind": "elevation-metres", "outcome": "as_supplied",
                                 "shape": "flat"}}
    (folder / "source.npz").write_bytes(_terrain_upload(upload, str(folder))["bytes"])
    from world.terrain_import import import_heightfield
    cfg = PlanetConfig(width=W, height=H, seed=1, world_shape="flat", terrain_heightmap_path="source.npz",
                       terrain_ground="as_supplied", stellar_irradiance_wm2=1361.0, out_dir=str(folder))
    grid = PlanarGrid(W, H, 40.0, edge="walled")
    terrain = import_heightfield(cfg, grid)
    clim = flat_climate.simulate(grid, cfg, flat_sun.sunlight(grid, cfg), terrain.elevation, terrain.land,
                                 authored_ground=True)
    return clim


def test_a_worlds_lakes_come_back_with_its_heightmap_whatever_the_new_sky(world, tmp_path):
    data = _png(world)
    want = np.isfinite(_levels())
    dried = _built(_without_lakes(data), tmp_path / "before")
    assert (dried.lake & want).sum() < want.sum() / 2, "this sky dries the basin"
    clim = _built(data, tmp_path / "after")
    assert (clim.lake & want).sum() == want.sum()
    # Held where it stood, and no farther up the basin.
    assert not clim.lake[12:26, 41:50].any()
    depth = clim.water.lake_depth_m
    assert depth[20, 30] == pytest.approx(39.0, abs=0.5) and depth[20, 39] == pytest.approx(3.0, abs=0.5)


def test_the_levels_survive_the_png_and_every_turn_of_the_sheet(world):
    source = read_source(_png(world), "h.png")
    np.testing.assert_allclose(source["lakes"], _levels(), atol=held_lakes.STEP_M)
    for steps in ([{"op": "flip", "axis": "vertical"}], [{"op": "rotate", "quarter_turns": 1}],
                  [{"op": "roll", "columns": 7}], [{"op": "crop", "top": 5, "left": 10, "bottom": 30, "right": 45}]):
        turned = apply_operations(source, steps)
        assert turned["lakes"].shape == turned["field"].shape
        wet = np.isfinite(turned["lakes"])
        # Water still stands over its own ground.
        assert wet.any() and (turned["lakes"][wet] > turned["field"][wet]).all()
        assert turned["field"][wet].max() < 190.0
        np.testing.assert_array_equal(turned["lakes_fresh"], wet)
    assert not {"lakes", "lakes_fresh"} & set(apply_operations(source, [{"op": "invert"}]))


def test_the_import_report_says_the_lakes_are_held(world):
    rows = inspect(_png(world), "h.png")["report"]["preserved"]
    assert any(row["what"] == "Lakes" and "carries 1 lake," in row["detail"] for row in rows)


@pytest.mark.parametrize("text", ["", "{}", "not json", '{"height": 40, "width": 60, "low_m": 0, "step_m": 0.01, "cells": "AAAA"}',
                                  '{"height": 41, "width": 60, "low_m": 0, "step_m": 0.01, "cells": ""}'])
def test_lakes_that_cannot_be_read_leave_the_ground_alone(text):
    assert held_lakes.decode(text, (H, W)) is None


def test_a_lake_raised_out_of_its_hollow_is_gone():
    grid = PlanarGrid(W, H, 40.0, edge="walled")
    z, levels = _ground(), _levels()
    raised = z.copy()
    raised[12:26, 30:50] = 230.0     # over the lake, and still under the plain
    month = np.ones((12, H, W))
    for ground, wet in ((z, True), (raised, False)):
        hollows = fh.settle_hollows(grid, ground, ground > 0, preserve_ground=True, held=levels)
        assert hollows.kept[20, 35]
        water = fh.water(grid, PlanetConfig(width=W, height=H, world_shape="flat"), hollows.filled_ground,
                         ground > 0, hollows.kept, 25.0 * month, 1.0 * month, 400.0 * month, 2.6e6, held=levels)
        assert water.lake[20, 35] == wet


def test_a_globes_carried_lakes_are_given_to_its_water_one_level_each():
    from world.sphere import Grid
    grid = Grid(W, 30, 6371.0)
    levels = np.full((30, W), np.nan)
    levels[10, 58:] = levels[10, :2] = 120.0     # one lake across the seam
    levels[20, 20:23], levels[20, 23:25] = 80.0, 95.0   # two that touch
    ground = np.full((30, W), 60.0)
    ground[10, 59] = 40.0
    found = held_lakes.fills(grid, levels, ground, np.ones((30, W), bool))
    assert sorted(row["level_m"] for row in found) == [80.0, 95.0, 120.0]
    assert next(row for row in found if row["level_m"] == 120.0)["lon"] == pytest.approx(float(grid.lon_deg[59]))


def test_a_damaged_note_leaves_the_ground_to_be_read():
    """Lists inside lists, 200,000 deep, stopped the whole import."""
    for text in ("[" * 200_000, "[1]", "5", '{"height": 4}', '{"height": 1e999, "width": 4}'):
        assert held_lakes.decode(text, (4, 4)) is None


@pytest.mark.parametrize("regime, kept", [(1, 2), (4, 2), (3, 3), (None, 3)])
def test_a_lake_that_was_fresh_comes_back_fresh(world, tmp_path, regime, kept):
    """The hollow alone is a closed basin under the drier sky, and closed
    basins are salt; a heightmap that does not say leaves it to the sky."""
    path = tmp_path / "old" / "world_data.npz"
    with np.load(path) as data:
        fields = {name: data[name] for name in data.files}
    del fields["lake_regime_id"]
    if regime:
        fields["lake_regime_id"] = np.where(fields["lake"], regime, 0).astype(np.int8)
    np.savez(path, **fields)
    clim = _built(_png(world), tmp_path / "new")
    want = np.isfinite(_levels())
    assert np.unique(clim.water.lake_regime_id[want]).tolist() == [kept]


@pytest.mark.parametrize("fresh, regime", [(None, "closed_saline"), (False, "closed_saline"), (True, "closed_fresh")])
def test_a_globes_carried_lake_that_was_fresh_is_not_salt(fresh, regime):
    """The globe's settled water (world/settled_water.py) under a dry sky."""
    from test_basin_outlets import CENTRE, basin_world
    from world.hydrology import Hydrology
    cfg, grid, ground, land = basin_world()
    levels = np.full(ground.shape, np.nan)
    levels[CENTRE[0] - 1:CENTRE[0] + 2, CENTRE[1] - 1:CENTRE[1] + 2] = 160.0
    water = Hydrology(grid, cfg, ground, land, np.full(land.shape, 60.0), np.full(land.shape, 28.0))
    water.authored_lake_fills = held_lakes.fills(grid, levels, ground, land)
    if fresh is not None:
        water.carried_lake_sign = np.where(np.isfinite(levels), 1 if fresh else -1, 0)
    model = water.settle_lakes() or water
    held = [node for node in model.lake_nodes if node.routing.get("authored_level")]
    assert [node.regime.replace("small_freshwater_lake", "closed_fresh") for node in held] == [regime]
