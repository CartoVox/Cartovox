"""A flat world's water, islands, spin, almanac and Climate Lab
(world/flat_hydrology.py, world/flat_currents.py, world/flat_almanac.py,
world/flat_lab.py; docs/design/flat-worlds.md P4)."""

import os

import numpy as np
import pytest

from world import flat_climate as fc
from world import flat_currents
from world import flat_hydrology as fh
from world.config import PlanetConfig
from world.planar_grid import PlanarGrid


def _cfg(**kw):
    values = dict(width=120, height=60, world_shape="flat", seed=5)
    values.update(kw)
    return PlanetConfig(**values)


def _slope(w=40, h=30, cell_km=40.0):
    """Land rising from a sea along the west edge."""
    grid = PlanarGrid(w, h, cell_km, edge="walled")
    z = 50.0 + 20.0 * np.arange(w)[None, :] * np.ones((h, 1))
    z[:, :2] = -500.0
    return grid, z


def test_accumulate_gathers_each_cell_and_everything_upstream():
    grid, z = _slope()
    land = z > 0
    down, _filled = fh.flood(grid, z, land)
    local = np.where(land, 1.0, 0.0).reshape(-1)
    total = fh.accumulate(down, local)
    flat = down.reshape(-1)
    # The naive sum: walk each cell to its outlet.
    naive = np.zeros_like(total)
    for cell in np.flatnonzero(land.reshape(-1)):
        here = cell
        while here >= 0:
            naive[here] += 1.0
            here = flat[here]
    assert np.allclose(total, naive)
    # Everything reaches an outlet once: the outlets carry the whole land.
    outlets = land.reshape(-1) & (flat < 0)
    assert total[outlets].sum() == pytest.approx(land.sum())
    assert fh.longest_path(down).max() == pytest.approx(grid.w - 2, abs=2)


def test_a_hollow_its_rivers_fill_is_a_plain_and_a_sinking_one_keeps_its_lake():
    grid, z = _slope()
    # A wide, deep basin with little ground draining into it ...
    z[5:15, 26:39] = 150.0 + 2.0 * np.arange(13)[None, :]
    # ... and a small pit under the long slope's whole drainage.
    z[22:24, 4:6] -= 40.0
    land = z > 0
    hollows = fh.settle_hollows(grid, z, land)
    assert hollows.kept[10, 32] and not hollows.kept[22, 4]
    # The filled pit stands at its brim; the kept basin is untouched.
    assert hollows.filled_ground[22, 4] > z[22, 4] + 20.0
    assert hollows.filled_ground[10, 32] == z[10, 32]
    assert hollows.measures["hollows_kept"] == 1 and hollows.measures["hollows_filled"] >= 1


def _water(z, rain_mm, temp_c, kept=None, cfg=None):
    grid = PlanarGrid(z.shape[1], z.shape[0], 40.0, edge="walled")
    land = z > 0
    monthly = np.broadcast_to(np.asarray(temp_c, dtype=float)[:, None, None], (12,) + z.shape)
    rain = np.broadcast_to(np.asarray(rain_mm, dtype=float)[:, None, None], (12,) + z.shape)
    pet = fc.PET_MM_PER_C * np.maximum(monthly, 0.0) / 12.0
    hollows = fh.settle_hollows(grid, z, land)
    return grid, fh.water(grid, cfg or _cfg(), hollows.filled_ground, land,
                          hollows.kept if kept is None else kept, np.array(monthly),
                          np.array(rain), pet, fc.year_seconds(_cfg()) / 12.0)


def _basin_ground():
    grid, z = _slope()
    z[5:15, 26:39] = 150.0 + 2.0 * np.arange(13)[None, :]
    return z


def test_a_wet_hollow_is_an_open_lake_and_a_dry_one_a_closed_salt_lake():
    z = _basin_ground()
    _grid, wet = _water(z, [150.0] * 12, [12.0] * 12)
    assert wet.lake_regime_id[10, 32] == fh.OPEN_LAKE
    wet_cells = int(wet.lake.sum())
    _grid, dry = _water(z, [30.0] * 12, [20.0] * 12)
    closed = dry.lake_regime_id == fh.CLOSED_SALINE
    # A dry hollow's lake fills only its lowest ground, and keeps its water.
    assert 0 < int(closed.sum()) < wet_cells
    assert dry.lake[:, 26].any() and not dry.lake[:, 38].any()


def test_water_is_conserved_down_to_the_sea_without_lakes():
    grid, z = _slope()
    _grid, out = _water(z, [80.0] * 12, [10.0] * 12, kept=np.zeros(z.shape, dtype=bool))
    land = z > 0
    outlets = land & (out.downstream < 0)
    month_s = fc.year_seconds(_cfg()) / 12.0
    runoff_m3s = out.runoff_monthly_mm.mean(axis=0)[land].sum() * grid.cell_km ** 2 * 1e3 / month_s
    assert out.discharge_mean_m3s[outlets].sum() == pytest.approx(runoff_m3s, rel=1e-6)
    assert (out.discharge_min_m3s <= out.discharge_mean_m3s + 1e-9).all()
    assert (out.discharge_mean_m3s <= out.discharge_peak_m3s + 1e-9).all()
    seasons = out.seasonal()
    assert set(seasons) >= {"discharge_midwinter_m3s", "discharge_autumn_m3s", "runoff_spring_mm"}


