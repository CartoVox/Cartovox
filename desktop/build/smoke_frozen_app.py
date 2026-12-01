#!/usr/bin/env python3
"""Start a frozen CartoVox runtime and verify it as an installed product.

The smoke checks (Phase 6.2 / 10.2 packaged smoke) run against the executable
exactly as an author would launch it, with an isolated data root:

* local server/bridge health, bundled web assets, app version, offline
  startup, writable data root, and clean shutdown;
* the compact professionalization fixture opened through the real routes:
  map catalog, exact saved-cell inspection, Travel places, Campaign,
  Chronicle, Compendium, a project backup, and a GeoJSON export;
* the world library survives the process exiting, and a non-ASCII data
  path (with an optional Windows long path) is honoured.

The same verification functions run against the source server in
``tests/test_packaged_smoke.py`` so the checks themselves are exercised on
every platform in CI before the four native artifacts run them.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[2]
# The native startup budget is 45 seconds. Allow process launch overhead too.
SMOKE_STARTUP_TIMEOUT_SECONDS = 50.0
urlopen = build_opener(ProxyHandler({})).open
STARTED_RE = re.compile(r"CartoVox started at (http://127\.0\.0\.1:\d+)")
SESSION_TOKEN_RE = re.compile(
    br'<meta name="atlas-session-token" content="([^"]+)">'
)
RUNTIME_ASSETS = {
    "coastline-detection.js": "application/javascript; charset=utf-8",
    "dashboard-shell.js": "application/javascript; charset=utf-8",
    "interaction-state.css": "text/css; charset=utf-8",
    "interaction-state.js": "application/javascript; charset=utf-8",
    "layout-presets.js": "application/javascript; charset=utf-8",
    "vendor/marked.min.js": "application/javascript; charset=utf-8",
    "vendor/three.min.js": "application/javascript; charset=utf-8",
    "vendor/atlas-editor.min.js": "application/javascript; charset=utf-8",
    "vendor/fonts/Archivo-Variable.ttf": "font/ttf",
    "vendor/fonts/Archivo-Variable.woff2": "font/woff2",
    "vendor/fonts/DMMono-Regular.woff2": "font/woff2",
}
#: The line the server worker logs at startup (desktop/lifecycle.py).
TRANSPORT_KERNEL_LOG_RE = re.compile(r"Moisture transport kernel: (.+)")
TRANSPORT_LIBRARY_NAMES = ("libcartovox_transport.dylib", "cartovox_transport.dll",
                           "libcartovox_transport.so")
FIXTURE_WORLD_ID = "world_professionalization"
# A folder name that is not ASCII on purpose: worlds must open from it.
NON_ASCII_DATA_DIRNAME = "CartoVox Stüdio — 世界 ✓"


def _start_url(log_path: Path) -> str | None:
    if not log_path.is_file():
        return None
    match = STARTED_RE.search(log_path.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def wait_for_start_url(
    process: subprocess.Popen,
    log_path: Path,
    timeout: float,
) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        url = _start_url(log_path)
        if url:
            return url
        return_code = process.poll()
        if return_code is not None:
            raise RuntimeError(
                f"Frozen CartoVox exited before startup (status {return_code})"
            )
        time.sleep(0.1)
    raise TimeoutError(f"Frozen CartoVox did not start within {timeout:.1f}s")


#: The window key the frozen app was started with. An installed build
#: serves its interface and its API only to its own window (studio.py), so
#: the smoke test presents the key the window would on every request.
WINDOW_KEY = ""


def fetch_asset(base_url: str, relative: str) -> tuple[bytes, str]:
    target = f"{base_url}/{relative}"
    if WINDOW_KEY:
        target = Request(target, headers={"X-CartoVox-Window": WINDOW_KEY})
    with urlopen(target, timeout=5) as response:
        return response.read(), response.headers.get("Content-Type", "")


def expected_asset(relative: str, source: bytes) -> tuple:
    """What a runtime may serve for one file: the source, or -- from an
    installed build's sealed pack -- its comment-stripped form."""
    try:
        from desktop.build.web_minify import minify_asset
    except ImportError:
        return (source,)
    return (source, minify_asset(relative, source))


