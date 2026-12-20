"""Import/Draw's map review as named pages, and guide layers that say what
they read.

Tester, Delta V8: "when adding in supplementary files (in the confirm
coastline page) there's no indicator that guide layer assets have been
successfully uploaded ... i have no idea how your software is parsing my
Koppen climate map until after i've already uploaded it ... I think atm you
are cramming too many rather fiddly settings under the 'confirm coastline'
header that probably merit distinct pages."

The review is four steps now -- Coastline, On the planet, Guide layers and
Details -- each with its title and what happens there and next; a guide
card says how its file is read before it is chosen and what was read after;
a Köppen map is read against the standard palette; and a confirmed
coastline is never silently lost on a later page.
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests.e2e.test_v082_flow import open_create
from world.koppen_guide import STANDARD_PALETTE

pytestmark = pytest.mark.e2e

RELIEF = Path(__file__).resolve().parents[2] / "docs" / "screenshots" / "world-relief.png"
SIZES = {"desktop": (1440, 900), "laptop": (1280, 720)}
STEP_NAMES = ["Import or draw", "Coastline", "On the planet", "Guide layers optional",
              "Details optional", "Candidates optional", "Build"]


def _png(array) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(np.asarray(array, dtype=np.uint8)).save(stream, format="PNG")
    return stream.getvalue()


def _koppen_map() -> bytes:
    """Latitude bands in the standard Köppen colours, the relief sheet's size."""
    width, height = Image.open(RELIEF).size
    palette = dict(STANDARD_PALETTE)
    latitude = 90 - 180 * (np.arange(height) + 0.5) / height
    picture = np.full((height, width, 3), 255, np.uint8)
    for low, high, code in ((60, 90, "ET"), (40, 60, "Dfb"), (25, 40, "Cfb"), (10, 25, "BWh"),
                            (-10, 10, "Af"), (-25, -10, "Aw"), (-40, -25, "BSk"),
                            (-60, -40, "Cfb"), (-90, -60, "EF")):
        picture[(latitude >= low) & (latitude < high)] = palette[code]
    return _png(picture)


