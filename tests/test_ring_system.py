"""Unit tests for K11 Phase 1 ring systems: model, validation, costed jobs, layout and routing."""

from __future__ import annotations

import dataclasses
import json
import os
from unittest.mock import patch

import numpy as np
import pytest

from studio_routes.flat_worlds import post_flat_world_build
from studio_routes.registry import (
    dispatch_library_route,
    dispatch_world_mutation_route,
    dispatch_world_read_route,
)
from world import card_picture, flat_library, ring_system, title_picture
from world.job_costs import MIB, ring_system_cost
from world.manifest import ensure_manifest, record_revision, update_manifest


_REAL_BUILD_RING_CONFIG = ring_system.build_ring_config


def _small_ring_cfg(ring, ring_out_dir, *, memory_profile="standard"):
    """Fast small-grid config (width <= 120) so unit builds run in seconds."""
    cfg, adj = _REAL_BUILD_RING_CONFIG(ring, ring_out_dir, memory_profile=memory_profile)
    # Keep per-ring tier distinction while keeping test grid compact (<= 120).
    width = 96 if ring.get("detail") == "quick" else 64
    height = max(12, round(width * cfg.flat_height_km / cfg.flat_width_km))
    return dataclasses.replace(cfg, width=width, height=height), adj


# ---------------------------------------------------------------------------
# Model, presets and validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("preset", ring_system.PRESETS)
def test_presets_validate_and_cover_counts_two_to_five(preset):
    base = ring_system.preset_spec(preset)
    validated = ring_system.validate_system({**base, "name": f"Test {preset}", "seed": 42})
    assert ring_system.MIN_RINGS <= len(validated["rings"]) <= ring_system.MAX_RINGS
    assert validated["preset"] == preset
    assert validated["name"] == f"Test {preset}"
    assert validated["shared_story"] is False
    assert validated["primary_ring_id"] in {r["id"] for r in validated["rings"]}
    assert validated["active_ring_id"] == validated["primary_ring_id"]
    for count in (2, 3, 4, 5):
        sized = ring_system.validate_system({**ring_system.preset_spec(preset, count=count), "seed": 42})
        assert len(sized["rings"]) == count
        assert any(r["role"] == "primary" for r in sized["rings"])


def test_presets_carry_expected_k7_roles_and_crossed_gimbal():
    roles = ring_system.validate_system(ring_system.preset_spec("roles"))
    assert {r["role"] for r in roles["rings"]} == set(ring_system.ROLES)

    crossed = ring_system.validate_system(ring_system.preset_spec("crossed"))
    assert len(crossed["rings"]) == 5
    assert [r["plane"]["precession_k"] for r in crossed["rings"]] == [31, 23, 17, 11, 0]
    assert crossed["clock"]["syzygy_days"] == 360
    assert any(r["plane"]["tilt_deg"] > 0 for r in crossed["rings"])

    coplanar = ring_system.validate_system(ring_system.preset_spec("coplanar"))
    assert all(r["plane"]["tilt_deg"] == 0.0 for r in coplanar["rings"])
    radii = [r["radius_km"] for r in ring_system.rings_by_radius(coplanar)]
    assert radii == sorted(radii)


def test_system_and_rings_keep_distinct_names_and_shared_star():
    raw = {
        "name": "Gimbal Cluster",
        "seed": 123,
        "preset": "custom",
        "star": {"light_source": "orbital", "stellar_irradiance_wm2": 1512, "star_type": "k"},
        "rings": [
            {
                "id": "alpha",
                "name": "Inner Dawn",
                "role": "inner",
                "plane": {"tilt_deg": 15, "node_deg": 30},
                "detail": "sketch",
                "settings": {"flat_width_km": 10000, "flat_height_km": 1500, "ring_landform": "spine"},
            },
            {
                "id": "beta",
                "name": "Outer Dusk",
                "role": "outer",
                "plane": {"tilt_deg": 45, "node_deg": -60},
                "detail": "quick",
                "settings": {"flat_width_km": 24000, "flat_height_km": 2400, "ring_landform": "archipelago"},
            },
        ],
    }
    validated = ring_system.validate_system(raw)
    assert validated["name"] == "Gimbal Cluster"
    assert [r["name"] for r in validated["rings"]] == ["Inner Dawn", "Outer Dusk"]
    assert [r["detail"] for r in validated["rings"]] == ["sketch", "quick"]
    assert all(r["settings"]["ring_light_source"] == "orbital" for r in validated["rings"])
    assert validated["rings"][0]["seed"] != validated["rings"][1]["seed"]
    # Phase 2 seams: shared_story is off by default; innermost ring has no inner
    # eclipsing ring; outer ring receives an active eclipse_context; tilted rings
    # get orbital_season_context.
    assert ring_system.shared_story_context(validated)["enabled"] is False
    assert ring_system.eclipse_context(validated, "alpha") is None
    beta_ecl = ring_system.eclipse_context(validated, "beta")
    assert beta_ecl is not None and beta_ecl["casters"][0]["id"] == "alpha"
    alpha_seas = ring_system.orbital_season_context(validated, "alpha")
    assert alpha_seas is not None and alpha_seas["tilt_deg"] == 15.0 and alpha_seas["seasonal_swing_deg"] > 0.0


def test_each_ring_keeps_its_own_keel_through_validation_and_build(tmp_path):
    raw = {
        "name": "Keel Pair",
        "seed": 42,
        "preset": "custom",
        "rings": [
            {"id": "thin", "name": "Thin Keel", "role": "inner", "detail": "sketch",
             "settings": {"flat_width_km": 10000, "flat_height_km": 1500,
                          "ring_keel_thickness_km": 0.5}},
            {"id": "thick", "name": "Thick Keel", "role": "outer", "detail": "sketch",
             "settings": {"flat_width_km": 18000, "flat_height_km": 2200,
                          "ring_keel_thickness_km": 2.0}},
        ],
    }
    validated = ring_system.validate_system(raw)
    assert [r["settings"]["ring_keel_thickness_km"] for r in validated["rings"]] == [0.5, 2.0]
    for index, ring in enumerate(validated["rings"]):
        cfg, _adjustments = ring_system.build_ring_config(ring, str(tmp_path / f"ring-{index}"))
        assert cfg.ring_keel_thickness_km == ring["settings"]["ring_keel_thickness_km"]
    # An out-of-range keel on one ring refuses the whole system.
    with pytest.raises(ValueError):
        ring_system.validate_system({**raw, "rings": [{**raw["rings"][0],
            "settings": {**raw["rings"][0]["settings"], "ring_keel_thickness_km": 5000}},
            raw["rings"][1]]})


