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
from desktop.version import APP_DISPLAY_NAME
from installer_fixtures import verification_run
from scripts import verify_installer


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
    assert journeys["cell_inspected"] is True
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


def test_every_artifact_verification_runs_the_packaged_smoke(tmp_path, monkeypatch):
    """Something still runs these checks against something a user installs.

    For a long time exactly one thing did: the hosted `Build desktop
    installers` workflow, three times, plus the portable job once. Neither
    `desktop/build/build.py` nor `release_orchestrator.py` ever called
    `smoke_frozen_app.py`, so when the workflow was deleted the checks above
    kept passing against the source server while no shipped artifact was
    opened by anybody.

    The question is therefore not whether the script exists. Each artifact's
    verification is started here for real with the machine faked out, and
    what it tried to execute is read back -- the same way
    `tests/test_e2e_shard.py` reads back the shards the runner starts.
    """
    for kind, installed in (
        ("macos", f"{APP_DISPLAY_NAME}.app/Contents/MacOS/{APP_DISPLAY_NAME}"),
        ("windows", f"atlas-install-check/{APP_DISPLAY_NAME}.exe"),
        ("linux", f"package/opt/cartovox/{APP_DISPLAY_NAME}"),
        ("portable", f"{APP_DISPLAY_NAME}/{APP_DISPLAY_NAME}"),
    ):
        with monkeypatch.context() as patch:
            _report, shell = verification_run(kind, tmp_path / kind, patch)

        smoked = shell.ran("smoke_frozen_app.py")
        assert len(smoked) == 1, f"the {kind} artifact was not smoke-tested"
        executable = smoked[0][smoked[0].index("--executable") + 1]
        assert executable.endswith(installed.replace("/", os.sep)), (
            f"the {kind} smoke ran against {executable}, not the copy a user "
            f"installs")


def test_the_two_artifacts_a_user_installs_prove_their_library_survives(
    tmp_path, monkeypatch
):
    """`--keep-data` exists so the worlds can be looked for afterwards.

    On macOS that is shutdown; on Windows it is the uninstaller, which is the
    one with a person behind it. Removing CartoVox must not remove an
    author's worlds, and an uninstaller that takes the library with it has to
    fail the build that produced it.
    """
    for kind in ("macos", "windows"):
        with monkeypatch.context() as patch:
            _report, shell = verification_run(kind, tmp_path / kind, patch)
        smoked = shell.ran("smoke_frozen_app.py")[0]
        assert "--keep-data" in smoked, (
            f"the {kind} smoke threw its library away, so nothing could check "
            f"that it survived")

    with monkeypatch.context() as patch:
        with pytest.raises(verify_installer.VerificationError,
                           match="removed the world library"):
            verification_run("windows", tmp_path / "hostile", patch,
                             uninstall_keeps_library=False)


def test_the_fixture_builds_when_the_smoke_is_run_as_a_script(tmp_path):
    """The way the installer verifier actually invokes it.

    Under pytest the checkout is already importable, so `prepare_fixture_world`
    only had to add `tests/` for the fixture builder -- and that is the only
    way this had ever been exercised. Run as a script, `sys.path[0]` is
    `desktop/build/`, the checkout is on the path nowhere, and the builder's
    own `from world.biomes import ...` raised ModuleNotFoundError. Every
    artifact verification failed at the smoke, on every platform.

    So this runs it the way `verify_installer.run_packaged_smoke` does: a
    fresh interpreter, no inherited path, cwd somewhere else entirely.
    """
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "desktop" / "build" / \
        "smoke_frozen_app.py"
    environment = dict(os.environ)
    # A stray PYTHONPATH would hide the failure this guards against.
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-c",
         "import runpy, sys; "
         f"sys.argv = ['smoke', '--executable', {str(tmp_path / 'absent')!r}]; "
         f"mod = runpy.run_path({str(script)!r}); "
         "mod['prepare_fixture_world'](sys.argv and __import__('pathlib')"
         f".Path({str(tmp_path / 'data')!r}))"],
        cwd=tmp_path, env=environment, capture_output=True, text=True)

    assert "ModuleNotFoundError" not in result.stderr, (
        "the packaged smoke cannot import the checkout when run as a script, "
        f"so every installer verification fails at it:\n{result.stderr[-800:]}")
    assert result.returncode == 0, result.stderr[-800:]
    assert (tmp_path / "data" / "worlds").is_dir()
