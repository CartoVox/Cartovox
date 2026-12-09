"""Compendium maps are grouped by era, read-only, and remembered per world."""

import hashlib
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_maps_page_toggles_between_the_world_as_built_and_its_past_eras(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    history = world / "historical_map.json"
    lore = world / "world_lore.json"
    atlas_page.open_fixture_world()
    before = (_digest(history), _digest(lore))
    # A second era written while the world is open, so the page groups two.
    data = json.loads(history.read_text())
    data["eras"].append({
        "id": "era_harbour", "title": "Harbour years", "year_label": "Year 40",
        "summary": "The harbour walls were raised.", "order": 1,
        "created_at": 2, "updated_at": 2,
        "events": [{
            "id": "event_harbour", "type": "settlement",
            "title": "The harbour wall raised", "description": "",
            "participants": [], "geometry": {"type": "point", "coordinates": [10, 12]},
            "colour": "#8fc485", "persistent": False,
            "canon_status": "author_canon", "updated_at": 2,
        }],
    })
    history.write_text(json.dumps(data))
    written = (_digest(history), _digest(lore))

    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "maps")
    expect(page.locator("#dossier-content h1")).to_contain_text("Maps")
    current = page.locator('input[name="compendium-maps-era"][value="current"]')
    past = page.locator('input[name="compendium-maps-era"][value="past"]')
    expect(current).to_be_checked()
    expect(page.locator("#compendium-maps-content")).not_to_have_attribute("aria-busy", "true")
    expect(page.locator("#dossier-content .compendium-map-card").filter(
        has_text="Physical relief")).to_be_visible()

    # The toggle is a radio group: the arrow key moves the choice, as Tab
    # alone would only enter it.
    current.focus()
    page.keyboard.press("ArrowRight")
    expect(past).to_be_checked()
    eras = page.locator(".compendium-era-section")
    expect(eras).to_have_count(2)
    assert eras.evaluate_all(
        "sections => sections.map(section => section.querySelector('h2').firstChild.textContent.trim())"
    ) == ["Founding Era", "Harbour years"]
    expect(eras.nth(0).locator(".compendium-era-map img")).to_have_count(1)
    expect(eras.nth(0).locator("polyline.compendium-era-event")).to_have_count(1)
    expect(eras.nth(1).locator("circle.compendium-era-event, .compendium-era-event circle")).to_have_count(1)
    expect(eras.nth(0)).to_contain_text("Meridian Road opened")
    expect(eras.nth(1)).to_contain_text("The harbour wall raised")

    cut_off = scan(page, also=".compendium-maps-page p, .compendium-era-events li")
    assert not cut_off, format_rows(cut_off)

    # The choice lives in the page, by world: leaving the section and coming
    # back reopens on past eras.
    open_compendium_section(page, "overview")
    expect(page.locator("#dossier-content h1")).not_to_contain_text("Maps")
    open_compendium_section(page, "maps")
    expect(page.locator('input[name="compendium-maps-era"][value="past"]')).to_be_checked()
    expect(page.locator(".compendium-era-section")).to_have_count(2)

    # And back to the world as built, without writing anything into the world.
    page.locator('input[name="compendium-maps-era"][value="past"]').focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator('input[name="compendium-maps-era"][value="current"]')).to_be_checked()
    expect(page.locator(".compendium-era-section")).to_have_count(0)
    assert (_digest(history), _digest(lore)) == written
    assert written[0] != before[0] and written[1] == before[1]
