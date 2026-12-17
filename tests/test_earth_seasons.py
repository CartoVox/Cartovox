"""The seasonal reality check (TP-6): the reduction, the comparison, the
committed Earth table's sanity, and Earth read against itself as no bias.

world/earth_seasons.py sets a saved world's seasons beside Earth's in 2.5°
bands on sea, coast and inland ground; tools/build_earth_zonal_tables.py
reduces public climatologies to the table it reads. Method and
measurements: docs/design/tp6-reality-check.md.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from world import earth_seasons as es
from world.config import CONFIG

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "web" / "assets" / "reference" / "earth-zonal-seasons.json"


# ---------------------------------------------------------------------------
# The calendar and the reduction
# ---------------------------------------------------------------------------

def test_a_season_is_the_quarter_year_round_its_solstice_or_equinox():
    for period in es.PERIODS:
        weights = es.month_weights(period)
        assert weights.shape == (12,) and abs(weights.sum() - 1.0) < 1e-12
        assert (weights >= 0).all()
    # Midwinter is the 91.25 days round 21 December: November's last week,
    # all of December and January, and the first days of February.
    winter = es.month_weights("midwinter")
    assert winter[11] == pytest.approx(31 / 91.25) and winter[0] == pytest.approx(31 / 91.25)
    assert 0.2 < winter[10] / winter[11] < 0.9 and 0 < winter[1] < winter[10]
    assert winter[2:10].sum() == 0
    # Midsummer is the same window six months on; the year weights by days.
    summer = es.month_weights("midsummer")
    assert summer[5] > 0.3 and summer[6] > 0.3 and summer[[0, 1, 2, 9, 10, 11]].sum() == 0
    assert es.month_weights("year")[1] == pytest.approx(28 / 365)


def _continent(height=180, width=360, rows=(60, 120), cols=(100, 220)):
    land = np.zeros((height, width), bool)
    land[rows[0]:rows[1], cols[0]:cols[1]] = True
    return land


def test_coast_is_land_within_250_km_of_the_sea_on_the_sphere():
    land = _continent()
    classes = es.surface_classes(land)
    assert (classes[~land] == es.SEA).all()
    # Along the equator a degree is 111 km: the second land cell lies 222 km
    # from the last sea cell's centre (coast), the third 333 km (inland).
    row = 90
    assert classes[row, 100] == es.COAST and classes[row, 101] == es.COAST
    assert classes[row, 102] == es.INLAND
    # East-west degrees shrink with latitude, so at 60° the coast runs
    # twice as many columns in.
    high = _continent(rows=(10, 50))
    near_60 = int(round(90 - 60 - 0.5))
    coast_cols = np.flatnonzero(es.surface_classes(high)[near_60, 100:160] == es.COAST)
    assert coast_cols.max() >= 3
    # The columns wrap: land at the seam is coast from the sea across it.
    seam = np.ones((90, 180), bool)
    seam[:, 0:10] = False
    wrapped = es.surface_classes(seam)
    assert wrapped[45, 179] == es.COAST and wrapped[45, 175] == es.INLAND


def test_band_means_are_area_weighted_and_shares_cover_the_planet():
    land = _continent()
    classes = es.surface_classes(land)
    means, shares = es.band_reduce(np.full(land.shape, 7.0), classes)
    assert np.nanmax(np.abs(means - 7.0)) < 1e-12
    assert shares.sum() == pytest.approx(1.0)
    # Band b of the 72 runs from -90 + 2.5 b; a 1° row is in the band its
    # centre falls in, so a band's mean latitude is within a degree of its centre.
    lat = es.row_latitudes(180)[:, None] * np.ones((1, 360))
    means, _ = es.band_reduce(lat, classes)
    assert np.allclose(means[:, es.SEA], es.band_centres(), atol=1.0)


def test_a_zone_bias_weights_bands_by_the_worlds_own_ground():
    # Earth's inland is colder poleward; a world whose inland sits only at
    # the zone's poleward edge, as cold as Earth's there, has no bias.
    centres = es.band_centres()
    earth = 30.0 - 0.5 * np.abs(centres)
    world = earth.copy()
    share = np.where((centres > 52) & (centres < 60), 0.01, 0.0)
    result = es.zone_bias(world, earth, share, 35.0, 60.0, "north")
    assert result["bias"] == pytest.approx(0.0)
    assert result["matched"] == pytest.approx(1.0)
    # Bands where Earth has none of the ground are left out and counted.
    earth_gap = earth.copy()
    earth_gap[(centres > 55) & (centres < 60)] = np.nan
    gap = es.zone_bias(world + 2.0, earth_gap, share, 35.0, 60.0, "north")
    assert gap["bias"] == pytest.approx(2.0) and 0 < gap["matched"] < 1


# ---------------------------------------------------------------------------
# The committed table
# ---------------------------------------------------------------------------

def test_the_committed_table_is_small_attributed_and_complete():
    assert TABLE.stat().st_size < 1_000_000
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    assert table["schema_version"] == 1 and table["bands"]["count"] == es.N_BANDS
    assert table["coast_km"] == es.COAST_KM and table["surfaces"] == list(es.SURFACES)
    for name, spec in es.VARIABLES.items():
        entry = table["variables"][name]
        assert entry["surfaces"] == list(spec["surfaces"])
        block = entry["monthly" if spec["linear"] else "seasonal"]
        for surface in spec["surfaces"]:
            rows = block[surface]
            assert len(rows) == es.N_BANDS
            assert {len(row) for row in rows} == {12 if spec["linear"] else len(es.PERIODS)}
    ids = {source["id"] for source in table["sources"]}
    assert ids == {"ncep_air2m", "ncep_slp", "ncep_uwnd", "ncep_vwnd", "gpcp", "oisst", "isccp_h"}
    for source in table["sources"]:
        assert source["url"].startswith("https://") and source["license"] and source["citation"]
    assert "psl.noaa.gov" in table["credit"]
    # Earth against itself at a world's 1° frames, by the reader's own code:
    # what the method reads as bias when the world is Earth stays well under
    # the size a headline needs.
    for key, residual in table["self_check"]["residual"].items():
        variable = key.split(".")[0]
        assert residual["max_abs_bias"] < 0.5 * es.VARIABLES[variable]["notable"] or (
            variable == "temperature" and residual["max_abs_bias"] < 1.0), (key, residual)


def test_the_committed_table_holds_earths_climate():
    table = es.load_table()
    centres = es.band_centres()

    def at(variable, surface, period, lat):
        return es.earth_profile(table, variable, surface, period)[np.abs(centres - lat).argmin()]

    # The warm pool, and summer against winter inland at 47.5° N.
    assert 26.0 < at("sst", "sea", "year", 1.25) < 30.0
    assert at("temperature", "inland", "midsummer", 48.75) - at(
        "temperature", "inland", "midwinter", 48.75) > 15.0
    # The ITCZ is wetter than the subtropical sea; the storm tracks blow
    # from the west and the trades from the east.
    assert at("precip", "sea", "year", 6.25) > 2 * at("precip", "sea", "year", 23.75)
    assert at("zonal_wind", "sea", "year", -51.25) > 5.0
    assert at("zonal_wind", "sea", "year", 13.75) < -2.0
    # The subtropical highs and the Southern Ocean's trough.
    assert at("pressure", "sea", "year", 31.25) > 3.0 and at("pressure", "sea", "year", -63.75) < -15.0
    # Cloud cover is a share of the sky, the Southern Ocean's the cloudiest.
    for surface in es.SURFACES:
        values = es.earth_profile(table, "cloud", surface, "year")
        assert np.nanmin(values) >= 0 and np.nanmax(values) <= 100
    assert at("cloud", "sea", "year", -56.25) > 80.0
    # Nothing inland round the South Pole's ocean ring.
    assert np.isnan(at("temperature", "inland", "year", -58.75))


# ---------------------------------------------------------------------------
# Earth against itself, and a world that differs
# ---------------------------------------------------------------------------

def _earth_land(shape):
    from world.grid_sampling import box_grid
    elevation = np.load(ROOT / "web" / "assets" / "reference" / "earth-etopo2022-1deg.npz")["elevation"]
    return box_grid((elevation > 0).astype(np.float32), shape) > 0.5


def _earth_fields(land, table, offsets=None):
    """Every frame cell holding Earth's value for its band, ground and period."""
    classes = es.surface_classes(land)
    bands = es.band_index(es.row_latitudes(land.shape[0]))
    fields = {}
    for period in es.PERIODS:
        fields[period] = {}
        for variable, spec in es.VARIABLES.items():
            grid = np.full(land.shape, np.nan)
            for surface in spec["surfaces"]:
                column = es.SURFACES.index(surface)
                profile = es.earth_profile(table, variable, surface, period)
                grid = np.where(classes == column, profile[bands][:, None], grid)
            if offsets and (period, variable) in offsets:
                grid = grid + offsets[(period, variable)](classes)
            fields[period][variable] = grid
    return fields


