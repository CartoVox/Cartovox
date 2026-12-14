"""KT-1 regression tests: Rebuild settings, checkpoints, restore and 409 copy on
flat, ring, multi-ring and planet+ring worlds."""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import io
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from studio_routes.registry import dispatch_job_route, dispatch_world_action_route
from world import flat_world, terrain_snapshot, world_reproduction
from world.config import CONFIG
from world.jobs import JobHandle
from world.manager import get_world, register_world, worlds_dir
from world.manifest import ensure_manifest, load_manifest, record_revision


class _DummyHandle:
    """Synchronous stand-in for JobHandle in route-level tests."""

    def __init__(self) -> None:
        self.logs: list[str] = []
        self.completed: tuple | None = None
        self.failed: tuple | None = None

    def log(self, line: str) -> None:
        self.logs.append(str(line))

    def progress(self, _fraction: float, _label: object) -> None:
        pass

    def cancel(self) -> None:
        pass

    def protect(self, _note: str) -> None:
        pass

    def update(self, **_kwargs) -> None:
        pass

    def complete(self, step: object, **kwargs) -> None:
        self.completed = (str(step), kwargs)

    def fail(self, exc: BaseException, step: object = None, **_kwargs) -> None:
        self.failed = (exc, step)


def _sync_context(worlds_root: str) -> tuple[dict, list]:
    launched: list = []

    def launch(job):
        launched.append(job)
        return {"status": "started", "world_id": job.world_id, **(job.started_response or {})}, 202

    return {"launch": launch, "worlds_root": lambda: worlds_root}, launched


def _sha256_arrays(world_dir: Path) -> tuple[str, str]:
    with np.load(world_dir / "world_data.npz", allow_pickle=False) as saved:
        elev = hashlib.sha256(np.ascontiguousarray(saved["elevation"]).tobytes()).hexdigest()
        land = hashlib.sha256(np.ascontiguousarray(saved["land"]).tobytes()).hexdigest()
    return elev, land


@pytest.fixture(scope="module")
def built_ringworld(tmp_path_factory) -> Path:
    """One tiny ringworld (air field) built once per module and copied per test."""
    root = tmp_path_factory.mktemp("kt1_ring_base")
    out = root / "ring-base"
    cfg = dataclasses.replace(
        CONFIG,
        seed=4242,
        world_shape="flat",
        flat_edge="ring",
        flat_outline="rectangle",
        flat_width_km=12000.0,
        flat_height_km=3000.0,
        ring_air_holder="field",
        width=180,
        height=90,
        out_dir=str(out),
    )
    flat_world.build(cfg)
    ensure_manifest(str(out), world_id="ring-base", seed=4242, name="Sahra-Akhet",
                    preset="balanced", project_status="completed")
    record_revision(str(out), kind="generation", label="Initial generation",
                    resolved_config=dataclasses.asdict(cfg))
    return out