def fetch_json(base_url: str, relative: str, *, token: str | None = None,
               body: dict | None = None, timeout: float = 15.0) -> dict:
    data = None
    headers = {"X-CartoVox-Window": WINDOW_KEY} if WINDOW_KEY else {}
    method = "GET"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
        if token:
            headers["X-Atlas-Session"] = token
    request = Request(f"{base_url}/{relative}", data=data, headers=headers,
                      method=method)
    with urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        if not content_type.startswith("application/json"):
            raise RuntimeError(
                f"{relative} answered {content_type!r}, not JSON")
        return json.loads(response.read())


def session_token(html: bytes) -> str:
    match = SESSION_TOKEN_RE.search(html)
    if not match or match.group(1) == b"__ATLAS_SESSION_TOKEN__":
        raise RuntimeError("Frozen dashboard did not receive a session token")
    return match.group(1).decode("utf-8")


def verify_checklist_endpoint(base_url: str, html: bytes) -> None:
    """Exercise the authenticated POST route used by the native Setup guide."""
    payload = fetch_json(base_url, "api/creation-checklist",
                         token=session_token(html), timeout=10.0, body={
                             "path": "", "purpose": "", "preset": "balanced",
                             "values": {}, "quick": False, "atlas": False,
                             "atlas_options": {}, "visited": []})
    if not isinstance(payload.get("steps"), list) or not payload["steps"]:
        raise RuntimeError("Frozen setup-guide endpoint returned no steps")
    if not isinstance(payload.get("preflight"), dict):
        raise RuntimeError("Frozen setup-guide endpoint returned no preflight")


def verify_legal_endpoint(base_url: str, source_root: Path) -> None:
    """Prove the packaged build carries the licence it was distributed under.

    `GET /api/legal` reads EULA.md and THIRD-PARTY-NOTICES.md through
    `world.paths.resource_path`. A frozen build that dropped them from the
    bundle would still start, and would show a tester an empty licence gate --
    so the packaged smoke test asks for both, requires each to be a full
    document with a version, and checks that the default document is the
    agreement itself. Byte equality with the checkout is enforced earlier, at
    build time, by `verify_frozen_licence_documents`.
    """
    for key, filename in (("eula", "EULA.md"),
                          ("third-party-notices", "THIRD-PARTY-NOTICES.md")):
        payload = fetch_json(base_url, f"api/legal?document={key}", timeout=10.0)
        text = payload.get("text")
        if not isinstance(text, str) or len(text) < 1000:
            raise RuntimeError(f"Frozen build served no {filename}")
        if not payload.get("version") or not payload.get("effective_date"):
            raise RuntimeError(f"Frozen build served {filename} without a version")

    source = source_root / "EULA.md"
    if not source.is_file():
        raise RuntimeError("EULA.md is missing from the source checkout")
    if "End User License Agreement" not in fetch_json(
            base_url, "api/legal", timeout=10.0)["text"]:
        raise RuntimeError("Frozen build served the wrong licence document")


def verify_runtime_assets(base_url: str, source_web: Path) -> bytes:
    html, content_type = fetch_asset(base_url, "")
    if content_type != "text/html; charset=utf-8":
        raise RuntimeError(f"Unexpected dashboard content type: {content_type!r}")
    if b"<title>CartoVox</title>" not in html:
        raise RuntimeError("Frozen dashboard did not serve the CartoVox shell")

    for relative, expected_type in RUNTIME_ASSETS.items():
        payload, content_type = fetch_asset(base_url, relative)
        if content_type != expected_type:
            raise RuntimeError(
                f"Unexpected {relative} content type: {content_type!r}"
            )
        source = source_web / relative
        if payload not in expected_asset(relative, source.read_bytes()):
            raise RuntimeError(f"Frozen runtime changed {relative}")

    verify_checklist_endpoint(base_url, html)
    verify_legal_endpoint(base_url, source_web.parent)
    # Exercise the packaged OpenCV extension, not just its Python import.
    outline = fetch_json(base_url, "api/world-canvas/detect-outline",
                         token=session_token(html), timeout=10.0, body={
                             "data_url": "data:image/png;base64,"
                             "iVBORw0KGgoAAAANSUhEUgAAACAAAAAQCAAAAABSayKFAAAAG0lE"
                             "QVR4nGNgGHjACGP8xyHBRMgEpmGhYDAAAJULARC6HRyIAAAAAElFTkSuQmCC",
                             "options": {"mode": "light-land"}})
    if (outline.get("land_regions") != 1 or outline.get("width") != 1024
            or not 0.2 < outline.get("land_share", 0) < 0.3
            or not outline.get("mask_data_url", "").startswith("data:image/png;base64,")):
        raise RuntimeError("Frozen coastline detection returned an invalid land mask")
    return html


