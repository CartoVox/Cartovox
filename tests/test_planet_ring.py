"""Comprehensive tests for K12a + K12b + K12c planet + ring worlds."""
from __future__ import annotations

import dataclasses
import math
import os

import numpy as np
import pytest

from world import (
    flat_almanac,
    flat_climate,
    flat_sun,
    flat_tectonics,
    flat_world,
    gazetteer,
    home_fate,
    omni_search,
    place_almanac,
    planet_ring,
    ring_system,
    ring_system_sheet,
    ring_system_story,
    world_ids,
)
from world.planet_ring import Light, physics_summary, place_elevators, tether_specs


def test_sheet_names_compound_bodies_in_the_diagram_and_legend(tmp_path):
    from xml.etree import ElementTree

    planet = "AbenddämmerungslandschaftenderWintersonnenwende"
    ring = "MorgenrötenbeobachtungsstationenamHimmelsäquator"
    system = ring_system.validate_system(request(
        planet_extra={"name": planet}, ring_extra={"name": ring}))
    ring_system.save_system(str(tmp_path), system)
    root = ElementTree.fromstring(ring_system_sheet.draw(str(tmp_path), fmt="svg", language="de"))
    labels = [node.text or "" for node in root.findall(".//{*}text")]
    assert sum(label.startswith("Abenddämmerung") for label in labels) == 2
    assert any(label.startswith("Morgenrötenbeobachtung") for label in labels)
    assert "…" not in labels


def request(mode="inside", radius=10000, **extra):
    ring_extra = extra.pop("ring_extra", {})
    planet_extra = extra.pop("planet_extra", {})
    return {
        "kind": "ring_system",
        "system_mode": "planet_ring",
        "habitat_mode": mode,
        "name": "Haven",
        "seed": 72,
        "detail": "sketch",
        "planet": {
            "name": "Meridian",
            "brief": {},
            "radius_km": 6371,
            "gravity": 9.80665,
            "day_length_hours": 24,
            **planet_extra,
        },
        "rings": [{
            "id": "halo",
            "name": "Halo",
            "radius_km": radius,
            "width_km": 1000,
            "tilt_deg": 12,
            **ring_extra,
        }],
        **extra,
    }


# ---------------------------------------------------------------------------
# K12a — Three modes, physics, validation, store resolution, tethers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("radius", [6671, 10000, 18000])
def test_inside_uses_ring_spin_and_resolves_both_bodies(tmp_path, radius):
    system = ring_system.validate_system(request("inside", radius=radius))
    ring, = system["rings"]
    expected_hours = math.tau * math.sqrt(radius * 1000.0 / 9.80665) / 3600.0
    expected_speed = math.sqrt(9.80665 * radius * 1000.0) / 1000.0
    assert ring["spin"]["hours"] == pytest.approx(expected_hours, rel=1e-4)
    assert ring["spin"]["speed_kms"] == pytest.approx(expected_speed, rel=1e-4)
    assert ring["spin"]["spin_gravity_ms2"] == pytest.approx(9.80665, rel=1e-4)
    # Shared star defaults to Earth's 1,361 W/m² on both planet and ring.
    assert system["star"]["stellar_irradiance_wm2"] == pytest.approx(1361.0)
    assert system["planet"]["stellar_irradiance_wm2"] == pytest.approx(1361.0)
    assert ring["settings"]["stellar_irradiance_wm2"] == pytest.approx(1361.0)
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
    assert record["physics"]["habitat_mode"] == "inside"
    if radius == 10000:
        # Owner's benchmark: R = 10,000 km -> ~1 h 46 min (1.766 h), ~9.90 km/s.
        assert 1.75 <= ring["spin"]["hours"] <= 1.78
        assert 9.85 <= ring["spin"]["speed_kms"] <= 9.95


@pytest.mark.parametrize("radius", [10000, 18000, 42164])
def test_orbit_mode_uses_keplerian_orbital_period_and_engineered_gravity(radius):
    system = ring_system.validate_system(request("orbit", radius=radius))
    ring, = system["rings"]
    local_g = 9.80665 * (6371.0 / radius) ** 2
    expected_orb_h = math.tau * math.sqrt(radius * 1000.0 / local_g) / 3600.0
    assert ring["spin"]["hours"] == pytest.approx(expected_orb_h, rel=1e-4)
    assert ring["spin"]["gravity_ms2"] == pytest.approx(9.80665, rel=1e-4)
    phys = physics_summary(system)
    assert phys["orbital_period_hours"] == pytest.approx(expected_orb_h, rel=1e-3)
    assert phys["transport_mode"] == "shuttle"
    assert phys["tether_count"] == 0
    if radius == 42164:
        # Geostationary orbit: ~23.95 h orbital period, equinox eclipse > 0, solstice eclipse = 0.
        assert 23.8 <= phys["orbital_period_hours"] <= 24.1
        assert phys["eclipse_equinox_hours"] > 0.8
        assert phys["eclipse_solstice_hours"] == 0.0


