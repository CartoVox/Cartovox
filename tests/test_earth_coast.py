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
