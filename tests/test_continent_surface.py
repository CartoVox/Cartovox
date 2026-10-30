"""Surface and life on a continent's tiles (docs/continent-maps.md, phase C5):
biomes, wetlands, soils, resources, dunes, wild life's realms and farming
classified on each tile's fine ground and water, and drawn by the viewer."""

import io
import os

import numpy as np
import pytest
from PIL import Image

from world import continent_generation as gen
from world import continent_surface as cs
from world import continent_tiles as ct
from world import continent_views as cv
from world import continents as cn
from world.biomes import BIOME_INDEX, fold_small_deserts, wetland_classes
from world.sphere import Grid

from test_continent_generation import RADIUS, _hashes, _saved_world, small_tiles  # noqa: F401


def _window(frame_cells=40, factor=4):
    from world.frames import LAEAFrame
    frame = LAEAFrame(10.0, 20.0, 10.0, frame_cells, frame_cells, RADIUS)
    tile = {"id": "0-0", "row": 0, "col": 0, "core": [0, frame_cells, 0, frame_cells],
            "halo": [0, frame_cells, 0, frame_cells]}
    return ct.TileWindow(frame, factor, tile, reach_km=1.0e6, margin_blocks=0)


def test_the_plane_grid_repeats_its_edges_and_folds_only_whole_deserts():
    grid = cs.PlaneGrid(_window(), RADIUS)
    values = np.arange(grid.h * grid.w, dtype=float).reshape(grid.h, grid.w)
    north, ne, east = grid.neighbors8(values)[:3]
    # The window's edge repeats rather than wrapping to the far side.
    assert np.array_equal(north[0], values[0])
    assert np.array_equal(east[:, -1], values[:, -1])
    assert ne[5, 5] == values[4, 6]
    assert np.allclose(grid.smooth(np.ones((grid.h, grid.w)), passes=3), 1.0)
    # A small desert inside the window folds into the steppe round it; one
    # the window cuts off at its edge may be part of a larger one, and stays.
    biome = np.full((grid.h, grid.w), BIOME_INDEX["cold_steppe"], dtype=np.int16)
    biome[10:13, 10:13] = BIOME_INDEX["hot_desert"]
    biome[0:3, 20:23] = BIOME_INDEX["hot_desert"]
    land = np.ones(biome.shape, dtype=bool)
    out = fold_small_deserts(grid, biome, land, biome.copy(), 40000.0)
    assert (out[10:13, 10:13] == BIOME_INDEX["cold_steppe"]).all()
    assert (out[0:3, 20:23] == BIOME_INDEX["hot_desert"]).all()


def test_wetland_water_from_the_tiles_names_the_wetlands_kind():
    grid = Grid(16, 8, RADIUS)
    shape = (grid.h, grid.w)
    out = np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16)
    land = np.ones(shape, dtype=bool)
    sources = np.zeros(shape, dtype=np.int8)
    sources[3, 4] = 1           # a flood plain
    sources[5, 9] = 3           # a delta

    class Climate:
        temp_warmest = np.full(shape, 26.0)
        precip_annual = np.full(shape, 900.0)
        temp_coldest = np.full(shape, 5.0)
        temp_annual = np.full(shape, 14.0)

    class Hydro:
        max_slope = np.full(shape, 0.05)
        lake = np.zeros(shape, dtype=bool)

    result, drivers = wetland_classes(grid, out, land, elev=np.full(shape, 50.0),
                                      climate=Climate, hydro=Hydro,
                                      aridity=np.full(shape, 1.4), moisture=np.full(shape, 1.0),
                                      sources=sources)
    # Hot summers under forest flood as swamp; nothing else is wet.
    assert result[3, 4] == BIOME_INDEX["swamp"] and result[5, 9] == BIOME_INDEX["swamp"]
    assert drivers["flood"][3, 4] and drivers["delta"][5, 9]
    assert (result[sources == 0] == BIOME_INDEX["temperate_forest"]).all()


def test_the_hazard_rules_measure_a_continents_square_cells():
    from world.field_source import ContinentFieldSource, WorldFieldSource
    from world.frames import LAEAFrame
    from world.hazard_maps import _Geo, _geo_for

    class Continent(ContinentFieldSource):
        frame = LAEAFrame(40.0, 10.0, 7.0, 60, 30, RADIUS)

    geo = _geo_for(Continent(WorldFieldSource("unused"), 1), 15, 30, RADIUS)
    assert geo.dlat_km == pytest.approx(14.0) and np.allclose(geo.dlon_km, 14.0)
    assert geo.lat.shape == (15,) and 30.0 < geo.lat.mean() < 50.0
    world = _geo_for("a world folder", 90, 180, RADIUS)
    assert type(world) is _Geo and world.dlat_km == pytest.approx(np.pi * RADIUS / 90)


def _surface_world(root):
    """The generation tests' world, with the surface and life it saved:
    temperate forest on the hills, a dune sea in the east, two realms of
    wild life split down the date line and a farming origin."""
    world = _saved_world(root, "world_c5")
    path = world / "world_data.npz"
    with np.load(path) as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    land = arrays["land"]
    cols = np.indices(land.shape)[1]
    biome = np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"])
    arrays.update({
        "biome_id": biome.astype(np.int16),
        "aridity": np.where(land, 1.3, 0.0).astype(np.float32),
        "bio_realm": np.where(land, np.where(cols < 70, 1, 0), -1).astype(np.int16),
        "farming_origin": np.where(land, 2, -1).astype(np.int16),
        "resource_copper": np.where(land, 0.7, 0.0).astype(np.float32),
        "resource_iron": np.where(land, 0.3, 0.0).astype(np.float32),
        "glacial_intensity": np.where(land, 0.25, 0.0).astype(np.float32),
        "dune_type_id": np.where(land & (cols > 135), 2, 0).astype(np.int8),
        "dune_height_m": np.where(land & (cols > 135), 40.0, 0.0).astype(np.float32),
    })
    np.savez_compressed(path, **arrays)
    return world