def test_supported_highway_follows_planet_and_places_tethers(tmp_path):
    # Tilted orbital ring -> 2 nodal tether anchors.
    tilted = ring_system.validate_system(request("outside", 6671, ring_extra={"tilt_deg": 10}))
    ring, = tilted["rings"]
    assert ring["spin"]["gravity_ms2"] == pytest.approx(9.80665 * (6371 / 6671) ** 2, rel=1e-4)
    assert ring["spin"]["hours"] == pytest.approx(24.0)
    assert ring["spin"]["spin_gravity_ms2"] < 0.1
    assert len(tilted["tethers"]) == 2
    assert tilted["tethers"][0]["altitude_km"] == pytest.approx(300.0)

    # Equatorial orbital ring -> 4 evenly spaced tether anchors.
    equatorial = ring_system.validate_system(request("outside", 6671, ring_extra={"tilt_deg": 0}))
    assert len(equatorial["tethers"]) == 4
    assert [t["lon"] for t in equatorial["tethers"]] == [0.0, 90.0, -180.0, -90.0]

    # Placing elevators on both bodies is idempotent and cross-platform safe.
    p_dir = tmp_path / "rings" / "planet"
    r_dir = tmp_path / "rings" / "halo"
    p_dir.mkdir(parents=True)
    r_dir.mkdir(parents=True)
    placed_p = place_elevators(str(p_dir), equatorial)
    placed_r = place_elevators(str(r_dir), equatorial)
    assert len(placed_p) == 4 and len(placed_r) == 4
    assert place_elevators(str(p_dir), equatorial) == []
    from world.override import get_world_overrides
    p_pins = get_world_overrides(str(p_dir))["custom_pois"]
    r_pins = get_world_overrides(str(r_dir))["custom_pois"]
    assert len(p_pins) == 4 and len(r_pins) == 4
    assert "Halo" in p_pins[0]["description"] and "300" in p_pins[0]["description"]
    assert "Meridian" in r_pins[0]["description"] and "300" in r_pins[0]["description"]


@pytest.mark.parametrize("mode,radius", [
    ("unknown", 10000),
    ("inside", 6000),
    ("outside", 6371),
    ("outside", 50000),  # planet gravity < 0.5 m/s²
])
def test_invalid_geometry_refused(mode, radius):
    with pytest.raises(ValueError):
        ring_system.validate_system(request(mode, radius))


def test_ring_config_preserves_common_planet_year(tmp_path):
    system = ring_system.validate_system(request("inside", 10000))
    ring_system.save_system(str(tmp_path), system)
    r_dir = tmp_path / "rings" / "halo"
    r_dir.mkdir(parents=True)
    cfg_r, _ = ring_system.build_ring_config(system["rings"][0], str(r_dir))
    planet_year_s = system["planet"]["year_length_days"] * system["planet"]["day_length_hours"] * 3600.0
    assert flat_climate.year_seconds(cfg_r) == pytest.approx(planet_year_s, rel=1e-3)


# ---------------------------------------------------------------------------
# K12b — Coupled light, shadow band, latitude-gated ringshine, eclipses,
#        planetshine (visible + thermal IR), overlays & almanacs
# ---------------------------------------------------------------------------

