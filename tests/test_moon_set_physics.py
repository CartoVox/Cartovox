"""Several moons, with physics: every moon's tide adds at the coast, the
strongest sets the rhythm, the moons steady the tilt together, and the Sky
setup says whether the set keeps its orbits (world/tides.py,
world/orbit.py ``moons_steady_tilt``, world/sky_observatory.py ``moon_set``)."""
import json
from dataclasses import replace

import numpy as np
import pytest

from world import sky_observatory
from world.config import CONFIG
from world.orbit import (STEADY_TILT_MOON_SHARE, moon_share_of_wobble, moons_steady_tilt,
                         physical_precession_period_years)
from world.sphere import Grid
from world.tides import (Tides, added_moon_month_local_days, moon_equilibrium_range_m,
                         planet_mass_earth, semidiurnal_period_hours)

MOON = {"name": "Second", "mass_lunar": 1.0, "distance_km": 384400.0, "inclination_deg": 5.1,
        "radius_km": 1737.0, "albedo": 0.12, "node_deg": 0.0, "phase_deg": 90.0}


def _tides(folder, moons, **settings):
    folder.mkdir(exist_ok=True)
    if moons is not None:
        setup = sky_observatory.clean({"moons": moons})
        (folder / sky_observatory.FILE).write_text(json.dumps(setup), encoding="utf-8")
    width, height = 96, 48
    cfg = replace(CONFIG, width=width, height=height, out_dir=str(folder), **settings)
    land = np.zeros((height, width), dtype=bool)
    land[10:38, 30:60] = True
    return Tides(Grid(width, height, cfg.radius_km), cfg, np.where(land, 50.0, -200.0), land).run()


def test_each_moon_s_tide_scales_as_mass_over_distance_cubed_and_they_add(tmp_path):
    heavy = dict(MOON, name="Heavy", mass_lunar=2.0, inclination_deg=0.0)
    far = dict(MOON, name="Far", distance_km=2 * 384400.0, inclination_deg=0.0)
    out = _tides(tmp_path / "sky", [heavy, far])
    extra = out.stats["extra_moon_equilibrium_range_m"]
    # Twice the mass, twice the tide; twice the distance, an eighth.
    assert extra["Heavy"] == pytest.approx(16.0 * extra["Far"], rel=1e-12)
    radius = float(CONFIG.radius_km)
    assert extra["Heavy"] == pytest.approx(
        moon_equilibrium_range_m(radius, planet_mass_earth(CONFIG), heavy), rel=1e-12)
    # The coast is forced by the sum of every tide, the dominant moon's too.
    total = (out.stats["lunar_equilibrium_range_m"] + out.stats["stellar_equilibrium_range_m"]
             + extra["Heavy"] + extra["Far"])
    assert out.stats["equilibrium_range_m"] == pytest.approx(total, rel=1e-12)
    alone = _tides(tmp_path / "none", None)
    ratio = out.stats["equilibrium_range_m"] / alone.stats["equilibrium_range_m"]
    # Coastal amplification multiplies the summed tide, so the open-ocean
    # coast's range grows by the same factor (where no cap bites).
    coast = alone.coastal_range_m > 0
    grown = out.coastal_range_m[coast] / alone.coastal_range_m[coast]
    assert np.allclose(grown[alone.coastal_range_m[coast] < 5.0], ratio, rtol=1e-5)


def test_a_world_without_added_moons_is_unchanged(tmp_path):
    before = _tides(tmp_path / "none", None)
    empty = _tides(tmp_path / "empty", [])
    for name in ("tidal_range_m", "coastal_range_m", "intertidal_fraction"):
        assert np.array_equal(getattr(before, name), getattr(empty, name))
    assert before.stats == empty.stats
    assert "semidiurnal_moon" not in before.stats
    assert "extra_moon_equilibrium_range_m" not in before.stats


