"""Real Earth's coast finer than the build grid (RD50, world/earth_coast.py)."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import earth_coast as ec


@pytest.fixture(scope="module")
def coast():
    found = ec.bitmap()
    assert found is not None, "the coast bitmap ships in web/assets/reference"
    return found


def sign(coast, lat, lon):
    return float(ec.land_sign(coast, np.array([lon]), np.array([lat]))[0])


def test_vancouver_island_stands_apart_from_the_mainland(coast):
    # The island, the Strait of Georgia, the mainland at Vancouver.
    assert sign(coast, 49.6, -125.3) > 0
    assert sign(coast, 49.25, -123.7) < 0
    assert sign(coast, 49.25, -122.9) > 0
    # Johnstone Strait between the island and the mainland's islands.
    assert sign(coast, 50.5, -126.35) < 0


def _straight_share(land, run):
    """Share of the mask's edge pixels in axis-aligned runs of ``run`` pixels."""
    straight, edges = 0, 0
    for edge in (land[:, 1:] != land[:, :-1], (land[1:, :] != land[:-1, :]).T):
        count = np.zeros(edge.shape[1], int)
        for row in edge:
            count = np.where(row, count + 1, 0)
            straight += int((count == run).sum()) * run
        edges += int(edge.sum())
    return straight / max(edges, 1)


def test_a_magnified_coast_is_a_curve_not_the_samples_staircase(coast):
    # The Gulf of Uraba at 16 pixels a sample (CZ3): read bilinearly the
    # coast ran in sample-long straight steps, the gulf's end a box.
    px = 16
    step = 1.0 / (ec.SAMPLES_PER_DEGREE * px)
    lon, lat = np.meshgrid(-76.95 + (np.arange(480) + .5) * step,
                           8.3 - (np.arange(480) + .5) * step)
    curve = ec.land_sign(coast, lon, lat, px) > 0
    stairs = ec.land_sign(coast, lon, lat) > 0
    assert _straight_share(stairs, int(1.5 * px)) > .1
    assert _straight_share(curve, int(1.5 * px)) < .02
    assert abs(curve.mean() - stairs.mean()) < .01
    # Every sample's centre keeps its side.
    rows, cols = np.mgrid[int(81.7 * 128) + 2:int(81.7 * 128) + 40,
                          int(103.05 * 128) + 2:int(103.05 * 128) + 40]
    centres = ec.land_sign(coast, (cols + .5) / 128 - 180, 90 - (rows + .5) / 128, px)
    assert np.array_equal(centres > 0, coast.bits(rows, cols) > .5)


def test_neighbouring_tiles_draw_one_magnified_coast(coast):
    px = 8
    step = 1.0 / (ec.SAMPLES_PER_DEGREE * px)
    lon, lat = np.meshgrid(-124.0 + (np.arange(300) + .5) * step,
                           49.4 - (np.arange(200) + .5) * step)
    whole = ec.land_sign(coast, lon, lat, px)
    # Two tiles' windows overlapping by a bleed of twenty pixels.
    west = ec.land_sign(coast, lon[:, :170], lat[:, :170], px)
    east = ec.land_sign(coast, lon[:, 150:], lat[:, 150:], px)
    assert np.array_equal(west, whole[:, :170])
    assert np.array_equal(east, whole[:, 150:])


def earth_land(coast, rows=90, columns=180):
    return ec.cell_land_share(coast, rows, columns) >= .5


def test_only_a_real_earth_whose_land_is_still_earths_is_trusted(coast, tmp_path):
    land = earth_land(coast)
    cfg = SimpleNamespace(real_earth="named", radius_km=6371.0)
    trusted = ec.trusted_cells(str(tmp_path), cfg, land)
    assert trusted is not None and trusted.mean() > .7
    # Antarctica's coast is ETOPO's ice front.
    assert not trusted[-1].any()
    assert ec.trusted_cells(str(tmp_path), SimpleNamespace(real_earth=""), land) is None
    # A raised sea: the land is no longer Earth's.
    assert ec.trusted_cells(str(tmp_path), cfg, np.zeros_like(land)) is None


def test_sculpted_ground_keeps_its_own_coast(coast, tmp_path):
    land = earth_land(coast)
    (tmp_path / "overrides.json").write_text(json.dumps({"elevation_nudges": [
        {"lat": 49.5, "lon": -125.0, "radius_km": 100, "delta_m": 500},
        {"lat": 0.0, "lon": 0.0, "radius_km": 100, "mode": "plate_motion"}]}))
    trusted = ec.trusted_cells(str(tmp_path), SimpleNamespace(real_earth="named", radius_km=6371.0), land)
    row = lambda lat: int((90 - lat) / 2)
    col = lambda lon: int((lon + 180) / 2)
    assert not trusted[row(49.5), col(-125.0)]
    assert trusted[row(49.5), col(-115.0)]
    assert trusted[row(0.5), col(0.5)]


def test_the_measured_coast_replaces_only_trusted_pixels(coast):
    rows, columns = 360, 720
    sy, sx = np.meshgrid(np.linspace(80.0, 82.0, 8), np.linspace(109.0, 113.0, 8), indexing="ij")
    shore = np.full(sx.shape, 0.5, np.float32)
    trusted = np.zeros((rows, columns), bool)
    trusted[:, 110:] = True
    out = ec.observed_shore(shore, trusted, sx, sy, columns, rows)
    kept = np.rint(sx) < 110
    assert np.array_equal(out[kept], shore[kept])
    # Pixels at 48.8-49.8 N, 125.3-123.3 W: island, strait and mainland.
    assert (out[~kept] < 0).any() and (out[~kept] > 0).any()


