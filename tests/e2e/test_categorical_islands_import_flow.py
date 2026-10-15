"""Resolvable islands and ocean straits survive the confirmed import upload."""
import base64
import io
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from e2e.test_v082_flow import open_create
from test_import_categorical_islands import categorical_archipelago

pytestmark = pytest.mark.e2e


def _mask(url):
    data = base64.b64decode(url.split(",", 1)[1])
    return np.asarray(Image.open(io.BytesIO(data)).convert("L")) > 127


def test_categorical_islands_are_reviewed_confirmed_and_prepared(atlas_page, tmp_path):
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    shots = Path(os.environ.get("CARTOVOX_ISLAND_COAST_SHOTS", str(tmp_path)))
    shots.mkdir(parents=True, exist_ok=True)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    raw, _truth = categorical_archipelago()
    with page.expect_response("**/api/import-workshop/inspect") as inspected:
        page.locator("#terrain-heightfield-file").set_input_files({
            "name": "blue-white-islands.png", "mimeType": "image/png", "buffer": raw})
    review = inspected.value.json()
    page.wait_for_function("document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    assert review["using_kind"] == "land-water"
    assert review["interpretation"]["categorical_coastline"]
    warning = page.locator("#import-workshop .workshop-warn").filter(
        has_text="No rivers were inferred")
    expect(warning).to_be_visible()

    # Whole planet or a region is decided on its own page.
    atlas_page.open_create_step("placement")
    if not page.locator('[data-import-extent][value="planet"]').is_checked():
        with page.expect_response("**/api/import-workshop/inspect") as whole:
            page.locator('[data-import-extent][value="planet"]').check()
        review = whole.value.json()
        page.wait_for_function("document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    land = _mask(review["land_mask_data_url"])
    assert land[81, 460:630].all(), "thin authored island was removed as ink"
    assert land[151:155, 351:354].all(), "small authored island disappeared"
    assert not land[110:300, 182].any(), "ocean strait was repaired as a river"
    assert not land[100:102, 320:322].any(), "the explicit small-artifact cutoff was ignored"
    page.screenshot(path=str(shots / f"categorical-review-{atlas_page.viewport['name']}.png"))

    atlas_page.open_create_step("review")
    page.locator("[data-confirm-import]").click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator("[data-import-continue]").click()
    expect(page.locator("#create-stage-build")).to_be_visible()
    page.route("**/api/generate", lambda route: route.fulfill(
        json={"world_id": "categorical-islands-browser"}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
        "kind": "generation", "world_id": "categorical-islands-browser",
        "status": "queued", "progress": 0, "logs": [], "log_from": 0, "log_total": 0}))
    with page.expect_request("**/api/generate") as request:
        page.locator("#btn-generate-full").click()
        page.locator("#text-input-value").fill("The Island Strait")
        page.get_by_role("button", name="Build world", exact=True).click()
    upload = request.value.post_data_json["terrain_import"]
    assert upload["interpretation"]["confirmed"] is True
    assert upload["interpretation"]["requested_kind"] == "auto"

    # Inspect the production preparation of the exact browser upload. Only the
    # final expensive world simulation is mocked in this journey.
    from studio_routes.jobs import _terrain_upload
    prepared = _terrain_upload(upload, str(tmp_path / "prepared"))
    prepared_land = np.asarray(Image.open(io.BytesIO(prepared["bytes"])).convert("RGB"))[..., 0] == 255
    np.testing.assert_array_equal(prepared_land, land)
    report = prepared["preparation"]["report"]
    assert report["map_rivers"]["count"] == 0
    assert report["map_rivers"]["ambiguous_water_cells"] > 0
    # Aspect-placement advice belongs only to the review; the river decision
    # itself must survive the generation adapter exactly.
    river_notes = lambda result: [note for note in result["interpretation"]["warnings"]
                                 if note.startswith("Narrow blue water")]
    assert river_notes(report) == river_notes(review)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    # An accepted trace is a new binary coastline. Its water boundaries must
    # not be joined again by raster river inference after the author applies it.
    page.locator("#btn-work-elsewhere").click()
    atlas_page.open_create_step("review")
    page.locator(".import-preview-actions [data-import-trace]").click()
    page.locator("#import-viewer-auto-trace").click()
    expect(page.locator("#import-viewer-status")).to_contain_text("Auto-traced")
    with page.expect_response("**/api/import-workshop/inspect") as traced:
        page.locator("#import-viewer-apply").click()
    traced_review = traced.value.json()
    page.wait_for_function("document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    assert traced_review["map_rivers"]["mode"] == "water"
    assert traced_review["map_rivers"]["enabled"] is False
    assert traced_review["sea_level"] == 0.5
    assert page.evaluate("state.terrainImportUpload.interpretation.import_rivers") == "water"
    traced_land = _mask(traced_review["land_mask_data_url"])
    rows, columns = traced_land.shape
    assert traced_land[round(152 * rows / 600), round(352 * columns / 900)]
    assert traced_land[round(81 * rows / 600), round(550 * columns / 900)]
    assert not traced_land[round(200 * rows / 600), round(182 * columns / 900)]
    page.screenshot(path=str(shots / f"categorical-traced-{atlas_page.viewport['name']}.png"))
