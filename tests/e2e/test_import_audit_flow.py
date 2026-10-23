"""The Import route items of the 22 October author-experience audit.

A river-free outline used to be said to hold rivers, with "Keep the rivers I
drew" chosen for the author; its straits and inlets were filled in as land.
"""
import pytest

from e2e.test_v082_flow import open_create
from test_map_rivers import outline, sheet

pytestmark = pytest.mark.e2e


def _upload(page, name, data):
    with page.expect_response("**/api/import-workshop/inspect") as inspected:
        page.locator("#terrain-heightfield-file").set_input_files({
            "name": name, "mimeType": "image/png", "buffer": data})
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    return inspected.value.json()


def test_a_river_free_outline_keeps_its_water_and_says_what_rivers_would_change(atlas_page):
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    review = _upload(page, "outline.png", outline(ink=True))
    rivers = review["map_rivers"]
    assert rivers["chosen"] == "auto" and rivers["mode"] == "water"
    assert rivers["confidence"] == "low" and rivers["found"] > 0

    field = page.locator("[data-import-rivers-field]")
    expect(field.locator('[data-import-river-confidence="low"]')).to_be_visible()
    water = field.locator('[data-import-rivers][value="water"]')
    expect(water).to_be_checked()
    expect(field.locator('label:has([data-import-rivers][value="water"]) '
                         '[data-import-river-recommended]')).to_be_visible()
    change = field.locator("[data-import-river-change]")
    expect(change).to_be_visible()
    expect(change).to_contain_text("landmasses")
    # The candidates are drawn over the author's own map whichever answer stands.
    assert page.locator("[data-import-river-overlay]").count() == 1

    with page.expect_response("**/api/import-workshop/inspect") as kept:
        field.locator('[data-import-rivers][value="author"]').check()
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    answered = kept.value.json()
    assert answered["map_rivers"]["chosen"] == "author"
    assert answered["map_rivers"]["mode"] == "author"
    assert answered["after"]["land_share"] >= review["after"]["land_share"]
    expect(page.locator('[data-import-rivers][value="author"]')).to_be_checked()


def test_rivers_drawn_in_their_own_colour_are_kept_by_default(atlas_page):
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    review = _upload(page, "rivers.png", sheet())
    assert review["map_rivers"]["confidence"] == "high"
    assert review["map_rivers"]["mode"] == "author"
    field = page.locator("[data-import-rivers-field]")
    expect(field.locator('[data-import-river-confidence="high"]')).to_be_visible()
    expect(field.locator('[data-import-rivers][value="author"]')).to_be_checked()