@pytest.mark.parametrize("bad", [
    {"rings": []},
    {"rings": [{"name": "Only One"}]},
    {"rings": [{"name": f"R{i}"} for i in range(6)]},
    {"rings": [{"id": "bad/id", "name": "A"}, {"id": "ok", "name": "B"}]},
    {"rings": [{"id": "dup", "name": "A"}, {"id": "dup", "name": "B"}]},
    {"rings": [{"role": "moon", "name": "A"}, {"role": "outer", "name": "B"}]},
    {"rings": [{"plane": {"tilt_deg": 95}}, {"plane": {"tilt_deg": 0}}]},
    {"rings": [{"plane": {"node_deg": 200}}, {"plane": {"node_deg": 0}}]},
    {"rings": [{"settings": {"flat_width_km": 2000, "flat_height_km": 1500}}, {}]},
    {"primary_ring_id": "missing", "rings": [{"id": "r1"}, {"id": "r2"}]},
    {"active_ring_id": "missing", "rings": [{"id": "r1"}, {"id": "r2"}]},
    {"shared_story": "yes", "rings": [{}, {}]},
    {"preset": "unknown", "rings": [{}, {}]},
    {"star": {"light_source": "pulsar"}, "rings": [{}, {}]},
])
def test_validation_rejects_invalid_ring_systems(bad):
    with pytest.raises(ValueError):
        ring_system.validate_system(bad)
    resp = post_flat_world_build({"kind": "ring_system", **bad}, {})
    assert resp.status == 400


# ---------------------------------------------------------------------------
# Costed jobs estimate and preflight refusal
# ---------------------------------------------------------------------------

def test_costed_jobs_scales_with_ring_count_and_refuses_when_short_of_ram(monkeypatch):
    two_rings = ring_system.validate_system(ring_system.preset_spec("coplanar", count=2))["rings"]
    five_rings = ring_system.validate_system(ring_system.preset_spec("coplanar", count=5))["rings"]
    c2 = ring_system_cost(two_rings, room=(8192 * MIB, 16384 * MIB))
    c5 = ring_system_cost(five_rings, room=(8192 * MIB, 16384 * MIB))
    assert c2["fits"] is True and c5["fits"] is True
    assert c5["ring_count"] == 5 and c2["ring_count"] == 2
    assert c5["seconds"] > c2["seconds"] * 2.0
    assert c5["peak_bytes"] == c2["peak_bytes"]  # sequential build: peak is one ring

    quick_rings = [{**r, "detail": "quick"} for r in two_rings]
    cq = ring_system_cost(quick_rings, room=(8192 * MIB, 16384 * MIB))
    assert cq["seconds"] > c2["seconds"] and cq["peak_bytes"] > c2["peak_bytes"]

    # Estimate-only precheck returns 200 without calling launch.
    launched = []
    ctx = {"worlds_root": lambda: "/nonexistent", "launch": lambda spec: (launched.append(spec), ({}, 202))[1]}
    monkeypatch.setattr("world.job_costs.machine_room", lambda: (4096 * MIB, 8192 * MIB))
    est = post_flat_world_build({
        "kind": "ring_system",
        "name": "Quote Test",
        "estimate_only": True,
        **ring_system.preset_spec("coplanar", count=3),
    }, ctx)
    assert est.status == 200 and est.body["cost"]["ring_count"] == 3 and not launched

    # Too little RAM refuses with 409 before launching.
    monkeypatch.setattr("world.job_costs.machine_room", lambda: (100 * MIB, 8192 * MIB))
    full_req = ring_system.preset_spec("coplanar", count=2)
    full_req["detail"] = "full"
    refused = post_flat_world_build({"kind": "ring_system", "name": "Too Big", **full_req}, ctx)
    assert refused.status == 409 and refused.body["refused"] is True and not launched


# ---------------------------------------------------------------------------
# On-disk build layout, independent sheets and ring-switching API routes
# ---------------------------------------------------------------------------