def test_earth_against_itself_reads_no_bias_anywhere():
    table = es.load_table()
    land = _earth_land((180, 360))
    result = es.compare_fields(_earth_fields(land, table), land, table)
    assert set(result["available"]) == set(es.VARIABLES)
    biases = [row["bias"] for period in result["results"].values()
              for variable in period.values() for rows in variable.values()
              for row in rows if row["bias"] is not None]
    assert len(biases) > 300 and max(abs(b) for b in biases) < 0.01
    assert all(not rows for rows in result["headlines"].values())


def test_a_warm_inland_summer_is_reported_as_a_bias_not_a_grade():
    table = es.load_table()
    land = _earth_land((180, 360))
    lat = es.row_latitudes(180)[:, None]
    warm = lambda classes: np.where((classes == es.INLAND) & (lat > 35) & (lat < 60), 2.1, 0.0)
    result = es.compare_fields(_earth_fields(land, table, {("midsummer", "temperature"): warm}),
                               land, table)
    row = next(item for item in result["results"]["midsummer"]["temperature"]["inland"]
               if item["zone"] == "north_midlatitudes")
    assert row["bias"] == pytest.approx(2.1, abs=0.01)
    headline = result["headlines"]["midsummer"][0]
    assert (headline["variable"], headline["surface"], headline["zone"], headline["local_season"]) == (
        "temperature", "inland", "north_midlatitudes", "midsummer")
    assert "pass" not in json.dumps(result) and "fail" not in json.dumps(result)
    # The southern mid-latitudes' midsummer sample is their winter.
    assert es.OPPOSITE["midsummer"] == "midwinter"