def test_a_strait_the_grid_made_land_has_measured_depth(coast):
    rows, columns = 360, 720
    land = np.zeros((rows, columns), bool)
    r, c = int(90 - 49.25) * 2, int((-123.7 + 180) * 2)
    land[r - 3:r + 4, c - 4:c + 5] = True
    trusted = np.ones_like(land)
    water, depths, ground, heights = ec.measured_sides(land, trusted)
    assert water[r, c] and depths[r, c] <= ec.SHALLOW_M
    assert not water[~land].any() and not ground[land].any()
    assert (heights[ground] >= ec.LOW_M).all()


def _synthetic_coast(land_blocks):
    """A bitmap of whole one-degree blocks: land where ``land_blocks``."""
    state = np.where(land_blocks, ec.LAND, ec.SEA).astype(np.uint8)
    return ec.Coast(state, np.full(state.shape, -1, np.int32),
                    np.zeros((0, ec.SAMPLES_PER_DEGREE, ec.SAMPLES_PER_DEGREE // 8), np.uint8))


def test_a_strait_the_grid_pinched_shut_is_sea_again(monkeypatch):
    # Quarter-degree cells under a bitmap of whole degrees: a continent with
    # a sea basin behind a strait. The measured coast has the strait open;
    # the grid closed it, so the basin was water the ocean never reached:
    # land below the datum, then lakes (CZ3).
    from world.sphere import Grid
    from world.sea_basins import sea_basins
    measured = np.zeros((180, 360), bool)
    measured[40:50, 100:115] = True
    measured[44:46, 104:106] = False        # the basin
    measured[44, 106:115] = False           # its strait to the open sea
    measured[47, 102] = True                # a hollow the coast holds as land
    monkeypatch.setattr(ec, "bitmap", lambda: _synthetic_coast(measured))
    cells = lambda a, b, c, d: np.s_[4 * a:4 * b, 4 * c:4 * d]
    land = np.repeat(np.repeat(measured, 4, 0), 4, 1)
    pinch = cells(44, 45, 110, 111)
    land[pinch] = True                      # the grid closed the strait
    elevation = np.where(land, 200.0, -300.0).astype(np.float32)
    hollow = cells(47, 48, 102, 103)
    land[hollow], elevation[hollow] = False, -40.0
    grid = Grid(1440, 720, 6371.0)
    assert (sea_basins(grid, ~land)[0][cells(44, 46, 104, 106)] < 0).all()
    out, opened, reopened = ec.reopen_straits(grid, elevation, land)
    basins, _ = sea_basins(grid, ~opened)
    assert (basins[cells(44, 46, 104, 106)] == 0).all()
    assert reopened[pinch].any() and not reopened[~land].any()
    assert int(reopened.sum()) <= 8 and (out[reopened] <= ec.SHALLOW_M).all()
    # The hollow the measured coast holds as land keeps its depth, enclosed.
    assert (basins[hollow] < 0).all() and (out[hollow] == -40.0).all()
    # A world whose land is not Earth's any more keeps its own.
    assert not ec.reopen_straits(grid, elevation, land & (np.arange(720) > 300)[:, None])[2].any()


def test_real_earth_keeps_the_strait_of_georgia_a_sea():
    # The Full grid's import of Earth's ground (CZ3): 38 cells round the
    # Strait of Georgia, Puget Sound and the fjords were land below the datum.
    import dataclasses
    from world.config import CONFIG
    from world.import_outcomes import config_fields
    from world.real_earth import foundation
    from world.sphere import Grid
    from world.terrain_import import import_heightfield
    import tempfile
    found = foundation(True)
    with tempfile.TemporaryDirectory() as out:
        with open(f"{out}/{found['filename']}", "wb") as handle:
            handle.write(found["bytes"])
        prepared = found["preparation"]
        cfg = dataclasses.replace(
            CONFIG, width=1440, height=720, out_dir=out, terrain_heightmap_path=found["filename"],
            terrain_image_mode=prepared["terrain_image_mode"],
            terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"],
            real_earth="named", **config_fields(prepared["report"]))
        made = import_heightfield(cfg, Grid(1440, 720, cfg.radius_km))
    box = np.s_[int((90 - 53.0) * 4):int((90 - 48.0) * 4), int((180 - 128.0) * 4):int((180 - 121.0) * 4)]
    below = made.land[box] & (made.elevation[box] < 0)
    assert int(below.sum()) == 0
    assert made.report["mapping"]["measured_straits"]["reopened_cells"] > 0
    # Earth's own ground below sea level stays: the Dead Sea and Qattara.
    for lat, lon in ((31.5, 35.5), (29.6, 27.4)):
        row, col = int((90 - lat) * 4), int((lon + 180) * 4)
        near = np.s_[row - 2:row + 3, col - 2:col + 3]
        assert (made.land[near] & (made.elevation[near] < 0)).any()


def test_fully_measured_shore_does_not_draw_the_generated_edge():
    sx, sy = np.meshgrid(np.arange(4), np.arange(2))
    trusted = np.ones((2, 4), dtype=bool)
    expected = ec.observed_shore(np.zeros_like(sx), trusted, sx, sy, 4, 2)
    actual = ec.observed_shore(lambda: pytest.fail("Generated edge was read"),
                               trusted, sx, sy, 4, 2)
    np.testing.assert_array_equal(actual, expected)
