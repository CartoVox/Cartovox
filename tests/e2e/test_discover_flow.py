"""Discover: open the shelf, filter it, open a world and build it."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = json.loads((ROOT / "web/assets/discover/catalogue.json").read_text(encoding="utf-8"))


def fits(page, selector):
    return page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth + 1")


def test_discover_filters_opens_a_world_and_starts_its_build(atlas_page, tmp_path):
    page = atlas_page.page
    worlds = CATALOGUE["worlds"]
    page.locator("#discover-open").click()
    expect(page.locator("#tab-discover")).to_be_visible()
    expect(page.locator("#discover-open")).to_have_attribute("aria-current", "page")
    cards = page.locator("#discover-grid .discover-card")
    expect(cards).to_have_count(len(worlds))
    assert fits(page, "#tab-discover")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.wait_for_function("[...document.querySelectorAll('#discover-grid img')].slice(0, 4)"
                           ".every(image => image.complete && image.naturalWidth > 0)")
    page.screenshot(path=str(tmp_path / "discover.png"))

    # Two tags narrow to worlds with both; a rarity narrows again.
    page.locator('[data-discover-tag="ice"]').click()
    expect(page.locator('[data-discover-tag="ice"]')).to_have_attribute("aria-pressed", "true")
    icy = [row for row in worlds if "ice" in row["tags"]]
    expect(cards).to_have_count(len(icy))
    rarity = icy[0]["rarity"]
    page.locator("#discover-rarity").select_option(rarity)
    chosen = [row for row in icy if row["rarity"] == rarity]
    expect(cards).to_have_count(len(chosen))

    # The card is a button: the keyboard opens it.
    first = cards.first
    first.focus()
    page.keyboard.press("Enter")
    dialog = page.locator("#discover-detail")
    expect(dialog).to_be_visible()
    expect(page.locator("#discover-detail-title")).to_have_text(chosen[0]["name"])
    page.wait_for_function("document.querySelector('#discover-detail-plate').complete"
                           " && document.querySelector('#discover-detail-plate').naturalWidth > 0")
    assert fits(page, "#discover-detail")
    page.screenshot(path=str(tmp_path / "discover-world.png"))
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(first).to_be_focused()

    # Build: the server's job is stubbed, the generation window is real.
    started = []

    def build(route):
        started.append(json.loads(route.request.post_data))
        route.fulfill(json={"status": "started", "world_id": "discover-stub",
                            "seed": chosen[0]["recipe"]["seed"], "name": chosen[0]["name"]})

    page.route("**/api/discover/build", build)
    page.route("**/api/generate/status?world_id=discover-stub*", lambda route: route.fulfill(
        json={"status": "running", "world_id": "discover-stub", "progress": 4,
              "current_step": "Shaping the plates", "elapsed": 1, "kind": "generation"}))
    first.click()
    page.locator("#discover-build").click()
    expect(page.locator("#generation-modal")).to_be_visible(timeout=15000)
    assert started == [{"id": chosen[0]["id"]}]
    expect(dialog).not_to_be_visible()


def test_use_discover_shelves_with_and_without_an_open_world(atlas_page):
    page = atlas_page.page
    page.locator("#discover-open").click()
    shelf = page.locator("#discover-shelf")
    shelf.select_option("theme")
    page.locator('[data-discover-use="theme-atlas-light"]').click()
    expect(page.locator("html")).to_have_attribute("data-app-theme", "atlas-light")
    shelf.select_option("scene")
    page.get_by_role("button", name="Open the Library").click()
    atlas_page.open_fixture_world()
    page.locator("#discover-open").click()
    shelf.select_option("style")
    page.locator('[data-discover-use="style-portolan"]').click()
    expect(page.locator("#style-packs-preview")).to_be_visible()
    page.keyboard.press("Escape")
    shelf.select_option("city")
    page.locator('[data-discover-use="willow-ford"]').click()
    frame = page.frame_locator('iframe[src*="city-builder.html"]')
    expect(frame.locator("#city-name")).to_have_value("Willow Ford")
    expect(frame.locator("#city-status")).to_contain_text("Planned", timeout=90_000)
