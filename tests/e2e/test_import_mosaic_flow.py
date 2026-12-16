"""Two overlapping map files of one world: combined, placed automatically,
and read as a single map by the ordinary import."""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect

from tests.e2e.clipped_text import format_rows, scan
from tests.handdrawn_fixtures import paper_sheet_photos
from tests.test_import_mosaic import encode, relief_map
from tests.test_import_mosaic_paper import patterned_sheet_photo

pytestmark = pytest.mark.e2e

SHOTS = Path(os.environ.get("ATLAS_MOSAIC_SHOTS", "/tmp/mosaic-ui"))


def _sections(tmp_path):
    rgb, _land = relief_map()
    west, east = rgb[:, :900].copy(), rgb[:, 700:].copy()
    # A different survey mark at the same location on each sheet.
    west[300:340, 780:820] = [255, 0, 255]
    east[300:340, 80:120] = [0, 255, 0]
    paths = []
    for name, part in (("west-half.jpg", west), ("east-half.jpg", east)):
        path = tmp_path / name
        path.write_bytes(encode(part, "JPEG"))
        paths.append(path)
    return paths, rgb.shape


def test_two_overlapping_files_become_one_map(atlas_page, tmp_path, viewport):
    page = atlas_page.page
    SHOTS.mkdir(parents=True, exist_ok=True)
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    paths, shape = _sections(tmp_path)

    button = page.locator("#btn-import-mosaic")
    button.scroll_into_view_if_needed()
    with page.expect_response(lambda response: response.url.endswith("/api/import-workshop/mosaic") and response.request.post_data_json.get("step") == "match", timeout=60_000) as matched:
        with page.expect_file_chooser() as chooser:
            button.click()
        chooser.value.set_files([str(p) for p in paths])
    window = page.locator("#import-mosaic")
    expect(window).to_be_visible()
    match = matched.value.json()
    assert [p["matched"] for p in match["pairs"]] == [True]
    assert all(p["placed"] for p in match["placements"])
    pair = window.locator('[data-mosaic-pair="0-1"]')
    expect(pair).to_contain_text("matched")
    expect(window.locator("[data-mosaic-status]")).to_contain_text("sections were placed from where they overlap")
    expect(window.locator('[data-mosaic-method="matched"], [data-mosaic-method="anchor"]')).to_have_count(2)
    # applyMatch schedules the arrangement drawing on a browser frame. Observe
    # that frame and the decoded section pictures before capturing the canvas.
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    page.wait_for_function("""() => {
      const sections = importMosaicDomain.sections;
      const canvas = document.querySelector('[data-mosaic-canvas]');
      if (sections.length !== 2 || sections.some(section =>
          !section.image?.complete || !section.image.naturalWidth)) return false;
      if (!canvas?.width || !canvas.height) return false;
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      let opaque = 0;
      for (let i = 3; i < pixels.length; i += 4) if (pixels[i] > 200) opaque++;
      return opaque > canvas.width * canvas.height * .1;
    }""")
    page.screenshot(path=str(SHOTS / f"arrangement-{viewport['name']}.png"))

    # A nudge by hand, and back: the fine controls move the selected file.
    before = page.evaluate("importMosaicDomain.sections[0].transform.x")
    window.locator('[data-mosaic-nudge="right"]').click()
    assert page.evaluate("importMosaicDomain.sections[0].transform.x") == pytest.approx(before + 1)
    window.locator('[data-mosaic-nudge="left"]').click()
    assert page.evaluate("importMosaicDomain.sections[0].transform.x") == pytest.approx(before)

    # The first listed file should win even after another one is selected.
    window.locator('[data-mosaic-select="1"]').click()
    window.get_by_role("button", name="Move file up").click()
    expect(window.locator('[data-mosaic-select="0"]')).to_contain_text("east-half.jpg")
    expect(window.get_by_role("button", name="Move file up")).to_be_disabled()
    window.locator('[data-mosaic-select="1"]').click()
    expect(window.locator('[data-mosaic-blend][value="stack"]')).to_be_checked()
    page.wait_for_function("""() => {
      const canvas = document.querySelector('[data-mosaic-canvas]');
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      let green = 0, magenta = 0;
      for (let i = 0; i < pixels.length; i += 4) {
        if (pixels[i] < 15 && pixels[i+1] > 240 && pixels[i+2] < 15) green++;
        if (pixels[i] > 240 && pixels[i+1] < 15 && pixels[i+2] > 240) magenta++;
      }
      return green > 10 && magenta === 0;
    }""")

    with page.expect_response("**/api/import-workshop/mosaic", timeout=60_000) as built, \
            page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as inspected:
        window.locator("[data-mosaic-build]").click()
    combined = built.value.json()
    assert combined["name"] == "combined-map.png"
    with Image.open(io.BytesIO(base64.b64decode(combined["data_url"].split(",", 1)[1]))) as image:
        red, green, blue = image.convert("RGB").getpixel((800, 320))
    assert green > 240 and max(red, blue) < 15
    assert [s["name"] for s in combined["arrangement"]["sections"]] == ["east-half.jpg", "west-half.jpg"]
    review = inspected.value.json()
    expect(window).to_be_hidden()
    # One map, the size of the whole it was cut from.
    height, width = review["source"]["shape"]
    assert abs(height - shape[0]) <= 3 and abs(width - shape[1]) <= 3
    assert review["using_kind"] != "transparent-mask"
    assert [part["name"] for part in review["mosaic"]["sections"]] == ["east-half.jpg", "west-half.jpg"]
    assert 0.3 < review["after"]["land_share"] < 0.8

    panel = page.locator("#import-workshop")
    expect(panel.locator(".import-source-name")).to_contain_text("combined from 2 files")
    confirm = panel.locator("[data-confirm-import]")
    expect(confirm).to_be_visible(timeout=30_000)
    page.wait_for_function(
        "document.querySelector('[data-import-original]')?.naturalWidth > 0", timeout=30_000)
    panel.scroll_into_view_if_needed()
    page.screenshot(path=str(SHOTS / f"reading-{viewport['name']}.png"))
    assert page.evaluate("state.terrainImportUpload.mosaic.sections.length") == 2

    # The arrangement opens again from the review, with both files.
    panel.locator("[data-import-arrange]").click()
    expect(window).to_be_visible()
    expect(window.locator(".import-mosaic-item")).to_have_count(2)
    expect(window.locator('[data-mosaic-select="0"]')).to_contain_text("east-half.jpg")
    expect(window.locator('[data-mosaic-blend][value="stack"]')).to_be_checked()
    window.locator("[data-mosaic-close]").click()
    expect(window).to_be_hidden()
    confirm.click()
    expect(confirm).to_be_disabled()