def test_a_continent_classifies_its_surface_on_its_own_ground(tmp_path, small_tiles):
    world = _surface_world(tmp_path)
    before = _hashes(world)
    labels = []
    record = gen.generate(str(world), 1, workers=1,
                          progress=lambda fraction, label: labels.append((fraction, label)))
    assert record["status"] == "generated"
    assert any(label.startswith("Growing the continent's forests") for _f, label in labels)
    fractions = [fraction for fraction, _label in labels]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    tiles = record["levels"]["standard"]["tiles"]
    for tile in tiles:
        path = cs.surface_path(str(world), 1, tile["id"])
        assert tile["surface_digest"] == gen.file_digest(path)
        assert tile["surface_algorithm"] == cs.SURFACE_ALGORITHM
        assert set(cs.TILE_FIELDS) <= set(gen.read_tile(path))
    assert record["generation"]["measured"]["disk_bytes"] == sum(
        t["bytes"] + t["water_bytes"] + t["surface_bytes"] for t in tiles) + record[
        "generation"]["places"]["bytes"]

    owner = gen.tile_owner(str(world), 1)
    fields = gen.generated_fields(str(world), 1, list(cs.TILE_FIELDS) + ["land", "elevation"])
    inland = (owner >= 0) & fields["land"]
    sea = (owner >= 0) & ~fields["land"]
    biome = fields["biome_id"]
    # The fine climate classifies the land (a mild, wet climate: forest);
    # the sea keeps the sea's classes.
    assert (biome[inland] >= BIOME_INDEX["ice_cap"]).all()
    assert (biome[sea] < BIOME_INDEX["lake"]).all()
    assert np.mean(np.isin(biome[inland], [BIOME_INDEX["temperate_forest"],
                                           BIOME_INDEX["temperate_rain"]])) > 0.5
    assert 0.0 <= fields["canopy"][inland].min() and fields["canopy"][inland].max() <= 1.0
    # Wild life's realms are the world's, edged between its cells.
    assert set(np.unique(fields["bio_realm"][inland]).tolist()) == {0, 1}
    # Resources keep the world's leading deposit and its rule for it.
    from world.resources import RESOURCE_INDEX
    assert (fields["resource_primary_id"][inland] == RESOURCE_INDEX["copper"]).mean() > 0.9
    assert np.allclose(fields["glacial_intensity"][inland], 0.25, atol=1e-3)
    # Soils, farming and their measures are on the fine land only.
    assert (fields["soil_id"][sea] == 0).all() and (fields["soil_id"][inland] > 0).all()
    assert fields["farming_potential"][inland].max() > 0.0
    assert (fields["farming_origin"][inland & (fields["wild_crop_count"] > 0)] == 2).all()

    # The same bytes in reverse order and in a worker pool.
    analysis = cn.analyse(str(world))
    continent = cn._find(analysis, 1)
    inputs = gen._world_inputs(str(world), analysis, continent)
    inputs["seed"] = record["generation"]["seed"]
    cf = continent["frames"]["standard"]
    tasks = gen._tasks(str(world), 1, cf, inputs, record["generation"]["scales"], "surface",
                       cf.tiles)
    backwards = {}
    for task in reversed(tasks):
        task["path"] = str(tmp_path / "reversed" / f"{task['tile']['id']}.npz")
        backwards[task["tile"]["id"]] = gen.run_tile(task)["digest"]
    assert [backwards[t["id"]] for t in cf.tiles] == [t["surface_digest"] for t in tiles]

    # Generating again keeps every surface archive as it is.
    stamps = {t["id"]: os.stat(cs.surface_path(str(world), 1, t["id"])).st_mtime_ns
              for t in tiles}
    gen.generate(str(world), 1, workers=1)
    assert stamps == {t["id"]: os.stat(cs.surface_path(str(world), 1, t["id"])).st_mtime_ns
                      for t in tiles}
    # A lost surface archive is classified again, alone.
    os.remove(cs.surface_path(str(world), 1, tiles[0]["id"]))
    again = gen.generate(str(world), 1, workers=1)
    assert [t["surface_digest"] for t in again["levels"]["standard"]["tiles"]] == \
        [t["surface_digest"] for t in tiles]

    # The viewer draws the surface's views and reads them in a cell.
    info = cv.describe(str(world), 1)
    for view in ("biomes", "natural_colour", "soils", "vegetation_types", "seismic_hazard"):
        assert info["catalog_views"][{"natural_colour": "natural_colour"}.get(view, view)]
        image = Image.open(io.BytesIO(cv.render_tile(str(world), 1, view, 0, 0, 0)))
        assert image.size == (cv.TILE_SIZE, cv.TILE_SIZE)
    row, col = np.argwhere(inland)[len(np.argwhere(inland)) // 2]
    height, width = inland.shape
    cell = cv.read_cell(str(world), 1, (col + 0.5) / width, (row + 0.5) / height)
    from world.biomes import BIOME_NAMES
    assert cell["biome"] == BIOME_NAMES[int(biome[row, col])]
    assert {"soil", "canopy", "farming_potential", "resource"} <= set(cell)
    # Nothing of the world's own changed.
    assert _hashes(world) == before
