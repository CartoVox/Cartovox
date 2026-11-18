"""A flat world's ground and peoples (world/flat_ground.py, world/flat_peoples.py;
docs/design/flat-worlds.md section 10)."""

import os

import numpy as np
import pytest

from world.config import PlanetConfig
from world.planar_grid import planar_grid_for


def _cfg(tmp_path, **kw):
    values = dict(width=120, height=60, world_shape="flat", seed=5,
                  out_dir=str(tmp_path / "flat"))
    values.update(kw)
    return PlanetConfig(**values)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from world import flat_climate, flat_ground, flat_sun, flat_tectonics, flat_world
    cfg = _cfg(tmp_path_factory.mktemp("peoples"))
    grid = planar_grid_for(cfg)
    tec = flat_tectonics.build(grid, cfg, np.random.default_rng(cfg.seed))
    sun = flat_sun.sunlight(grid, cfg)
    clim = flat_climate.simulate(grid, cfg, sun, tec.elevation, tec.land)
    tec.elevation = clim.ground_m
    ground = flat_ground.build(grid, cfg, tec, clim)
    landmass_id, _rows = flat_world.label_landmasses(grid, tec.land)
    fields = flat_world.world_fields(grid, tec, sun, clim, landmass_id)
    fields.update(flat_ground.archive_fields(ground))
    return cfg, grid, tec, ground, fields


def test_the_ground_is_saved_under_the_globes_names(world):
    from world.flat_peoples import missing_fields
    _cfg_, grid, tec, ground, fields = world
    land = tec.land
    assert missing_fields(fields) == []
    for name in ("soil_fertility", "soil_depth_m", "canopy", "resource_development_potential",
                 "farming_potential", "groundwater_storage_mm", "aquifer_thickness_m"):
        values = np.asarray(fields[name], dtype=float)
        assert values.shape == land.shape and np.isfinite(values).all(), name
    assert 0.0 <= fields["soil_fertility"][land].min() <= fields["soil_fertility"][land].max() <= 1.0
    assert fields["soil_fertility"][land].mean() > 0.2
    # Somewhere grows a crop and holds a forest; the sea grows neither.
    assert (fields["farming_potential"][land] > 0.05).any()
    assert fields["canopy"][land].max() > 0.5 and not fields["canopy"][~land].any()
    assert (fields["groundwater_storage_mm"][land] > 0).mean() > 0.5
    assert int(fields["aquifer_id"].max()) >= 1


def test_the_seasons_are_the_flat_suns_months(world):
    from world.flat_ground import seasons
    from world import flat_climate, flat_sun
    cfg, grid, tec, _ground, _fields = world
    clim = flat_climate.simulate(grid, cfg, flat_sun.sunlight(grid, cfg), tec.elevation, tec.land)
    frames = seasons(clim)
    assert list(frames) == list(cfg.seasons)
    year = np.mean([frame["precip_mm"] for frame in frames.values()], axis=0)
    # Each season's rain is a yearly rate: the four together near the year's.
    assert np.median(year[tec.land] / np.maximum(clim.precipitation_mm[tec.land], 1.0)) == \
        pytest.approx(1.0, abs=0.25)


def test_flat_civilisation_settles_names_and_joins_a_flat_world(world):
    from world.flat_peoples import flat_civilisation
    cfg, grid, tec, _ground, fields = world
    lines = []
    result = flat_civilisation(grid, fields, cfg, log=lines.append)
    civ, settle = result.civ, result.settle
    land = tec.land
    places = civ.cradles + civ.secondary + civ.towns
    assert civ.cradles and civ.secondary and civ.towns
    assert all(land[int(p["row"]), int(p["col"])] for p in places)
    # Hearths keep their separation on the plane's own metric.
    seats = [(grid.x_km[int(p["col"])], grid.y_km[int(p["row"])]) for p in civ.cradles]
    nearest = min(float(np.hypot(a[0] - b[0], a[1] - b[1]))
                  for i, a in enumerate(seats) for b in seats[i + 1:])
    assert nearest >= cfg.cradle_min_separation_km - grid.cell_km
    assert settle.roads
    for road in settle.roads:
        road = np.asarray(road)
        assert land[road[:, 0], road[:, 1]].all()
        steps = np.abs(np.diff(road, axis=0))
        assert steps.max() <= 1                    # never across the sheet's seam
    realm = np.asarray(settle.realm)
    assert (realm[land] >= 0).mean() > 0.2 and not (realm[~land] >= 0).any()
    names = result.names
    assert names["world"] and len(names["cities"]) >= len(civ.cradles)
    assert all(names["cities"].get(f"C{i}") for i in range(1, len(civ.cradles) + 1))
    summary = result.summary
    assert summary["counts"]["capitals"] == len(civ.cradles)
    assert summary["places"][0]["name"] == names["cities"]["C1"]
    assert any("cradles" in line for line in lines)


def test_flat_civilisation_refuses_a_globe_or_missing_ground(world):
    from world.flat_peoples import flat_civilisation
    from world.sphere import Grid
    cfg, grid, _tec, _ground, fields = world
    with pytest.raises(ValueError, match="soil_fertility"):
        flat_civilisation(grid, {k: v for k, v in fields.items() if k != "soil_fertility"}, cfg)
    with pytest.raises(ValueError, match="plane"):
        flat_civilisation(Grid(grid.w, grid.h, 6371.0), fields, cfg)


def test_the_flat_build_saves_the_ground(tmp_path):
    from world.flat_world import SCHEMA_VERSION, build
    from world.manifest import read_json
    cfg = _cfg(tmp_path, width=80, height=40)
    summary = build(cfg)
    folder = cfg.out_dir
    with np.load(os.path.join(folder, "world_data.npz")) as data:
        for name in ("soil_fertility", "resource_development_potential", "farming_potential",
                     "canopy", "groundwater_storage_mm", "aquifer_id", "resource_iron"):
            assert name in data.files, name
    assert read_json(os.path.join(folder, "aquifers.json"), None) is not None
    assert read_json(os.path.join(folder, "domestication.json"), None) is not None
    flat = summary["flat_world"]
    assert flat["schema_version"] == SCHEMA_VERSION == 6
    assert 0.0 < flat["ground"]["soil_fertility"] < 1.0
