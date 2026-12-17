"""D-5: the import door asks what the author wants from their map."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageFilter

pytestmark = pytest.mark.e2e


def _heightmap(path):
    """A continent with some texture to it, which the reader takes for heights
    (a smooth ramp reads as a flat mask)."""
    rows = np.linspace(-1.0, 1.0, 180)[:, None]
    cols = np.linspace(-1.0, 1.0, 360)[None, :]
    shape = np.exp(-((cols + 0.3) ** 2 + rows ** 2) / 0.12)
    grain = np.asarray(Image.fromarray(
        (np.random.default_rng(3).normal(0.0, 1.0, (180, 360)) * 40 + 128)
        .clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3)), dtype=float)
    grain = (grain - grain.mean()) / grain.std()
    tone = np.clip(0.3 + 0.6 * shape + 0.05 * grain, 0.0, 1.0)
    Image.fromarray(np.rint(tone * 255).astype(np.uint8), "L").save(path)
    return path


def test_the_author_chooses_to_keep_their_heights_and_the_choice_travels(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="Generate a world").click()
    page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#terrain-heightfield-file").set_input_files(_heightmap(tmp_path / "heights.png"))
    page.locator("[data-confirm-import]").wait_for(timeout=30_000)

    # What the author wants from the map is asked on its Details page.
    atlas_page.open_create_step("details")
    field = page.locator("[data-import-outcome-field]")
    field.scroll_into_view_if_needed()
    assert field.locator("legend").inner_text() == "What do you want from this map?"
    choices = field.locator(".import-outcome-choice")
    assert choices.count() == 4
    # A picture of heights has heights to keep, and is not a project file.
    project = field.locator('input[value="project"]')
    assert project.is_disabled()
    assert "project file" in field.locator(".import-outcome-choice.is-unavailable").inner_text()
    assert page.evaluate("state.terrainImportUpload.interpretation.outcome") == "reconstruct"

    atlas_page.open_create_step("review")
    page.locator("[data-confirm-import]").click()
    # Confirming opens the next page and Build is one click on; the details
    # and their answers are a step back.
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    atlas_page.open_create_step("details")
    field.locator(".import-outcome-choice", has_text="Keep my land and heights as they are").click()
    page.wait_for_function(
        "() => state.terrainImportUpload.interpretation.outcome === 'as_supplied'")
    # Choosing leaves the preview as it was, so the confirmation stands.
    assert page.evaluate("state.terrainImportUpload.interpretation.confirmed")
    assert "is-selected" in (field.locator(".import-outcome-choice", has_text="Keep my land")
                             .get_attribute("class") or "")

    # The server takes the choice and records it as the settings it stands for.
    # Since 956c1dcf5 (IM-1 chunked uploads) the picture lives on the server
    # under an upload id; the request names it the way the import door does.
    report = page.evaluate("""async () => {
      const upload = state.terrainImportUpload;
      const source = upload.upload_id ? {upload_id: upload.upload_id} : {data_url: upload.data_url};
      const response = await fetch('/api/import-workshop/inspect', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...source, filename: upload.name})});
      return (await response.json()).outcomes.map(row => [row.id, row.available]);
    }""")
    assert report == [["reconstruct", True], ["as_supplied", True], ["picture", True],
                      ["project", False]]
