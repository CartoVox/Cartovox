"""Regression tests for the causal bedrock and soil layer."""

import os
import tempfile
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world.biomes import BIOME_INDEX
from world.cell_inspector import inspect_world_cell
from world.civilization import Civilization
from world.config import CONFIG
from world.render import render_soils
from world.scientific_export import FIELD_METADATA
from world.sphere import Grid
from world.surface import (
    BEDROCK_INDEX,
    SOIL_INDEX,
    SurfaceGeology,
)
from world.tectonics import ARC


def synthetic_surface_world(width=96, height=48):
    grid = Grid(width, height, CONFIG.radius_km)
    land = grid.xyz[..., 0] > -0.55
    elevation = np.where(land, 380.0, -3200.0)
    elevation += np.where(land, 600.0 * np.maximum(grid.xyz[..., 2], 0.0), 0.0)

    boundary = np.zeros((height, width), np.int8)
    boundary[:, width * 3 // 4] = ARC
    continental = land.copy()
    tectonics = SimpleNamespace(
        btype=boundary,
        b_intensity=(boundary > 0).astype(float),
        continental_mask=continental,
        hotspots=[],
    )

    temperature = 25.0 - 30.0 * np.abs(grid.lat2d_deg) / 90.0
    precipitation = 900.0 + 900.0 * np.cos(grid.lat2d) ** 2
    climate = SimpleNamespace(
        temp_annual=temperature,
        precip_annual=precipitation,
        ice_fraction=np.clip((np.abs(grid.lat2d_deg) - 67.0) / 15.0, 0.0, 1.0),
    )

    # Hydrology exposes a dimensionless rise/run gradient (metres per metre).
    slope = np.full((height, width), 0.012)
    drainage = np.full((height, width), 800.0)
    floodplain = land & (grid.lon2d_deg < -85.0) & (np.abs(grid.lat2d_deg) < 24.0)
    slope[floodplain] = 0.0008
    drainage[floodplain] = 3000000.0
    lake = np.zeros((height, width), bool)
    water = ~land | lake
    hydrology = SimpleNamespace(
        max_slope=slope,
        drainage_km2=drainage,
        water=water,
        lake=lake,
        is_river=floodplain,
        river_branches=[],
        rivers=[],
    )

    biome = np.full((height, width), BIOME_INDEX["temperate_forest"], np.int16)
    biome[floodplain] = BIOME_INDEX["temperate_grass"]
    biome[np.abs(grid.lat2d_deg) > 62.0] = BIOME_INDEX["tundra"]
    aridity = np.where(land, 1.15, 0.0)
    cfg = replace(CONFIG, width=width, height=height, seed=4471)
    return grid, cfg, elevation, land, tectonics, climate, hydrology, biome, aridity


def test_surface_geology_is_deterministic_bounded_and_causally_varied():
    args = synthetic_surface_world()
    first = SurfaceGeology(*args).run()
    second = SurfaceGeology(*args).run()

    np.testing.assert_array_equal(first.soil_id, second.soil_id)
    np.testing.assert_allclose(first.fertility, second.fertility)
    assert np.all((first.fertility >= 0.0) & (first.fertility <= 1.0))
    assert np.all((first.rockiness >= 0.0) & (first.rockiness <= 1.0))
    assert np.all((first.drainage >= 0.0) & (first.drainage <= 1.0))
    assert np.all(first.soil_depth_m >= 0.0)

    alluvial = first.soil_id == SOIL_INDEX["alluvial"]
    volcanic = first.soil_id == SOIL_INDEX["volcanic"]
    shield = first.bedrock_id == BEDROCK_INDEX["ancient_shield"]
    assert alluvial.any()
    assert volcanic.any()
    assert shield.any()
    assert float(np.median(first.fertility[alluvial])) > float(
        np.median(first.fertility[shield]))
    assert first.summary["median_depth_m"] > 0.0


def test_measured_soils_change_settlement_suitability():
    width, height = 40, 20
    grid = Grid(width, height, CONFIG.radius_km)
    shape = (height, width)
    land = np.ones(shape, bool)
    elevation = np.full(shape, 250.0)
    temperature = np.full(shape, 16.0)
    precipitation = np.full(shape, 850.0)
    seasons = {
        str(index): {"temperature": np.full(shape, value)}
        for index, value in enumerate((9.0, 16.0, 23.0, 15.0))
    }
    climate = SimpleNamespace(
        temp_annual=temperature,
        temp_coldest=np.full(shape, 5.0),
        temp_warmest=np.full(shape, 25.0),
        precip_annual=precipitation,
        precip_wettest=np.full(shape, 1000.0),
        precip_driest=np.full(shape, 700.0),
        seasons=seasons,
    )
    hydro = SimpleNamespace(
        max_slope=np.full(shape, 0.006),
        discharge_m3yr=np.full(shape, 2.0e8),
        drainage_km2=np.full(shape, 4000.0),
        water=np.zeros(shape, bool),
        tides=None,
    )
    fertile = np.full(shape, 0.16)
    fertile[:, : width // 2] = 0.92
    rocky = np.full(shape, 0.82)
    rocky[:, : width // 2] = 0.08
    surface = SimpleNamespace(
        fertility=fertile,
        rockiness=rocky,
        drainage=np.full(shape, 0.72),
        soil_depth_m=np.where(rocky < 0.5, 2.2, 0.22),
    )
    civilization = Civilization(
        grid, replace(CONFIG, width=width, height=height), elevation, land,
        climate, hydro,
        np.full(shape, BIOME_INDEX["temperate_grass"], np.int16),
        np.zeros(shape), np.full(shape, 1.0), surface=surface)

    suitability = civilization.score()

    assert float(suitability[:, : width // 2].mean()) > float(
        suitability[:, width // 2:].mean()) + 0.25
    assert "soil_fertility" in civilization.components
    assert "soil_workability" in civilization.components


def test_soil_map_inspector_and_scientific_allowlist_expose_the_new_layer():
    args = synthetic_surface_world(width=80, height=40)
    grid, cfg, elevation, land, _, _, hydrology, _, _ = args
    surface = SurfaceGeology(*args).run()
    with tempfile.TemporaryDirectory() as root:
        target = os.path.join(root, "soils.png")
        render_soils(grid, cfg, elevation, land, hydrology, surface, target)
        assert Image.open(target).size == (80, 40)

        np.savez_compressed(
            os.path.join(root, "world_data.npz"),
            elevation=elevation.astype(np.float32), land=land,
            biome_id=np.zeros(land.shape, np.int16),
            realm=np.full(land.shape, -1, np.int16),
            plate_id=np.zeros(land.shape, np.int16),
            boundary_type=np.zeros(land.shape, np.int8),
            bedrock_id=surface.bedrock_id, soil_id=surface.soil_id,
            soil_depth_m=surface.soil_depth_m,
            soil_fertility=surface.fertility,
            soil_rockiness=surface.rockiness,
            soil_drainage=surface.drainage,
            soil_organic_carbon=surface.organic_carbon,
            surface_crust_age_myr=surface.crust_age_myr,
            igneous_province_intensity=surface.igneous_province_intensity,
        )
        cell = inspect_world_cell(root, 0.0, -120.0)
        geology = cell["surface_geology"]
        assert geology["soil"] is not None
        assert geology["bedrock"] is not None
        assert geology["soil_depth_m"] is not None
        assert geology["surface_crust_age_myr"] is not None
        assert geology["flood_basalt_intensity"] is not None

    expected = {
        "bedrock_id", "soil_id", "soil_depth_m", "soil_fertility",
        "soil_rockiness", "soil_drainage", "soil_organic_carbon",
        "surface_crust_age_myr", "igneous_province_intensity",
    }
    assert expected <= FIELD_METADATA.keys()


def _wet_flat_world(aridity_value, *, gathering=True, dry_season=False):
    """The synthetic world with one flat patch whose wetness can be set.

    The patch lies away from the floodplain and the arc. `gathering` gives it
    a dozen cells of ground draining in (a valley floor); without it the same
    flat only catches its own rain. `dry_season` gives its climate a season
    with almost no rain.
    """
    (grid, cfg, elevation, land, tectonics, climate, hydrology, biome,
     aridity) = synthetic_surface_world()
    patch = (land & (grid.lon2d_deg > -60.0) & (grid.lon2d_deg < -40.0)
             & (np.abs(grid.lat2d_deg) < 20.0))
    hydrology.max_slope = np.where(patch, 0.0008, hydrology.max_slope)
    if gathering:
        hydrology.drainage_km2 = np.where(
            patch, 12.0 * grid.cell_area_km2, hydrology.drainage_km2)
    aridity = np.where(patch, aridity_value, aridity)
    rain = np.asarray(climate.precip_annual, dtype=float)
    driest = rain * (0.02 if dry_season else 1.0)
    climate.seasons = {name: {"precip_raw": value} for name, value in (
        ("midwinter", driest), ("spring", rain), ("midsummer", rain),
        ("autumn", rain))}
    args = (grid, cfg, elevation, land, tectonics, climate, hydrology,
            biome, aridity)
    return SurfaceGeology(*args).run(), patch


def test_waterlogged_ground_is_on_humid_flats_not_dry_ones():
    # `aridity` is rainfall over the Koeppen dry threshold: higher is wetter.
    # The waterlogging ramp once ran the other way, so a steppe flat drained
    # worst and a humid one drained freely.
    humid, patch = _wet_flat_world(2.0)
    steppe, _ = _wet_flat_world(0.7)
    assert float(humid.drainage[patch].mean()) < float(steppe.drainage[patch].mean()) - 0.2
    assert float(humid.organic_carbon[patch].mean()) > float(
        steppe.organic_carbon[patch].mean()) + 0.2
    assert not (steppe.soil_id[patch] == SOIL_INDEX["peat"]).any()
    assert (humid.soil_id[patch] == SOIL_INDEX["peat"]).mean() > 0.5


def test_peat_needs_water_gathering_and_a_wet_driest_season():
    # A humid flat that only catches its own rain is not a valley bog: on a
    # coarse grid half the land reads as flat, and waterlogging all of it put
    # peat under ~40% of a world's land.
    lone, patch = _wet_flat_world(2.0, gathering=False)
    assert not (lone.soil_id[patch] == SOIL_INDEX["peat"]).any()
    gathered, _ = _wet_flat_world(2.0)
    assert float(gathered.drainage[patch].mean()) < float(lone.drainage[patch].mean()) - 0.2
    # A flat that floods in one season and bakes in another is still poorly
    # drained, but grows no peat: it never stays wet long enough.
    seasonal, _ = _wet_flat_world(2.0, dry_season=True)
    np.testing.assert_allclose(seasonal.drainage[patch], gathered.drainage[patch])
    assert not (seasonal.soil_id[patch] == SOIL_INDEX["peat"]).any()