def test_the_strongest_moon_sets_the_rhythm_of_the_tide(tmp_path):
    # A world whose dominant moon has no mass took its star's half-day rhythm
    # even under a heavy added moon.
    day = float(CONFIG.day_length_hours)
    moonless = _tides(tmp_path / "moonless", [], moon_mass_lunar=0.0)
    assert moonless.stats["semidiurnal_period_hours"] == pytest.approx(day / 2.0)
    lantern = dict(MOON, name="Lantern")
    lit = _tides(tmp_path / "lit", [lantern], moon_mass_lunar=0.0)
    assert lit.stats["semidiurnal_moon"] == "Lantern"
    month = added_moon_month_local_days(CONFIG, lantern)
    assert lit.stats["semidiurnal_period_hours"] == pytest.approx(
        semidiurnal_period_hours(day, month, 1.0, CONFIG))
    assert lit.stats["semidiurnal_period_hours"] > day / 2.0 + 0.3
    # A small added moon leaves the dominant moon's rhythm alone.
    small = _tides(tmp_path / "small", [dict(MOON, name="Pebble", mass_lunar=0.01)])
    assert "semidiurnal_moon" not in small.stats
    assert small.stats["semidiurnal_period_hours"] == pytest.approx(
        _tides(tmp_path / "plain", None).stats["semidiurnal_period_hours"])


def test_the_moons_steady_the_tilt_together():
    earth = moons_steady_tilt(CONFIG)
    assert earth["steadied"] and earth["moons_share"] == pytest.approx(0.685, abs=0.01)
    assert not moons_steady_tilt({"moon_mass_lunar": 0.0})["steadied"]
    # Two small moons, neither enough alone, steady it between them.
    pair = [{"mass_lunar": 0.15, "distance_km": 300000.0},
            {"mass_lunar": 0.15, "distance_km": 300000.0}]
    one = moons_steady_tilt({"moon_mass_lunar": 0.0}, pair[:1])
    both = moons_steady_tilt({"moon_mass_lunar": 0.0}, pair)
    assert one["moons_share"] < STEADY_TILT_MOON_SHARE <= both["moons_share"]
    assert not one["steadied"] and both["steadied"]
    # Added moons speed the wobble; none leaves the estimate as it was.
    assert physical_precession_period_years(CONFIG, ()) == physical_precession_period_years(CONFIG)
    assert physical_precession_period_years(CONFIG, pair) < physical_precession_period_years(CONFIG)
    assert moon_share_of_wobble(CONFIG, ()) == moon_share_of_wobble(CONFIG)


def test_the_sky_setup_says_whether_the_moons_keep_their_orbits():
    # A world whose only moon was added in the sky: it keeps its orbit,
    # raises the whole tide and steadies the tilt as Earth's Moon does.
    alone = replace(CONFIG, moon_mass_lunar=0.0)
    calm = sky_observatory.clean({"moons": [dict(MOON, name="Lantern")]})
    _sun, _dist, moons, planet, _lon, _tilt = sky_observatory.bodies(alone, calm, 0.0)
    assert [moon["name"] for moon in moons] == ["Lantern"]
    verdict = sky_observatory.screen(alone, moons, planet)
    assert verdict["n_body"]["stable"] and verdict["n_body"]["complete"]
    assert verdict["stability_verified"]
    reading = sky_observatory.moon_set(alone, calm)
    assert reading["added"] == 1 and reading["main_range_m"] == 0.0
    assert reading["total_range_m"] == reading["added_range_m"] > 0.0
    assert reading["tilt"]["steadied"]
    both = sky_observatory.moon_set(CONFIG, calm)
    assert both["total_range_m"] == pytest.approx(2 * both["main_range_m"], rel=1e-3)
    # A lunar-mass twin close beside the Moon throws one of them out.
    crowded = sky_observatory.clean({"moons": [dict(MOON, name="Twin", distance_km=300000.0)]})
    _sun, _dist, moons, planet, _lon, _tilt = sky_observatory.bodies(CONFIG, crowded, 0.0)
    verdict = sky_observatory.screen(CONFIG, moons, planet)
    assert not verdict["n_body"]["stable"] and verdict["n_body"]["findings"]
    assert not verdict["stability_verified"]
    assert planet == pytest.approx(planet_mass_earth(CONFIG))
