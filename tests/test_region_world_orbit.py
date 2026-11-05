"""Create › A region's Star and orbit (world/region_worlds.py clean_orbit):
the star and orbit the author sets reach the host planet's build as its
last overrides, are kept in the region world's record through the choice
of its region, and are said beside the region on its card and overview.
Nothing set leaves the host planet's request exactly as it was."""

from __future__ import annotations

import json
import os

import pytest

from world import region_worlds as rw

RID = "r0123456789"
DIM_ECCENTRIC = {"star_luminosity_solar": 0.3, "orbital_eccentricity": 0.3}


def test_the_orbit_is_read_as_its_settings_read_it():
    assert rw.clean_orbit(None) == {} and rw.clean_orbit({}) == {}
    cleaned = rw.clean_orbit({"star_luminosity_solar": "0.3", "orbital_eccentricity": 0.99,
                              "rotation_direction": "retrograde", "precession_period_years": 26000})
    # Held to each setting's range (world/config.py LIMITS), as the build would.
    assert cleaned == {"star_luminosity_solar": 0.3, "orbital_eccentricity": 0.92,
                       "rotation_direction": "retrograde", "precession_period_years": 26000.0}
    with pytest.raises(rw.RegionWorldError):
        rw.clean_orbit({"sea_level": 0.5})
    with pytest.raises(rw.RegionWorldError):
        rw.clean_orbit({"rotation_direction": "sideways"})
    with pytest.raises(rw.RegionWorldError):
        rw.clean_orbit({"orbital_eccentricity": "round"})
    with pytest.raises(rw.RegionWorldError):
        rw.clean_orbit(["star_luminosity_solar"])


def test_the_sheet_offers_create_s_own_star_and_orbit_group():
    """The settings the server takes are the panel's (celestial-settings.js
    GROUPS "star"), in its order."""
    import re
    from pathlib import Path
    script = (Path(__file__).resolve().parents[1] / "web" / "celestial-settings.js").read_text(
        encoding="utf-8")
    group = script.split("id: 'star'", 1)[1].split("id: 'host'", 1)[0]
    assert tuple(re.findall(r"name: '([a-z_]+)'", group)) == rw.ORBIT_SETTINGS


def _host_request(monkeypatch, body):
    """What the host planet route hands the build: the request and the
    manifest it starts with."""
    from studio_routes import jobs
    from studio_routes.parsers import JsonResponse
    seen = {}

    def generate(request, _context, manifest_extras=None):
        seen.update(request=request, manifest=manifest_extras)
        return JsonResponse({"world_id": "host"}, 200)

    monkeypatch.setattr(jobs, "post_generate", generate)
    monkeypatch.setattr(rw, "discard_hosts", lambda *_a, **_k: False)
    answer = jobs.post_region_world_host(
        {"size": "50mi", "level": "standard", "seed": 4242, **body},
        {"worlds_root": lambda: "/nonexistent"})
    return answer, seen


def test_the_orbit_reaches_the_host_planet_and_its_record(monkeypatch):
    from world.generation_inputs import compiled_overrides, structural_inputs
    answer, seen = _host_request(monkeypatch, {"choices": {"planet": "glaciated"},
                                               "orbit": dict(DIM_ECCENTRIC)})
    assert answer.status == 200, answer.body
    assert seen["request"]["overrides"] == DIM_ECCENTRIC
    assert seen["request"]["planet_profile"] == "glaciated"
    # The build composes them last, over the planet (world/composition.py).
    _archetype, overrides = compiled_overrides(structural_inputs(seen["request"]),
                                               preset="balanced")
    assert overrides["star_luminosity_solar"] == 0.3
    assert overrides["orbital_eccentricity"] == 0.3
    assert seen["manifest"][rw.MANIFEST_KEY]["orbit"] == DIM_ECCENTRIC

    refused, _seen = _host_request(monkeypatch, {"orbit": {"albedo": 0.9}})
    assert refused.status == 400 and "Not a star or orbit setting" in refused.body["error"]


def test_no_orbit_leaves_the_host_request_as_it_was(monkeypatch):
    """No orbit, or an empty one, is the request the route always made."""
    _answer, plain = _host_request(monkeypatch, {"choices": {"climate": "cold"}})
    _answer, empty = _host_request(monkeypatch, {"choices": {"climate": "cold"}, "orbit": {}})
    for seen in (plain, empty):
        assert "overrides" not in seen["request"]
        assert "orbit" not in seen["manifest"][rw.MANIFEST_KEY]
    assert plain["request"] == empty["request"] and plain["manifest"] == empty["manifest"]
    assert set(plain["request"]) == {"seed", "preset", "atlas", "tier", "brief",
                                     "planet_profile"}


def test_the_orbit_is_kept_with_the_region_world_and_said_beside_it(tmp_path, monkeypatch):
    from world.manifest import load_manifest, update_manifest
    world = tmp_path / "w"
    world.mkdir()
    size = rw.clean_size({"size": "50mi"})
    update_manifest(str(world), {rw.MANIFEST_KEY: rw.host_record(
        size, "standard", "", "auto", {"climate": "cold"}, dict(DIM_ECCENTRIC))})
    # Choosing its region keeps the planet's star and orbit.
    rw.record_choice(str(world), RID, 60.0, 10.0, size, "standard", choices={"climate": "cold"})
    record = load_manifest(str(world))[rw.MANIFEST_KEY]
    assert record["stage"] == "region" and record["orbit"] == DIM_ECCENTRIC
    # The card and the overview say it beside the region's own facts.
    _picture, facts_path = rw.card_paths(str(world), RID)
    os.makedirs(os.path.dirname(facts_path))
    with open(facts_path, "w", encoding="utf-8") as handle:
        json.dump({"schema_version": rw.CARD_SCHEMA, "region": RID, "level": "standard",
                   "area_km2": 6475.0}, handle)
    monkeypatch.setattr(rw, "home_state", lambda *_a: "rebuild_needed")
    summary = rw.library_summary("w", str(world), load_manifest(str(world)))
    assert summary["facts"]["orbit"] == DIM_ECCENTRIC
    # The card on disk is the region's alone.
    with open(facts_path, encoding="utf-8") as handle:
        assert "orbit" not in json.load(handle)
    # A region world built without one says nothing of it.
    update_manifest(str(world), {rw.MANIFEST_KEY: {**record, "orbit": {}}})
    plain = rw.library_summary("w", str(world), load_manifest(str(world)))
    assert "orbit" not in plain["facts"]
