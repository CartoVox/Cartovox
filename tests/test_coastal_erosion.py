"""Coastal erosion: waves wear the shores they reach, and 0 is no step at all."""

from __future__ import annotations

import dataclasses
import math
from types import SimpleNamespace

import numpy as np
import pytest

from world import coastal_erosion as ce
from world.config import CONFIG, CONFIG_SCHEMA_VERSION, LIMITS
from world.sphere import Grid

W, H = 720, 360


def _grid():
    return Grid(W, H, CONFIG.radius_km)


def _cfg(value: float, **extra):
    return dataclasses.replace(CONFIG, seed=4242, width=W, height=H,
                               coastal_erosion=value, **extra)


def _tec(elev):
    return SimpleNamespace(elevation=elev, land=elev > 0.0,
                           btype=np.zeros(elev.shape, dtype=np.int8),
                           b_intensity=np.zeros(elev.shape),
                           active_margin_km=np.full(elev.shape, 5000.0),
                           igneous_province_intensity=np.zeros(elev.shape))


def _strip_continent(grid):
    """A low continent between 34 and 58 degrees N, both shores ragged.

    In the westerlies, so its west coast faces the swell and its east coast
    is in the lee. Low ground (a coastal plain) is soft rock. The east shore
    is the west shore mirrored, so the two differ only in which way they face.
    """
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    wobble = 4.0 * np.sin(np.deg2rad(lat) * 23.0) + 3.0 * np.sin(np.deg2rad(lat) * 41.0)
    land = (lat > 34) & (lat < 58) & (np.abs(lon) < 40 + wobble)
    elev = np.where(land, 30.0, -3000.0)
    return elev


@pytest.fixture(scope="module")
def world():
    grid = _grid()
    elev = _strip_continent(grid)
    return grid, elev


def test_the_setting_is_wired_and_defaults_to_nothing():
    assert CONFIG.coastal_erosion == 0.0
    assert LIMITS["coastal_erosion"] == (0.0, 2.0)
    assert CONFIG_SCHEMA_VERSION >= 27


def test_zero_is_no_step_at_all(world):
    grid, elev = world
    tec = _tec(elev)
    before = elev.copy()
    out, report = ce.apply_coastal_erosion(_cfg(0.0), grid, elev, tec)
    assert report is None
    assert out is elev                      # the same object, untouched
    assert np.array_equal(elev, before)
    assert tec.elevation is elev


def test_exposed_shores_retreat_and_sheltered_ones_hold(world):
    grid, elev = world
    tec = _tec(elev.copy())
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), tec)
    land0, land1 = elev > 0, out > 0
    cut = land0 & ~land1
    assert report["cells_eroded"] == int(cut.sum()) > 0
    assert report["km2_lost"] > 0
    assert np.array_equal(tec.land, land1)
    assert np.array_equal(tec.elevation, out)
    lon = grid.lon2d_deg
    # The westerlies drive the swell east onto the west coast; the east coast
    # faces downwind and keeps its ground.
    lat = grid.lat2d_deg
    middle = (lat > 40) & (lat < 52)
    # Along the west and east shores (the north and south ones face the
    # same seas from both halves), the west one takes the waves.
    assert (cut & (lon < -30)).sum() > 2 * (cut & (lon > 30)).sum()
    assert (cut & middle & (lon < 0)).sum() > 0
    assert (cut & middle & (lon > 0)).sum() == 0
    # Cut ground is a shallow wave-cut platform, not deep sea.
    assert (out[cut] < 0).all() and (out[cut] >= -ce.PLATFORM_M[1] - 1e-6).all()
    # Nothing is ever made land.
    assert not (land1 & ~land0).any()


def test_retreat_is_bounded(world):
    grid, elev = world
    out, report = ce.apply_coastal_erosion(_cfg(2.0), grid, elev.copy(), _tec(elev.copy()))
    cut = (elev > 0) & ~(out > 0)
    cell_km = math.pi * grid.radius_km / grid.h
    most = ce.RETREAT_KM * 2.0 * ce.MAX_DRIVE
    # No cut cell lies further inland than the largest retreat allows.
    from world.terrain_import import coast_distance_cells
    inland = coast_distance_cells(elev > 0, 64)
    assert inland[cut].max() <= math.ceil(most / cell_km - 0.5)
    assert report["land_share_lost"] < 0.2