def test_ring_system_build_layout_and_ring_switching_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    worlds_root = tmp_path / "worlds"
    worlds_root.mkdir()
    world_id = "aurelia-system"
    world_dir = worlds_root / world_id
    world_dir.mkdir()

    raw = {
        "name": "Aurelia System",
        "seed": 707,
        "preset": "coplanar",
        "rings": [
            {
                "id": "ring-1",
                "name": "Ember Band",
                "role": "inner",
                "detail": "sketch",
                "plane": {"tilt_deg": 0.0, "node_deg": 0.0},
                "settings": {
                    "flat_width_km": 10000,
                    "flat_height_km": 1500,
                    "ring_landform": "spine",
                    "target_land_fraction": 0.40,
                    "generated_lore": "none",
                },
            },
            {
                "id": "ring-2",
                "name": "Azure Halo",
                "role": "primary",
                "detail": "quick",
                "plane": {"tilt_deg": 24.0, "node_deg": 45.0},
                "settings": {
                    "flat_width_km": 18000,
                    "flat_height_km": 2200,
                    "ring_landform": "archipelago",
                    "target_land_fraction": 0.28,
                    "generated_lore": "none",
                },
            },
        ],
    }
    validated = ring_system.validate_system(raw)

    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        root_summary, primary_cfg, persisted = ring_system.build_system(validated, str(world_dir))

    ensure_manifest(str(world_dir), world_id=world_id, seed=707, preset="balanced",
                    name="Aurelia System", resolved_config=primary_cfg, project_status="completed")
    record_revision(str(world_dir), kind="generation", label="Initial generation",
                    resolved_config=primary_cfg)
    update_manifest(str(world_dir), {"project_status": "completed"})

    # Layout check: one folder, ring_system.json, rings/<id>/ sheets, no duplicated .npz at root.
    assert ring_system.is_ring_system(str(world_dir))
    assert (world_dir / "ring_system.json").is_file()
    assert (world_dir / "flat_world.json").is_file()
    assert (world_dir / "world_config.json").is_file()
    assert (world_dir / "world_summary.json").is_file()
    assert not (world_dir / "world_data.npz").exists()
    assert not (world_dir / "flat_world.npz").exists()

    widths = {}
    for rid, expected_name in (("ring-1", "Ember Band"), ("ring-2", "Azure Halo")):
        rdir = world_dir / "rings" / rid
        assert (rdir / "world_data.npz").is_file()
        assert (rdir / "flat_world.npz").is_file()
        assert (rdir / "flat_world.json").is_file()
        assert (rdir / "maps" / "relief.png").is_file()
        assert (rdir / "maps" / "ringworld.png").is_file()
        rsum = json.loads((rdir / "world_summary.json").read_text())
        assert rsum["world_name"] == expected_name
        assert rsum["names"]["world"] == expected_name
        rflat = json.loads((rdir / "flat_world.json").read_text())
        widths[rid] = rflat["grid"]["width"] * rflat["grid"]["height"]
    assert widths["ring-2"] > widths["ring-1"]  # Quick vs Sketch per ring honoured!

    assert root_summary["world_name"] == "Aurelia System"
    assert len(list(ring_system.cross_ring_records(str(world_dir)))) == 2

    # Library card, card picture and title picture work cleanly from primary ring.
    lcard = flat_library.library_card(str(world_dir))
    assert lcard["ring_system"]["ring_count"] == 2
    assert lcard["ring_system"]["ring_names"] == ["Ember Band", "Azure Halo"]
    assert card_picture.picture(str(world_dir), 720)[:4] == b"RIFF"
    assert title_picture.picture(str(world_dir), 1600)[:4] == b"RIFF"

    # Default active ring is the primary ring (ring-2: Azure Halo, 18000 x 2200).
    sys_resp = dispatch_world_read_route(f"/api/worlds/{world_id}/ring-system",
                                         query={}, worlds_root=str(worlds_root))
    assert sys_resp.status == 200
    assert sys_resp.body["active_ring_id"] == "ring-2"
    assert sys_resp.body["name"] == "Aurelia System"

    # The author can find both charts even when their sheet-local slug is identical.
    from tests.test_structured_lore_editors import _save_structured
    from world.gazetteer import build_gazetteer_index
    for rid in ("ring-1", "ring-2"):
        _save_structured(str(world_dir / "rings" / rid), "court", "Court of " + rid,
                         {"kind": "pantheon", "deities": []})
    index = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer",
                                      query={"q": ["Court of"]}, worlds_root=str(worlds_root))
    assert {r["id"] for r in index.body["entries"] if r["id"].endswith(":note:court")} == {
        "ring:ring-1:lore:note:court", "ring:ring-2:lore:note:court"}
    assert all(":note:court" not in r["id"] for r in build_gazetteer_index(str(world_dir))["entries"])

    fw_resp = dispatch_world_read_route(f"/api/worlds/{world_id}/flat-world",
                                        query={}, worlds_root=str(worlds_root))
    assert fw_resp.status == 200
    assert fw_resp.body["sheet_km"][0] == 18000.0
    assert fw_resp.body["ringworld"]["width_km"] == 2200.0
    assert fw_resp.body["ring_system"]["active_ring"]["name"] == "Azure Halo"

    # Explicit ?ring=ring-1 reads Ring 1 without mutating active_ring_id.
    r1_fw = dispatch_world_read_route(f"/api/worlds/{world_id}/flat-world",
                                      query={"ring": ["ring-1"]}, worlds_root=str(worlds_root))
    assert r1_fw.status == 200 and r1_fw.body["sheet_km"][0] == 10000.0
    assert r1_fw.body["ringworld"]["width_km"] == 1500.0

    maps_r2 = dispatch_world_read_route(f"/api/worlds/{world_id}/maps",
                                        query={}, worlds_root=str(worlds_root))
    assert maps_r2.status == 200
    relief_r2 = next(v for v in maps_r2.body["views"] if v["id"] == "flat_relief")
    assert "ring=ring-2" in relief_r2["url"]

    token_path = f"/api/worlds/{world_id}/tokens"
    kept = dispatch_world_mutation_route("PATCH", token_path, worlds_root=str(worlds_root),
                                         body={"action": "save", "name": "Seal of the Azure Halo"})
    assert kept.status == 200
    assert (world_dir / "rings" / "ring-2" / "tokens.json").is_file()
    assert not (world_dir / "tokens.json").exists()

    # Switch active ring to ring-1 via PATCH /api/worlds/<id>/ring-system.
    sw = dispatch_world_mutation_route("PATCH", f"/api/worlds/{world_id}/ring-system",
                                       body={"active_ring_id": "ring-1"}, worlds_root=str(worlds_root))
    assert sw.status == 200
    assert sw.body["ring_system"]["active_ring_id"] == "ring-1"
    assert sw.body["flat_world"]["sheet_km"][0] == 10000.0

    assert dispatch_world_read_route(token_path, query={}, worlds_root=str(worlds_root)).body["tokens"] == []
    assert not (world_dir / "rings" / "ring-1" / "tokens.json").exists()
    saved = dispatch_world_read_route(token_path, query={"ring": ["ring-2"]}, worlds_root=str(worlds_root))
    assert [row["name"] for row in saved.body["tokens"]] == ["Seal of the Azure Halo"]

    # Opening the title uses the primary ring even if World last showed another ring.
    primary = lcard["ring_system"]["primary_ring_id"]
    prefix = f"/api/worlds/{world_id}/"
    title_floor = dispatch_world_read_route(prefix + "flat-world/terrain3d",
                                            query={"ring": [primary], "nodes": ["257"]}, worlds_root=str(worlds_root))
    assert title_floor.status == 200
    header_size = int.from_bytes(title_floor.body[4:8], "little")
    header = json.loads(title_floor.body[8:8 + header_size])
    assert header["extent_m"] == pytest.approx([18_000_000, 2_200_000])
    title_file = dispatch_world_read_route(prefix + "file/maps/relief.png", query={"ring": [primary]},
                                           worlds_root=str(worlds_root))
    assert os.path.realpath(title_file.path) == os.path.realpath(world_dir / "rings" / primary / "maps" / "relief.png")

    # Subsequent reads follow active_ring_id = ring-1 (maps, relief file, world detail, names).
    fw_after = dispatch_world_read_route(f"/api/worlds/{world_id}/flat-world",
                                         query={}, worlds_root=str(worlds_root))
    assert fw_after.body["sheet_km"][0] == 10000.0

    relief_file = dispatch_world_read_route(f"/api/worlds/{world_id}/file/maps/relief.png",
                                            query={}, worlds_root=str(worlds_root))
    assert os.path.realpath(relief_file.path) == os.path.realpath(world_dir / "rings" / "ring-1" / "maps" / "relief.png")

    detail = dispatch_library_route("GET", f"/api/worlds/{world_id}",
                                    query={}, worlds_root=str(worlds_root),
                                    context={"reconcile": lambda _wid: None})
    assert detail.status == 200
    assert detail.body["name"] == "Aurelia System"
    assert detail.body["ring_system"]["active_ring_id"] == "ring-1"
    assert detail.body["flat_world"]["sheet_km"][0] == 10000.0
    assert detail.body["summary"]["world_name"] == "Ember Band"

    # Unknown ring returns 404.
    missing = dispatch_world_mutation_route("PATCH", f"/api/worlds/{world_id}/ring-system",
                                            body={"active_ring_id": "ring-99"}, worlds_root=str(worlds_root))
    assert missing.status == 404

    # System-level metadata mutation still operates on root manifest.
    fav = dispatch_world_mutation_route("PATCH", f"/api/worlds/{world_id}",
                                        body={"is_favorite": True}, worlds_root=str(worlds_root))
    assert fav.status == 200
    assert json.loads((world_dir / "world.json").read_text())["is_favorite"] is True


