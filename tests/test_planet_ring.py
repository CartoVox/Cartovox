"""A globe and habitat share the existing system identity and sheet resolver."""
import math

import pytest

from world import ring_system


def request(mode="inside", radius=10000, **extra):
    return dict(kind="ring_system", system_mode="planet_ring", habitat_mode=mode,
                name="Haven", seed=72, planet={"name": "Home", "brief": {},
                                               "radius_km": 6371, "gravity": 9.80665},
                rings=[{"id": "halo", "name": "Halo", "radius_km": radius,
                        "width_km": 800, "tilt_deg": 22}], **extra)


@pytest.mark.parametrize("radius", [6671, 10000, 18000])
def test_inside_uses_ring_spin_and_resolves_both_bodies(tmp_path, radius):
    system = ring_system.validate_system(request(radius=radius))
    ring, = system["rings"]
    assert ring["spin"]["hours"] == pytest.approx(math.tau * math.sqrt(radius * 1000 / 9.80665) / 3600)
    assert ring["spin"]["spin_gravity_ms2"] == pytest.approx(9.80665)
    ring_system.save_system(str(tmp_path), system)
    for member in (ring, system["planet"]):
        folder = tmp_path / "rings" / member["id"]
        folder.mkdir(parents=True)
        assert ring_system.ring_dir(str(tmp_path), member["id"]) == str(folder)
        assert ring_system.system_for_ring_dir(str(folder))[2]["name"] == member["name"]
    assert len(list(ring_system.cross_ring_records(str(tmp_path)))) == 2
    record = ring_system.set_active_ring(str(tmp_path), "planet")
    assert record["active_ring_id"] == "planet"
    assert record["planet"]["radius_km"] == 6371
    assert record["system_mode"] == "planet_ring" and record["ring_count"] == 1


def test_supported_highway_follows_planet():
    system = ring_system.validate_system(request("outside", 6671))
    ring, = system["rings"]
    assert ring["spin"]["gravity_ms2"] == pytest.approx(9.80665 * (6371 / 6671) ** 2)
    assert ring["spin"]["hours"] == pytest.approx(system["planet"]["day_length_hours"])
    assert ring["spin"]["spin_gravity_ms2"] < 0.1


@pytest.mark.parametrize("mode,radius", [("unknown", 10000), ("inside", 6000)])
def test_invalid_geometry_refused(mode, radius):
    with pytest.raises(ValueError):
        ring_system.validate_system(request(mode, radius))


def test_cylindrical_belt_shades_daylight_and_eclipse_geometry():
    import numpy as np
    from world.planet_ring import Light
    raw = request()
    raw["rings"][0]["tilt_deg"] = 0
    light = Light(ring_system.validate_system(raw))
    # Equinox at a coplanar equator: the cylinder intercepts every daytime ray.
    assert light.planet_day(0, .25)[0] < .1
    assert light.planet_day(math.radians(60), .25)[0] == pytest.approx(1)
    assert light.planet_day(math.radians(20), 0)[0] < light.planet_day(math.radians(20), .5)[0]
    angle = light.eclipse_half_angle(.25, 0)
    assert angle == pytest.approx(math.asin(6371/10000))
    assert np.all(np.isfinite(light.eclipse_half_angle(0, np.arange(-400, 401))))
