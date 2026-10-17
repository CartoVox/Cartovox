"""Silicate weathering is Deep Time's carbon thermostat: carbon dioxide settles
where the land's weathering keeps pace with the volcanoes' degassing
(world/geologic_history.py, packet
docs/scientific-evidence/deep-time-weathering-2026-10-16)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.geologic_history import (
    CARBON_FACTOR_RANGE, DEGASSING_AMPLITUDE, EVENT_ARC, EVENT_STABLE, WEATHERING_CO2_RESPONSE,
    WEATHERING_FRESH_GAIN, CycleConfig, GeologicCycle,
)


def _cycle() -> GeologicCycle:
    return GeologicCycle(dataclasses.replace(
        CycleConfig(), seed=4242, width=48, height=24, duration_myr=20.0,
        step_myr=5.0, snapshot_interval_myr=10.0, n_plates=5, n_terranes=4))


def _ground(cycle, temperature=15.0, rain=1000.0, height=200.0):
    shape = (cycle.grid.h, cycle.grid.w)
    land = np.abs(cycle.grid.lat2d_deg) < 40.0
    return (np.full(shape, temperature), np.full(shape, rain),
            np.full(shape, height), land)


def test_the_response_is_geocarbs():
    # Warming of 3 °C a doubling through exp(0.09 dT), the rain it brings and
    # the plants: weathering rises as about CO2^0.6, so carbon dioxide moves
    # as about (degassing / weatherability)^1.6.
    assert 0.55 < WEATHERING_CO2_RESPONSE < 0.7


def test_carbon_settles_where_weathering_keeps_pace_with_degassing():
    cycle = _cycle()
    t, p, h, land = _ground(cycle)
    assert cycle._carbon_balance(t, p, h, land, None) == pytest.approx(1.0)
    # Faster degassing on the same land: more carbon dioxide.
    cycle._degassing_ratio = 1.5
    risen = cycle._carbon_balance(t, p, h, land, None)
    assert risen > 1.0
    # Warmer, wetter land weathers more and draws it down again.
    cycle._degassing_ratio = 1.0
    drawn = cycle._carbon_balance(t + 5.0, p * 1.5, h, land, None)
    assert drawn < 1.0
    expected = (1.0 / cycle._weathering_ratio) ** (1.0 / WEATHERING_CO2_RESPONSE)
    assert drawn == pytest.approx(max(expected, CARBON_FACTOR_RANGE[0]))


def test_mountains_and_fresh_rock_weather_faster():
    cycle = _cycle()
    t, p, h, land = _ground(cycle)
    cycle._carbon_balance(t, p, h, land, None)
    reference = cycle._weathering_reference
    cycle._carbon_balance(t, p, h + 3000.0, land, None)
    assert cycle._weathering_ratio > 1.0
    cycle._weathering_reference = reference
    shape = land.shape
    fields = {"last_event": np.full(shape, EVENT_ARC, dtype=np.uint8),
              "last_event_myr": np.full(shape, 10.0, dtype=np.float32)}
    fresh = cycle._fresh_rock(fields, 10.0)
    assert np.allclose(fresh, 1.0 + WEATHERING_FRESH_GAIN)
    fields["last_event"][:] = EVENT_STABLE
    assert np.allclose(cycle._fresh_rock(fields, 10.0), 1.0)
    cycle._carbon_balance(t, p, h, land, np.full(shape, 2.0))
    assert cycle._weathering_ratio > 1.0


def test_the_balance_stays_in_its_bounds():
    cycle = _cycle()
    t, p, h, land = _ground(cycle)
    cycle._carbon_balance(t, p, h, land, None)
    cycle._degassing_ratio = 50.0
    assert cycle._carbon_balance(t, p, h, land, None) == CARBON_FACTOR_RANGE[1]
    cycle._degassing_ratio = 0.01
    assert cycle._carbon_balance(t, p, h, land, None) == CARBON_FACTOR_RANGE[0]


def test_an_era_reports_its_carbon_balance():
    cycle = _cycle()
    history = cycle.run()
    epoch = history.snapshots[-1].metrics["glacial_epoch"]
    for key in ("degassing_ratio", "weathering_ratio", "carbon_factor"):
        assert key in epoch
    low, high = CARBON_FACTOR_RANGE
    assert low <= epoch["carbon_factor"] <= high


def test_degassing_follows_the_volcanism_damped_toward_earths_range():
    cycle = _cycle()
    events = {"seafloor_spreading": 10, "island_arc": 0, "hotspot_volcanism": 0}
    cycle._update_degassing(events, 5.0)
    assert cycle._degassing_ratio == pytest.approx(1.0)
    reference = cycle._degassing_reference
    cycle._update_degassing({**events, "seafloor_spreading": 40}, 5.0)
    raw = (40 / 5.0) / cycle._degassing_reference
    assert cycle._degassing_reference > reference
    assert cycle._degassing_ratio == pytest.approx(raw ** DEGASSING_AMPLITUDE)
    assert 1.0 < cycle._degassing_ratio < raw


def test_a_long_quiet_stretch_rarely_reaches_the_clip():
    # Seed 101 degasses at a fifth of its mean for tens of millions of years;
    # its carbon factor sat on a bound in 35 of 84 steps before the amplitude
    # was calibrated.
    hits = []
    cycle = GeologicCycle(dataclasses.replace(CycleConfig(), seed=101))
    balance = cycle._carbon_balance

    def record(*args, **kwargs):
        factor = balance(*args, **kwargs)
        hits.append(factor in CARBON_FACTOR_RANGE)
        return factor

    cycle._carbon_balance = record
    cycle.run()
    assert len(hits) == 84
    assert sum(hits) <= 4
