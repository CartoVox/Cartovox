"""The Empire Builder (FK-13): opened from the World map's location menu, a
few simulated years in its worker, nothing clipped in German, back to the map.
Opening and running it writes nothing to the world."""
import csv
import hashlib

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from conftest import FIXTURE_ID

pytestmark = pytest.mark.e2e


def _hashes(world):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir() if p.is_file()}


def _year(frame):
    return frame.evaluate("Number((document.getElementById('year-readout').textContent.match(/\\d+/) || [0])[0])")


def test_empire_builder_opens_runs_a_few_years_and_closes(atlas_page, viewport):
    page = atlas_page.page
    assert page.evaluate("typeof window.AtlasEmbeddedPages") == "undefined"
    atlas_page.open_fixture_world()
    world = atlas_page.server.data_root / "worlds" / FIXTURE_ID
    before = _hashes(world)

    regions = []
    def loading(route):
        try:
            regions.append(route.request.frame.evaluate("""() => [
                document.getElementById('btn-seed-cradles').disabled,
                document.querySelector('[data-tool=capital]').disabled,
            ]"""))
        finally:
            route.continue_()

    page.route("**/empire-region?*", loading, times=1)
    area = page.locator("#map-viewport")
    box = area.bounding_box()
    page.mouse.click(round(box["x"] + box["width"] * .5), round(box["y"] + box["height"] * .5), button="right")
    page.get_by_role("menuitem", name="Grow empires here").click()
    expect(page.locator("#tab-empire")).to_be_visible()
    host = page.locator("#empire-frame")
    host.wait_for(state="visible")
    frame = host.element_handle().content_frame()
    frame.wait_for_function("(document.getElementById('status-line').textContent || '').startsWith('Ready')",
                            timeout=60000)

    assert regions == [[True, True]]
    expect(frame.locator("#btn-play")).to_be_hidden()
    expect(frame.locator('[data-tool="rival"]')).to_be_hidden()
    expect(frame.locator("#sim-fps-readout")).to_be_hidden()
    frame.locator('[data-tool="capital"]').press("F8")
    expect(frame.locator("#sim-fps-readout")).to_be_visible()
    frame.locator('[data-tool="capital"]').press("F8")
    # Two cradles, then eight years a step: the simulation runs in its worker.
    frame.get_by_role("button", name="Seed natural cradles", exact=True).click()
    frame.get_by_role("button", name="Pause", exact=True).click()
    start = _year(frame)
    frame.get_by_role("button", name="Step 8 years", exact=True).click()
    frame.wait_for_function(f"Number((document.getElementById('year-readout').textContent.match(/\\d+/) || [0])[0]) >= {start + 8}")
    assert frame.evaluate("document.querySelectorAll('#empire-telemetry .emp-card').length") >= 1

    # Let the last worker frame settle, then count actual canvas clears
    # across animation ticks. A paused map must stop painting.
    clears = frame.evaluate("""async () => {
      const tick = () => new Promise(requestAnimationFrame);
      await tick(); await tick();
      const ctx = document.getElementById('sim-canvas').getContext('2d');
      const clear = ctx.clearRect;
      let count = 0;
      ctx.clearRect = function(...args) { count++; return clear.apply(this, args); };
      try { for (let i = 0; i < 10; i++) await tick(); }
      finally { ctx.clearRect = clear; }
      return count;
    }""")
    assert clears == 0

    opener = frame.locator("#btn-commit-lore")
    opener.click()
    expect(frame.locator("#commit-title-input")).to_be_focused()
    expect(frame.locator("#commit-page-count")).to_contain_text("pages")
    expect(frame.locator("#commit-pin-budget")).to_contain_text("Pins")
    frame.locator("#btn-commit-cancel").click()
    expect(opener).to_be_focused()
    expect(frame.locator("#btn-play")).to_have_text("Play")

    # German is the longest of the six: nothing in the builder's chrome is clipped.
    page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", "de")
    frame.wait_for_function("document.documentElement.lang === 'de'")
    expect(frame.locator("#btn-step")).to_have_text("8 Jahre weiter")
    rows = scan(frame, ".empire-sim-page header .btn, .empire-sim-page aside .btn, .empire-sim-page h3")
    assert rows == [], format_rows(rows)
    assert frame.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), viewport
    # The already-running worker changes language without a new region.
    # With no second empire, asking for a rival war actually starts raids.
    frame.locator("#offscreen-select").select_option("4")
    frame.locator("#run-confirm [value=cancel]").click()
    expect(frame.locator("#offscreen-select")).to_have_value("2")
    frame.locator(".run-menu summary").click()
    frame.locator("#btn-reset").click()
    frame.locator("#run-proceed").click()
    expect(frame.locator("#btn-play")).to_be_hidden()
    # A single capital on the central land allows the worker to start.
    frame.locator("#sim-canvas").click()
    expect(frame.locator("#btn-play")).to_be_visible()
    frame.locator("#btn-tinker").click()
    frame.locator("#tinker-tab-disasters").click()
    frame.locator("#tinker-disaster-kind").select_option("rival")
    frame.locator("#sim-canvas").click()
    expect(frame.locator("#status-line")).to_have_text("Banditenüberfälle ausgelöst.")
    tab = frame.locator("button[data-emp-tab=chronicle]")
    if tab.is_visible():
        tab.click()
    frame.locator("#btn-chronicle-popout").click()
    expect(frame.locator("#chronicle-explorer .exp-title")).to_have_text("Chronik des Durchlaufs")
    frame.locator("#exp-search").fill("Krieg")
    expect(frame.locator("#exp-log-list .pill").first).to_have_text("Krieg")
    expect(frame.locator("#exp-log-list")).to_contain_text("Eine Plündererbande")
    with page.expect_download() as download:
        frame.locator("#btn-exp-csv").click()
    with download.value.path().open(encoding="utf-8-sig") as stream:
        header, *events = list(csv.reader(stream))
    assert header == ["Jahr", "Art", "Titel", "X-Koordinate", "Y-Koordinate", "Imperium-IDs"]
    assert any(row[1] == "Krieg" and "Plündererbande" in row[2] for row in events)
    expect(frame.locator("#btn-exp-close")).to_be_in_viewport(ratio=0.99)
    frame.locator("#btn-exp-close").click()
    page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", "en")
    frame.wait_for_function("document.documentElement.lang === 'en'")

    # Back to the map: the World map link stays inside CartoVox.
    frame.get_by_role("link", name="World map", exact=True).click()
    frame.locator("#run-confirm [value=cancel]").click()
    expect(page.locator("#tab-empire")).to_be_visible()
    frame.get_by_role("link", name="World map", exact=True).click()
    frame.locator("#run-proceed").click()
    expect(page.locator("#tab-studio")).to_be_visible()
    assert _hashes(world) == before
