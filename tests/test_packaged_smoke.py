"""Phase 6.2 — the packaged smoke checks, exercised against the source server.

The four native artifacts run ``desktop/build/smoke_frozen_app.py`` in CI.
This suite runs the same verification functions against ``studio.create_server``
on an ephemeral loopback port with an isolated, non-ASCII data root, so the
checks themselves are proven before a build ever exists.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from desktop.build import smoke_frozen_app as smoke


@pytest.fixture
def source_server(tmp_path, monkeypatch):
    data_root = smoke.make_data_root(tmp_path)
    monkeypatch.setenv("ATLAS_STUDIO_DATA_DIR", str(data_root))
    world_dir = smoke.prepare_fixture_world(data_root)
    from world.manager import rebuild_index
    rebuild_index()
    import studio

    server, port = studio.create_server(0, "127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", data_root, world_dir
    finally:
        server.shutdown()
        server.server_close()


def test_non_ascii_data_root_and_optional_long_path(tmp_path):
    root = smoke.make_data_root(tmp_path)
    assert root.is_dir()
    assert root.name == smoke.NON_ASCII_DATA_DIRNAME
    long = smoke.make_data_root(tmp_path / "long", long_path=True)
    assert long.is_dir() and len(str(long)) >= 270


def test_source_server_passes_every_packaged_check(source_server):
    base_url, data_root, world_dir = source_server
    from desktop.version import APP_VERSION

    result = smoke.run_verifications(
        base_url, smoke.ROOT / "web", data_root, world_dir, APP_VERSION)
    assert result["app_info"]["version"] == APP_VERSION
    journeys = result["journeys"]
    assert journeys["views"] > 0 and journeys["available_views"] > 0
    assert journeys["places"] > 0
    assert journeys["backup_bytes"] > 0
    smoke.verify_library_survives(world_dir)


def test_version_mismatch_and_missing_fixture_are_refused(source_server):
    base_url, data_root, world_dir = source_server
    with pytest.raises(RuntimeError, match="does not match"):
        smoke.verify_health_version_and_data_root(base_url, data_root, "0.0.0")
    html = smoke.verify_runtime_assets(base_url, smoke.ROOT / "web")
    with pytest.raises(RuntimeError, match="not in the library"):
        smoke.verify_fixture_journeys(base_url, html, world_id="world_missing")
    (world_dir / "world_data.npz").unlink()
    with pytest.raises(RuntimeError, match="lost world_data.npz"):
        smoke.verify_library_survives(world_dir)


def test_workflows_run_the_packaged_smoke_for_every_artifact():
    root = Path(__file__).resolve().parents[1]
    desktop = (root / ".github" / "workflows" / "build-desktop.yml").read_text(
        encoding="utf-8")
    portable = (root / ".github" / "workflows" / "build-linux-portable.yml"
                ).read_text(encoding="utf-8")
    assert desktop.count("smoke_frozen_app.py") >= 3   # macOS, Windows, Linux
    assert portable.count("smoke_frozen_app.py") >= 1  # portable bundle
    assert "--keep-data" in desktop
    assert "world.json" in desktop  # library survives uninstall check