def _painted_map() -> bytes:
    """A biome map's greens and tans, which match no Köppen colour."""
    width, height = Image.open(RELIEF).size
    picture = np.zeros((height, width, 3), np.uint8)
    picture[:, : width // 2] = (40, 110, 58)
    picture[:, width // 2:] = (222, 186, 110)
    return _png(picture)


def _settled(page) -> None:
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def _attach(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator("#terrain-heightfield-file").set_input_files(str(RELIEF))
    _settled(page)
    page.locator("[data-confirm-import]").wait_for()
    return page


def _current(page) -> str:
    return " ".join(page.locator(
        '#create-steps [aria-current="step"] .create-step-name').inner_text().split())


def _choose_guide(page, kind, name, data):
    with page.expect_file_chooser() as chooser:
        page.locator(f'[data-import-guide-choose="{kind}"]').click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as response:
        chooser.value.set_files({"name": name, "mimeType": "image/png", "buffer": data})
    _settled(page)
    return response.value.json()


def _fits(page, label: str) -> None:
    """The page on screen fits the window: the sheet does not scroll, and its
    head and its action bar are both in view."""
    box = page.evaluate("""() => {
      const page = [...document.querySelectorAll('#import-workshop .import-page')]
        .find(el => el.checkVisibility());
      const head = [...document.querySelectorAll('#import-workshop .import-page-head')]
        .find(el => el.checkVisibility()).getBoundingClientRect();
      const bar = document.querySelector('#import-workshop .import-generation-actions')
        .getBoundingClientRect();
      const tab = document.getElementById('tab-explorer');
      return {page: page?.dataset.importPage, headTop: head.top, barBottom: bar.bottom,
        barTop: bar.top, height: innerHeight,
        sheetScrolls: document.scrollingElement.scrollHeight > innerHeight + 1
          || tab.scrollHeight > tab.clientHeight + 1};
    }""")
    assert not box["sheetScrolls"], (label, box)
    assert box["headTop"] >= 0 and box["barBottom"] <= box["height"] + 1, (label, box)


def test_the_review_is_named_pages_and_guides_say_what_they_read(atlas_page, tmp_path):
    viewport = atlas_page.viewport["name"]
    if viewport in SIZES:
        width, height = SIZES[viewport]
        atlas_page.page.set_viewport_size({"width": width, "height": height})
    page = _attach(atlas_page)
    names = [" ".join(name.split()) for name in page.locator(
        '#create-steps [data-steps-for="own"] .create-step-name').all_inner_texts()]
    # On a phone (at most 620 px wide) the step bar drops its "optional"
    # notes to fit seven steps; Skip on each step says it instead. The 960 px
    # minimum window keeps them.
    expected = STEP_NAMES if viewport != "compact" else [
        name.removesuffix(" optional") for name in STEP_NAMES]
    assert names == expected
    build = page.locator("#create-step-own-build")
    assert build.get_attribute("aria-disabled") == "true"
    assert _current(page) == "Coastline"
    title = page.locator('[data-import-page-title="review"]')
    assert title.inner_text() == "Check the coastline"
    assert "Nothing is simulated yet." in page.locator(
        '.import-page-head[data-import-page="review"]').inner_text()
    # The coastline's own controls are here; the planet's are a page on.
    assert page.get_by_role("region", name="Coastline options").is_visible()
    assert not page.locator("[data-import-extent-field]").is_visible()
    assert not page.locator("[data-import-next]").is_visible()
    if viewport != "compact":
        _fits(page, "coastline")
    page.screenshot(path=str(tmp_path / "1-coastline.png"))

    # Confirming opens the next page; Build opens from here on.
    page.locator("[data-confirm-import]").click()
    page.locator('#create-steps [data-create-step="placement"][data-step-state="current"]').wait_for()
    assert build.get_attribute("aria-disabled") == "false"
    assert page.locator("[data-import-next]").inner_text() == "Next: Guide layers →"
    assert page.locator("[data-import-continue]").is_visible()
    assert page.locator("#import-workshop [data-create-back]").inner_text() == "← Coastline"
    assert "% of the planet" in page.locator("[data-import-world-share]").inner_text()
    if viewport != "compact":
        _fits(page, "placement")
    # Placing it never changes the coastline, so it stays confirmed.
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator('[data-import-extent][value="region"]').check()
    _settled(page)
    assert page.evaluate("state.terrainImportUpload.interpretation.confirmed")
    assert build.get_attribute("aria-disabled") == "false"
    assert page.locator("[data-import-reconfirm-note]").is_hidden()
    assert _current(page) == "On the planet"
    page.screenshot(path=str(tmp_path / "2-placement.png"))

    # Guide layers: how each is read is on the page before any file is.
    page.locator("[data-import-next]").click()
    page.locator('#create-steps [data-create-step="guides"][data-step-state="current"]').wait_for()
    assert page.locator(".import-guide-explain").get_by_text("How each guide is read").is_visible()
    koppen_how = page.locator('[data-import-guide-how="koppen"]')
    koppen_how.scroll_into_view_if_needed()
    assert "Matched, not guessed:" in koppen_how.inner_text()
    assert "BWh" in koppen_how.inner_text() and "#ff0000" in koppen_how.inner_text()
    assert "What it does not do:" in koppen_how.inner_text()
    assert "same crop, turns and flips" in (
        page.locator(".import-guides > legend").get_attribute("data-tip") or "")
    if viewport != "compact":
        _fits(page, "guides")
    # The colour keys save as files an author can paint from.
    with page.expect_download() as downloaded:
        koppen_how.locator('[data-import-key-download="koppen"][data-key-format="png"]').click()
    assert downloaded.value.suggested_filename == "cartovox-koppen-colour-key.png"
    with Image.open(downloaded.value.path()) as key:
        assert key.width >= 1000 and key.height > 900
    with page.expect_download() as downloaded:
        koppen_how.locator('[data-import-key-download="koppen"][data-key-format="gpl"]').click()
    palette = Path(downloaded.value.path()).read_text(encoding="utf-8")
    assert palette.startswith("GIMP Palette") and "255   0   0\tBWh · Hot desert" in palette
    with page.expect_download() as downloaded:
        page.locator('[data-import-key-download="biome"][data-key-format="png"]').click()
    assert downloaded.value.suggested_filename == "cartovox-biome-colour-key.png"

    # A Köppen map is read on its own card: what, how big, the zones found
    # and a picture of the reading, kept on screen.
    report = _choose_guide(page, "koppen", "zones.png", _koppen_map())
    page.locator('[data-compare-guide=koppen]').click()
    page.locator('#import-guide-compare').wait_for()
    page.locator('#import-viewer-zoom-in').click()
    scale = page.locator('#import-viewer-zoom-label').text_content()
    page.locator('#import-guide-compare').click()
    assert page.locator('#import-viewer-zoom-label').text_content() == scale
    page.locator('#import-viewer-close').click()

    layer = report["guides"]["layers"]["koppen"]
    assert not report["guides"]["errors"]
    assert {row["code"] for row in layer["codes"]} >= {"Af", "BWh", "Dfb", "EF"}
    card = page.locator('[data-import-guide-row="koppen"]')
    card.scroll_into_view_if_needed()
    status = card.locator("[data-import-guide-status]")
    assert status.get_attribute("role") == "status"
    assert "Added zones.png" in status.inner_text()
    facts = card.locator("[data-guide-facts]")
    assert facts.is_visible() and "PNG" in facts.inner_text() and "Conflicts" in facts.inner_text()
    assert "1,440 × 720 px" in status.inner_text()
    assert "Köppen zones" in status.inner_text() and "not recognised" in status.inner_text()
    assert card.locator("img[data-import-guide-picture]").is_visible()
    assert card.get_attribute("data-guide-state") == "read"
    # The step counts what it carries; on a phone the bar hides its notes to
    # fit seven steps, so read the note itself.
    assert page.locator("#create-step-guides [data-create-step-note]").text_content() == "1 added"
    # A guide never touches the coastline: still confirmed.
    assert page.evaluate("state.terrainImportUpload.interpretation.confirmed")
    assert page.locator("[data-import-reconfirm-note]").is_hidden()
    page.screenshot(path=str(tmp_path / "3-guides-koppen.png"))

    # A biome map says what grows where too: it replaces the Köppen map,
    # and the Köppen card says so.
    _choose_guide(page, "biome", "painted.png", _painted_map())
    assert "Removed zones.png" in page.locator(
        '[data-import-guide-row="koppen"] [data-import-guide-status]').inner_text()
    assert page.locator('[data-import-guide-row="biome"]').get_attribute("data-guide-state") in (
        "read", "error")
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator('[data-import-guide-remove="biome"]').click()
    _settled(page)
    assert "Removed painted.png" in page.locator(
        '[data-import-guide-row="biome"] [data-import-guide-status]').inner_text()
    assert page.locator("#create-step-guides [data-create-step-note]").text_content() == "optional"
    _choose_guide(page, "koppen", "zones.png", _koppen_map())

    # Details is the map's last page: its way on is the Candidates, and
    # Continue to Build the quiet way past them.
    page.locator("[data-import-next]").click()
    page.locator('#create-steps [data-create-step="details"][data-step-state="current"]').wait_for()
    assert page.locator("[data-import-outcome-field]").is_visible()
    assert page.locator("[data-import-next]").inner_text() == "Next: Candidates →"
    assert "btn-primary" not in (page.locator("[data-import-continue]").get_attribute("class") or "")
    if viewport != "compact":
        _fits(page, "details")
    page.screenshot(path=str(tmp_path / "4-details.png"))
    page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": "steps-browser"}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
        "world_id": "steps-browser", "status": "queued", "kind": "generation",
        "logs": [], "log_from": 0, "log_total": 0, "progress": 0}))
    page.locator("[data-import-continue]").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert page.locator("#btn-create-back-build").inner_text() == "← Candidates"
    page.get_by_label("Name this world").fill("Zoned World")
    with page.expect_request("**/api/generate") as request:
        page.locator("#btn-generate-full").click()
    payload = request.value.post_data_json["terrain_import"]
    assert payload["interpretation"]["confirmed"] is True
    assert payload["interpretation"]["complete_world"] is True
    assert payload["guides"]["koppen"]["name"] == "zones.png"