def verify_health_version_and_data_root(base_url: str, data_root: Path,
                                        expected_version: str | None) -> dict:
    """Server health, app version, close safety, and a writable data root."""
    health = fetch_json(base_url, "api/health")
    if health.get("status") != "ok":
        raise RuntimeError(f"Health endpoint answered {health!r}")
    info = fetch_json(base_url, "api/app-info")
    history = fetch_json(base_url, "api/release-notes")
    if not any(note.get("version") == info.get("version")
               and note.get("body") for note in history.get("releases", [])):
        raise RuntimeError("Bundled release notes are missing for the running version")
    if expected_version and info.get("version") != expected_version:
        raise RuntimeError(
            f"App version {info.get('version')!r} does not match "
            f"{expected_version!r}")
    state = fetch_json(base_url, "api/app-state")
    if state.get("safe_to_close") is not True:
        raise RuntimeError("A fresh runtime reported unsafe-to-close state")
    worlds_dir = data_root / "worlds"
    if not worlds_dir.is_dir():
        raise RuntimeError(f"Data root {data_root} has no worlds folder")
    probe = worlds_dir / ".smoke-write-probe"
    probe.write_text("writable", encoding="utf-8")
    probe.unlink()
    storage = fetch_json(base_url, "api/storage")
    if "worlds" not in storage or "disk" not in storage:
        raise RuntimeError("Storage report is incomplete")
    return info


def bundled_transport_kernel(executable: Path) -> Path | None:
    """The transport kernel this frozen build carries, if it compiled one."""
    executable = Path(executable)
    if executable.parent.name == "MacOS":
        roots = [executable.parents[1] / "Frameworks", executable.parents[1] / "Resources"]
    else:
        roots = [executable.parent / "_internal"]
    for root in roots:
        for name in TRANSPORT_LIBRARY_NAMES:
            path = root / "native" / "atlas_transport" / name
            if path.is_file():
                return path
    return None


def verify_transport_kernel_loaded(executable: Path, log_dir: Path) -> str | None:
    """A frozen app that carries the transport kernel must load it.

    The server worker logs once at startup whether it can use the kernel. A
    library without its entry points, or one the platform refuses to load,
    would otherwise ship as dead weight and every world would take the slower
    path without a word.
    """
    library = bundled_transport_kernel(executable)
    if library is None:
        return None
    reports = []
    for log in sorted(Path(log_dir).glob("*.log")):
        reports += TRANSPORT_KERNEL_LOG_RE.findall(
            log.read_text(encoding="utf-8", errors="replace"))
    if not reports:
        raise RuntimeError(
            f"The frozen app carries {library.name} but never said whether it loaded it")
    if not reports[-1].startswith("loaded"):
        raise RuntimeError(
            f"The frozen app carries {library.name} but did not load it: {reports[-1]}")
    if "threaded" not in reports[-1]:
        raise RuntimeError(
            f"The frozen app carries {library.name} but did not load its threaded "
            f"entry points: {reports[-1]}")
    return reports[-1]


def verify_offline(base_url: str) -> None:
    """No route the dashboard loads may reach outside the loopback origin."""
    for relative in ("", "app.js", "dashboard-shell.js"):
        payload, _content_type = fetch_asset(base_url, relative)
        text = payload.decode("utf-8", errors="replace")
        for match in re.finditer(r"https?://[^\s\"'<>)]+", text):
            url = match.group(0)
            if url.startswith(("http://127.0.0.1", "http://localhost")):
                continue
            # Documentation links and the update feed are allowed as text;
            # what is forbidden is a runtime asset fetched from the network.
            if re.search(r"\.(js|css|woff2?|ttf|png|svg)(\?|$)", url):
                raise RuntimeError(f"{relative} loads a remote asset: {url}")