# ---------------------------------------------------------------------------
# Phase 2 Step 1: Eclipses and syzygy calendar cycle
# ---------------------------------------------------------------------------

def test_eclipse_geometry_enters_sunlight_climate_and_almanac(tmp_path):
    from world import calendar, flat_almanac, place_almanac, ringworld
    from world.planar_grid import planar_grid_for

    raw = {
        "name": "Gimbal Eclipse Pair",
        "seed": 313,
        "preset": "crossed",
        "clock": {"syzygy_days": 360, "precession_enabled": True, "eclipses_enabled": True},
        "rings": [
            {
                "id": "ring-1",
                "name": "Inner Veil",
                "role": "inner",
                "detail": "sketch",
                "plane": {"tilt_deg": 28.0, "node_deg": 0.0, "precession_k": 11},
                "settings": {"flat_width_km": 14000, "flat_height_km": 1600, "generated_lore": "none"},
            },
            {
                "id": "ring-2",
                "name": "Outer Crown",
                "role": "primary",
                "detail": "sketch",
                "plane": {"tilt_deg": 0.0, "node_deg": 0.0, "precession_k": 0},
                "settings": {"flat_width_km": 24000, "flat_height_km": 2000, "generated_lore": "none"},
            },
        ],
    }
    sys_on = ring_system.validate_system(raw)
    sys_off = ring_system.validate_system({
        **raw,
        "clock": {"syzygy_days": 360, "precession_enabled": True, "eclipses_enabled": False},
    })

    # Innermost ring has no caster inside it; outer ring is eclipsed by ring-1.
    assert ring_system.eclipse_context(sys_on, "ring-1") is None
    ecl = ring_system.eclipse_context(sys_on, "ring-2")
    assert ecl is not None
    assert [c["id"] for c in ecl["casters"]] == ["ring-1"]
    assert ecl["casters"][0]["relative_k"] == 11
    assert ring_system.eclipse_context(sys_off, "ring-2") is None

    # Sunlight on ring-2 feels moving eclipse bands; single-ring sunlight stays untouched.
    cfg_r2, _ = _small_ring_cfg(sys_on["rings"][1], str(tmp_path / "probe"))
    grid = planar_grid_for(cfg_r2)
    sun_plain = ringworld.sunlight(grid, cfg_r2)
    sun_ecl = ringworld.sunlight(grid, cfg_r2, eclipse=ecl)
    assert float(sun_ecl.annual.mean()) < float(sun_plain.annual.mean())
    assert float(sun_ecl.monthly.min()) < float(sun_plain.monthly.min())
    # Precession makes the eclipse pattern vary across the 12 months.
    assert float(sun_ecl.monthly.std(axis=0).max()) > 1.0
    # At syzygy (day 0 and day 360) the gimbal returns to identical alignment.
    a0 = ring_system.eclipse_attenuation_at_day(grid.x2d_km, grid.y2d_km, grid.width_km, ecl, 0.0)
    a360 = ring_system.eclipse_attenuation_at_day(grid.x2d_km, grid.y2d_km, grid.width_km, ecl, 360.0)
    assert np.allclose(a0, a360, atol=1e-9)

    # Full builds: eclipses off vs on change outer ring temperature & insolation,
    # while inner ring-1 (with no inner caster) stays identical.
    dir_on = tmp_path / "sys_on"
    dir_off = tmp_path / "sys_off"
    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        ring_system.build_system(sys_on, str(dir_on))
        ring_system.build_system(sys_off, str(dir_off))

    with np.load(dir_on / "rings" / "ring-2" / "world_data.npz") as d_on, \
            np.load(dir_off / "rings" / "ring-2" / "world_data.npz") as d_off:
        assert float(d_on["flat_insolation_wm2"].mean()) < float(d_off["flat_insolation_wm2"].mean())
        assert float(d_on["temp_annual"].mean()) < float(d_off["temp_annual"].mean())
    with np.load(dir_on / "rings" / "ring-1" / "world_data.npz") as d1_on, \
            np.load(dir_off / "rings" / "ring-1" / "world_data.npz") as d1_off:
        assert np.array_equal(d1_on["flat_insolation_wm2"], d1_off["flat_insolation_wm2"])
        assert np.array_equal(d1_on["temp_annual"], d1_off["temp_annual"])

    # Almanac on ring-2 carries eclipse band events, ring_shadow rows, and syzygy cycle.
    r2_dir = str(dir_on / "rings" / "ring-2")
    book = flat_almanac.almanac(r2_dir, 0.0, 0.0)
    assert book["ring_system"]["syzygy_days"] == 360.0
    assert book["ring_system"]["eclipse_casters"] == ["Inner Veil"]
    assert any(ev.get("kind") == "syzygy" for ev in book["sky_events"])
    assert book["eclipses"]["available"] is True
    assert len(book["eclipses"]["events"]) >= 1
    assert any("ring_shadow" in row for row in book["rows"])
    # Printable SVG and CSV render cleanly with syzygy & eclipse markers.
    svg = place_almanac.draw(book, "svg")
    assert b"<svg" in svg
    csv_text = place_almanac.table_csv(book).decode("utf-8")
    assert "syzygy" in csv_text.lower()
    assert "Inner Veil" in csv_text
    # Calendar exposes syzygy realignment period.
    cal = calendar.world_calendar(r2_dir, json.loads((dir_on / "rings" / "ring-2" / "world_config.json").read_text()))
    assert cal["syzygy"]["period_days"] == 360.0
    assert any("syzygy" in line.lower() for line in calendar.describe(cal))
    # Day & night PNG overlay renders with eclipse band.
    assert flat_almanac.night_png(r2_dir, month=0, hour=12)[:4] == b"\x89PNG"


# ---------------------------------------------------------------------------
# Phase 2 Step 2: Orbital seasons from ring plane tilt
# ---------------------------------------------------------------------------

