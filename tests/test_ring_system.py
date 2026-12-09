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


def test_presets_carry_expected_k7_roles_and_helios_gimbal():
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
        "name": "Helios Cluster",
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
    assert validated["name"] == "Helios Cluster"
    assert [r["name"] for r in validated["rings"]] == ["Inner Dawn", "Outer Dusk"]
    assert [r["detail"] for r in validated["rings"]] == ["sketch", "quick"]
    assert all(r["settings"]["ring_light_source"] == "orbital" for r in validated["rings"])
    assert validated["rings"][0]["seed"] != validated["rings"][1]["seed"]
    # Phase 2 seams exist and are inert in Phase 1.
    assert ring_system.shared_story_context(validated)["enabled"] is False
    assert ring_system.eclipse_context(validated, "alpha") is None
    assert ring_system.orbital_season_context(validated, "alpha") is None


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

    # Switch active ring to ring-1 via PATCH /api/worlds/<id>/ring-system.
    sw = dispatch_world_mutation_route("PATCH", f"/api/worlds/{world_id}/ring-system",
                                       body={"active_ring_id": "ring-1"}, worlds_root=str(worlds_root))
    assert sw.status == 200
    assert sw.body["ring_system"]["active_ring_id"] == "ring-1"
    assert sw.body["flat_world"]["sheet_km"][0] == 10000.0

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
