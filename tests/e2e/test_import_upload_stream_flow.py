"""A map picture travels to the importer in chunks, never as one data URL.

IM-1 part A: the page slices the chosen File into 8 MB pieces, sends each
with its offset, says how far it has got, and commits the whole with its
size and SHA-256. A dropped piece is asked about and sent again, not the
whole file. The review and the build then name the upload; no request
carries the picture as base64.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e

RELIEF = Path(__file__).resolve().parents[2] / "docs" / "screenshots" / "world-relief.png"
CHUNK = 8 * 1024 * 1024


def _big_relief(path: Path) -> int:
    """The relief sheet at twice its size, stored uncompressed: about 12 MB,
    so it travels as two chunks."""
    with Image.open(RELIEF) as image:
        image.convert("RGB").resize((image.width * 2, image.height * 2)).save(path, compress_level=0)
    return path.stat().st_size


def test_a_map_uploads_in_chunks_resumes_a_dropped_one_and_builds_from_the_upload(atlas_page, tmp_path):
    source = tmp_path / "relief-large.png"
    size = _big_relief(source)
    assert size > CHUNK
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()

    # Every status line the import says while it works.
    page.evaluate("""() => {
      const status = document.getElementById('terrain-heightfield-status');
      window.__importSaid = [];
      new MutationObserver(() => window.__importSaid.push(status.textContent || ''))
        .observe(status, {childList: true, characterData: true, subtree: true});
    }""")
    chunks: list[tuple[str, str]] = []
    dropped = {"done": False}

    def chunk_route(route):
        offset = route.request.headers.get("x-upload-offset", "")
        if offset == "0" and not dropped["done"]:
            dropped["done"] = True
            chunks.append(("dropped", offset))
            route.abort("connectionreset")
            return
        chunks.append(("sent", offset))
        route.continue_()

    page.route("**/api/uploads/*/chunk", chunk_route)
    with page.expect_request("**/api/import-workshop/inspect", timeout=120_000) as inspected:
        page.locator("#terrain-heightfield-file").set_input_files(str(source))
    body = inspected.value.post_data_json
    assert body.get("upload_id") and not body.get("data_url"), sorted(body)
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    page.locator("[data-confirm-import]").wait_for(timeout=120_000)

    # One piece was dropped and sent again from the same offset; the rest
    # followed in order. Nothing was sent twice that arrived.
    assert chunks == [("dropped", "0"), ("sent", "0"), ("sent", str(CHUNK))], chunks
    # The one reset this journey caused on purpose is not a failure. Each
    # engine words an aborted request its own way (Chromium "ERR_CONNECTION_RESET",
    # macOS WebKit "Blocked by Web Inspector"), so the dropped piece is known by
    # its URL: exactly one chunk request may have failed.
    failures = atlas_page.failures
    dropped_rows = [row for row in failures.request_failures if "/chunk" in row]
    assert len(dropped_rows) == 1, failures.request_failures
    failures.request_failures.remove(dropped_rows[0])
    resets = [row for row in failures.console_errors
              if "CONNECTION_RESET" in row.upper() or "/chunk" in row]
    assert len(resets) <= 1, failures.console_errors
    for row in resets:
        failures.console_errors.remove(row)
    said = page.evaluate("window.__importSaid")
    assert any("Uploading relief-large.png" in line and "%" in line for line in said), said
    upload_id = body["upload_id"]
    status = page.request.get(f"{atlas_page.server.url}/api/uploads/{upload_id}").json()
    assert status["status"] == "committed" and status["offset"] == size

    # The picture the review shows is the upload itself.
    served = page.request.get(f"{atlas_page.server.url}/api/uploads/{upload_id}/file")
    assert served.ok and served.headers["content-type"].startswith("image/png")
    assert Image.open(io.BytesIO(served.body())).size == (2880, 1440)

    # The build names the upload; no base64 rides along.
    page.locator("[data-confirm-import]").click()
    page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": "upload-stream"}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
        "world_id": "upload-stream", "status": "queued", "kind": "generation",
        "logs": [], "log_from": 0, "log_total": 0, "progress": 0}))
    atlas_page.open_create_step("own-build")
    page.get_by_label("Name this world").fill("Chunked World")
    with page.expect_request("**/api/generate") as generate:
        page.locator("#btn-generate-full").click()
    terrain = generate.value.post_data_json["terrain_import"]
    assert terrain["upload_id"] == upload_id
    # Only the pictures the server drew (preview, land mask, placement) come
    # back, each far smaller than the source; never the source itself.
    assert not terrain.get("data_url") and not terrain.get("source_data_url")
    assert sum(len(value) for key, value in terrain.items()
               if key.endswith("data_url") and isinstance(value, str)) < size / 2
