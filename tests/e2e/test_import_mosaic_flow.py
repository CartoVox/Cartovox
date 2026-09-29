"""Two overlapping map files of one world: combined, placed automatically,
and read as a single map by the ordinary import."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.test_import_mosaic import encode, relief_map

pytestmark = pytest.mark.e2e

SHOTS = Path(os.environ.get("ATLAS_MOSAIC_SHOTS", "/tmp/mosaic-ui"))


def _sections(tmp_path):
    rgb, _land = relief_map()
    west, east = rgb[:, :900], rgb[:, 700:]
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
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    paths, shape = _sections(tmp_path)

    button = page.locator("#btn-import-mosaic")
    button.scroll_into_view_if_needed()
    with page.expect_response("**/api/import-workshop/mosaic", timeout=60_000) as matched:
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
    page.wait_for_timeout(150)
    page.screenshot(path=str(SHOTS / f"arrangement-{viewport['name']}.png"))

    # A nudge by hand, and back: the fine controls move the selected file.
    before = page.evaluate("importMosaicDomain.sections[0].transform.x")
    window.locator('[data-mosaic-nudge="right"]').click()
    assert page.evaluate("importMosaicDomain.sections[0].transform.x") == pytest.approx(before + 1)
    window.locator('[data-mosaic-nudge="left"]').click()
    assert page.evaluate("importMosaicDomain.sections[0].transform.x") == pytest.approx(before)

    with page.expect_response("**/api/import-workshop/mosaic", timeout=60_000) as built, \
            page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as inspected:
        window.locator("[data-mosaic-build]").click()
    combined = built.value.json()
    assert combined["name"] == "combined-map.png"
    assert [s["name"] for s in combined["arrangement"]["sections"]] == ["west-half.jpg", "east-half.jpg"]
    review = inspected.value.json()
    expect(window).to_be_hidden()
    # One map, the size of the whole it was cut from.
    height, width = review["source"]["shape"]
    assert abs(height - shape[0]) <= 3 and abs(width - shape[1]) <= 3
    assert review["using_kind"] != "transparent-mask"
    assert [part["name"] for part in review["mosaic"]["sections"]] == ["west-half.jpg", "east-half.jpg"]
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
    window.locator("[data-mosaic-close]").click()
    expect(window).to_be_hidden()
    confirm.click()
    expect(confirm).to_be_disabled()
