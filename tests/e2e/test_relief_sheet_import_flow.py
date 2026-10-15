"""A cropped relief map keeps its terrain through the single-file workshop."""

import io
import os
from pathlib import Path

import pytest
from PIL import Image

from tests.e2e.test_v082_flow import open_create
from tests.test_import_mosaic import relief_map

pytestmark = pytest.mark.e2e


def test_cropped_relief_is_not_offered_as_a_sheet_of_paper(atlas_page, tmp_path):
    page = open_create(atlas_page)
    rgb, _ = relief_map(1200, 800, seed=11)
    stream = io.BytesIO()
    Image.fromarray(rgb[:400, :600]).save(stream, format="PNG")
    with page.expect_response("**/api/import-workshop/inspect", timeout=90000) as pending:
        page.locator("#terrain-heightfield-file").set_input_files({
            "name": "cropped-relief.png", "mimeType": "image/png", "buffer": stream.getvalue()})
    review = pending.value.json()
    assert review["source"]["frame"] is None
    assert review["source"]["shape"] == review["source"]["working_shape"] == [400, 600]
    assert not any(row["what"] == "Sheet" for row in review["report"]["transformed"])
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    assert not page.locator("[data-import-crop-frame]").is_visible()
    shots = Path(os.environ.get("CARTOVOX_HANDDRAWN_SHOTS") or tmp_path)
    shots.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shots / "cropped-relief-workshop.png"))
    page.locator("[data-confirm-import]").click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert page.locator("#btn-generate-full").is_enabled()
