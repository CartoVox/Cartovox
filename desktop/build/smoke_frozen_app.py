#!/usr/bin/env python3
"""Start a frozen Atlas Studio runtime and verify its local offline assets."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
STARTED_RE = re.compile(r"Atlas Studio started at (http://127\.0\.0\.1:\d+)")
SESSION_TOKEN_RE = re.compile(
    br'<meta name="atlas-session-token" content="([^"]+)">'
)
RUNTIME_ASSETS = {
    "dashboard-shell.js": "application/javascript; charset=utf-8",
    "interaction-state.css": "text/css; charset=utf-8",
    "interaction-state.js": "application/javascript; charset=utf-8",
    "layout-presets.js": "application/javascript; charset=utf-8",
    "vendor/marked.min.js": "application/javascript; charset=utf-8",
    "vendor/three.min.js": "application/javascript; charset=utf-8",
    "vendor/fonts/Inter-Variable.ttf": "font/ttf",
}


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
                f"Frozen Atlas Studio exited before startup (status {return_code})"
            )
        time.sleep(0.1)
    raise TimeoutError(f"Frozen Atlas Studio did not start within {timeout:.1f}s")


def fetch_asset(base_url: str, relative: str) -> tuple[bytes, str]:
    with urlopen(f"{base_url}/{relative}", timeout=5) as response:
        return response.read(), response.headers.get("Content-Type", "")


def verify_checklist_endpoint(base_url: str, html: bytes) -> None:
    """Exercise the authenticated POST route used by the native Setup guide."""
    match = SESSION_TOKEN_RE.search(html)
    if not match or match.group(1) == b"__ATLAS_SESSION_TOKEN__":
        raise RuntimeError("Frozen dashboard did not receive a session token")
    request = Request(
        f"{base_url}/api/creation-checklist",
        data=json.dumps({
            "path": "",
            "purpose": "",
            "preset": "balanced",
            "values": {},
            "quick": False,
            "atlas": False,
            "atlas_options": {},
            "visited": [],
        }).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Atlas-Session": match.group(1).decode("utf-8"),
        },
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        content_type = response.headers.get("Content-Type", "")
        payload = json.loads(response.read())
    if content_type != "application/json; charset=utf-8":
        raise RuntimeError(
            f"Unexpected setup-guide content type: {content_type!r}"
        )
    if not isinstance(payload.get("steps"), list) or not payload["steps"]:
        raise RuntimeError("Frozen setup-guide endpoint returned no steps")
    if not isinstance(payload.get("preflight"), dict):
        raise RuntimeError("Frozen setup-guide endpoint returned no preflight")


def verify_runtime_assets(base_url: str, source_web: Path) -> None:
    html, content_type = fetch_asset(base_url, "")
    if content_type != "text/html; charset=utf-8":
        raise RuntimeError(f"Unexpected dashboard content type: {content_type!r}")
    if b"<title>Atlas Studio</title>" not in html:
        raise RuntimeError("Frozen dashboard did not serve the Atlas Studio shell")

    for relative, expected_type in RUNTIME_ASSETS.items():
        payload, content_type = fetch_asset(base_url, relative)
        if content_type != expected_type:
            raise RuntimeError(
                f"Unexpected {relative} content type: {content_type!r}"
            )
        source = source_web / relative
        if payload != source.read_bytes():
            raise RuntimeError(f"Frozen runtime changed {relative}")

    verify_checklist_endpoint(base_url, html)


def smoke_frozen_app(
    executable: Path,
    source_web: Path = ROOT / "web",
    timeout: float = 20.0,
) -> str:
    executable = executable.resolve()
    source_web = source_web.resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"Frozen executable not found: {executable}")
    if not source_web.is_dir():
        raise FileNotFoundError(f"Dashboard source not found: {source_web}")

    with tempfile.TemporaryDirectory(prefix="atlas-frozen-smoke-") as temporary:
        state = Path(temporary)
        environment = os.environ.copy()
        environment.update(
            {
                "ATLAS_STUDIO_DATA_DIR": str(state / "data"),
                "ATLAS_STUDIO_BETA_GATE": "0",
                "ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS": str(max(5.0, timeout)),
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
            log_path = state / "data" / "logs" / "atlas-studio.log"
            base_url = wait_for_start_url(process, log_path, timeout)
            verify_runtime_assets(base_url, source_web)
            return base_url
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--source-web", type=Path, default=ROOT / "web")
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()

    base_url = smoke_frozen_app(args.executable, args.source_web, args.timeout)
    print(
        "Frozen Atlas Studio served matching local HTML, JavaScript, and font "
        f"assets from {base_url}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