def _detect(page, mode=None):
    """Run the trace window's coastline reading, optionally in another mode."""
    with page.expect_response("**/api/world-canvas/detect-outline", timeout=60_000) as answered:
        if mode:
            page.select_option("#import-coast-mode", mode)
        page.locator("#import-coast-run").click()
    return answered.value.json()


def test_photographed_paper_sheets_are_read_sheet_by_sheet_and_can_be_traced(
        atlas_page, tmp_path, viewport):
    """Tester (Delta V8): three photos of paper maps combined came back as
    three solid rectangles of land, and tracing them offered no way out.

    Each sheet is read as a single photographed sheet is: the table left out,
    the paper read as paper and the drawn line as the coast. The trace window
    reads the same way, in every Map reading but Transparency.
    """
    page = atlas_page.page
    SHOTS.mkdir(parents=True, exist_ok=True)
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    paths = []
    for photo in [patterned_sheet_photo(), *paper_sheet_photos()[1:]]:
        path = tmp_path / photo["name"]
        path.write_bytes(photo["jpeg"])
        paths.append(path)

    button = page.locator("#btn-import-mosaic")
    button.scroll_into_view_if_needed()
    with page.expect_response(lambda response: response.url.endswith("/api/import-workshop/mosaic") and response.request.post_data_json.get("step") == "match", timeout=60_000) as matched:
        with page.expect_file_chooser() as chooser:
            button.click()
        chooser.value.set_files([str(p) for p in paths])
    # Separate sheets share nothing to match: they are laid out by hand.
    assert not any(p["placed"] for p in matched.value.json()["placements"])
    window = page.locator("#import-mosaic")
    expect(window).to_be_visible()
    expect(window.locator("[data-mosaic-trim]")).to_be_checked()
    # Display copies remove the cloth, while the uploaded source and source-pixel
    # dimensions remain available for matching and saved arrangements.
    assert page.evaluate("""() => importMosaicDomain.sections.every(section => {
      const canvas = document.createElement('canvas');
      canvas.width = section.image.naturalWidth; canvas.height = section.image.naturalHeight;
      const context = canvas.getContext('2d'); context.drawImage(section.image, 0, 0);
      // The source travels as an upload (IM-1), the display copy as a picture.
      return /^[a-f0-9]{32}$/.test(section.upload_id || '') && section.paper_sheet
        && context.getImageData(0, 0, 1, 1).data[3] === 0;
    })""")
    window.locator("[data-mosaic-grid] summary").click()
    window.locator("[data-mosaic-grid-rows]").fill("1")
    window.locator("[data-mosaic-grid-columns]").fill("3")
    window.locator("[data-mosaic-grid-apply]").click()
    expect(window.locator('[data-mosaic-method="grid"]')).to_have_count(3)
    page.screenshot(path=str(SHOTS / f"paper-sheets-arrangement-{viewport['name']}.png"))
    # The margins choice now names the table too, and every word of it shows.
    expect(window.locator("label:has([data-mosaic-trim])")).to_contain_text("the table around paper")
    clipped = [row for row in scan(page) if "mosaic" in row["selector"] or "table around" in row["text"]]
    assert not clipped, format_rows(clipped)
    with page.expect_response("**/api/import-workshop/mosaic", timeout=60_000) as built, \
            page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as inspected:
        window.locator("[data-mosaic-build]").click()
    assert all(part.get("paper_sheet") for part in built.value.json()["arrangement"]["sections"])
    review = inspected.value.json()
    expect(window).to_be_hidden()
    # Before: read as brightness, 63% of the picture land -- every sheet solid.
    assert review["detected"]["reading"] == "drawn-outline"
    assert review["detected"]["sheets"] == 3
    assert review["using_kind"] == "land-water"
    assert 0.06 < review["after"]["land_share"] < 0.16
    assert review["after"]["landmasses"] == 7

    panel = page.locator("#import-workshop")
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    expect(panel.locator(".import-source-name")).to_contain_text("combined from 3 files")
    expect(panel).to_contain_text("Drawn outline map")
    expect(panel).to_contain_text("Each of the 3 sheets was read on its own")
    page.wait_for_function(
        "document.querySelector('[data-world-placement]')?.naturalWidth > 0", timeout=30_000)
    panel.scroll_into_view_if_needed()
    page.screenshot(path=str(SHOTS / f"paper-sheets-review-{viewport['name']}.png"))

    # Inspect the reading: the drawn regions, ready to swap, as for one sheet.
    page.locator(".import-preview-actions [data-import-zoom]").click()
    page.locator("#import-viewer-region-tools").wait_for(state="visible", timeout=30_000)
    assert page.locator("#import-viewer-reading").inner_text() == "Read as a drawn outline map"
    assert page.locator("#import-viewer-fix-regions").get_attribute("aria-pressed") == "true"
    page.locator("#import-viewer-close").click()
    page.locator("#import-viewer").wait_for(state="hidden")

    # Tracing is offered, and its coastline reading sees each sheet.
    trace = panel.locator(".import-preview-actions [data-import-trace]")
    expect(trace).to_be_visible()
    expect(trace).to_have_text("Trace the coastline yourself")
    with page.expect_response("**/api/world-canvas/detect-outline", timeout=60_000) as opened:
        trace.click()
        page.locator("#import-viewer").wait_for(state="visible", timeout=30_000)
    auto = opened.value.json()
    # Before: the transparency was read as the coastline -- 97% land.
    assert auto["method"] == "drawn-outline", auto
    assert auto["land_share"] < 0.16
    assert "combined-map.png" in page.locator("#import-viewer-title").inner_text()
    expect(page.locator("#import-coast-panel")).to_contain_text("Each of the 3 sheets")
    line = _detect(page, "line-art")
    assert line["method"] == "line-art" and line["land_share"] < 0.2
    drawn = _detect(page, "drawn-outline")
    assert drawn["method"] == "drawn-outline"
    assert abs(drawn["land_share"] - auto["land_share"]) < 0.005
    page.screenshot(path=str(SHOTS / f"paper-sheets-trace-{viewport['name']}.png"))
    use = page.locator("#import-viewer-apply")
    expect(use).to_have_text("Use detected coastline")
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as traced:
        use.click()
    corrected = traced.value.json()
    assert corrected["mosaic"]["gaps"] == "unknown"
    assert corrected["mosaic"]["known_share"] < .9
    assert abs(corrected["after"]["land_share"] - review["after"]["land_share"]) < 0.03
    page.locator("#import-viewer-close").click()
    page.locator("#import-viewer").wait_for(state="hidden")
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    expect(panel).to_contain_text("Hand-traced coastline in use")
    panel.locator("[data-confirm-import]").click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
