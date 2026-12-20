"""The map saved as shown, and the Rivers aid (Delta V9 tester).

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
to save already"); the Export menu's chip for the projection on screen saves
the map as shown instead: its turn, the grid while it is on, the borders,
places and pins while they show, and the 3:2 Mercator as "Mercator (as
shown)".
"""

from __future__ import annotations

from tests.e2e.map_shell import open_world_export_formats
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
        page.select_option('#export-projection', control_id)
        page.locator('.export-projection').get_by_role('button', name='Download', exact=True).click()
    download = caught.value
    target = tmp_path / download.suggested_filename
    download.save_as(target)
    notice = page.locator('#interaction-notices .interaction-notice').filter(has_text=download.suggested_filename)
    if notice.is_visible():
        notice.get_by_role('button', name='Dismiss status message').click()
    return download.suggested_filename, _rgb(target)


def test_the_chip_on_screen_saves_the_grid_only_while_it_is_on(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _choose_projection(page, "equirectangular")
    assert page.evaluate("AtlasMapExtras.instance.captureGrid().mode") == "off"
    assert page.locator("#btn-view-save-picture").count() == 0

    # The Stretched chip: the one projection the export could not make.
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    chip = page.locator("#btn-dl-stretched")
    assert chip.get_attribute("aria-current") == "true"
    assert "on screen" in chip.evaluate("el => getComputedStyle(el, '::after').content")
    assert chip.get_attribute("aria-label") == "Current map as shown: Stretched"
    name, viewed = _download(page, "btn-dl-stretched", tmp_path)
    assert name == "Meridian Test World - Physical relief - Stretched.png", name
    # The same measure reads about 20 on this fixture's 1x relief as drawn
    # before Delta V9, when the 30 degree graticule was ruled into it.
    assert abs(_grid_lift(viewed)) < 8, _grid_lift(viewed)

    # The author's own 30 degree squares, saved because they are on.
    page.evaluate("AtlasMapExtras.instance.applyGrid({mode: 'square', size: {square: '30', hex: '1000'}})")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    assert chip.get_attribute("aria-label") == "Current map as shown: Stretched, 30° grid"
    _name, gridded = _download(page, "btn-dl-stretched", tmp_path)
    assert gridded.shape == viewed.shape
    assert _grid_lift(gridded) > 12, _grid_lift(gridded)
    # Off the lines, the picture is the one saved without the grid.
    away = np.ones(viewed.shape[:2], dtype=bool)
    width, height = viewed.shape[1], viewed.shape[0]
    for k in range(0, 13):
        x = int(round(k * width / 12))
        away[:, max(0, x - 2):x + 2] = False
    for k in range(0, 7):
        y = int(round(k * height / 6))
        away[max(0, y - 2):y + 2, :] = False
    assert np.array_equal(gridded[away], viewed[away])

    # A chip for another projection draws its own sheet, as it always did.
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    assert page.locator("#btn-dl-equal-earth").get_attribute("aria-current") is None
    name, _equal_earth = _download(page, "btn-dl-equal-earth", tmp_path)
    assert name.endswith("_equal_earth.png"), name


def test_the_chip_on_screen_keeps_the_turn(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _choose_projection(page, "equirectangular")
    asked = []
    page.on("request", lambda request: asked.append(request.url)
            if "/scaled-map?" in request.url or "/file/" in request.url else None)
    page.evaluate('AtlasMapProjection.setCentre(90); document.dispatchEvent(new CustomEvent("cartovox:map-turned"))')
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    chip = page.locator("#btn-dl-stretched")
    assert chip.get_attribute("aria-label") == "Current map as shown: Stretched, turned 90° E"
    # The name carries the "as shown" detail; the tip says what a click saves.
    assert chip.get_attribute("data-tip") == "Save the map exactly as it is shown on screen."
    name, turned = _download(page, "btn-dl-stretched", tmp_path)
    assert name == "Meridian Test World - Physical relief - Stretched - turned 90° E.png", name
    saved_from = [url for url in asked if "centre_lon=90" in url]
    assert saved_from, asked
    address = saved_from[-1][len(atlas_page.server.url.rstrip("/")):]
    unturned = _fetched(page, address.replace("&centre_lon=90", "").replace("centre_lon=90&", ""))
    # A quarter turn of the cylinder: the same sheet opened 90 degrees east.
    assert np.array_equal(turned, np.roll(unturned, -unturned.shape[1] // 4, axis=1))


def test_the_chip_on_screen_carries_the_borders_while_they_show(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _choose_projection(page, "equirectangular")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    _name, plain = _download(page, "btn-dl-stretched", tmp_path)

    # The realms' borders alone, from Map appearance's Borders and places.
    page.locator("#map-view-menu > summary").click()
    page.locator("#map-political-layers .map-political-fold summary").click()
    page.locator("[data-political-layer='realm_borders']").check()
    for layer in ("capitals", "roads"):
        page.locator(f"[data-political-layer='{layer}']").uncheck()
    page.locator("#lore-map-overlay .lore-route.is-realm_borders").wait_for(state="attached")
    # The fixture's one border is a single 105 degree step, which the screen
    # breaks as if it crossed a seam; a built world's border is a line of
    # cell edges. Lay it as one, so the screen draws it.
    page.evaluate("""() => {
      for (const route of state.loreMapData.routes.filter(row => row.category === 'realm_borders')) {
        route.segments = route.segments.map(segment => segment.flatMap((point, index) => {
          const next = segment[index + 1];
          if (!next) return [point];
          return Array.from({length: 30}, (_, k) => [point[0] + (next[0] - point[0]) * k / 30,
            point[1] + (next[1] - point[1]) * k / 30]);
        }));
      }
      window.dispatchEvent(new Event('resize'));
    }""")
    page.wait_for_function("""() => /L-?\\d/.test(document.querySelector(
      '#lore-map-overlay .lore-route.is-realm_borders')?.getAttribute('d') || '')""")
    page.locator("#map-view-menu > summary").click()
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    assert page.locator("#btn-dl-stretched").get_attribute("aria-label") == (
        "Current map as shown: Stretched, borders and places")
    _name, bordered = _download(page, "btn-dl-stretched", tmp_path)
    assert bordered.shape == plain.shape

    # Points along the border as the screen draws it, in the file's pixels.
    height, width = plain.shape[:2]
    samples = page.evaluate("""([width, height]) => {
      const svg = document.getElementById('lore-map-overlay');
      const view = svg.viewBox.baseVal;
      const d = svg.querySelector('.lore-route.is-realm_borders').getAttribute('d');
      const points = [];
      let previous = null;
      for (const m of d.matchAll(/([ML])\\s*(-?[\\d.]+)[ ,](-?[\\d.]+)/g)) {
        const at = [Number(m[2]), Number(m[3])];
        if (m[1] === 'L' && previous) {
          for (let k = 1; k <= 4; k += 1) {
            const f = k / 4;
            points.push([previous[0] + (at[0] - previous[0]) * f, previous[1] + (at[1] - previous[1]) * f]);
          }
        }
        previous = at;
      }
      return points.map(([x, y]) => [x / view.width * width, y / view.height * height]);
    }""", [width, height])
    # The fixture's sheet is a few dozen pixels across, so the border is laid
    # as thin as the screen draws it against the sheet: any change counts.
    changed = np.any(bordered != plain, axis=-1)
    near = 0
    for x, y in samples:
        col, row = int(x), int(y)
        window = changed[max(0, row - 1):row + 2, max(0, col - 1):col + 2]
        near += bool(window.any())
    # Elsewhere, the realms' two names aside, it is the picture saved without
    # (a narrow screen draws the line, its shadow and the names bigger
    # against the sheet, so the margin is a few pixels).
    labels = page.evaluate("""([width, height]) => {
      const svg = document.getElementById('lore-map-overlay');
      const view = svg.viewBox.baseVal;
      const top = svg.getBoundingClientRect();
      return [...svg.querySelectorAll('.lore-label.is-realm')].map(label => {
        const box = label.getBoundingClientRect();
        return [(box.left - top.left) / top.width * width, (box.top - top.top) / top.height * height,
          (box.right - top.left) / top.width * width, (box.bottom - top.top) / top.height * height];
      });
    }""", [width, height])
    elsewhere = changed.copy()
    for x, y in samples:
        elsewhere[max(0, int(y) - 4):int(y) + 5, max(0, int(x) - 4):int(x) + 5] = False
    for left, top, right, bottom in labels:
        elsewhere[max(0, int(top) - 4):int(bottom) + 5, max(0, int(left) - 4):int(right) + 5] = False
    assert not elsewhere.any(), np.argwhere(elsewhere)[:10]
    # The saved picture carries the border where the screen draws it.
    assert len(samples) > 20 and near >= 0.9 * len(samples), (near, len(samples), samples[:5])


def test_the_export_menu_marks_and_saves_the_projection_on_screen(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Robinson: the warped sheet the screen shows, not a stretched one.
    _choose_projection(page, "robinson")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    assert page.locator("#btn-dl-robinson").get_attribute("aria-current") == "true"
    assert page.locator("#btn-dl-stretched").get_attribute("aria-current") is None
    assert page.locator("#btn-dl-mercator-shown").is_hidden()
    name, robinson = _download(page, "btn-dl-robinson", tmp_path)
    assert name == "Meridian Test World - Physical relief - Robinson.png", name
    with Image.open(tmp_path / name) as image:
        alpha = np.asarray(image.convert("RGBA"))[..., 3]
    # A Robinson sheet: about 1.97 wide for 1 high, its corners outside the world.
    assert abs(robinson.shape[1] / robinson.shape[0] - 1.97) < 0.05
    assert alpha[0, 0] == 0 and alpha[alpha.shape[0] // 2, alpha.shape[1] // 2] == 255


def test_mercator_on_screen_saves_the_three_by_two_sheet(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _choose_projection(page, "mercator")
    shown_ratio = page.evaluate("""() => {
      const image = document.getElementById('active-map-img');
      return image.naturalWidth / image.naturalHeight;
    }""")
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    shown = page.locator("#btn-dl-mercator-shown")
    square = page.locator("#btn-dl-mercator")
    assert page.locator('#export-projection').input_value() == 'btn-dl-mercator-shown'
    assert shown.text_content().strip() == "Mercator (as shown)"
    assert shown.get_attribute("aria-current") == "true"
    assert shown.get_attribute("aria-label") == "Current map as shown: Mercator"
    # The square web sheet stays, and is not the map on screen.
    assert page.locator('#export-projection option[value=btn-dl-mercator]').count() == 1
    assert square.get_attribute("aria-current") is None
    name, mercator = _download(page, "btn-dl-mercator-shown", tmp_path)
    assert name == "Meridian Test World - Physical relief - Mercator.png", name
    # The 3:2 sheet cut at 76 degrees, as the screen shows it.
    ratio = mercator.shape[1] / mercator.shape[0]
    assert abs(ratio - 1.5) < 0.02 and abs(ratio - shown_ratio) < 0.02, (ratio, shown_ratio)
    page.evaluate("document.getElementById('btn-export-dropdown').click()")
    open_world_export_formats(page)
    _name, web = _download(page, "btn-dl-mercator", tmp_path)
    assert abs(web.shape[1] / web.shape[0] - 1.0) < 0.02, web.shape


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
