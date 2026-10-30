"""The relief pipeline every map look shares keeps to its working planes.

The hillshade, height tints, sea colour and compositing behind the Natural,
Illustrated and Satellite relief sheets (world/render.py, world/satellite.py)
are worked in place and a band of rows at a time, the same sums in the same
order as the whole-sheet expressions they replaced: the sheets hash the same
as before. These pin the memory that bought, and the pieces whose sameness
the sheets rest on.
"""
import json
import os
import tracemalloc

import numpy as np
import pytest

LOOKS = ("natural", "satellite", "illustrated")


def _peak_mb(call):
    tracemalloc.start()
    try:
        call()
        return tracemalloc.get_traced_memory()[1] / 1e6
    finally:
        tracemalloc.stop()


def _relief_world(directory, height, width):
    """A saved world with relief, ice sheets, sea ice, a lake and land cover."""
    from world.biomes import BIOME_INDEX
    rng = np.random.default_rng(7)
    rows, columns = np.indices((height, width))
    lat = 90.0 - (rows + 0.5) * 180.0 / height
    shape = (np.sin(columns * 4.0 * np.pi / width) * np.cos(np.deg2rad(lat))
             + 0.15 * rng.standard_normal((height, width)).cumsum(axis=1) / np.sqrt(width))
    land = shape > 0.15
    elevation = np.where(land, 200.0 + 3000.0 * (shape - 0.15),
                         -200.0 - 4000.0 * np.clip(0.15 - shape, 0.0, 1.0))
    elevation += 60.0 * rng.standard_normal((height, width))
    elevation = np.where(land, np.maximum(elevation, 1.0), np.minimum(elevation, -1.0))
    polar = np.abs(lat) > 70.0
    lake = np.zeros((height, width), dtype=bool)
    lake[height // 2 - 4:height // 2 + 4, width // 8:width // 8 + 8] = True
    lake &= land
    fields = {
        "elevation": elevation.astype(np.float32),
        "land": land,
        "lake": lake,
        "lake_id": np.where(lake, 0, -1).astype(np.int32),
        "lake_depth_m": np.where(lake, 40.0, 0.0).astype(np.float32),
        "biome_id": np.where(land, BIOME_INDEX["temperate_grass"],
                             BIOME_INDEX["ocean"]).astype(np.int16),
        "canopy": np.where(land, 0.5, 0.0).astype(np.float32),
        "ice_thickness_m": np.where(land & polar, 800.0, 0.0).astype(np.float32),
        "ice_fraction": np.where(polar, 0.9, 0.0).astype(np.float32),
        "temp_annual": (28.0 - 0.6 * np.abs(lat)).astype(np.float32),
    }
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 7, "radius_km": 6371.0, "width": width, "height": height}, handle)
    return str(directory)


@pytest.fixture(scope="module")
def relief_world(tmp_path_factory):
    """A 720 x 360 world, every look's imports warmed on a small one first so
    the peaks measured are the drawings' own arrays."""
    from world.presentation import save_presentation
    from world.upsample import render_scaled_source
    warm = _relief_world(tmp_path_factory.mktemp("warm"), 90, 180)
    for look in LOOKS:
        save_presentation(warm, {"map_style": look})
        for scale in (1, 2):
            render_scaled_source(warm, "relief", scale)
    return _relief_world(tmp_path_factory.mktemp("world"), 360, 720)


# Was 80 MB at 1x and 294-320 MB at 2x on this fixture, every look; now
# 36-42 MB and 130-157 MB.
CEILINGS_MB = {1: 52, 2: 190}


@pytest.mark.parametrize("scale", (1, 2))
@pytest.mark.parametrize("look", LOOKS)
def test_a_relief_sheet_keeps_to_its_working_planes(relief_world, look, scale):
    from world.presentation import save_presentation
    from world.upsample import render_scaled_source
    save_presentation(relief_world, {"map_style": look})
    assert _peak_mb(lambda: render_scaled_source(relief_world, "relief", scale)) < CEILINGS_MB[scale]


def _whole_sheet_hillshade(grid, elev, vert_exag, azimuth_deg, altitude_deg):
    """The hillshade as one whole-sheet expression, before it was banded."""
    dzdx = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * grid.dlon_km * 1000.0)
    dzdy = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    dzdx = dzdx * vert_exag
    dzdy = dzdy * vert_exag
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    az = np.deg2rad(360.0 - azimuth_deg + 90.0)
    alt = np.deg2rad(altitude_deg)
    sh = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(sh, 0.0, 1.0)


@pytest.mark.parametrize("dtype", (np.float64, np.float32))
@pytest.mark.parametrize("size", ((720, 360), (333, 601), (37, 19)))
def test_the_banded_hillshade_is_the_whole_sheet_one(size, dtype):
    from world.render import _hillshade_cpu
    from world.sphere import Grid
    width, height = size
    rng = np.random.default_rng(3)
    elev = (rng.standard_normal((height, width)).cumsum(axis=1) * 300.0).astype(dtype)
    grid = Grid(width, height, 6371.0)
    banded = _hillshade_cpu(grid, elev, 4.0, 315.0, 45.0)
    whole = _whole_sheet_hillshade(grid, elev, 4.0, 315.0, 45.0)
    assert banded.dtype == whole.dtype
    assert np.array_equal(banded, whole)


@pytest.mark.parametrize("size", ((1440, 720), (2880, 1440), (37, 19)))
def test_a_drawing_grid_reads_the_planes_a_full_grid_holds(size):
    from world.sphere import Grid
    full = Grid(*size, 6371.0)
    drawing = Grid(*size, 6371.0, drawing=True)
    # Nothing is made until it is read; the cell sizes are kept as columns.
    assert "xyz" not in vars(drawing) and "lat2d" not in vars(drawing)
    assert drawing.dlon_km.strides[1] == 0 and drawing.cell_area_km2.strides[1] == 0
    for name in ("lat2d", "lon2d", "lat2d_deg", "lon2d_deg", "xyz",
                 "dlon_km", "cell_area_km2"):
        assert np.array_equal(getattr(drawing, name), getattr(full, name)), name
    assert drawing.total_area_km2 == full.total_area_km2


def test_a_ramp_is_the_stacked_channels():
    from world.map_appearance import land_ramp, ramp, ramp_stops
    land_stops, sea_stops = ramp_stops("natural")
    heights = np.linspace(-500.0, 9000.0, 41 * 97).reshape(41, 97)
    positions, colours = zip(*land_stops)
    stacked = np.stack([np.interp(np.maximum(heights, 0.0), positions,
                                  np.asarray(colours)[:, c]) for c in range(3)], axis=-1)
    tinted = land_ramp(heights, land_stops)
    assert np.array_equal(tinted[heights >= 0.0], stacked[heights >= 0.0])
    depths, colours = zip(*sea_stops)
    assert np.array_equal(ramp(np.array(-200.0), sea_stops), np.stack(
        [np.interp(-200.0, depths, np.asarray(colours)[:, c]) for c in range(3)], axis=-1))