def verify_fixture_journeys(base_url: str, html: bytes,
                            world_id: str = FIXTURE_WORLD_ID) -> dict:
    """Open the compact fixture through the same routes the dashboard uses."""
    token = session_token(html)
    worlds = fetch_json(base_url, "api/worlds")
    ids = {row.get("id") for row in worlds.get("worlds", [])}
    if world_id not in ids:
        raise RuntimeError(f"Fixture world {world_id} is not in the library")
    # This first full record starts the map stack on a cold installation.
    # Under Rosetta its imports alone can exceed the usual 15-second read limit.
    detail = fetch_json(base_url, f"api/worlds/{world_id}", timeout=40.0)
    if detail.get("id") != world_id:
        raise RuntimeError("World detail did not return the fixture")
    catalog = fetch_json(base_url, f"api/worlds/{world_id}/maps")
    views = catalog.get("views") or []
    if not views:
        raise RuntimeError("Map catalog returned no views")
    available = [row for row in views if row.get("available")]
    if not available:
        raise RuntimeError("Map catalog has no available view")
    # This runs against the installed Windows executable too. Previous
    # packaged checks did not exercise the cell route that users reported.
    for _ in range(2):
        cell = fetch_json(
            base_url, f"api/worlds/{world_id}/cell?lat=10.27&lon=29.40")
        if (cell.get("coordinates", {}).get("latitude") != 10.27
                or not isinstance(cell.get("surface", {}).get("elevation_m"),
                                  (int, float))):
            raise RuntimeError("Saved-cell inspection returned no cell data")
    places = fetch_json(base_url, f"api/worlds/{world_id}/travel/places")
    if not places.get("places"):
        raise RuntimeError("Travel returned no places")
    campaigns = fetch_json(base_url, f"api/worlds/{world_id}/campaigns")
    if "campaigns" not in campaigns:
        raise RuntimeError("Campaign route answered without campaigns")
    chronicle = fetch_json(base_url, f"api/worlds/{world_id}/historical-map")
    if not isinstance(chronicle, dict):
        raise RuntimeError("Chronicle route answered without a document")
    codex = fetch_json(base_url, f"api/worlds/{world_id}/lore-map")
    if not isinstance(codex, dict):
        raise RuntimeError("Compendium/lore route answered without a document")
    backup, content_type = fetch_asset(
        base_url, f"api/worlds/{world_id}/export/project_backup")
    if content_type != "application/zip":
        raise RuntimeError(f"Project backup answered {content_type!r}")
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        names = set(archive.namelist())
    if "atlas-project.json" not in names or not any(
            name.startswith("project/") for name in names):
        raise RuntimeError("Project backup archive is malformed")
    geojson, content_type = fetch_asset(
        base_url, f"api/worlds/{world_id}/export/geojson")
    if not content_type.startswith("application/geo+json"):
        raise RuntimeError(f"GeoJSON export answered {content_type!r}")
    plate, content_type = fetch_asset(
        base_url, f"api/worlds/{world_id}/file/plates/00-world-unlabelled.png")
    if content_type != "image/png" or not plate.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("A WebP plate was not handed out as PNG")
    preview = fetch_json(
        base_url, "api/storage/cleanup/preview", token=token,
        body={"categories": ["derived_cache"]})
    if "entry_count" not in preview:
        raise RuntimeError("Storage cleanup preview is incomplete")
    return {"views": len(views), "available_views": len(available),
            "cell_inspected": True,
            "places": len(places["places"]), "backup_bytes": len(backup)}


def prepare_fixture_world(data_root: Path) -> Path:
    """Write the compact fixture into the data root before the app starts."""
    # The fixture builder lives under `tests/` and imports `world` on the way
    # in, so both have to be importable. Under pytest the checkout is already
    # on the path and only `tests/` is missing; run as a script -- which is
    # how the installer verifier runs it -- `sys.path[0]` is this file's own
    # directory and neither is there.
    for entry in (ROOT / "tests", ROOT):
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    from professionalization_world import build_professionalization_world
    from world.manifest import read_json, record_revision

    worlds = data_root / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    world_dir = build_professionalization_world(worlds, world_id=FIXTURE_WORLD_ID)
    # Plates are kept as lossless WebP (world/sheet_files.py). One is, here,
    # so the packaged app shows it can read WebP and hand it out as PNG.
    from PIL import Image
    from world.sheet_files import save_sheet
    companion = world_dir / "plates" / "00-world-unlabelled.png"
    with Image.open(companion) as image:
        save_sheet(image, str(companion.with_suffix(".webp")))
    companion.unlink()
    config = read_json(str(world_dir / "world_config.json"), {})
    record_revision(str(world_dir), kind="generate",
                    label="Packaged smoke fixture", resolved_config=config)
    return world_dir


def verify_library_survives(world_dir: Path) -> None:
    for name in ("world.json", "world_data.npz", "world_summary.json"):
        if not (world_dir / name).is_file():
            raise RuntimeError(f"World library lost {name} across shutdown")


