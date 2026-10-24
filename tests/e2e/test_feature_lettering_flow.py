"""Saved regions become editable, path-aware lettering across responsive layouts."""

import json
from pathlib import Path

import pytest

from conftest import open_section
from test_cartography_flow import _open_render, reach


pytestmark = pytest.mark.e2e


def test_saved_feature_lettering_roundtrip(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    open_section(page, "Titles and captions")
    panel = page.locator("#render-feature-label-panel")
    panel.locator("summary").click()
    page.locator("#render-feature-label-status").get_by_text(
        "saved feature paths are ready", exact=False).wait_for()

    page.locator("#render-feature-label-group").select_option("regions")
    feature = page.locator("#render-feature-label-select")
    assert feature.locator("option").count() == 2
    expected_text = page.locator("#render-feature-label-text").input_value()
    assert expected_text in {"Westreach", "Eastmark"}
    assert "saved realm territory" in page.locator(
        "#render-feature-label-evidence").inner_text().lower()

    page.locator("#btn-render-feature-label").click()
    page.get_by_text(f"Added “{expected_text}”", exact=False).wait_for()
    row = page.locator(".render-caption-row").last
    assert row.get_by_label("Caption 1 label purpose", exact=True).input_value() == "region"
    assert row.get_by_label("Caption 1 typeface", exact=True).input_value() == "display"
    assert float(row.get_by_label("Caption 1 text size", exact=True).input_value()) == 1.45
    row.get_by_label("Caption 1 path and fine tuning", exact=True).click()
    assert row.get_by_label("Caption 1 keep path lettering upright", exact=True).is_checked()
    assert not row.get_by_label("Caption 1 distance from path (em)", exact=True).is_disabled()
    assert "following a" in row.inner_text().lower()
    assert "1 already on map" in page.locator("#btn-render-feature-label").inner_text()

    reach(page, "#btn-object-undo").click()
    assert page.locator(".render-caption-row").count() == 0
    page.locator("#btn-object-redo").click()
    assert page.locator(".render-caption-row").count() == 1

    reach(page, "#render-recipe-name").fill("Saved feature lettering")
    with page.expect_download() as download:
        page.locator("#btn-render-export-recipe").click()
    target = tmp_path / "feature-lettering.json"
    download.value.save_as(target)
    caption = json.loads(target.read_text())["settings"]["appearance"]["page_labels"][0]
    assert caption["role"] == "region" and caption["source"].startswith("realm:")
    assert caption["upright"] is True and len(caption["path"]) >= 3

    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    open_section(page, "Titles and captions")
    assert page.get_by_label("Caption 1 caption", exact=True).input_value() == expected_text
    assert page.get_by_label("Caption 1 label purpose", exact=True).input_value() == "region"

    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    assert page.locator("#render-feature-label-panel summary").evaluate(
        "element => getComputedStyle(element).cursor") == "pointer"
    artifact = Path("out/test-artifacts/feature-lettering") / atlas_page.viewport["name"]
    artifact.mkdir(parents=True, exist_ok=True)
    page.locator("#render-studio").screenshot(path=str(artifact / "feature-lettering.png"))