# ---------------------------------------------------------------------------
# Which planets are compared
# ---------------------------------------------------------------------------

def test_the_earthlike_profile_is_comparable_and_other_planets_say_why_not():
    assert es.comparability(CONFIG)["comparable"]
    changes = {"radius_km": 3400.0, "gravity": 3.7, "day_length_hours": 60.0,
               "axial_tilt_deg": 45.0, "year_length_days": 687.0, "star_luminosity_solar": 0.5,
               "orbital_eccentricity": 0.2, "surface_pressure_bar": 0.1}
    for field, value in changes.items():
        verdict = es.comparability(dataclasses.replace(CONFIG, **{field: value}))
        assert not verdict["comparable"], field
        assert verdict["reasons"][0]["low"] < verdict["reasons"][0]["high"]
    disc = es.comparability(dataclasses.replace(CONFIG, world_shape="disc"))
    assert [row["code"] for row in disc["reasons"]] == ["shape"]
    locked = es.comparability(dataclasses.replace(CONFIG, spin_orbit_resonance="1:1"))
    assert "spin_lock" in [row["code"] for row in locked["reasons"]]


# ---------------------------------------------------------------------------
# A saved world, read and left as it was
# ---------------------------------------------------------------------------

def _digests(world: Path):
    out = {}
    for folder, _dirs, files in os.walk(world):
        for name in files:
            path = Path(folder) / name
            out[str(path.relative_to(world))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def test_a_saved_world_is_read_and_left_byte_for_byte(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path)
    before = _digests(world)
    result = es.reality_check(str(world))
    assert _digests(world) == before
    assert result["comparable"] and result["schema_version"] == es.SCHEMA_VERSION
    # The fixture keeps temperature and rainfall seasons, no wind or pressure.
    assert {"temperature", "sst", "precip"} <= set(result["available"])
    assert "pressure" not in result["available"] and "wind_speed" not in result["available"]
    assert set(result["results"]) == set(es.PERIODS)
    assert result["sources"] and result["credit"]


def test_a_planet_unlike_earth_is_not_compared(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path)
    config = json.loads((world / "world_config.json").read_text())
    config["axial_tilt_deg"] = 40.0
    (world / "world_config.json").write_text(json.dumps(config))
    before = _digests(world)
    result = es.reality_check(str(world))
    assert _digests(world) == before
    assert not result["comparable"]
    assert [row["code"] for row in result["reasons"]] == ["axial_tilt_deg"]
    assert "results" not in result