def test_a_dry_season_makes_seasonal_rivers_and_a_snowy_winter_a_spring_flood():
    grid, z = _slope(w=60, h=40)
    rain = [200.0] * 6 + [0.0] * 6
    _grid, monsoon = _water(z, rain, [24.0] * 12)
    regimes = monsoon.channel_regime_id[monsoon.river]
    assert monsoon.river.any() and (regimes == fh.SEASONAL).mean() > 0.5
    _grid, steady = _water(z, [60.0] * 12, [12.0] * 12)
    assert (steady.channel_regime_id[steady.river] == fh.PERENNIAL).all()
    # Snow from month 0 to 4 melts in months 5 and 6.
    temps = [-12.0, -12.0, -10.0, -8.0, -4.0, 8.0, 14.0, 16.0, 14.0, 8.0, 2.0, -6.0]
    _grid, snowy = _water(z, [50.0] * 12, temps)
    river = snowy.river
    assert river.any()
    peaks = snowy.discharge_monthly_m3s[:, river].argmax(axis=0)
    assert np.isin(peaks, (5, 6)).mean() > 0.8
    assert snowy.snowmelt_fraction[river].mean() > 0.3


def _island_basin(island_rule=True):
    grid = PlanarGrid(120, 80, 50.0, edge="sea")
    cg = fc.climate_grid(grid)
    land = np.zeros((grid.h, grid.w))
    land[:, :5] = land[:, -5:] = land[:5] = land[-5:] = 1.0
    land[15:25, 55:65] = 1.0                 # an island in the middle of the northern gyre
    share = cg.down(land)
    y = cg.grid.y2d_km
    u = np.repeat((-8.0 * np.cos(np.pi * y / cg.grid.height_km))[None], 12, 0)
    limit = flat_currents.ISLAND_LIMIT
    if not island_rule:
        flat_currents.ISLAND_LIMIT = 0
    try:
        return flat_currents.solve(cg, 1.0 - share, u, np.zeros_like(u), 0.0, 0.0), cg, share
    finally:
        flat_currents.ISLAND_LIMIT = limit


def test_an_island_takes_the_gyres_own_streamfunction_and_the_current_circles_it():
    ruled, cg, share = _island_basin()
    held, _cg, _share = _island_basin(island_rule=False)
    assert ruled.islands == 1 and held.islands == 0
    island = np.zeros(share.shape, dtype=bool)
    island[15:25, 55:65] = True
    middle = ruled.psi[island].mean()
    # The island stands near the gyre's own value there, not at the coast's 0 ...
    assert abs(middle) > 0.3 * np.abs(held.psi).max()
    # ... so the flow beside it is the gyre's, not a jet forced round a 0.
    ring = np.zeros_like(island)
    ring[1:-1, 1:-1] = (island[:-2, 1:-1] | island[2:, 1:-1] | island[1:-1, :-2]
                        | island[1:-1, 2:]) & ~island[1:-1, 1:-1]
    speed = np.hypot(ruled.gyre_u, ruled.gyre_v)[ring].max()
    held_speed = np.hypot(held.gyre_u, held.gyre_v)[ring].max()
    assert speed < held_speed
    # The heat the currents carry still sums to nothing.
    carried = fc._carried_heat(cg.grid, ruled.psi, 1.0 - (1.0 - share))
    assert abs(carried.sum()) < 1e-6 * np.abs(carried).sum()


def test_the_spin_gradient_is_the_authors():
    grid = PlanarGrid(60, 40, 100.0)
    _f0, none, f = fc.coriolis(grid, _cfg(flat_wind_turn_deg=30.0, flat_spin_gradient=0.0))
    assert none == 0.0 and np.ptp(f) == 0.0
    f0, gentle, _f = fc.coriolis(grid, _cfg(flat_wind_turn_deg=30.0))
    _f0, strong, f = fc.coriolis(grid, _cfg(flat_wind_turn_deg=30.0, flat_spin_gradient=1.5))
    assert strong == pytest.approx(3.0 * gentle)
    # Past 1 the spin turns the other way toward the foot of the sheet.
    assert f[-1, 0] * f0 < 0.0 < f[0, 0] * f0
    latitude, _radius = fc.spin_latitude({"flat_wind_turn_deg": 30, "flat_spin_gradient": 0.0}, 8)
    assert np.ptp(latitude) == 0.0


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("flat") / "world"
    cfg = _cfg(flat_sun="twin", flat_wind_turn_deg=30.0, out_dir=str(out))
    build(cfg)
    return str(out)