def test_stronger_setting_wears_more_and_is_deterministic(world):
    grid, elev = world
    one, r1 = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    again, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    two, r2 = ce.apply_coastal_erosion(_cfg(2.0), grid, elev.copy(), _tec(elev.copy()))
    assert np.array_equal(one, again)
    assert r2["cells_eroded"] > r1["cells_eroded"]


def test_a_retrograde_spin_mirrors_which_coast_is_hit(world):
    grid, elev = world
    out, _ = ce.apply_coastal_erosion(
        _cfg(1.0, rotation_direction="retrograde"), grid, elev.copy(), _tec(elev.copy()))
    cut = (elev > 0) & ~(out > 0)
    lon, lat = grid.lon2d_deg, grid.lat2d_deg
    middle = (lat > 40) & (lat < 52)
    assert (cut & (lon > 30)).sum() > 2 * (cut & (lon < -30)).sum()
    assert (cut & middle & (lon > 0)).sum() > 0
    assert (cut & middle & (lon < 0)).sum() == 0


def test_kept_ground_is_neither_cut_nor_raised(world):
    grid, elev = world
    keep = grid.lon2d_deg < 0
    out, report = ce.apply_coastal_erosion(
        _cfg(2.0), grid, elev.copy(), _tec(elev.copy()), terrain_protection=keep)
    assert np.array_equal(out[keep], elev[keep])
    assert report["held_cells"] == int(keep.sum())
    held = SimpleNamespace(mask=keep)
    out2, _ = ce.apply_coastal_erosion(
        _cfg(2.0), grid, elev.copy(), _tec(elev.copy()), terrain_protection=held)
    assert np.array_equal(out, out2)


def test_hard_exposed_rock_stands_as_a_cliff_and_never_dams_the_land():
    grid = _grid()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    land = (lat > 35) & (lat < 55) & (lon > -40) & (lon < 40)
    # A gentle ramp up from the west shore to an 800 m upland: hard ground.
    rise = np.clip((lon + 40.0) / 8.0, 0.0, 1.0)
    elev = np.where(land, 20.0 + 780.0 * rise, -3000.0)
    tec = _tec(elev.copy())
    tec.active_margin_km = np.full(elev.shape, 50.0)        # a trench offshore
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), tec)
    assert report["cliff_cells"] > 0
    raised = out > elev + 5.0
    assert raised.any()
    # Raised no higher than the cliff a setting of 1 allows.
    assert (out - elev).max() <= ce.CLIFF_M + 1e-6
    # No new hollow: every raised cell has a neighbour at or below it that
    # is sea or lower ground, so water still runs to the sea.
    land1 = out > 0
    for r, c in zip(*np.nonzero(raised)):
        nbrs = [(r, (c - 1) % W), (r, (c + 1) % W)]
        nbrs += [(r - 1, c)] if r > 0 else []
        nbrs += [(r + 1, c)] if r < H - 1 else []
        assert min(out[n] for n in nbrs) <= out[r, c]
        assert land1[r, c]


def test_the_setting_is_described_beside_the_coasts():
    from world import setting_help
    from world.config import config_schema
    help_ = setting_help.help_for("coastal_erosion")
    assert help_["definition_source"] == "authored"
    assert "tectonics" in [s["id"] for s in help_["affects"]]
    assert setting_help.FIELD_INTRODUCED_VERSION["coastal_erosion"] == 27
    assert setting_help.option_label(
        "coastal_erosion", setting_help.unit_for("coastal_erosion", 0.0)) == "Coastal erosion"
    schema = config_schema()
    groups = schema["groups"] if isinstance(schema, dict) else schema
    for group in groups:
        names = [f["name"] for f in group["fields"]]
        if "coastal_erosion" in names:
            assert "coast_raggedness" in names
            break
    else:
        raise AssertionError("coastal_erosion is not in the settings sheet")
