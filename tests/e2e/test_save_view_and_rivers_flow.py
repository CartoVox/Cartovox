"""Grid-free exports of the map on screen and the Rivers aid (Delta V9 tester).

"When saving image of the map, like i selected biomes, it saved with grid,
but grid wasn't selected in the map view. Also export option should have easy
way to save the current map easily because when i selected stretched
projection and wanted to save the biomes map, it didn't show any save option,
rather gave all other projection choice and not the current projection."

"Can we get a button to toggle rivers on and off please? I find the rivers
sort of ruin my maps most of the times sadly."

Every claim here is read from the pixels of the file the browser saved, not
from an address. Save this view, which first answered the tester, left the
Map appearance menu on 16 October 2026 (the owner: "we have multiple options
to save already"); the Export menu's projection chips mark the map on screen.
"""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image


pytestmark = pytest.mark.e2e

SETTLED = """() => {
  const image = document.getElementById('active-map-img');
  return image?.complete && image.naturalWidth && !state.mapDetailPending
    && document.getElementById('map-viewport')?.getAttribute('aria-busy') !== 'true';
}"""


def _settle(page):
    page.wait_for_function(SETTLED, timeout=120_000)


def _rgb(path_or_bytes) -> np.ndarray:
    source = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes
    with Image.open(source) as image:
        return np.asarray(image.convert("RGB"), dtype=np.int16)


def _fetched(page, url) -> np.ndarray:
    encoded = page.evaluate("""async url => {
      const response = await fetch(url, {credentials: 'same-origin'});
      if (!response.ok) throw new Error(`HTTP ${response.status} for ${url}`);
      const bytes = new Uint8Array(await response.arrayBuffer());
      let text = '';
      for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return btoa(text);
    }""", url)
    return _rgb(base64.b64decode(encoded))


def _grid_lift(pixels: np.ndarray, step_deg: int = 30) -> float:
    """How much brighter the columns on a `step_deg` graticule are than the
    columns just beside them, in grey levels. A ruled grid lifts them by
    tens of levels; a sheet without one by about nothing."""
    height, width = pixels.shape[:2]
    grey = pixels.mean(axis=-1)
    # Halfway between two lines is never on one.
    half = max(1, int(round(width * step_deg / 360 / 2)))
    lifts = []
    for lon in range(-180 + step_deg, 180, step_deg):
        x = int(round((lon + 180) / 360 * width))
        ruled = max(grey[:, max(0, x - 1)].mean(), grey[:, min(width - 1, x)].mean())
        beside = (grey[:, (x + half) % width].mean() + grey[:, (x - half) % width].mean()) / 2
        lifts.append(ruled - beside)
    return float(np.mean(lifts))


def _choose_projection(page, projection):
    page.evaluate("""projection => {
      const select = document.getElementById('map-projection-select');
      select.value = projection;
      select.dispatchEvent(new Event('change', {bubbles: true}));
    }""", projection)
    page.wait_for_function("p => state.mapPresentation?.projection === p", arg=projection,
                           timeout=60_000)
    _settle(page)


def _download(page, control_id, tmp_path):
    with page.expect_download(timeout=180_000) as caught:
        page.evaluate("id => document.getElementById(id).click()", control_id)
    download = caught.value
    target = tmp_path / download.suggested_filename
    download.save_as(target)
    return download.suggested_filename, _rgb(target)


def test_a_picture_saved_from_the_export_menu_has_no_grid_in_it(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _choose_projection(page, "equirectangular")
    assert page.evaluate("AtlasMapExtras.instance.captureGrid().mode") == "off"
    assert page.locator("#btn-view-save-picture").count() == 0

    # The Stretched chip: the one projection the export could not make.
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    chip = page.locator("#btn-dl-stretched")
    assert chip.get_attribute("aria-current") == "true"
    assert "on screen" in chip.evaluate("el => getComputedStyle(el, '::after').content")
    name, stretched = _download(page, "btn-dl-stretched", tmp_path)
    assert name.endswith("_stretched.png")
    # The same measure reads about 20 on this fixture's 1x relief as drawn
    # before Delta V9, when the 30 degree graticule was ruled into it.
    assert abs(_grid_lift(stretched)) < 8, _grid_lift(stretched)

    # The grid over the map is a way of reading it, not part of the picture:
    # with the author's own 30 degree squares on, the export is unchanged.
    page.evaluate("AtlasMapExtras.instance.applyGrid({mode: 'square', size: {square: '30', hex: '1000'}})")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    _name, gridded = _download(page, "btn-dl-stretched", tmp_path)
    assert np.array_equal(gridded, stretched)


def test_the_export_menu_marks_and_saves_the_projection_on_screen(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Robinson: the warped sheet the screen shows, not a stretched one.
    _choose_projection(page, "robinson")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    assert page.locator("#btn-dl-robinson").get_attribute("aria-current") == "true"
    assert page.locator("#btn-dl-stretched").get_attribute("aria-current") is None
    name, robinson = _download(page, "btn-dl-robinson", tmp_path)
    assert name.endswith("_robinson.png"), name
    with Image.open(tmp_path / name) as image:
        alpha = np.asarray(image.convert("RGBA"))[..., 3]
    # A Robinson sheet: about 1.97 wide for 1 high, its corners outside the world.
    assert abs(robinson.shape[1] / robinson.shape[0] - 1.97) < 0.05
    assert alpha[0, 0] == 0 and alpha[alpha.shape[0] // 2, alpha.shape[1] // 2] == 255


def test_the_rivers_aid_hides_the_rivers_and_the_world_remembers(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("selectMapView('biomes')")
    page.wait_for_function("document.getElementById('active-map-img').src.includes('view=biomes')")
    _settle(page)
    shown = _fetched(page, page.evaluate("document.getElementById('active-map-img').src"))

    page.locator('#map-view-menu > summary').click()
    rivers = page.locator('#btn-map-rivers')
    assert rivers.is_visible() and rivers.get_attribute('aria-pressed') == 'true'
    assert page.locator('#world-view-aids #btn-map-rivers').count() == 1
    rivers.click()
    page.wait_for_function("state.mapPresentation?.rivers === false", timeout=60_000)
    page.wait_for_function("document.getElementById('active-map-img').src.includes('rivers=0')")
    _settle(page)
    assert rivers.get_attribute('aria-pressed') == 'false'
    src = page.evaluate("document.getElementById('active-map-img').src")
    assert "norivers" in src
    hidden = _fetched(page, src)

    # The river's ink is gone, and only the river's: the fixture's one
    # river runs down column 14 of 48.
    changed = np.any(shown != hidden, axis=-1)
    assert changed.any()
    columns = np.flatnonzero(changed.any(axis=0)) / changed.shape[1]
    assert columns.min() > 12 / 48 and columns.max() < 17 / 48, (columns.min(), columns.max())
    saved = json.loads((atlas_page.server.world_dir / "presentation.json").read_text())
    assert saved["rivers"] is False

    # The world remembers.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    assert page.evaluate("state.mapPresentation.rivers") is False
    assert page.locator('#btn-map-rivers').get_attribute('aria-pressed') == 'false'
    # U brings them back, from the keyboard.
    page.locator('#map-viewport').click(position={"x": 5, "y": 5})
    page.keyboard.press('u')
    page.wait_for_function("state.mapPresentation?.rivers === true", timeout=60_000)
    assert json.loads((atlas_page.server.world_dir / "presentation.json").read_text())["rivers"] is True
