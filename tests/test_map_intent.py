"""A map's classes reach the world built on it, within stated bounds.

Painted mountains become ridges, painted ice sits higher, and the solved
climate is steered part of the way toward what forest, desert and ice imply.
Every step is gated on the class sidecar the import writes, so a world without
one is built exactly as before.
"""
from __future__ import annotations

import io
import os
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world import map_intent as mi
from world import map_reading as mr
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield


def _png(array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


def biome_map(height=160, width=320):
    image = Image.new("RGB", (width, height), (52, 104, 176))
    draw = ImageDraw.Draw(image)
    draw.ellipse([30, 20, 290, 140], fill=(150, 186, 88))
    draw.rectangle([50, 50, 120, 120], fill=(44, 110, 60))        # forest
    draw.rectangle([190, 60, 270, 120], fill=(224, 190, 112))     # desert
    draw.rectangle([130, 90, 180, 130], fill=(118, 96, 80))       # mountains
    draw.rectangle([110, 32, 210, 44], fill=(238, 244, 250))      # ice
    return np.asarray(image)


class FakeClimate:
    def __init__(self, shape, precip=500.0, temp=12.0):
        self.precip_annual = np.full(shape, precip)
        self.precip_wettest = np.full(shape, precip * 0.4)
        self.precip_driest = np.full(shape, precip * 0.1)
        self.precip_warm_season = np.full(shape, precip * 0.3)
        self.precip_cold_season = np.full(shape, precip * 0.2)
        self.precip_warm_half = np.full(shape, precip * 0.6)
        self.precip_cold_half = np.full(shape, precip * 0.4)
        self.precip_warm_half_share = np.full(shape, 0.6)
        self.temp_annual = np.full(shape, temp)
        self.temp_warmest = np.full(shape, temp + 8)
        self.temp_coldest = np.full(shape, temp - 8)
        self.seasons = {name: {"precip_mm": np.full(shape, precip * f),
                               "temperature": np.full(shape, temp + d)}
                        for name, f, d in (("spring", 0.25, 0.0), ("summer", 0.35, 8.0),
                                           ("autumn", 0.25, 0.0), ("winter", 0.15, -8.0))}


def test_sidecar_round_trips_the_class_raster():
    raster = np.arange(20, dtype=np.uint8).reshape(4, 5)
    with tempfile.TemporaryDirectory() as folder:
        path = mi.sidecar_path(os.path.join(folder, "source_heightfield.png"))
        assert path.endswith("source_heightfield.classes.npz")
        mi.write_sidecar(path, raster)
        loaded = mi.load_sidecar(path)
        assert np.array_equal(loaded["class_index"], raster)
        assert loaded["class_ids"] == list(mr.CLASS_IDS)
        assert mi.load_sidecar(os.path.join(folder, "missing.npz")) is None
        Path(os.path.join(folder, "bad.npz")).write_bytes(b"not a file")
        assert mi.load_sidecar(os.path.join(folder, "bad.npz")) is None


def test_resize_is_nearest_so_classes_never_blend():
    raster = np.array([[1, 2], [3, 4]], dtype=np.uint8)
    big = mi.resize_classes(raster, 8, 4)
    assert set(np.unique(big)) <= {1, 2, 3, 4}
    assert big[0, 0] == 1 and big[3, 7] == 4


def _grid_fields():
    grid = Grid(96, 48, 6371.0)
    land = np.zeros((48, 96), dtype=bool)
    land[10:40, 10:80] = True
    classes = np.full((48, 96), mr.CLASS_IDS.index("grassland"), dtype=np.uint8)
    classes[~land] = mr.CLASS_IDS.index("water")
    classes[14:24, 14:34] = mr.CLASS_IDS.index("forest")
    classes[14:24, 50:74] = mr.CLASS_IDS.index("desert")
    classes[28:36, 30:60] = mr.CLASS_IDS.index("mountains")
    classes[10:12, 20:70] = mr.CLASS_IDS.index("ice")
    return grid, land, classes


def test_intent_fields_lean_wet_under_forest_and_dry_under_desert():
    grid, land, classes = _grid_fields()
    fields = mi.intent_fields(classes, land, grid)
    assert fields["moisture"][19, 24] > 0.7
    assert fields["moisture"][19, 62] < 0.25
    assert np.isnan(fields["moisture"][5, 5])            # sea: no opinion
    assert fields["ridge"][32, 45] and not fields["ridge"][19, 24]
    assert fields["ice"][10, 40]
    assert 0.9 <= fields["moisture_confidence"][19, 24] <= 1.0
    assert fields["classed_land_share"] > 0.9


def test_relief_rises_under_painted_ranges_and_nowhere_else():
    grid, land, classes = _grid_fields()
    fields = mi.intent_fields(classes, land, grid)
    elevation = np.where(land, 200.0, -1500.0).astype(np.float32)
    before = elevation.copy()
    report = mi.apply_relief(elevation, land, fields["ridge"], fields["ice"], grid, seed=7)
    assert report["ridge_cells"] > 0 and report["ridge_added_max_m"] > 1000
    centre = elevation[32, 45]
    edge = elevation[28, 30]
    assert centre > edge > before[28, 30]
    untouched = land & ~fields["ridge"] & ~fields["ice"]
    assert np.array_equal(elevation[untouched], before[untouched])
    assert np.array_equal(elevation[~land], before[~land])
    assert elevation[10, 40] > before[10, 40]            # ice sits higher


def test_classed_lowland_gets_gentle_texture_but_never_sinks():
    grid, land, classes = _grid_fields()
    fields = mi.intent_fields(classes, land, grid)
    assert fields["lowland"][19, 24] and not fields["lowland"][32, 45]
    elevation = np.where(land, 40.0, -1500.0).astype(np.float32)
    before = elevation.copy()
    report = mi.apply_relief(elevation, land, fields["ridge"], fields["ice"], grid,
                             seed=3, lowland=fields["lowland"])
    assert report["textured_cells"] > 0
    changed = elevation[fields["lowland"]] - before[fields["lowland"]]
    assert changed.std() > 20 and np.abs(changed).max() < 400
    assert elevation[land].min() >= 6.0
    assert np.array_equal(elevation[~land], before[~land])


def test_climate_steer_moves_toward_the_classes_within_bounds():
    grid, land, classes = _grid_fields()
    fields = mi.intent_fields(classes, land, grid)
    climate = FakeClimate((48, 96), precip=500.0, temp=12.0)
    report = mi.apply_climate_intent(climate, fields, land)
    assert report["applied"] is True
    forest, desert, sea = (19, 24), (19, 62), (5, 5)
    assert climate.precip_annual[forest] > 900
    assert climate.precip_annual[desert] < 400
    assert climate.precip_annual[sea] == 500.0
    lo, hi = report["rainfall_factor_range"]
    assert mi.PRECIP_FLOOR_FACTOR <= lo <= hi
    # Wetting is bounded by the steer, not a ratio: 60% of the way at most.
    target = mi.moisture_target_mm(fields["moisture"][forest])
    assert climate.precip_annual[forest] <= 500.0 + (target - 500.0) * mi.PRECIP_STEER + 1e-6
    assert abs(report["temperature_shift_range_c"][0]) <= mi.TEMP_LIMIT_C
    # Seasons carry the same factor, so the seasonal shape survives.
    factor = climate.precip_annual[forest] / 500.0
    assert np.isclose(climate.seasons["summer"]["precip_mm"][forest], 500.0 * 0.35 * factor)
    assert np.isclose(climate.precip_driest[forest], 50.0 * factor)
    assert np.isclose(climate.precip_warm_half_share[forest], 0.6)
    # Ice cools; the sea is untouched.
    assert climate.temp_annual[10, 40] < 12.0
    assert climate.temp_annual[sea] == 12.0
    assert climate.temp_warmest[forest] - climate.temp_coldest[forest] == 16.0


def test_no_opinion_means_no_change():
    grid, land, _classes = _grid_fields()
    plain = np.full(land.shape, mr.CLASS_IDS.index("unknown"), dtype=np.uint8)
    plain[~land] = mr.CLASS_IDS.index("water")
    fields = mi.intent_fields(plain, land, grid)
    climate = FakeClimate((48, 96))
    before = climate.precip_annual.copy()
    report = mi.apply_climate_intent(climate, fields, land)
    assert report["applied"] is False
    assert np.array_equal(climate.precip_annual, before)


def test_import_heightfield_honours_a_sidecar_and_ignores_its_absence():
    prepared = iw.prepare_generation(_png(biome_map()), "biomes.png", kind="colour-map")
    reference = np.full((64, 128), -1200.0, dtype=float)
    reference[10:50, 10:100] = 300.0
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "source_heightfield.png")
        Path(path).write_bytes(prepared["data"])
        cfg = replace(CONFIG, width=128, height=64, out_dir=folder,
                      terrain_heightmap_path=path,
                      terrain_image_mode=prepared["terrain_image_mode"],
                      terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
        plain = import_heightfield(cfg, Grid(128, 64, cfg.radius_km),
                                   reference_elevation=reference)
        assert plain.intent is None and "map_reading" not in plain.report
        mi.write_sidecar(mi.sidecar_path(path), prepared["class_index"])
        read = import_heightfield(cfg, Grid(128, 64, cfg.radius_km),
                                  reference_elevation=reference)
        assert read.intent is not None
        assert read.report["map_reading"]["relief"]["ridge_cells"] > 0
        assert np.array_equal(read.land, plain.land)          # coastline untouched
        assert read.elevation.max() > plain.elevation.max()    # the range rose
        forest = ~np.isnan(read.intent["moisture"]) & (read.intent["moisture"] > 0.7)
        assert forest.any()


def _fill_depth(elevation, land):
    """Water each land cell would hold once every hollow is filled (8-way, as rivers route)."""
    filled = np.where(land, np.inf, elevation).astype(float)
    changed = True
    while changed:
        changed = False
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            shifted = np.roll(filled, (dy, dx), axis=(0, 1))
            lower = np.maximum(elevation, np.minimum(filled, shifted))
            if np.any(lower < filled - 1e-9):
                filled = np.where(land, lower, filled)
                changed = True
    return np.where(land, filled - elevation, 0.0)


def test_a_synthetic_surface_drains_to_the_sea_and_keeps_the_drawn_lakes():
    land = np.zeros((40, 80), dtype=bool)
    land[8:32, 10:70] = True
    elevation = np.where(land, 300.0, -1500.0).astype(np.float32)
    elevation[14:26, 20:40] = 120.0            # a valley the colours implied
    elevation[12:28, 18:42] = np.where(elevation[12:28, 18:42] == 120.0, 120.0, 900.0)  # ringed by a range
    elevation[16:22, 50:60] = 200.0            # a hollow the author drew as a lake
    lakes = np.zeros_like(land)
    lakes[16:22, 50:60] = True
    before = elevation.copy()
    report = mi.drain_surface(elevation, land, lakes=lakes)
    # The valley kept its floor: it was breached through the range, not filled.
    assert report["breached_cells"] > 0 and report["gorges"] >= 1
    assert abs(float(elevation[20, 30]) - 120.0) < 1.0, "the floor is kept, tilted a hair to drain"
    assert float(elevation[12:28, 18:42].min()) < 120.0, "a gorge leaves the valley below its floor"
    # Nothing outside the scope moved, and no hollow is left but the lake.
    assert np.array_equal(elevation[~land], before[~land])
    depth = _fill_depth(elevation, land)
    assert float(depth[land & ~lakes].max()) < 0.5
    # The drawn lake stayed a lake: a basin a lake's depth below its floor.
    assert float(depth[lakes].min()) >= 60.0
    assert report["lake_cells"] == int(lakes.sum())


def test_draining_stays_inside_the_import_when_asked():
    land = np.ones((20, 40), dtype=bool)
    land[:, :2] = False
    elevation = np.full(land.shape, 100.0, dtype=np.float32)
    elevation[:, :2] = -1500.0
    elevation[5:15, 10:20] = 20.0             # inside the import
    elevation[5:15, 25:35] = 20.0             # outside it
    within = np.zeros_like(land)
    within[:, :22] = True
    before = elevation.copy()
    mi.drain_surface(elevation, land, within=within)
    # Inside the import the hollow gained a way out; outside, nothing moved.
    depth = _fill_depth(elevation, land)
    assert float(depth[within & land].max()) < 0.5
    assert np.array_equal(elevation[~within], before[~within])
    assert elevation[10, 30] == 20.0


def test_lakes_come_from_the_water_class_inside_the_land_and_ridge_specks_are_dropped():
    grid, land, classes = _grid_fields()
    water = mr.CLASS_IDS.index("water")
    ridge = mr.CLASS_IDS.index("mountains")
    classes = classes.copy()
    classes[20:24, 60:66] = water              # a drawn lake
    classes[10, 70] = water                    # a stray blue pixel
    classes[40, 20] = ridge                    # a lone brown pixel
    fields = mi.intent_fields(classes, land, grid)
    assert fields["lakes"][22, 62] and not fields["lakes"][10, 70]
    assert not fields["ridge"][40, 20]
    # Unclassed land is part of the lowland dome now, so it cannot stay a hollow.
    plain = mr.CLASS_IDS.index("unknown")
    assert fields["lowland"][classes == plain].all() if (classes == plain).any() else True


def test_import_heightfield_drains_a_colour_map_surface():
    prepared = iw.prepare_generation(_png(biome_map()), "biomes.png", kind="hypsometric-map")
    reference = np.full((64, 128), -1200.0, dtype=float)
    reference[10:50, 10:100] = 300.0
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "source_heightfield.png")
        Path(path).write_bytes(prepared["data"])
        mi.write_sidecar(mi.sidecar_path(path), prepared["class_index"])
        cfg = replace(CONFIG, width=128, height=64, out_dir=folder,
                      terrain_heightmap_path=path,
                      terrain_image_mode=prepared["terrain_image_mode"],
                      terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
        read = import_heightfield(cfg, Grid(128, 64, cfg.radius_km),
                                  reference_elevation=reference)
    relief = read.report["map_reading"]["relief"]
    assert "drainage" in relief
    # Every land cell can reach the sea downhill (or level): no hidden basin.
    elevation, land = read.elevation, read.land
    filled = elevation.astype(float).copy()
    changed = True
    while changed:
        changed = False
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            shifted = np.roll(filled, (dy, dx), axis=(0, 1))
            lower = np.minimum(filled, np.maximum(shifted, elevation))
            if np.any(lower < filled - 1e-6):
                filled = np.where(land, lower, filled)
                changed = True
    assert float((filled - elevation)[land].max()) < 1.0


def test_a_hypsometric_import_borrows_the_generated_valleys_and_still_drains():
    prepared = iw.prepare_generation(_png(biome_map()), "biomes.png", kind="hypsometric-map")
    rng = np.random.default_rng(5)
    grid = Grid(128, 64, CONFIG.radius_km)
    reference = (grid.smooth(rng.normal(0, 1, (64, 128)), passes=2, weight=0.5) * 80.0
                 + grid.smooth(rng.normal(0, 1, (64, 128)), passes=12, weight=0.5) * 600.0)
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "source_heightfield.png")
        Path(path).write_bytes(prepared["data"])
        mi.write_sidecar(mi.sidecar_path(path), prepared["class_index"])
        cfg = replace(CONFIG, width=128, height=64, out_dir=folder,
                      terrain_heightmap_path=path,
                      terrain_image_mode=prepared["terrain_image_mode"],
                      terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
        flat = import_heightfield(cfg, grid, reference_elevation=None)
        detailed = import_heightfield(cfg, grid, reference_elevation=reference)
    assert np.array_equal(flat.land, detailed.land), "the coastline never moves"
    land = detailed.land
    # What the reference added is its own fine relief, its valleys included.
    from world.map_reading import _box_blur
    added = (detailed.elevation - flat.elevation)[land]
    fine_reference = (reference - _box_blur(reference, 10))[land]
    assert np.corrcoef(added, fine_reference)[0, 1] > 0.7
    assert float(detailed.elevation[land].min()) > 0.0
    assert float(_fill_depth(detailed.elevation, land)[land].max()) < 0.5
