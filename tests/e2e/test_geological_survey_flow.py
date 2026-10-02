"""Survey selection, explanatory legend, filters, and the real PNG endpoint."""

import numpy as np
import pytest


pytestmark = pytest.mark.e2e


def test_geological_survey_controls_and_download(atlas_page, tmp_path):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    x = np.indices(fields["land"].shape)[1]
    fields["bedrock_id"] = np.where(x < x.max() / 2, 1, 2).astype(np.int16)
    np.savez_compressed(archive, **fields)
    before = archive.read_bytes()
    atlas_page.open_fixture_world()
    button = page.locator('[data-layer="geological_survey"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        page.locator('[data-map-group="terrain"]').click()
    button.click()
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('view=geological_survey') && img.complete && img.naturalWidth > 0;
    }""")
    assert "not surveyed faults" in page.locator(".map-reading-note").inner_text()
    classes = page.locator('[data-map-class="ancient_shield"]')
    if not classes.is_visible():
        page.get_by_role("button", name="Show classes", exact=True).click()
    classes.uncheck()
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      const url = new URL(img.src);
      return !url.searchParams.get('include').split(',').includes('ancient_shield')
        && img.complete && img.naturalWidth > 0;
    }""")
    assert not classes.is_checked()
    page.locator('[data-map-overlay="labels"]').uncheck()
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return new URL(img.src).searchParams.get('labels') === '0'
        && img.complete && img.naturalWidth > 0;
    }""")
    # The downloads share the Map layers drawer's Download menu.
    page.locator("#map-download-menu > summary").click()
    with page.expect_download() as download:
        page.locator("#btn-download-current-map").click()
    output = tmp_path / "geological-survey.png"
    download.value.save_as(output)
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert archive.read_bytes() == before
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "survey-browser.png"))