def _copy_ring(built_ringworld: Path, tmp_path: Path, name: str = "ring-one") -> tuple[str, Path]:
    dest = tmp_path / name
    shutil.copytree(built_ringworld, dest)
    # Keep out_dir inside world_config.json pointed at this test copy
    cfg_path = dest / "world_config.json"
    saved = json.loads(cfg_path.read_text(encoding="utf-8"))
    saved["out_dir"] = str(dest)
    cfg_path.write_text(json.dumps(saved), encoding="utf-8")
    manifest = load_manifest(str(dest)) or {}
    manifest["id"] = name
    (dest / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    return str(tmp_path), dest


def test_ringworld_keep_terrain_only_preserves_elevation_and_land_with_sculpt(built_ringworld, tmp_path, monkeypatch):
    root, ring_dir = _copy_ring(built_ringworld, tmp_path)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("world.manager.worlds_dir", lambda: root)
    ctx, launched = _sync_context(root)

    # First press a Sculpt mark and rebuild so we prove baked flat_sculpt marks do not double-apply
    rev0 = load_manifest(str(ring_dir))["active_revision"]
    resp = dispatch_job_route(
        "/api/worlds/ring-one/flat-sculpt",
        body={"append": True, "active_revision": rev0,
              "marks": [{"mode": "raise", "x_km": 0.0, "y_km": 0.0, "radius_km": 500.0, "amount_m": 600.0}]},
        worlds_root=root, context=ctx,
    )
    assert resp.status == 202
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None

    before_hashes = _sha256_arrays(ring_dir)
    rev1 = load_manifest(str(ring_dir))["active_revision"]
    assert get_world("ring-one")["rebuild_preservation"]["mode"] == "recipe"

    # Keep terrain only via exact UI route
    resp = dispatch_job_route(
        "/api/worlds/ring-one/terrain-foundation",
        body={"action": "keep", "active_revision": rev1, "preserve_world": False},
        worlds_root=root, context=ctx,
    )
    assert resp.status == 202, resp.body
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None

    assert _sha256_arrays(ring_dir) == before_hashes
    record = get_world("ring-one")
    assert record["rebuild_preservation"]["mode"] == "terrain"
    overrides = json.loads((ring_dir / "overrides.json").read_text(encoding="utf-8"))
    assert len(overrides["flat_sculpt"]) == 1
    assert terrain_snapshot.baked(overrides["flat_sculpt"][0])

    # A second rebuild with no new sculpt keeps elevation & land byte-identical (no double sculpt)
    saved_cfg = json.loads((ring_dir / "world_config.json").read_text(encoding="utf-8"))
    from world.config import load_saved_config
    cfg, _ = load_saved_config(saved_cfg)
    flat_world.build(dataclasses.replace(cfg, out_dir=str(ring_dir)))
    assert _sha256_arrays(ring_dir) == before_hashes


def test_ringworld_keep_world_features_holds_and_refuses_edits_then_restores(built_ringworld, tmp_path, monkeypatch):
    root, ring_dir = _copy_ring(built_ringworld, tmp_path)
    monkeypatch.setattr("world.manager.worlds_dir", lambda: root)
    ctx, launched = _sync_context(root)

    before_hashes = _sha256_arrays(ring_dir)
    lore_before = (ring_dir / "world_lore.json").read_bytes()
    rev0 = load_manifest(str(ring_dir))["active_revision"]

    resp = dispatch_job_route(
        "/api/worlds/ring-one/terrain-foundation",
        body={"action": "keep", "active_revision": rev0, "preserve_world": True},
        worlds_root=root, context=ctx,
    )
    assert resp.status == 202, resp.body
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None

    assert get_world("ring-one")["rebuild_preservation"]["mode"] == "world"
    assert _sha256_arrays(ring_dir) == before_hashes
    assert (ring_dir / "world_lore.json").read_bytes() == lore_before
    marker = json.loads((ring_dir / world_reproduction.MARKER).read_text(encoding="utf-8"))
    assert marker["enabled"] is True and "redrawn_with" in marker

    # Portable rebuild-map pack + unpack works on flat/ring worlds too
    packed = world_reproduction.pack(str(ring_dir))
    unpacked = world_reproduction.unpack(packed)
    assert "flat_world.npz" in unpacked and "world_data.npz" in unpacked

    # Held world refuses sculpt, climate-apply, resimulate, civilisation, generated-lore, nation-tongues
    rev_held = load_manifest(str(ring_dir))["active_revision"]
    for path, body in (
        ("/api/worlds/ring-one/flat-sculpt",
         {"append": True, "active_revision": rev_held,
          "marks": [{"mode": "raise", "x_km": 0.0, "y_km": 0.0, "radius_km": 300.0, "amount_m": 200.0}]}),
        ("/api/worlds/ring-one/climate-apply", {"changes": {"global_mean_precip_mm": 1200}}),
        ("/api/worlds/ring-one/resimulate", {"overrides": {"custom_pois": []}}),
        ("/api/worlds/ring-one/civilisation", {"civilisation": "sparse"}),
        ("/api/worlds/ring-one/generated-lore", {"mode": "none"}),
        ("/api/worlds/ring-one/nation-tongues", {}),
    ):
        refused = dispatch_job_route(path, body=body, worlds_root=root, context=ctx)
        assert refused.status == 409 and refused.body.get("reason") == "held_world", (path, refused.status, refused.body)

    # Checkpoint succeeds on a ringworld
    cp = dispatch_world_action_route(
        "/api/worlds/ring-one/checkpoint",
        body={"label": "Before restore"},
        worlds_root=root,
    )
    assert cp.status == 200, cp.body
    assert cp.body["revision"]["kind"] == "checkpoint"

    # Restore pre_terrain_foundation revision brings back recipe mode
    revisions = load_manifest(str(ring_dir))["revisions"]
    pre = next(row["id"] for row in revisions if row["kind"] == "pre_terrain_foundation")
    rest = dispatch_job_route(
        f"/api/worlds/ring-one/revisions/{pre}/restore",
        body={}, worlds_root=root, context=ctx,
    )
    assert rest.status == 202, rest.body
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None
    assert get_world("ring-one")["rebuild_preservation"]["mode"] == "recipe"


def test_ringworld_plate_map_inspect_and_apply(built_ringworld, tmp_path, monkeypatch):
    root, ring_dir = _copy_ring(built_ringworld, tmp_path)
    monkeypatch.setattr("world.manager.worlds_dir", lambda: root)
    ctx, launched = _sync_context(root)

    before_hashes = _sha256_arrays(ring_dir)
    rev = load_manifest(str(ring_dir))["active_revision"]
    img = Image.new("RGB", (180, 90), "red")
    img.paste("blue", (90, 0, 180, 90))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    inspected = dispatch_job_route(
        "/api/worlds/ring-one/terrain-foundation",
        body={"action": "inspect", "active_revision": rev, "name": "plates.png",
              "format": "plate-colors", "data_url": data_url},
        worlds_root=root, context=ctx,
    )
    assert inspected.status == 200, inspected.body
    assert inspected.body["report"]["plate_count"] == 2
    assert inspected.body["preview_data_url"].startswith("data:image/png;base64,")

    applied = dispatch_job_route(
        "/api/worlds/ring-one/terrain-foundation",
        body={"action": "apply", "active_revision": rev, "name": "plates.png",
              "format": "plate-colors", "data_url": data_url},
        worlds_root=root, context=ctx,
    )
    assert applied.status == 202, applied.body
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None
    assert _sha256_arrays(ring_dir) == before_hashes
    with np.load(ring_dir / "world_data.npz", allow_pickle=False) as saved:
        assert set(np.unique(saved["plate_id"]).tolist()) == {0, 1}


def test_planet_ring_system_terrain_foundation_routes_both_bodies(built_ringworld, tmp_path, monkeypatch):
    """Planet+ring: root active_revision matches GET /api/worlds/{id} for both
    bodies; planet delegates to ResimulateSpec(world_dir=planet/, system_root=root)
    and ring runs flat terrain-foundation on rings/ring-1/."""
    from world.ring_system import SYSTEM_FILE

    root = tmp_path
    sys_dir = root / "paired-world"
    ring_dir = sys_dir / "rings" / "ring-1"
    planet_dir = sys_dir / "rings" / "planet"
    shutil.copytree(built_ringworld, ring_dir)
    shutil.copytree(built_ringworld, sys_dir, dirs_exist_ok=True)
    # Prepare planet subfolder (globe archive + config + manifest with DIFFERENT active_revision from root)
    planet_dir.mkdir(parents=True)
    elev = np.tile(np.linspace(-2000, 3000, 32, dtype=np.float32), (16, 1))
    land = elev > 0
    np.savez_compressed(planet_dir / "world_data.npz", elevation=elev, land=land)
    planet_cfg = dataclasses.replace(CONFIG, seed=555, width=32, height=16, out_dir=str(planet_dir))
    (planet_dir / "world_config.json").write_text(json.dumps(dataclasses.asdict(planet_cfg)), encoding="utf-8")
    ensure_manifest(str(planet_dir), world_id="planet", seed=555, name="Paired Planet", project_status="completed")
    record_revision(str(planet_dir), kind="generation", resolved_config=dataclasses.asdict(planet_cfg))

    # Point ring config at ring_dir
    rcfg = json.loads((ring_dir / "world_config.json").read_text(encoding="utf-8"))
    rcfg["out_dir"] = str(ring_dir)
    (ring_dir / "world_config.json").write_text(json.dumps(rcfg), encoding="utf-8")
    ensure_manifest(str(sys_dir), world_id="paired-world", seed=4242, name="Paired", project_status="completed")
    record_revision(str(sys_dir), kind="generation", resolved_config=rcfg)
    record_revision(str(sys_dir), kind="checkpoint", label="Root bump", resolved_config=rcfg)

    from world.ring_system import validate_system
    system = validate_system({
        "system_mode": "planet_ring",
        "habitat_mode": "orbit",
        "name": "Paired",
        "seed": 4242,
        "planet": {"name": "Gaia", "seed": 555},
        "rings": [{"name": "Halo", "seed": 4242, "radius_km": 18000.0, "width_km": 3000.0}],
    })
    system["active_ring_id"] = system["rings"][0]["id"]
    (sys_dir / SYSTEM_FILE).write_text(json.dumps(system), encoding="utf-8")
    monkeypatch.setattr("world.manager.worlds_dir", lambda: str(root))
    ctx, launched = _sync_context(str(root))

    root_rev = load_manifest(str(sys_dir))["active_revision"]
    planet_rev = load_manifest(str(planet_dir))["active_revision"]
    assert root_rev != planet_rev  # proves the old planet_ring revision mismatch bug

    # 1. Ring sheet active -> keeps terrain on rings/ring-1 with byte-identical hashes
    ring_before = _sha256_arrays(ring_dir)
    resp = dispatch_job_route(
        "/api/worlds/paired-world/terrain-foundation",
        body={"action": "keep", "active_revision": root_rev, "preserve_world": False, "ring": "ring-1"},
        worlds_root=str(root), context=ctx,
    )
    assert resp.status == 202, resp.body
    handle = _DummyHandle()
    launched.pop().runner(handle)
    assert handle.failed is None and handle.completed is not None
    assert _sha256_arrays(ring_dir) == ring_before
    assert get_world("paired-world", ring_id="ring-1")["rebuild_preservation"]["mode"] == "terrain"

    # 2. Planet body active -> accepts ROOT active_revision and targets planet/ (not root!)
    root_rev2 = load_manifest(str(sys_dir))["active_revision"]
    captured_specs = []
    monkeypatch.setattr(
        "world.world_update_job_runners.run_resimulate",
        lambda _handle, spec: captured_specs.append(spec),
    )
    resp = dispatch_job_route(
        "/api/worlds/paired-world/terrain-foundation",
        body={"action": "keep", "active_revision": root_rev2, "preserve_world": False, "ring": "planet"},
        worlds_root=str(root), context=ctx,
    )
    assert resp.status == 202, resp.body
    launched.pop().runner(_DummyHandle())
    assert len(captured_specs) == 1
    spec = captured_specs[0]
    assert os.path.realpath(spec.world_dir) == os.path.realpath(str(planet_dir))
    assert os.path.realpath(spec.system_root) == os.path.realpath(str(sys_dir))

    # 3. Ring system reseed & version-update refuse plainly with action-named copy
    for path, action in (
        ("/api/worlds/paired-world/reseed", "Reseeding"),
        ("/api/worlds/paired-world/version-update", "Version update"),
    ):
        refused = dispatch_job_route(path, body={}, worlds_root=str(root), context=ctx)
        assert refused.status == 409, (path, refused.status, refused.body)
        assert refused.body["error"] == f"{action} is not available on this kind of world yet."
        assert "not on a flat world" not in refused.body["error"].lower()
        assert "experimental" not in refused.body["error"].lower()


def test_unsupported_flat_routes_name_action_and_never_say_not_on_flat_world(built_ringworld, tmp_path):
    root, _ring_dir = _copy_ring(built_ringworld, tmp_path)
    ctx, _ = _sync_context(root)

    refused = dispatch_job_route("/api/worlds/ring-one/upgrade-resolution", body={}, worlds_root=root, context=ctx)
    assert refused.status == 409
    assert refused.body["error"] == "Full-resolution rebuild is not available on this kind of world yet."
    assert refused.body["i18n"]["error"]["key"] == "{action} is not available on this kind of world yet."
    assert "not on a flat world" not in refused.body["error"].lower()
    assert "experimental" not in refused.body["error"].lower()

    sculpt_refused = dispatch_job_route(
        "/api/worlds/ring-one/resimulate",
        body={"overrides": {"elevation_nudges": [{"mode": "plate_motion", "lat": 0, "lon": 0}]}},
        worlds_root=root, context=ctx,
    )
    assert sculpt_refused.status == 409
    assert sculpt_refused.body["error"] == "This Sculpt edit is not available on this kind of world yet."
    assert sculpt_refused.body["i18n"]["error"]["key"] == "This Sculpt edit is not available on this kind of world yet."