def test_a_coastline_change_after_confirming_is_said_and_confirmed_in_one_click(atlas_page):
    page = _attach(atlas_page)
    page.locator("[data-confirm-import]").click()
    page.locator('#create-steps [data-create-step="placement"][data-step-state="current"]').wait_for()
    build = page.locator("#create-step-own-build")
    # Inverting reads land and sea again: the confirmation goes, and says why.
    atlas_page.open_create_step("review")
    page.locator(".import-corrections > summary").click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator('[data-import-op="invert"]').evaluate(
            "el => { el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true})); }")
    _settled(page)
    assert build.get_attribute("aria-disabled") == "true"
    assert "Changed: the clean-up" in page.locator(".import-uncommitted").text_content()
    atlas_page.open_create_step("placement")
    note = page.locator("[data-import-reconfirm-note]")
    assert note.is_visible()
    assert ("Your change to the clean-up re-read the coastline, so it needs confirming "
            "again before Build.") in note.inner_text()
    page.locator("[data-import-reconfirm]").click()
    assert note.is_hidden()
    assert build.get_attribute("aria-disabled") == "false"
    assert _current(page) == "On the planet", "confirming again leaves the author where they are"


def test_a_map_in_other_colours_is_refused_by_the_koppen_reader_on_its_card(atlas_page):
    page = _attach(atlas_page)
    atlas_page.open_create_step("guides")
    report = _choose_guide(page, "koppen", "painted.png", _painted_map())
    assert "standard Köppen-Geiger palette" in report["guides"]["errors"]["koppen"]
    card = page.locator('[data-import-guide-row="koppen"]')
    assert card.get_attribute("data-guide-state") == "error"
    assert "Download the colour key" in card.locator("[data-import-guide-status]").inner_text()
    # A guide that cannot be read stops the coastline being confirmed.
    assert page.locator("[data-import-reconfirm-note]").is_visible()
    assert page.locator("[data-import-reconfirm]").count() == 0
    assert page.locator("[data-confirm-import]").is_disabled()


@pytest.mark.viewports("compact", reason="the localized colour legend fits on a phone")
def test_colour_legend_and_coastline_corrections_fit_the_phone(atlas_page):
    from clipped_text import scan

    page = _attach(atlas_page)
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    legend = page.locator('#import-workshop [data-import-legend]')
    legend.locator('summary').click()
    assert legend.locator('select:visible').count() > 0
    assert not [row for row in scan(page) if 'import-legend-row' in row['selector']]
    assert legend.locator('[data-import-legend-reset]').evaluate(
        'el => AtlasUiHints.instance.explanationFor(el).trim()')
    page.locator('#import-workshop .import-corrections > summary').click()
    for operation in ('invert', 'despeckle'):
        assert page.locator(f'[data-import-op="{operation}"]').evaluate(
            'el => AtlasUiHints.instance.explanationFor(el).trim()')