def test_orbital_seasons_from_plane_tilt_enter_sunlight_climate_and_almanac(tmp_path):
    from world import flat_almanac, ringworld
    from world.planar_grid import planar_grid_for

    raw = {
        "name": "Tilted Seasons Pair",
        "seed": 419,
        "preset": "custom",
        "clock": {"syzygy_days": 360, "precession_enabled": False, "eclipses_enabled": False},
        "rings": [
            {
                "id": "flat-ring",
                "name": "Level Band",
                "role": "inner",
                "detail": "sketch",
                "plane": {"tilt_deg": 0.0, "node_deg": 0.0},
                "settings": {"flat_width_km": 16000, "flat_height_km": 2200, "generated_lore": "none"},
            },
            {
                "id": "tilted-ring",
                "name": "Canting Band",
                "role": "primary",
                "detail": "sketch",
                "plane": {"tilt_deg": 35.0, "node_deg": 30.0},
                "settings": {"flat_width_km": 16000, "flat_height_km": 2200, "generated_lore": "none"},
            },
        ],
    }
    validated = ring_system.validate_system(raw)
    assert ring_system.orbital_season_context(validated, "flat-ring") is None
    seas = ring_system.orbital_season_context(validated, "tilted-ring")
    assert seas is not None and seas["tilt_deg"] == 35.0 and seas["seasonal_swing_deg"] > 10.0

    # Sunlight swings seasonally between opposite rims on the tilted ring;
    # the 0-tilt ring stays seasonless.
    cfg_t, _ = _small_ring_cfg(validated["rings"][1], str(tmp_path / "probe_t"))
    grid = planar_grid_for(cfg_t)
    sun_plain = ringworld.sunlight(grid, cfg_t)
    sun_seas = ringworld.sunlight(grid, cfg_t, orbital_season=seas)
    assert float(sun_plain.swing.max()) == 0.0
    assert float(sun_seas.swing.max()) > 40.0
    # North rim and south rim peak in opposite halves of the year.
    north_peak_month = int(np.argmax(sun_seas.monthly[:, 0, 0]))
    south_peak_month = int(np.argmax(sun_seas.monthly[:, -1, 0]))
    assert abs(north_peak_month - south_peak_month) >= 5

    # Orbital light source also gets seasonal modulation when tilted.
    orbital_sys = ring_system.validate_system({
        **raw,
        "star": {"light_source": "orbital", "stellar_irradiance_wm2": 1512, "star_type": "g"},
    })
    orb_seas = ring_system.orbital_season_context(orbital_sys, "tilted-ring")
    cfg_orb, _ = _small_ring_cfg(orbital_sys["rings"][1], str(tmp_path / "probe_orb"))
    sun_orb = ringworld.sunlight(planar_grid_for(cfg_orb), cfg_orb, orbital_season=orb_seas)
    assert float(sun_orb.swing.max()) > 15.0

    # Full build: tilted ring gets real seasonal temperature range and almanac season marks.
    out_dir = tmp_path / "seasons_sys"
    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        ring_system.build_system(validated, str(out_dir))

    with np.load(out_dir / "rings" / "flat-ring" / "world_data.npz") as d_flat, \
            np.load(out_dir / "rings" / "tilted-ring" / "world_data.npz") as d_tilt:
        flat_range = float((d_flat["temp_warmest"] - d_flat["temp_coldest"]).mean())
        tilt_range = float((d_tilt["temp_warmest"] - d_tilt["temp_coldest"]).mean())
        assert tilt_range > flat_range + 2.0

    book = flat_almanac.almanac(str(out_dir / "rings" / "tilted-ring"), 45.0, 0.0)
    assert len(book["seasons"]) == 4
    assert book["ring_system"]["orbital_seasons"]["tilt_deg"] == 35.0
    decs = [row["declination_deg"] for row in book["rows"]]
    assert min(decs) < -8.0 and max(decs) > 8.0


# ---------------------------------------------------------------------------
# Phase 2 Step 3: Shared story toggle and Edit world setup costed rebuild
# ---------------------------------------------------------------------------

