"""Phase 6.2 — the packaged smoke checks, exercised against the source server.

Every native artifact is opened by ``desktop/build/smoke_frozen_app.py``
before it ships. This suite runs the same verification functions against
``studio.create_server`` on an ephemeral loopback port with an isolated,
non-ASCII data root, so the checks themselves are proven before a build ever
exists -- and then checks that the release path actually reaches them.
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
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(data_root))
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


def _context_in(tmp_path):
    """A release context whose asset directory is a scratch one."""
    import dataclasses
    from desktop.build import release_orchestrator as orchestrator
    return dataclasses.replace(
        orchestrator.release_context(),
        release_dir=tmp_path, asset_dir=tmp_path / "assets")


def test_the_release_path_opens_every_artifact_it_builds(monkeypatch, tmp_path):
    """A build that produces a file of the right name is not a build that runs.

    The hosted matrix used to open each native artifact and drive it. The
    release now happens on the machine that builds it, so the step moved into
    the orchestrator -- and a step that exists but is never reached is the
    failure this guards, so the phase is run with its subprocesses faked out
    and asked what it tried to launch.
    """
    from desktop.build import release_orchestrator as orchestrator

    reached = []
    monkeypatch.setattr(orchestrator, "validate_source_checkout",
                        lambda *a, **k: "0" * 40)
    monkeypatch.setattr(orchestrator, "ensure_release_state",
                        lambda *a, **k: None)
    monkeypatch.setattr(orchestrator, "stage_assets",
                        lambda ctx, paths, **k: list(paths))
    monkeypatch.setattr(orchestrator, "smoke_current_platform",
                        lambda ctx, runner: reached.append(ctx))

    # A scratch tree standing in for the checkout, so the test never writes
    # an artifact-shaped file into a real dist directory.
    monkeypatch.setattr(orchestrator, "ROOT", tmp_path)
    installers = tmp_path / "desktop" / "dist" / "installers"
    installers.mkdir(parents=True)
    names = orchestrator.current_platform_asset_names(
        orchestrator.APP_VERSION, portable=False)
    for name in names:
        (installers / name).write_bytes(b"artifact")

    class FakeRunner:
        dry_run = False

        def run(self, command, **kwargs):
            return None

    orchestrator.build_current_platform(
        _context_in(tmp_path), FakeRunner(),
        portable=False, skip_freeze=True, upload=False)

    assert reached, "the release built an artifact without ever opening it"


def test_the_packaged_smoke_runs_the_frozen_binary_and_keeps_the_library(
        monkeypatch, tmp_path):
    """What the step actually launches, and why it passes --keep-data."""
    from desktop.build import release_orchestrator as orchestrator

    launched = []

    class FakeRunner:
        dry_run = False

        def run(self, command, **kwargs):
            argv = [str(part) for part in command]
            launched.append(argv)
            keep = Path(argv[argv.index("--keep-data") + 1])
            (keep / "worlds" / "world_x").mkdir(parents=True)
            (keep / "worlds" / "world_x" / "world.json").write_text("{}")

    monkeypatch.setattr(orchestrator, "frozen_executable",
                        lambda: tmp_path / "CartoVox")
    orchestrator.smoke_current_platform(_context_in(tmp_path), FakeRunner())

    (argv,) = launched
    assert argv[1].endswith("smoke_frozen_app.py")
    assert argv[argv.index("--executable") + 1] == str(tmp_path / "CartoVox")
    assert "--keep-data" in argv, (
        "without --keep-data nothing proves the world library outlives the app")


def test_a_smoke_that_loses_the_world_library_fails_the_release(monkeypatch,
                                                                tmp_path):
    """The half of the uninstall check that survived the move.

    The Windows job installed silently, smoked, uninstalled, then looked for a
    `world.json`. There is no uninstaller to drive here, but the part that
    mattered -- that a user's library is still there afterwards -- is the same
    assertion, and it has to be able to fail.
    """
    from desktop.build import release_orchestrator as orchestrator

    class SilentRunner:
        dry_run = False

        def run(self, command, **kwargs):
            return None  # a smoke that writes nothing

    monkeypatch.setattr(orchestrator, "frozen_executable",
                        lambda: tmp_path / "CartoVox")
    with pytest.raises(orchestrator.ReleaseError, match="world library"):
        orchestrator.smoke_current_platform(_context_in(tmp_path), SilentRunner())


def test_the_frozen_binary_is_found_where_each_platform_writes_it(monkeypatch):
    """PyInstaller writes a different shape per platform, and the smoke needs
    the executable rather than the bundle around it."""
    from desktop.build import release_orchestrator as orchestrator

    for platform_name, tail in (
            ("darwin", ("CartoVox.app", "Contents", "MacOS", "CartoVox")),
            ("win32", ("CartoVox", "CartoVox.exe")),
            ("linux", ("CartoVox", "CartoVox"))):
        monkeypatch.setattr(orchestrator.sys, "platform", platform_name)
        assert orchestrator.frozen_executable().parts[-len(tail):] == tail


def test_the_portable_build_opens_the_archive_it_ships():
    """The portable bundle is smoked from the extracted archive rather than
    the build tree, which is the stronger of the two: it is the bytes a user
    downloads. That check lives in the build script, not the orchestrator."""
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts" / "build_linux_portable.sh").read_text(
        encoding="utf-8")
    assert "smoke_frozen_app.py" in script
    assert "check-runtime.sh" in script, (
        "nothing checks the bundle's Qt platform plugin can resolve its "
        "libraries, which is how Linux launches fail silently")
    assert "tar -xzf" in script and "$BUNDLE/CartoVox/CartoVox" in script