def test_the_rivers_are_saved_under_the_globes_names(built):
    archive = np.load(os.path.join(built, "world_data.npz"))
    for name in ("discharge_min_m3s", "discharge_peak_m3s", "permanence_index",
                 "channel_regime_id", "lake_regime_id", "snowmelt_fraction",
                 "discharge_midsummer_m3s", "runoff_annual_mm", "flat_discharge_monthly_m3s"):
        assert name in archive.files, name
    river = archive["is_river"]
    assert river.any() and (archive["channel_regime_id"][river] > 0).all()
    assert not (archive["channel_regime_id"][~river] > 0).any()
    lake = archive["lake"]
    assert (archive["lake_regime_id"][lake] > 0).all()
    from world.flat_library import cell, places
    row, col = np.argwhere(river)[0]
    h, w = river.shape
    reading = cell(built, 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w)
    hydrology = reading["hydrology"]
    assert hydrology["river"] and hydrology["river_regime"] in ("perennial", "seasonal", "ephemeral")
    assert hydrology["minimum_discharge_m3s"] <= hydrology["peak_discharge_m3s"]
    assert places(built)
    assert os.path.getsize(os.path.join(built, "maps", "rivers.png")) > 1000


def test_the_almanac_follows_the_flat_sun(built):
    from world.place_almanac import almanac, draw, table_csv
    corner = almanac(built, -85.0, -175.0)
    assert corner["flat_world"] and corner["sun"]["model"] == "twin"
    assert len(corner["rows"]) == 12
    row = corner["rows"][0]
    assert row["second_sun"]
    if row["sunrise"]:
        # Local solar time: sunrise and sunset stand either side of noon.
        rise = [int(part) for part in row["sunrise"].split(":")]
        set_ = [int(part) for part in row["sunset"].split(":")]
        day = corner["day_hours"]
        assert (rise[0] + rise[1] / 60 + set_[0] + set_[1] / 60) / 2 == pytest.approx(day / 2, abs=0.05)
    assert {mark["id"] for mark in corner["seasons"]} == {"widest_path", "nearest_path"}
    assert draw(corner, "svg") and table_csv(corner)


def test_a_fixed_sun_never_sets_within_its_reach(tmp_path, built):
    from world.flat_almanac import _setup, sun_day
    setup = _setup(built)
    setup.update(model="fixed", reach_km=1000.0)
    near = sun_day(setup, 100.0, 0.0, 0.0)
    far = sun_day(setup, 2500.0, 0.0, 0.0)
    assert near["polar"] == "day" and near["sunrise"] is None
    assert far["polar"] == "night" and far["daylight_hours"] == 0.0
    assert near["noon_altitude_deg"] > far["noon_altitude_deg"]


def test_day_and_night_darkens_the_sheet_away_from_the_sun(built):
    import io
    from PIL import Image
    from world.flat_almanac import _setup, light_at, night_png
    setup = _setup(built)
    setup.update(model="circling", reach_km=0.6 * setup["reach_km"])
    light = light_at(setup, 0, 12)
    grid = setup["grid"]
    # At noon on the north edge's clock the sun stands due north of the middle.
    assert light[0, grid.w // 2] > light[-1, grid.w // 2]
    picture = Image.open(io.BytesIO(night_png(built, 3, 6)))
    assert picture.mode == "RGBA"


def test_the_climate_lab_compares_and_plans_on_a_flat_world(built):
    from world.climate_lab import compare_climate, current_settings
    from world.flat_lab import plan, requested
    from world.config import PlanetConfig
    fields, _changed, rejected = requested(PlanetConfig(), {"axial_tilt_deg": 30,
                                                            "flat_sun_reach": 9.0})
    assert "axial_tilt_deg" in rejected and fields["flat_sun_reach"] == 4.0
    out = compare_climate(built, {"global_temperature_change_c": 4})
    assert out["flat_world"]
    temperature = next(row for row in out["comparisons"] if row["field"] == "temp_annual")
    assert temperature["mean_change"] > 2.0
    assert "flat_spin_gradient" in current_settings(built)
    planned = plan(built, {"flat_season_swing": 0.6})
    assert planned["fields"] == {"flat_season_swing": 0.6}
    with pytest.raises(ValueError):
        plan(built, {"orbital_eccentricity": 0.2})


def test_the_route_guard_opens_the_almanac_the_lab_and_day_and_night():
    from studio_routes import flat_worlds
    assert {"almanac", "almanac/file"} <= flat_worlds.PASS_THROUGH["world_read"]
    assert "climate-compare" in flat_worlds.PASS_THROUGH["world_actions"]
    assert ("world_read", "flat-world/night") in flat_worlds.FLAT_ANSWERS
    assert ("jobs", "climate-apply") in flat_worlds.FLAT_JOBS
    assert "flat_spin_gradient" in flat_worlds.SHEET_FIELDS