def test_cylindrical_belt_shades_daylight_seasons_and_gates_ringshine_by_horizon():
    raw = request("inside", 10000, ring_extra={"tilt_deg": 0})
    light = Light(ring_system.validate_system(raw))
    # Equinox at a coplanar equator: the cylinder intercepts every daytime ray.
    assert light.planet_day(0.0, 0.25)[0] < 0.1
    assert light.planet_day(math.radians(60.0), 0.25)[0] == pytest.approx(1.0)
    # Winter shadows the northern hemisphere; summer shadows the southern.
    assert light.planet_day(math.radians(20.0), 0.0)[0] < light.planet_day(math.radians(20.0), 0.5)[0]
    assert light.planet_day(math.radians(-20.0), 0.5)[0] < light.planet_day(math.radians(-20.0), 0.0)[0]
    # Exact local solar time shadow spans exist at equinox equator, none at poles.
    eq_spans = light.planet_shadow_spans(0.0, 0.25, 24.0)
    assert eq_spans["spans_hours"] and eq_spans["shadow_hours"] > 8.0
    pole_spans = light.planet_shadow_spans(math.radians(80.0), 0.25, 24.0)
    assert pole_spans["spans_hours"] == [] and pole_spans["shadow_hours"] == 0.0
    # Ringshine peaks at equator and vanishes beyond the ring's horizon near the poles.
    assert float(light.ringshine_at(0.0)) > 0.002
    assert float(light.ringshine_at(math.radians(85.0))) == 0.0
    # Eclipse half-angle matches arcsin(R_p / R) at equinox midline.
    angle = light.eclipse_half_angle(0.25, 0.0)
    assert angle == pytest.approx(math.asin(6371.0 / 10000.0))
    assert np.all(np.isfinite(light.eclipse_half_angle(0.0, np.arange(-500, 501))))


def test_ring_sunlight_keeps_inward_modes_temperate_and_outside_free_of_planetshine():
    from world.flat_climate import ALBEDO, FREEZE_RAMP_C, OLR_A, OLR_B
    snowball_wm2 = (OLR_A + OLR_B * FREEZE_RAMP_C[0]) / (1.0 - ALBEDO)

    class _Grid:
        h, w = 20, 40
        y2d_km = np.linspace(-500.0, 500.0, 20)[:, None] * np.ones((1, 40))

    class _Cfg:
        stellar_irradiance_wm2 = 1361.0

    for mode, rad in (("inside", 10000), ("orbit", 18000)):
        sys = ring_system.validate_system(request(mode, rad))
        light = Light(sys)
        sun = light.ring_sunlight(_Grid(), _Cfg())
        mean_flux = float(sun.monthly.mean())
        assert mean_flux > snowball_wm2 + 20.0, f"{mode} R={rad} fell near snowball: {mean_flux}"
        assert mean_flux < 420.0
        assert float(sun.daylight.mean()) < 0.5  # noon eclipse shortens daylight
        assert light.planetshine > 0.0 and light.planet_ir_eq > 0.0

    out_sys = ring_system.validate_system(request("outside", 6671))
    out_light = Light(out_sys)
    out_sun = out_light.ring_sunlight(_Grid(), _Cfg())
    assert out_light.planetshine == 0.0 and out_light.planet_ir_eq == 0.0
    assert float(out_sun.daylight.mean()) == pytest.approx(0.5)
    assert 380.0 < float(out_sun.monthly.mean()) < 440.0


def test_ring_night_brightness_shows_noon_eclipse_and_midnight_planetshine():
    sys_in = ring_system.validate_system(request("inside", 10000, ring_extra={"tilt_deg": 0}))
    light_in = Light(sys_in)
    lit = np.array([[1.0, 1.0, 0.0]])
    # At local noon (phase + hour = 0.5), midline is eclipsed; at 0.35 sunlit; at 0.0 midnight full planetshine.
    bright = light_in.ring_night_brightness(lit, 0.0, np.array([[0.5, 0.35, 0.0]]), 2, np.zeros((1, 3)))
    assert bright[0, 0] < 0.15  # noon eclipse umbra
    assert bright[0, 1] == pytest.approx(1.0)  # unobstructed daylight
    assert 0.15 < bright[0, 2] < 0.6  # full planetshine at midnight

    sys_out = ring_system.validate_system(request("outside", 6671, ring_extra={"tilt_deg": 0}))
    light_out = Light(sys_out)
    bright_out = light_out.ring_night_brightness(lit, 0.0, np.array([[0.5, 0.35, 0.0]]), 2, np.zeros((1, 3)))
    assert bright_out[0, 0] == pytest.approx(1.0)
    assert bright_out[0, 2] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# K12b + K12c End-to-End Build — Both almanacs, Shared story, Gazetteer,
#             Search, Exports, System Sheet, Library Summary & K12d+e Home Fate
# ---------------------------------------------------------------------------