def make_data_root(parent: Path, *, long_path: bool = False) -> Path:
    root = parent / NON_ASCII_DATA_DIRNAME
    if long_path:
        # Past the historical 260-character Windows limit, which the frozen
        # app must tolerate when long paths are enabled on the host.
        while len(str(root)) < 270:
            root = root / "deeply-nested-library-folder-for-long-path-smoke"
    root.mkdir(parents=True, exist_ok=True)
    return root


def run_verifications(base_url: str, source_web: Path, data_root: Path,
                      world_dir: Path | None,
                      expected_version: str | None) -> dict:
    """Every check that a live runtime must pass, source or frozen."""
    html = verify_runtime_assets(base_url, source_web)
    info = verify_health_version_and_data_root(
        base_url, data_root, expected_version)
    verify_offline(base_url)
    journeys = verify_fixture_journeys(base_url, html) if world_dir else {}
    return {"app_info": info, "journeys": journeys}


def smoke_frozen_app(
    executable: Path,
    source_web: Path = ROOT / "web",
    timeout: float = SMOKE_STARTUP_TIMEOUT_SECONDS,
    *,
    keep_data: Path | None = None,
    long_path: bool = False,
    expected_version: str | None = None,
) -> str:
    executable = executable.resolve()
    source_web = source_web.resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"Frozen executable not found: {executable}")
    if not source_web.is_dir():
        raise FileNotFoundError(f"Dashboard source not found: {source_web}")
    if expected_version is None:
        try:
            from desktop.version import APP_VERSION
            expected_version = APP_VERSION
        except Exception:  # noqa: BLE001 - the version file is optional here
            expected_version = None

    temporary = None
    if keep_data is None:
        temporary = tempfile.TemporaryDirectory(prefix="atlas-frozen-smoke-")
        parent = Path(temporary.name)
    else:
        parent = Path(keep_data)
        parent.mkdir(parents=True, exist_ok=True)
    try:
        state = parent / "state"
        state.mkdir(parents=True, exist_ok=True)
        data_root = make_data_root(parent, long_path=long_path)
        world_dir = prepare_fixture_world(data_root)
        environment = os.environ.copy()
        global WINDOW_KEY
        import secrets
        WINDOW_KEY = secrets.token_urlsafe(18)
        environment.update(
            {
                "CARTOVOX_WINDOW_KEY": WINDOW_KEY,
                "CARTOVOX_DATA_DIR": str(data_root),
                "CARTOVOX_DESKTOP_SMOKE_SECONDS": str(max(5.0, timeout)),
                "MPLCONFIGDIR": str(state / "matplotlib"),
            }
        )
        process = subprocess.Popen(
            [str(executable)],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            log_path = data_root / "logs" / "cartovox.log"
            base_url = wait_for_start_url(process, log_path, timeout)
            run_verifications(base_url, source_web, data_root, world_dir,
                              expected_version)
            verify_transport_kernel_loaded(executable, log_path.parent)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    status = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise RuntimeError(
                        "Frozen CartoVox did not shut down cleanly on SIGTERM")
            else:
                status = process.returncode
        # A clean shutdown exits 0 (smoke mode) or by the terminate signal.
        if status not in (0, -15, 143, 15, 0xC000013A & 0xFFFFFFFF, 1):
            raise RuntimeError(
                f"Frozen CartoVox exited with status {status}")
        verify_library_survives(world_dir)
        return base_url
    finally:
        if temporary is not None:
            temporary.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--source-web", type=Path, default=ROOT / "web")
    parser.add_argument("--timeout", type=float, default=SMOKE_STARTUP_TIMEOUT_SECONDS)
    parser.add_argument("--keep-data", type=Path, default=None,
                        help="place the smoke data root here and keep it, so "
                             "an uninstall/update step can prove the library "
                             "survived")
    parser.add_argument("--long-path", action="store_true",
                        help="nest the data root past 260 characters "
                             "(Windows long-path hosts only)")
    args = parser.parse_args()

    base_url = smoke_frozen_app(
        args.executable, args.source_web, args.timeout,
        keep_data=args.keep_data, long_path=args.long_path)
    print(
        "Frozen CartoVox served matching local assets, reported a healthy "
        f"bridge and version, opened the compact fixture, exported a backup, "
        f"and shut down cleanly from {base_url}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
