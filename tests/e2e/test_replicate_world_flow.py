"""Replicate this world names the world, and a Library card keeps one row.

Replicate fetched the world's ground as a 48 MB JSON recipe and posted it to
routes that refuse more than 36 MB, so it failed for every generated world.
The recipe now names the saved world and the studio reads its ground itself
(world/world_recipe.py, studio_routes/actions.py referenced_world_source).
"""

import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID

pytestmark = pytest.mark.e2e


def test_a_card_keeps_one_row_and_replicate_loads_the_world_into_create(atlas_page):
    page = atlas_page.page
    page.set_viewport_size({"width": 1280, "height": 720})
    card = page.locator("#archive-grid article.world-card").filter(
        has=page.locator(f'[data-world-id="{FIXTURE_ID}"]')).first
    card.wait_for(state="visible")
    # Open, Update, More and Delete on one line; the rest behind More.
    tops = card.locator(".card-actions > button, .card-actions > .card-more > button").evaluate_all(
        "nodes => nodes.filter(n => n.offsetParent).map(n => Math.round(n.getBoundingClientRect().top))")
    assert len(set(tops)) == 1, tops
    more = card.locator("[data-card-more]")
    more.focus()
    page.keyboard.press("Enter")
    menu = card.locator(".card-more-menu")
    expect(menu).to_be_visible()
    expect(more).to_have_attribute("aria-expanded", "true")
    items = menu.locator('[role="menuitem"]')
    expect(items.first).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(items.nth(1)).to_be_focused()
    page.keyboard.press("End")
    expect(items.last).to_be_focused()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(more).to_be_focused()

    atlas_page.open_fixture_world()
    atlas_page.open_world_panel().locator(".build-record-panel > summary").click()
    replicate = page.locator('#world-build-record [data-ui-action="replicate-world"]')
    replicate.wait_for(state="visible")
    with page.expect_response(lambda r: "/recipe?" in r.url) as recipe_reply:
        with page.expect_response("**/api/recipe/inspect") as inspect_reply:
            replicate.click()
    recipe = recipe_reply.value
    assert recipe.ok and len(recipe.body()) < 1024 * 1024
    assert recipe.json()["terrain_import"]["source_world"]
    assert inspect_reply.value.ok
    page.locator("#text-input-modal:not(.hidden)").wait_for()
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as reading:
        page.locator("#text-input-submit").click()
    assert reading.value.ok, reading.value.text()
    assert page.evaluate("state.terrainImportUpload.source_world") == FIXTURE_ID
    assert page.evaluate("state.terrainImportUpload.data_url") == ""
    # The recipe answered "How do you want to begin?".
    expect(page.locator("#create-start")).to_be_hidden()