def test_shared_story_build_and_edit_world_setup_toggle_with_costed_rebuild(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from studio_routes.world_setup import apply_setup
    from world import ring_system_story
    from world.job_costs import ring_system_rebuild_cost

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    worlds_root = tmp_path / "worlds"
    worlds_root.mkdir()
    world_id = "shared-story-sys"
    world_dir = worlds_root / world_id
    world_dir.mkdir()

    raw = {
        "name": "Concordia Array",
        "seed": 509,
        "preset": "coplanar",
        "shared_story": True,
        "clock": {"syzygy_days": 360, "precession_enabled": False, "eclipses_enabled": True},
        "rings": [
            {
                "id": "ring-1",
                "name": "Inner Hearth",
                "role": "primary",
                "detail": "sketch",
                "plane": {"tilt_deg": 0.0, "node_deg": 0.0},
                "settings": {"flat_width_km": 10000, "flat_height_km": 1500, "generated_lore": "suggestions"},
            },
            {
                "id": "ring-2",
                "name": "Outer Reach",
                "role": "outer",
                "detail": "sketch",
                "plane": {"tilt_deg": 18.0, "node_deg": 60.0},
                "settings": {"flat_width_km": 18000, "flat_height_km": 2000, "generated_lore": "suggestions"},
            },
        ],
    }
    validated = ring_system.validate_system(raw)
    assert validated["shared_story"] is True
    ctx_story = ring_system.shared_story_context(validated)
    assert ctx_story["enabled"] is True and ctx_story["mode"] == "shared"

    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        _root_sum, primary_cfg, _persisted = ring_system.build_system(validated, str(world_dir))

    ensure_manifest(str(world_dir), world_id=world_id, seed=509, preset="balanced",
                    name="Concordia Array", resolved_config=primary_cfg, project_status="completed")
    rev = record_revision(str(world_dir), kind="generation", label="Initial generation",
                          resolved_config=primary_cfg)
    update_manifest(str(world_dir), {"project_status": "completed"})

    # Shared story artifact exists and populates spanning peoples, inter-ring routes, and shared Chronicle.
    story = ring_system_story.load_shared_story(str(world_dir))
    assert story is not None
    assert len(story["spanning_peoples"]) >= 1
    assert len(story["inter_ring_routes"]) >= 1
    assert len(story["timeline"]) >= 3
    for rid in ("ring-1", "ring-2"):
        lore = json.loads((world_dir / "rings" / rid / "world_lore.json").read_text())
        assert lore["shared_system_story"]["enabled"] is True
        assert any(str(e.get("id") or "").startswith("ring-sys:") for e in lore["timeline"])
        assert any(r.get("kind") == "inter_ring" for r in lore["trade"]["routes"])
        assert len(lore["trade"]["inter_ring_routes"]) >= 1

    pub = ring_system.public_record(str(world_dir))
    assert pub["shared_story"] is True
    assert pub["shared_story_summary"]["inter_ring_routes_count"] >= 1

    # Capture terrain bytes before toggling Shared story off via Edit world setup.
    r1_elev_before = np.load(world_dir / "rings" / "ring-1" / "world_data.npz")["elevation"].copy()

    # Edit world setup read includes ring_system state.
    read_resp = apply_setup(world_id, str(world_dir), {"read": True}, {})
    assert read_resp.status == 200
    assert read_resp.body["ring_system"]["shared_story"] is True
    revision = read_resp.body["revision"]
    initial_settings = read_resp.body["settings"]

    # Preview toggling Shared story OFF quotes through Costed jobs and keeps terrain.
    preview_body = {
        "kind": "ringworld",
        "revision": revision,
        "settings": initial_settings,
        "initial_settings": initial_settings,
        "ring_system_edits": {"shared_story": False},
        "preview": True,
    }
    monkeypatch.setattr("world.job_costs.machine_room", lambda: (4096 * MIB, 8192 * MIB))
    prev_resp = apply_setup(world_id, str(world_dir), preview_body, {})
    assert prev_resp.status == 200
    assert prev_resp.body["changed"] is True
    assert prev_resp.body["terrain"] == "keep"
    assert prev_resp.body["shared_story_changed"] is True
    assert prev_resp.body["next_shared_story"] is False
    assert prev_resp.body["cost"]["fits"] is True
    assert prev_resp.body["cost"]["story_pass"] is True

    # Low RAM refuses with 409 before launching.
    monkeypatch.setattr("world.job_costs.machine_room", lambda: (16 * MIB, 4096 * MIB))
    refused = apply_setup(world_id, str(world_dir), {**preview_body, "preview": False}, {})
    assert refused.status == 409 and refused.body["refused"] is True

    # Apply toggling Shared story OFF: runs synchronously in test harness.
    monkeypatch.setattr("world.job_costs.machine_room", lambda: (4096 * MIB, 8192 * MIB))
    launched = []

    def fake_launch(spec):
        launched.append(spec)
        handle = SimpleNamespace(
            log=lambda _line: None,
            progress=lambda _f, _s: None,
            complete=lambda *_a, **_kw: None,
            fail=lambda exc, *_a, **_kw: (_ for _ in ()).throw(exc),
        )
        spec.runner(handle)
        return ({"world_id": world_id, "job_id": "test-job"}, 202)

    applied = apply_setup(world_id, str(world_dir), {**preview_body, "preview": False},
                          {"launch": fake_launch})
    assert applied.status == 202 and len(launched) == 1
    assert not (world_dir / ring_system_story.STORY_FILE).exists()
    assert ring_system.load_system(str(world_dir))["shared_story"] is False
    for rid in ("ring-1", "ring-2"):
        lore_off = json.loads((world_dir / "rings" / rid / "world_lore.json").read_text())
        assert "shared_system_story" not in lore_off
        assert not any(str(e.get("id") or "").startswith("ring-sys:") for e in lore_off.get("timeline") or ())
        assert not any(r.get("kind") == "inter_ring" for r in (lore_off.get("trade") or {}).get("routes") or ())
    # Terrain stayed byte-identical!
    r1_elev_after = np.load(world_dir / "rings" / "ring-1" / "world_data.npz")["elevation"]
    assert np.array_equal(r1_elev_before, r1_elev_after)

    # Toggle back ON through Edit world setup.
    read_again = apply_setup(world_id, str(world_dir), {"read": True}, {})
    on_resp = apply_setup(world_id, str(world_dir), {
        "kind": "ringworld",
        "revision": read_again.body["revision"],
        "settings": read_again.body["settings"],
        "initial_settings": read_again.body["settings"],
        "ring_system_edits": {"shared_story": True},
    }, {"launch": fake_launch})
    assert on_resp.status == 202
    assert (world_dir / ring_system_story.STORY_FILE).is_file()
    assert ring_system.load_system(str(world_dir))["shared_story"] is True

    # Rebuild cost function scales with affected ring count.
    c_story = ring_system_rebuild_cost(validated["rings"], rebuild_ids=[], story_pass=True,
                                       room=(4096 * MIB, 8192 * MIB))
    c_all = ring_system_rebuild_cost(validated["rings"], rebuild_ids=["ring-1", "ring-2"], story_pass=True,
                                     room=(4096 * MIB, 8192 * MIB))
    assert c_all["seconds"] > c_story["seconds"] and c_all["ring_count"] == 2


# ---------------------------------------------------------------------------
# Phase 2 Step 4: Cross-ring search, gazetteer, World panel & system dossier
# ---------------------------------------------------------------------------

def test_cross_ring_search_gazetteer_place_finder_and_system_dossier(tmp_path, monkeypatch):
    from node_helpers import WEB, run_commonjs
    from world import omni_search

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    worlds_root = tmp_path / "worlds"
    worlds_root.mkdir()
    world_id = "cross-ring-sys"
    world_dir = worlds_root / world_id
    world_dir.mkdir()

    raw = {
        "name": "Lyra Crown",
        "seed": 617,
        "preset": "roles",
        "shared_story": True,
        "clock": {"syzygy_days": 360, "precession_enabled": False, "eclipses_enabled": True},
        "rings": [
            {
                "id": "ring-1",
                "name": "Dawn Band",
                "role": "inner",
                "detail": "sketch",
                "plane": {"tilt_deg": 10.0, "node_deg": 0.0},
                "settings": {"flat_width_km": 10000, "flat_height_km": 1500, "generated_lore": "suggestions"},
            },
            {
                "id": "ring-2",
                "name": "Dusk Halo",
                "role": "primary",
                "detail": "sketch",
                "plane": {"tilt_deg": 22.0, "node_deg": 90.0},
                "settings": {"flat_width_km": 18000, "flat_height_km": 2000, "generated_lore": "suggestions"},
            },
        ],
    }
    validated = ring_system.validate_system(raw)
    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        _root_sum, primary_cfg, _persisted = ring_system.build_system(validated, str(world_dir))
    ensure_manifest(str(world_dir), world_id=world_id, seed=617, preset="balanced",
                    name="Lyra Crown", resolved_config=primary_cfg, project_status="completed")
    record_revision(str(world_dir), kind="generation", label="Initial generation", resolved_config=primary_cfg)
    update_manifest(str(world_dir), {"project_status": "completed"})

    # 1. Cross-ring gazetteer index covers every ring with ring_id and ring_name.
    gaz_resp = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer",
                                         query={}, worlds_root=str(worlds_root))
    assert gaz_resp.status == 200
    entries = gaz_resp.body["entries"]
    assert gaz_resp.body["world"] == "Lyra Crown"
    assert gaz_resp.body["ring_system"]["ring_count"] == 2
    ring_ids_seen = {e.get("ring_id") for e in entries if e.get("ring_id")}
    assert ring_ids_seen == {"ring-1", "ring-2"}
    r1_city = next(e for e in entries if e.get("ring_id") == "ring-1" and e["kind"] == "cities")
    r2_city = next(e for e in entries if e.get("ring_id") == "ring-2" and e["kind"] == "cities")
    assert r1_city["ring_name"] == "Dawn Band"
    assert r2_city["ring_name"] == "Dusk Halo"

    # Narrowing with ?ring=ring-1 scopes cleanly to Dawn Band alone.
    gaz_r1 = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer",
                                       query={"ring": ["ring-1"]}, worlds_root=str(worlds_root))
    assert gaz_r1.status == 200 and gaz_r1.body["world"] == "Dawn Band"

    # 2. Cross-ring omni-search finds cities on BOTH rings and names each ring on the hit.
    omni_search.forget(str(world_dir))
    hit_r1 = dispatch_world_read_route(f"/api/worlds/{world_id}/omni-search",
                                       query={"q": [r1_city["name"]]}, worlds_root=str(worlds_root))
    assert hit_r1.status == 200
    assert any(h.get("ring_id") == "ring-1" and h.get("ring_name") == "Dawn Band"
               for h in hit_r1.body["results"])
    hit_r2 = dispatch_world_read_route(f"/api/worlds/{world_id}/omni-search",
                                       query={"q": [r2_city["name"]]}, worlds_root=str(worlds_root))
    assert hit_r2.status == 200
    assert any(h.get("ring_id") == "ring-2" and h.get("ring_name") == "Dusk Halo"
               for h in hit_r2.body["results"])

    # 3. Cross-ring Find places covers every ring.
    pf_resp = dispatch_world_read_route(f"/api/worlds/{world_id}/place-finder",
                                        query={}, worlds_root=str(worlds_root))
    assert pf_resp.status == 200
    assert {e.get("ring_id") for e in pf_resp.body["entries"]} >= {"ring-1", "ring-2"}

    # 4. World dossier (world:world) has a dedicated Ring system section + Shared story section.
    world_dossier = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer/entry",
                                              query={"id": ["world:world"]}, worlds_root=str(worlds_root))
    assert world_dossier.status == 200
    sec_ids = [s["id"] for s in world_dossier.body["sections"]]
    assert "ring_system" in sec_ids
    assert "shared_story" in sec_ids
    sys_sec = next(s for s in world_dossier.body["sections"] if s["id"] == "ring_system")
    ring_titles = " ".join(item["title"] for item in sys_sec["items"])
    assert "Dawn Band" in ring_titles and "Dusk Halo" in ring_titles

    # 5. Non-active ring entry dossier (ring-1 while active is ring-2) opens with ring identity.
    r1_dossier = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer/entry",
                                           query={"id": [r1_city["id"]]}, worlds_root=str(worlds_root))
    assert r1_dossier.status == 200
    assert r1_dossier.body["ring_id"] == "ring-1"
    assert r1_dossier.body["ring_name"] == "Dawn Band"

    # 6. Physical dossier Markdown in GET /api/worlds/<id> includes the Ring system section.
    detail = dispatch_library_route("GET", f"/api/worlds/{world_id}",
                                    query={}, worlds_root=str(worlds_root),
                                    context={"reconcile": lambda _wid: None})
    assert detail.status == 200
    assert "## Ring system" in detail.body.get("dossier_markdown", "")
    assert "Dawn Band" in detail.body["dossier_markdown"] and "Dusk Halo" in detail.body["dossier_markdown"]

    # 7. JS web/gazetteer.js searchWorld & resultsHtml show the ring name on every hit.
    gaz_json = tmp_path / "gazetteer.json"
    gaz_json.write_text(json.dumps(gaz_resp.body), encoding="utf-8")
    js_out = run_commonjs(WEB / "gazetteer.js", f"""
      const fs = require('fs');
      const index = JSON.parse(fs.readFileSync({json.dumps(str(gaz_json))}, 'utf8'));
      const hits = api.searchWorld(index, [], {json.dumps(r1_city["name"])});
      const draw = api.renderers({{ escapeHtml: s => String(s ?? '') }});
      const html = draw.resultsHtml(hits, {{ query: {json.dumps(r1_city["name"])} }});
      return {{ count: hits.length, ringName: hits[0]?.ringName, html }};
    """)
    assert js_out["count"] >= 1
    assert js_out["ringName"] == "Dawn Band"
    assert "gazetteer-ring-tag" in js_out["html"] and "Dawn Band" in js_out["html"]