def test_full_planet_ring_build_almanacs_story_search_exports_and_home_fate(tmp_path):
    """Build an outside planet+ring world with shared story and recovering home,
    and verify every K12a/K12b/K12c surface end to end."""
    raw = request(
        "outside", 6671,
        name="Aurelia System",
        shared_story=True,
        ring_extra={"id": "ring-1", "name": "Skyway", "tilt_deg": 0, "width_km": 800},
        planet_extra={"name": "Aurelia", "home_fate": "recovering"},
    )
    validated = ring_system.validate_system(raw)
    world_dir = tmp_path / "aurelia"
    world_dir.mkdir()
    ring_system.build_system(validated, str(world_dir))

    p_dir = world_dir / "rings" / "planet"
    r_dir = world_dir / "rings" / "ring-1"
    assert (p_dir / "world_data.npz").is_file()
    assert (r_dir / "world_data.npz").is_file()
    assert (world_dir / "ring_system_story.json").is_file()

    # 1. Both almanacs + SVG chart rendering
    p_book = place_almanac.almanac(str(p_dir), 0.0, 0.0)
    assert p_book["planet_ring"]["body"] == "planet"
    assert p_book["planet_ring"]["peak_shadow_hours"] > 0.5
    assert any("ring_shadow" in row for row in p_book["rows"])
    p_svg = place_almanac.draw(p_book, fmt="svg")
    assert b"<svg" in p_svg

    r_book = flat_almanac.almanac(str(r_dir), 0.0, 0.0)
    assert r_book["planet_ring"]["body"] == "ring"
    assert r_book["planet_ring"]["habitat_mode"] == "outside"
    # Outside highway has unobstructed daytime sun (no fake daytime shadow_hours).
    assert all("shadow_hours" not in row for row in r_book["rows"])
    assert "Aurelia" in r_book["note"]
    r_svg = place_almanac.draw(r_book, fmt="svg")
    assert b"<svg" in r_svg

    # 2. Shared story: tether routes + 4 eras + clean unweave/reweave
    story = ring_system_story.load_shared_story(str(world_dir))
    assert story is not None
    assert len(story["spanning_peoples"]) >= 1
    assert story["inter_ring_routes"][0]["mode"] == "tether"
    assert "Elevator 1" in story["inter_ring_routes"][0]["description"]
    assert len(story["timeline"]) == 4

    # 3. Cross-body gazetteer, omni-search & world dossier
    idx = gazetteer.build_gazetteer_index(str(world_dir))
    ring_ids_seen = {row.get("ring_id") for row in idx["entries"] if row.get("ring_id")}
    assert {"planet", "ring-1"} <= ring_ids_seen
    assert any("Elevator 1" in str(row.get("name") or "") for row in idx["entries"])

    hits = omni_search.search(str(world_dir), "Elevator 1")
    assert hits["results"]
    sys_hits = omni_search.search(str(world_dir), "Aurelia System")
    assert any(h.get("kind_label") == "Planet + ring" for h in sys_hits["results"])

    dossier = gazetteer.build_gazetteer_entry(str(world_dir), "world:world")
    sec_ids = [s["id"] for s in dossier["sections"]]
    assert "ring_system" in sec_ids and "shared_story" in sec_ids
    md = ring_system.system_dossier_markdown(str(world_dir))
    assert "Aurelia" in md and "Skyway" in md and "Orbital tethers" in md

    # 4. Per-body export stems + system sheet (English & German)
    assert world_ids.export_stem(str(p_dir)) != world_ids.export_stem(str(r_dir))
    assert "aurelia" in world_ids.export_stem(str(p_dir))
    assert "skyway" in world_ids.export_stem(str(r_dir))
    sheet_svg = ring_system_sheet.draw(str(world_dir), fmt="svg", language="en")
    sheet_de = ring_system_sheet.draw(str(world_dir), fmt="svg", language="de")
    sheet_png = ring_system_sheet.draw(str(world_dir), fmt="png", language="en")
    assert b"<svg" in sheet_svg and b"<svg" in sheet_de
    assert sheet_png[:8] == b"\x89PNG\r\n\x1a\n"

    # 4b. K10b 3D orbital still draws the central textured planet (not a glowing star)
    from world import ring_system_still
    still = ring_system_still.render_system_still(str(world_dir), 320, 200)
    assert still.size == (320, 200)
    center_rgb = still.getpixel((still.width // 2, still.height // 2))
    assert max(center_rgb) < 235, f"Center pixel looks like a star instead of a planet: {center_rgb}"

    # 5. Library summary preserves K10b seam (rings = physical ring only, planet separate)
    lib = ring_system.library_summary(str(world_dir))
    assert lib["system_mode"] == "planet_ring"
    assert len(lib["rings"]) == 1 and lib["rings"][0]["id"] == "ring-1"
    assert lib["planet"]["id"] == "planet" and lib["planet"]["built"] is True
    assert lib["totals"] is not None and lib["totals"]["land_area_km2"] > lib["planet"]["land_area_km2"]
    assert len(lib["tethers"]) == 4

    # 6. K12d+e integration: ring observes recovering planet home & advances epoch
    obs = home_fate.observed_home("aurelia", str(r_dir))
    assert obs["home_fate"]["present"] is True
    assert obs["home_fate"]["kind"] == "recovering"
    assert obs["home_fate"]["ring"] == "planet"
    moved = home_fate.set_epoch(str(p_dir), "grass")
    assert moved["epoch"] == "grass"
    assert home_fate.observed_home("aurelia", str(r_dir))["home_fate"]["epoch"] == "grass"

    # 7. Unweave shared story cleans both bodies
    ring_system_story.unweave_shared_story(str(world_dir), validated)
    assert ring_system_story.load_shared_story(str(world_dir)) is None


def test_inside_mode_ring_almanac_shows_noon_eclipse_and_shuttle_story(tmp_path):
    """Build an inside spin-gravity planet+ring world and check noon eclipse & shuttle route."""
    raw = request(
        "inside", 10000,
        name="Caelum Pair",
        shared_story=True,
        ring_extra={"id": "ring-1", "name": "Caelum Ring", "tilt_deg": 0, "width_km": 1000},
        planet_extra={"name": "Caelum"},
    )
    validated = ring_system.validate_system(raw)
    world_dir = tmp_path / "caelum"
    world_dir.mkdir()
    ring_system.build_system(validated, str(world_dir))

    r_dir = world_dir / "rings" / "ring-1"
    r_book = flat_almanac.almanac(str(r_dir), 0.0, 0.0)
    assert r_book["planet_ring"]["habitat_mode"] == "inside"
    assert r_book["planet_ring"]["eclipse_equinox_hours"] > 0.3
    assert any("ring_shadow" in row for row in r_book["rows"])
    assert any((row.get("shadow_hours") or 0) > 0.3 for row in r_book["rows"])
    assert b"<svg" in place_almanac.draw(r_book, fmt="svg")

    story = ring_system_story.load_shared_story(str(world_dir))
    assert story is not None
    assert story["inter_ring_routes"][0]["mode"] == "shuttle"
    assert b"<svg" in ring_system_sheet.draw(str(world_dir), fmt="svg", language="en")


def test_k10b_ring_system_math_prepares_and_picks_central_planet():
    """CartoVoxRingSystemMath carries central planet geometry and picks it cleanly."""
    import json
    import subprocess
    from pathlib import Path

    script = r"""
const M = require('./web/ring-system-math.js');
const prep = M.prepareSystem({
  name: 'Solara + Halo',
  system_mode: 'planet_ring',
  habitat_mode: 'outside',
  planet: { id: 'planet', name: 'Solara', radius_km: 6371, gravity: 9.81, day_length_hours: 24, axial_tilt_deg: 23.4 },
  rings: [{ id: 'ring-1', name: 'Halo', radius_km: 8000, width_km: 500, plane: { tilt_deg: 0, node_deg: 0 }, spin: { hours: 24 } }],
});
const hit = M.pickPlanet([0, 0, 3.5], [0, 0, -1], prep.planet.unitRadius);
const miss = M.pickPlanet([2.0, 0, 3.5], [0, 0, -1], prep.planet.unitRadius);
console.log(JSON.stringify({
  light: prep.star.light_source,
  planet: prep.planet,
  hit: Boolean(hit && hit.isPlanet && hit.id === 'planet'),
  miss: miss === null,
}));
"""
    root = Path(__file__).resolve().parents[1]
    out = subprocess.check_output(["node", "-e", script], cwd=root, text=True)
    res = json.loads(out)
    assert res["light"] == "orbital"
    assert res["planet"]["id"] == "planet"
    assert 0.7 < res["planet"]["unitRadius"] < 0.85
    assert res["hit"] is True and res["miss"] is True


def test_gazetteer_dossiers_identify_the_body_that_contains_the_place(tmp_path):
    from shutil import copytree
    from test_gazetteer import build_world

    source = build_world(tmp_path)
    root = tmp_path / "system"
    root.mkdir()
    system = ring_system.validate_system(request())
    ring_system.save_system(str(root), system)
    for body in ring_system.system_members(system):
        copytree(source, ring_system.ring_dir(str(root), body["id"]))
        for local_id in ("world:world", "realms:C1"):
            entry = gazetteer.build_gazetteer_entry(str(root), f"ring:{body['id']}:{local_id}")
            identity = entry["sections"][0]["facts"][0]
            assert identity["label"] == ("Planet" if body["id"] == "planet" else "Ring")
            assert body["name"] in identity["value"]
