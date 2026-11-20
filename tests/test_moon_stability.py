"""Extra moons: their tides reach the coast, and an N-body run says when a set of
moons comes apart (world/moon_stability.py, world/tides.py; packet
docs/scientific-evidence/extra-moons-2026-11-10)."""
import json
from dataclasses import replace

import numpy as np

from world import sky_observatory
from world.config import CONFIG
from world.moon_stability import run
from world.sphere import Grid
from world.tides import Tides

EARTH = dict(planet_mass_earth=1.0, planet_radius_km=6371.0, star_mass_solar=1.0, orbit_au=1.0,
             year_days=365.25, tilt_deg=23.4, hill_km=1.5e6)
MOON = dict(name="Moon", mass_lunar=1.0, distance_km=384400.0, radius_km=1737.0)


def test_the_earth_and_its_moon_keep_their_orbit():
    out = run([MOON], **EARTH)
    assert out["stable"] and out["complete"] and out["outer_orbits"] == 100.0
    assert run([], **EARTH)["stable"]


def test_moons_that_fall_together_or_stray_to_the_star_are_unstable():
    twin = dict(MOON, name="Twin", distance_km=420000.0)
    out = run([MOON, twin], **EARTH)
    assert not out["stable"] and out["events"]
    edge = dict(name="Edge", mass_lunar=0.1, distance_km=800000.0, radius_km=800.0)
    assert "Edge is pulled away by the star" in run([edge], **EARTH)["events"]
    low = dict(name="Low", mass_lunar=0.1, distance_km=9000.0, radius_km=800.0)
    assert "Low falls inside the planet's Roche limit" in run([low], **EARTH)["events"]


def _tides(tmp_path, moons):
    tmp_path.mkdir(exist_ok=True)
    if moons is not None:
        setup = sky_observatory.clean({"moons": moons})
        (tmp_path / sky_observatory.FILE).write_text(json.dumps(setup), encoding="utf-8")
    width, height = 96, 48
    cfg = replace(CONFIG, width=width, height=height, out_dir=str(tmp_path))
    land = np.zeros((height, width), dtype=bool)
    land[10:38, 30:60] = True
    return Tides(Grid(width, height, cfg.radius_km), cfg, np.where(land, 50.0, -200.0), land).run()


def test_an_extra_moon_raises_the_coast_s_tide(tmp_path):
    before = _tides(tmp_path / "none", None)
    moon ={"name": "Second", "mass_lunar": 1.0, "distance_km": 384400.0, "inclination_deg": 5.1,
            "radius_km": 1737.0, "albedo": 0.12, "node_deg": 0.0, "phase_deg": 90.0}
    after = _tides(tmp_path / "sky", [moon])
    extra = after.stats["extra_moon_equilibrium_range_m"]["Second"]
    # A second moon like the first raises the same equilibrium tide.
    assert abs(extra - before.stats["lunar_equilibrium_range_m"]) < 1e-9
    assert after.stats["equilibrium_range_m"] > before.stats["equilibrium_range_m"]
    assert float(after.tidal_range_m.max()) > float(before.tidal_range_m.max())
    assert "extra_moon_equilibrium_range_m" not in before.stats


def test_the_extended_run_reports_actual_horizon_and_collision_at_start():
    import pytest

    # A small companion on the same orbit must fail before evaluating a singular force.
    twin = dict(MOON, name="Twin")
    out = run([MOON, twin], extended=True, **EARTH)
    assert out["steps"] == 0 and not out["stable"]
    assert out["findings"] == [{"kind": "collision", "names": ["Moon", "Twin"]}]
    # Limit the regression run while retaining the production target.
    from world import moon_stability
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(moon_stability, "STUDY_STEPS", 120)
        moon_stability._run.cache_clear()
        out = run([dict(MOON, eccentricity=.1)], extended=True, **EARTH)
        assert out["target_outer_orbits"] == 1000 and out["steps"] == 120
        assert out["stable"] and not out["complete"]
        assert 0 < out["outer_orbits"] < 1
        moon_stability._run.cache_clear()


def test_the_saved_exomoon_study_separates_siblings_and_preserves_climate(tmp_path, monkeypatch):
    from world import moon_stability, moon_study

    config = {"exomoon_enabled": True, "host_mass_jupiter": 1.0, "radius_km": 6300.,
              "exomoon_distance_km": 900_000., "exomoon_eccentricity": .02,
              "exomoon_inclination_deg": 8., "exomoon_sub_host_lon_deg": 63.0}
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    np.savez(tmp_path / "world_data.npz", elevation=np.zeros((2, 4)))
    sibling = dict(MOON, name="Ash", distance_km=1_400_000.)
    scenario = sky_observatory.clean({"host_moons": [sibling]})
    (tmp_path / sky_observatory.FILE).write_text(json.dumps(scenario))
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    calls = []
    def fake_study(moons, **kwargs):
        calls.append((moons, kwargs))
        return dict(events=[], findings=[], stable=True, complete=False,
                    outer_orbits=120., simulated_days=790., target_outer_orbits=1000)
    monkeypatch.setattr(moon_stability, "run", fake_study)
    result = moon_study.read(tmp_path)
    host_orbits, inputs = calls[-1]
    assert inputs["extended"] and inputs["planet_mass_earth"] > 300
    assert [moon["name"] for moon in host_orbits] == ["This world", "Ash"]
    assert host_orbits[0]["eccentricity"] == .02
    assert result["host"]["forcing"][0]["reflected_wm2"] > 0
    assert result["host"]["saved_climate"]["near_side_equator_wm2"] > 0
    assert result["host"]["saved_climate"]["tidal_heating_wm2"] > 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
