"""Regression tests for causal geological resource prospectivity."""

from contextlib import nullcontext
import os
import tempfile
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from world.biomes import BIOME_INDEX
from world.cell_inspector import inspect_world_cell
from world.civilization import Civilization
from world.config import CONFIG
from world.render import render_resources
from world.resources import GeologicalResources, RESOURCE_INDEX
from world.scientific_export import FIELD_METADATA
from world.sphere import Grid
from world.surface import BEDROCK_INDEX
from world.tectonics import ARC, RIFT


def synthetic_resource_world(width=96, height=48):
    grid = Grid(width, height, CONFIG.radius_km)
    shape = (height, width)
    land = grid.xyz[..., 0] > -0.72
    elevation = np.where(land, 420.0, -3500.0)
    elevation += np.where(land, 1100.0 * np.maximum(grid.xyz[..., 2], 0.0), 0.0)

    bedrock = np.full(shape, BEDROCK_INDEX["continental"], np.int16)
    sedimentary = land & (grid.lon2d_deg < -45.0)
    shield = land & (grid.lon2d_deg >= -45.0) & (grid.lon2d_deg < 50.0)
    volcanic = land & (grid.lon2d_deg >= 50.0)
    bedrock[sedimentary] = BEDROCK_INDEX["sedimentary_basin"]
    bedrock[shield] = BEDROCK_INDEX["ancient_shield"]
    bedrock[volcanic] = BEDROCK_INDEX["volcanic_arc"]
    bedrock[land & (grid.lon2d_deg > 120.0)] = BEDROCK_INDEX["rift_basalt"]

    aridity = np.where(grid.lat2d_deg > 10.0, 0.35, 1.15)
    surface = SimpleNamespace(
        bedrock_id=bedrock,
        crust_age_myr=np.where(shield, 2400.0, np.where(sedimentary, 180.0, 45.0)),
        rockiness=np.where(shield, 0.72, 0.24),
        organic_carbon=np.where(sedimentary, 0.72, 0.20),
        drainage=np.where(volcanic, 0.70, 0.46),
        aridity=aridity,
    )
    boundary = np.zeros(shape, np.int16)
    boundary[:, width * 3 // 4] = ARC
    boundary[:, width * 7 // 8] = RIFT
    tectonics = SimpleNamespace(
        btype=boundary,
        interior_basins=[{
            "lat": 0.0, "lon": -105.0, "radius_km": 1050.0,
        }],
    )
    temperature = 26.0 - 30.0 * np.abs(grid.lat2d_deg) / 90.0
    precipitation = np.where(grid.lat2d_deg > 10.0, 260.0, 1350.0)
    climate = SimpleNamespace(
        temp_annual=temperature,
        precip_annual=precipitation,
    )
    drainage_km2 = np.full(shape, 5000.0)
    drainage_km2[:, width // 2] = 350000.0
    hydrology = SimpleNamespace(
        drainage_km2=drainage_km2,
        salt_pan=sedimentary & (grid.lat2d_deg > 20.0),
        lake=np.zeros(shape, bool),
        river_branches=[],
        rivers=[],
        is_river=np.zeros(shape, bool),
        land=land,
    )
    glaciation = SimpleNamespace(
        erosion_m=np.where(shield & (np.abs(grid.lat2d_deg) > 35.0), 95.0, 0.0)
    )
    cfg = replace(CONFIG, width=width, height=height, seed=7719)
    return (grid, cfg, elevation, land, tectonics, climate, hydrology,
            surface, glaciation, sedimentary, shield, volcanic)


def test_resource_provinces_are_deterministic_bounded_and_geological():
    args = synthetic_resource_world()
    core = args[:8]
    glaciation, sedimentary, shield, volcanic = args[8:]
    first = GeologicalResources(*core, glaciation=glaciation).run()
    second = GeologicalResources(*core, glaciation=glaciation).run()

    np.testing.assert_array_equal(first.primary_id, second.primary_id)
    np.testing.assert_allclose(first.prospectivity, second.prospectivity)
    for value in first.potentials.values():
        assert np.all((value >= 0.0) & (value <= 1.0))
    assert float(first.hydrocarbons_potential[sedimentary].mean()) > \
        float(first.hydrocarbons_potential[shield].mean())
    assert float(first.iron_potential[shield].mean()) > \
        float(first.iron_potential[sedimentary].mean())
    assert float(first.copper_potential[volcanic].mean()) > \
        float(first.copper_potential[shield].mean())
    assert len(np.unique(first.primary_id[first.land])) >= 4
    assert first.summary["high_prospectivity_land_share"] > 0.0


@pytest.mark.parametrize("edge", [None, "sea", "wrap"])
@pytest.mark.parametrize("numpy_only", [False, True])
def test_resource_textures_skip_unused_cells_without_changing_saved_results(edge, numpy_only):
    from world import grid_kernel
    from world.planar_grid import PlanarGrid

    class DenseResources(GeologicalResources):
        def _texture(self, offset, frequency=6.5, *, shelf=None):
            value = self.noise.fbm(
                self.g.xyz, octaves=4, freq=frequency, lacunarity=2.03,
                gain=0.50, offset=float(offset))
            return np.clip(0.82 + 0.24 * value, 0.58, 1.08)

    grid, cfg, elevation, land, tec, climate, hyd, surface, ice, *_ = synthetic_resource_world(48, 24)
    if edge is not None:
        grid = PlanarGrid(grid.w, grid.h, 85.0, edge=edge)
    # Place shallow sea and land beside each other and across the join.
    land[:, 0] = False
    land[:, -1] = True
    elevation[:, 0] = -85.0
    elevation[:, -1] = 110.0
    tec.btype[:, 0] = RIFT
    # Let the same instance see a new wet/dry border on the second run.
    args = (grid, cfg, elevation, land, tec, climate, hyd, surface)
    narrow = GeologicalResources(*args, glaciation=ice)
    sampled = []
    fbm = narrow.noise.fbm

    def count_points(xyz, **kwargs):
        sampled.append(xyz.size // 3)
        return fbm(xyz, **kwargs)

    narrow.noise.fbm = count_points
    with grid_kernel.numpy_only() if numpy_only else nullcontext():
        for changes in (False, True):
            if changes:
                land[0, 0] = True
                elevation[0, 0] = 120.0
                land[1, -1] = False
                elevation[1, -1] = -90.0
                tec.btype[1, -1] = RIFT
            sampled.clear()
            expected = DenseResources(*args, glaciation=ice).run()
            actual = narrow.run()
            assert actual.summary == expected.summary
            for field in ("primary_id", "prospectivity", "diversity", "early_primary_id",
                          "early_prospectivity", "development_potential"):
                assert getattr(actual, field).tobytes() == getattr(expected, field).tobytes()
            for key, result in expected.potentials.items():
                assert actual.potentials[key].tobytes() == result.tobytes(), key
            assert np.count_nonzero(actual.offshore_hydrocarbons_potential) > 0
            assert len(sampled) == 15
            assert sampled[:-1] == [int(land.sum())] * 14
            assert 0 < sampled[-1] < int((~land).sum())
            assert not hasattr(actual, "_land_texture")


def test_resource_bonus_can_shift_otherwise_equal_settlement_ground():
    width, height = 40, 20
    grid = Grid(width, height, CONFIG.radius_km)
    shape = (height, width)
    land = np.ones(shape, bool)
    seasons = {
        str(index): {"temperature": np.full(shape, value)}
        for index, value in enumerate((9.0, 16.0, 23.0, 15.0))
    }
    climate = SimpleNamespace(
        temp_annual=np.full(shape, 16.0), temp_coldest=np.full(shape, 5.0),
        temp_warmest=np.full(shape, 25.0), precip_annual=np.full(shape, 850.0),
        precip_wettest=np.full(shape, 1000.0),
        precip_driest=np.full(shape, 700.0), seasons=seasons)
    hydro = SimpleNamespace(
        max_slope=np.full(shape, 0.006), discharge_m3yr=np.full(shape, 2.0e8),
        drainage_km2=np.full(shape, 4000.0), water=np.zeros(shape, bool),
        tides=None)
    surface = SimpleNamespace(
        fertility=np.full(shape, 0.62), rockiness=np.full(shape, 0.18),
        drainage=np.full(shape, 0.70), soil_depth_m=np.full(shape, 1.8))
    development = np.zeros(shape)
    development[:, : width // 2] = 1.0
    resources = SimpleNamespace(development_potential=development)
    civilization = Civilization(
        grid, replace(CONFIG, width=width, height=height, w_resources=0.22),
        np.full(shape, 250.0), land, climate, hydro,
        np.full(shape, BIOME_INDEX["temperate_grass"], np.int16),
        np.zeros(shape), np.full(shape, 1.0), surface=surface,
        resources=resources)

    suitability = civilization.score()
    assert float(suitability[:, : width // 2].mean()) > \
        float(suitability[:, width // 2:].mean()) + 0.08
    assert "resource_development" in civilization.components


def test_resource_map_inspector_and_scientific_export_are_available():
    args = synthetic_resource_world(width=80, height=40)
    grid, cfg, elevation, land, _, _, hydrology, _, glaciation, *_ = args
    resources = GeologicalResources(*args[:8], glaciation=glaciation).run()
    expected = {
        "resource_primary_id", "resource_prospectivity", "resource_diversity",
        "resource_development_potential", "resource_hydrocarbons",
        "resource_coal", "resource_iron", "resource_copper",
        "resource_precious", "resource_evaporites", "resource_strategic",
        "resource_geothermal",
    }
    assert expected <= FIELD_METADATA.keys()

    with tempfile.TemporaryDirectory() as root:
        target = os.path.join(root, "resources.png")
        render_resources(
            grid, cfg, elevation, land, hydrology, resources, target)
        assert Image.open(target).size == (80, 40)
        fields = {
            "elevation": elevation.astype(np.float32), "land": land,
            "resource_primary_id": resources.primary_id,
            "resource_prospectivity": resources.prospectivity,
            "resource_diversity": resources.diversity,
            "resource_development_potential": resources.development_potential,
        }
        for key in resources.potentials:
            fields[f"resource_{key}"] = resources.potentials[key]
        np.savez_compressed(os.path.join(root, "world_data.npz"), **fields)
        cell = inspect_world_cell(root, 0.0, -120.0)
        geology = cell["geological_resources"]
        assert geology["primary"] is not None
        assert geology["prospectivity"] is not None
        assert geology["interpretation"] == "prospectivity, not proven reserves"


def test_resource_model_can_be_disabled():
    args = synthetic_resource_world()
    cfg = replace(args[1], resource_model_enabled=False)
    result = GeologicalResources(
        args[0], cfg, *args[2:8], glaciation=args[8]).run()
    assert not result.primary_id.any()
    assert result.summary["enabled"] is False