def test_per_ring_exports_project_backup_and_ring_system_sheet(tmp_path, monkeypatch):
    import zipfile
    from studio_routes.registry import dispatch_world_export_route

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    worlds_root = tmp_path / "worlds"
    worlds_root.mkdir()
    world_id = "export-ring-sys"
    world_dir = worlds_root / world_id
    world_dir.mkdir()

    raw = {
        "name": "Aurelia Crown",
        "seed": 709,
        "preset": "roles",
        "shared_story": True,
        "clock": {"syzygy_days": 420, "precession_enabled": True, "eclipses_enabled": True},
        "rings": [
            {
                "id": "ring-1",
                "name": "Amber Inner",
                "role": "inner",
                "detail": "sketch",
                "plane": {"tilt_deg": 12.0, "node_deg": 15.0, "precession_k": 5},
                "settings": {"flat_width_km": 10000, "flat_height_km": 1400, "generated_lore": "suggestions"},
            },
            {
                "id": "ring-2",
                "name": "Cerulean Outer",
                "role": "primary",
                "detail": "sketch",
                "plane": {"tilt_deg": 24.0, "node_deg": 110.0, "precession_k": 3},
                "settings": {"flat_width_km": 18000, "flat_height_km": 2200, "generated_lore": "suggestions"},
            },
        ],
    }
    validated = ring_system.validate_system(raw)
    with patch.object(ring_system, "build_ring_config", side_effect=_small_ring_cfg):
        _root_sum, primary_cfg, _persisted = ring_system.build_system(validated, str(world_dir))
    ensure_manifest(str(world_dir), world_id=world_id, seed=709, preset="balanced",
                    name="Aurelia Crown", resolved_config=primary_cfg, project_status="completed")
    record_revision(str(world_dir), kind="generation", label="Initial generation", resolved_config=primary_cfg)
    update_manifest(str(world_dir), {"project_status": "completed"})

    # 1. Per-ring SVG exports produce distinct ring maps with ring-specific download names.
    svg_r1 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/svg",
                                         query={"ring": ["ring-1"]}, worlds_root=str(worlds_root))
    svg_r2 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/svg",
                                         query={"ring": ["ring-2"]}, worlds_root=str(worlds_root))
    assert svg_r1.download_name == "aurelia-crown_amber-inner_map.svg"
    assert svg_r2.download_name == "aurelia-crown_cerulean-outer_map.svg"
    assert b"<svg" in svg_r1.body and b"<svg" in svg_r2.body
    assert svg_r1.body != svg_r2.body

    # 2. Per-ring GeoJSON, heightmap and aligned layers route cleanly to the requested ring.
    gj_r1 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/geojson",
                                        query={"ring": ["ring-1"]}, worlds_root=str(worlds_root))
    gj_r2 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/geojson",
                                        query={"ring": ["ring-2"]}, worlds_root=str(worlds_root))
    assert "amber-inner" in (gj_r1.download_name or "")
    assert "cerulean-outer" in (gj_r2.download_name or "")

    hm_r1 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/heightmap",
                                        query={"ring": ["ring-1"], "bits": ["16"]}, worlds_root=str(worlds_root))
    hm_r2 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/heightmap",
                                        query={"ring": ["ring-2"], "bits": ["16"]}, worlds_root=str(worlds_root))
    assert "amber-inner_heightmap" in (hm_r1.download_name or "")
    assert "cerulean-outer_heightmap" in (hm_r2.download_name or "")

    layers_r1 = dispatch_world_export_route(f"/api/worlds/{world_id}/export/layers",
                                            query={"ring": ["ring-1"], "layer": ["land"]},
                                            worlds_root=str(worlds_root))
    assert layers_r1.download_name == "aurelia-crown_amber-inner_layers.zip"
    assert os.path.isfile(layers_r1.path)
    os.remove(layers_r1.path)

    # 3. Project backup runs at the system root and packages ring_system.json plus every ring folder.
    backup = dispatch_world_export_route(f"/api/worlds/{world_id}/export/project_backup",
                                         query={}, worlds_root=str(worlds_root))
    assert backup.download_name == "aurelia-crown_project.cartovox"
    with zipfile.ZipFile(backup.path) as zf:
        names = set(zf.namelist())
    assert "project/ring_system.json" in names
    assert any(n.startswith("project/rings/ring-1/") for n in names)
    assert any(n.startswith("project/rings/ring-2/") for n in names)

    # 4. System sheet draws all rings with names, radii, tilts, and syzygy in SVG, PDF, and PNG.
    sheet_svg = dispatch_world_export_route(f"/api/worlds/{world_id}/export/ring-system-sheet",
                                            query={"format": ["svg"]}, worlds_root=str(worlds_root))
    assert sheet_svg.download_name == "aurelia-crown_ring_system_sheet.svg"
    svg_text = sheet_svg.body.decode("utf-8")
    assert "<svg" in svg_text
    assert "Aurelia Crown" in svg_text
    assert "Amber Inner" in svg_text and "Cerulean Outer" in svg_text
    assert "12.0" in svg_text and "24.0" in svg_text
    assert "420" in svg_text
    assert "Shared story" in svg_text

    sheet_pdf = dispatch_world_export_route(f"/api/worlds/{world_id}/export/ring-system-sheet",
                                            query={"format": ["pdf"], "paper": ["letter"]},
                                            worlds_root=str(worlds_root))
    assert sheet_pdf.download_name == "aurelia-crown_ring_system_sheet.pdf"
    assert sheet_pdf.body.startswith(b"%PDF-")

    sheet_png = dispatch_world_export_route(f"/api/worlds/{world_id}/export/ring-system-sheet",
                                            query={"format": ["png"]}, worlds_root=str(worlds_root))
    assert sheet_png.download_name == "aurelia-crown_ring_system_sheet.png"
    assert sheet_png.body.startswith(b"\x89PNG")

    # 5. Single-ring or non-system worlds cleanly refuse the system sheet with 404.
    single_dir = worlds_root / "single-world"
    single_dir.mkdir()
    ensure_manifest(str(single_dir), world_id="single-world", seed=1, preset="balanced",
                    name="Plain Planet", resolved_config=primary_cfg, project_status="completed")
    refused = dispatch_world_export_route("/api/worlds/single-world/export/ring-system-sheet",
                                          query={}, worlds_root=str(worlds_root))
    assert refused.status == 404


