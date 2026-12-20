"""The Empire Builder (FK-13): opened from the World map's location menu, a
few simulated years in its worker, nothing clipped in German, back to the map.
Opening and running it writes nothing to the world."""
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
    atlas_page.open_fixture_world()
    world = atlas_page.server.data_root / "worlds" / FIXTURE_ID
    before = _hashes(world)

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

    # Two cradles, then eight years a step: the simulation runs in its worker.
    frame.get_by_role("button", name="Seed natural cradles", exact=True).click()
    frame.get_by_role("button", name="Pause", exact=True).click()
    start = _year(frame)
    frame.get_by_role("button", name="Step 8 years", exact=True).click()
    frame.wait_for_function(f"Number((document.getElementById('year-readout').textContent.match(/\\d+/) || [0])[0]) >= {start + 8}")
    assert frame.evaluate("document.querySelectorAll('#empire-telemetry .emp-card').length") >= 1

    # German is the longest of the six: nothing in the builder's chrome is clipped.
    page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", "de")
    frame.wait_for_function("document.documentElement.lang === 'de'")
    expect(frame.locator("#btn-step")).to_have_text("8 Jahre weiter")
    rows = scan(frame, ".empire-sim-page header .btn, .empire-sim-page aside .btn, .empire-sim-page h3")
    assert rows == [], format_rows(rows)
    assert frame.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), viewport
    page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", "en")
    frame.wait_for_function("document.documentElement.lang === 'en'")

    # Back to the map: the World map link stays inside CartoVox.
    frame.get_by_role("link", name="World map", exact=True).click()
    expect(page.locator("#tab-studio")).to_be_visible()
    assert _hashes(world) == before
