"""Air come down a range's lee rains less (``LEE_DESCENT_RAIN_STEEPNESS``).

Packet docs/scientific-evidence/rain-shadows-2026-11-07. The share of a
front's lift that still rains is read from the descent the carrier's air has
made since the high ground it crossed: none upwind of a range or over flat
ground, most behind a high crest, recovering downstream over the distance the
wind covers in ``LEE_DESCENT_RECOVERY_HOURS``.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid

RANGE_COLUMNS = slice(60, 63)


def _climate(crest_m):
    """A wide continent at every latitude with a north-south range across it."""
    grid = Grid(256, 128, CONFIG.radius_km)
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 30) & (xx < 140)
    elevation = np.where(land, 200.0, -3000.0)
    if crest_m:
        elevation[:, RANGE_COLUMNS] = crest_m
    cfg = replace(CONFIG, width=grid.w, height=grid.h)
    return grid, Climate(grid, cfg, elevation, land)


def _keep(crest_m, westerly_ms=14.0):
    grid, climate = _climate(crest_m)
    u = np.full(grid.lat2d.shape, westerly_ms)
    v = np.zeros_like(u)
    envelope = climate._blocking_barrier()["envelope"]
    keep = climate._lee_descent_keep(u, v, envelope, envelope)
    row = int(np.argmin(np.abs(grid.lat2d_deg[:, 0] - 45.0)))
    return grid, keep, row


def test_flat_ground_keeps_every_lift():
    grid, keep, _ = _keep(0.0)
    # Near the poles a 1,500 km read along a parallel reaches the coasts.
    mid = np.abs(grid.lat2d_deg[:, 0]) < 60.0
    # GR3 (epoch 228) smooths as far east-west as north-south in km, with a
    # heat kernel's tail: the far coast's fall reaches the plain's last cells
    # by under 1e-4 (the stencil alone stopped dead three cells out).
    assert np.allclose(keep[mid, 34:134], 1.0, rtol=0.0, atol=1e-4)
    # Off the far coast the air has come down only the plain's 200 m.
    assert keep.min() > 0.85


def test_a_high_range_dries_its_lee_and_not_its_windward_side():
    _, keep, row = _keep(2500.0)
    windward = keep[row, 40:60]
    # The lee foot is a cell further from the crest since GR3 (epoch 228):
    # at 45 degrees the envelope now reaches as far east-west in km as
    # north-south, so the descent starts a cell sooner and ends a cell later.
    lee_foot = keep[row, 64:68]
    far_lee = keep[row, 71:75]
    assert windward.min() > 0.99
    assert lee_foot.max() < 0.3
    # The air mixes back toward its surroundings downstream.
    assert lee_foot.max() < far_lee.min() < 1.0


def test_a_low_hill_barely_matters():
    _, keep, row = _keep(500.0)
    assert keep[row, 63:67].min() > 0.75


def test_a_faster_wind_carries_the_shadow_further():
    _, slow, row = _keep(2500.0, westerly_ms=6.0)
    _, fast, _ = _keep(2500.0, westerly_ms=18.0)
    assert fast[row, 68:74].mean() < slow[row, 68:74].mean()
    # Far beyond the range both have recovered.
    # Within 1e-4: GR3's heat-kernel tail (epoch 228), not a shadow.
    assert np.allclose(fast[row, 82:120], 1.0, rtol=0.0, atol=1e-4)


def test_lee_humidity_deficit_recovers_once_after_a_fixed_descent(monkeypatch):
    from world.climate import LEE_DESCENT_RECOVERY_HOURS

    grid, climate = _climate(0.0)
    ground = np.zeros((grid.h, grid.w))
    wind = np.full_like(ground, 12.0)

    def deficit_after(distance_km):
        # The same 1,000 m descent at two travel times. Holding the crest
        # height fixed isolates the replacement of the dry air downwind.
        def upstream(field, _east, _north, step_km):
            return field + 1000 if step_km == distance_km else field

        monkeypatch.setattr(climate, "_along_wind", upstream)
        keep = climate._lee_descent_keep(wind, ground, ground, ground)
        return -np.log(keep[grid.h // 2, grid.w // 2])

    near, far = deficit_after(300), deficit_after(600)
    distance_in_one_recovery = 12.0 * 3.6 * LEE_DESCENT_RECOVERY_HOURS
    assert near > far > 0
    assert far / near == pytest.approx(np.exp(-300 / distance_in_one_recovery))


def test_valley_shelter_requires_a_descent_and_is_bounded_by_local_relief(monkeypatch):
    grid, climate = _climate(0.0)
    crest = np.full((grid.h, grid.w), 500.0)
    wind = np.full_like(crest, 12.0)
    north = np.zeros_like(crest)

    def rain_keep(descent, relief):
        def upstream(field, _east, _north, step_km):
            return field + descent if step_km == 300 else field

        monkeypatch.setattr(climate, "_along_wind", upstream)
        return climate._lee_descent_keep(wind, north, crest, crest - relief)

    # Level ridge tops cannot create a shadow from local relief alone.
    assert np.array_equal(rain_keep(0, 400), rain_keep(0, 0))
    assert np.allclose(rain_keep(200, 100), rain_keep(300, 0))
    assert np.allclose(rain_keep(100, 400), rain_keep(200, 0))


@pytest.mark.parametrize("crest_m", (1500.0, 3000.0))
def test_the_shadow_deepens_with_the_crest(crest_m):
    _, low, row = _keep(crest_m / 2.0)
    _, high, _ = _keep(crest_m)
    assert high[row, 63:75].mean() < low[row, 63:75].mean()


# Sub-grid crests (``CREST_RELIEF_SIGMAS``, packet
# docs/scientific-evidence/crest-heights-2026-11-07): the lee descent falls
# from the ground's ridges, not from its mean height.


def test_the_crest_stands_on_the_ridges_and_not_on_the_plains():
    grid, climate = _climate(2500.0)
    barrier = climate._blocking_barrier()
    crest, envelope = barrier["crest"], barrier["envelope"]
    row = int(np.argmin(np.abs(grid.lat2d_deg[:, 0] - 45.0)))
    # The range stands above its surroundings, so its crest is raised.
    assert crest[row, 61] > envelope[row, 61] + 150.0
    # The plain far from it and the sea are left as they are.
    assert np.allclose(crest[row, 100:130], envelope[row, 100:130])
    assert np.allclose(crest[row, 150:250], envelope[row, 150:250])
    assert (crest >= envelope - 1e-6).all()


def test_flat_ground_has_no_crest():
    _, climate = _climate(0.0)
    barrier = climate._blocking_barrier()
    land = climate.land
    assert np.allclose(barrier["crest"][land], barrier["envelope"][land])


def test_the_crest_deepens_the_shadow():
    grid, climate = _climate(2500.0)
    u = np.full(grid.lat2d.shape, 14.0)
    v = np.zeros_like(u)
    barrier = climate._blocking_barrier()
    row = int(np.argmin(np.abs(grid.lat2d_deg[:, 0] - 45.0)))
    mean_ground = climate._lee_descent_keep(u, v, barrier["envelope"], barrier["envelope"])
    ridges = climate._lee_descent_keep(u, v, barrier["crest"], barrier["envelope"])
    assert ridges[row, 63:75].mean() < mean_ground[row, 63:75].mean()
    # Upwind of the range nothing has come down. The cell against the range
    # (59) sits inside the envelope's east-west reach since GR3 (epoch 228).
    assert ridges[row, 40:59].min() > 0.99


def test_the_air_climbs_onto_the_land_it_rises_to():
    # Packet docs/scientific-evidence/windward-slopes-2026-11-12. The slope
    # term read the centred gradient, which put half of a coast's rise over
    # the sea in front of it: the last sea cell before the westerlies'
    # ranges rained more than the slope behind it.
    grid, climate = _climate(2500.0)
    row = int(np.argmin(np.abs(grid.lat2d_deg[:, 0])))
    u = np.full(grid.lat2d.shape, 10.0)
    v = np.zeros_like(u)
    ground = climate._rain_rise_ground()
    climb = climate._upwind_climb(u, v, ground)
    east, north = climate._rain_terrain_gradient(ground)
    centred = np.maximum(u * east + v * north, 0.0) / 1000.0
    # Centred, the sea before the coast climbs as hard as the coast.
    assert centred[row, 29] >= 0.9 * centred[row, 30]
    assert climb[row, 29] < 0.6 * climb[row, 30]
    # Column 26 lies in GR3's heat-kernel tail (4e-9, epoch 228).
    assert np.all(climb[row, :26] < 1e-9)
    # The range's rise lifts the air over the range, not before it.
    assert 50 + int(np.argmax(centred[row, 50:70])) < RANGE_COLUMNS.start
    assert 50 + int(np.argmax(climb[row, 50:70])) in range(RANGE_COLUMNS.start,
                                                          RANGE_COLUMNS.stop)
    # Nothing climbs down the lee.
    assert np.all(climb[row, 64:120] < 1e-9)
    # The climbs add up to the ground's own rise from the sea to the crest.
    crest = int(np.argmax(ground[row, :100]))
    risen = climb[row, :crest + 1].sum() * grid.dlat_km * 1000.0 / 10.0
    assert risen == pytest.approx(ground[row, crest] - ground[row, 0], rel=0.03)


def test_static_shadow_holds_back_front_lift_but_slope_lift_uses_carried_moisture(monkeypatch):
    from world import rain_kernel

    class ForcingCaptured(Exception):
        pass

    grid, climate = _climate(2500.0)
    wind = np.full((grid.h, grid.w), 14.0)
    north = np.zeros_like(wind)
    temperature = np.full_like(wind, 12.0)
    forcing = []

    def capture(_cell_area, **terms):
        forcing.append({name: terms[name] for name in ("base_lift", "storm_lift", "slope_lift")})
        raise ForcingCaptured

    monkeypatch.setattr(rain_kernel.Step, "prepare", capture)
    for retained in (1.0, 0.25):
        monkeypatch.setattr(climate, "_lee_descent_keep",
                            lambda *_: np.full_like(wind, retained))
        with pytest.raises(ForcingCaptured):
            climate.precipitation(wind, north, temperature, temperature)
    clear, shadow = forcing
    assert clear["slope_lift"].max() > 0
    np.testing.assert_array_equal(shadow["slope_lift"], clear["slope_lift"])
    assert np.any(shadow["base_lift"] < clear["base_lift"])
    assert np.any(shadow["storm_lift"] < clear["storm_lift"])