def test_smoothstep_descending_edges_and_coplanar_eclipse_band():
    # Descending edge0 > edge1 must evaluate to 1.0 inside the shadow and 0.0 outside.
    assert ring_system._smoothstep(10.0, 5.0, 0.0) == 1.0
    assert ring_system._smoothstep(10.0, 5.0, 12.0) == 0.0
    assert 0.49 < ring_system._smoothstep(10.0, 5.0, 7.5) < 0.51

    # Coplanar preset: inner ring casts a real penumbra band peaked along Ring 2's midline.
    spec = ring_system.validate_system(ring_system.preset_spec("coplanar", 3))
    r2 = spec["rings"][1]
    ecl = ring_system.eclipse_context(spec, r2["id"])
    assert ecl is not None and len(ecl["casters"]) == 1
    w = float(r2["width_km"])
    L = float(r2["mapped_length_km"])
    mid = float(ring_system.eclipse_attenuation_at_day(0.0, 0.0, L, ecl, 0.0))
    rim = float(ring_system.eclipse_attenuation_at_day(0.0, 0.42 * w, L, ecl, 0.0))
    assert mid > 0.20 and rim < mid and rim > 0.05


def test_library_uses_all_three_saved_summaries_even_after_the_active_ring_changes(tmp_path):
    from world.world_collection import discovery_stats
    system = ring_system.validate_system(ring_system.preset_spec("coplanar"))
    ring_system.save_system(str(tmp_path), system)
    (tmp_path / "flat_world.json").write_text("{}")
    for i, ring in enumerate(system["rings"], 1):
        folder = tmp_path / "rings" / ring["id"]
        folder.mkdir(parents=True)
        summary = {"landmasses": [{"area_km2": 3e6}] * i + [{"area_km2": 60000}],
                   "planet": {"land_area_km2": 3e6 * i + 60000, "world_area_km2": 10e6 * i,
                              "highest_point_m": 2000 * i},
                   "peoples": {"capitals": i, "regional_centres": 2, "towns": 4, "realms": i},
                   "names": {"peoples": {str(n): f"People {n}" for n in range(i)}},
                   "flat_world": {"biome_shares": {"grass": .5, f"forest-{i}": .5}}}
        (folder / "world_summary.json").write_text(json.dumps(summary))
    card = flat_library.library_card(str(tmp_path))["ring_system"]
    assert [r["continents"] for r in card["rings"]] == [1, 2, 3]
    assert card["totals"] == {"continents": 6, "landmasses": 9, "islands": 3,
                              "land_area_km2": 18180000, "world_area_km2": 60000000,
                              "peoples": 6, "nations": 6, "cities": 24, "biomes": 4,
                              "highest_peak_m": 6000}
    assert discovery_stats(tmp_path) == {"continent_count": 6, "island_count": 3,
                                         "highest_peak_m": 6000, "land_fraction_pct": 30.3}
    ring_system.set_active_ring(str(tmp_path), "ring-3")
    assert ring_system.library_summary(str(tmp_path)) == card
    # A saved geography-only member contributes land. Population is unknown
    # until every member has built its settlements.
    member = tmp_path / "rings/ring-3/world_summary.json"
    saved = json.loads(member.read_text())
    del saved["peoples"]
    member.write_text(json.dumps(saved))
    geography = ring_system.library_summary(str(tmp_path))["totals"]
    assert geography["continents"] == 6
    assert not {"peoples", "nations", "cities"}.intersection(geography)
    (tmp_path / "rings/ring-2/world_summary.json").unlink()
    partial = ring_system.library_summary(str(tmp_path))
    assert partial["totals"] is None
    assert [row["built"] for row in partial["rings"]] == [True, False, True]
    assert partial["ring_names"] == card["ring_names"]
