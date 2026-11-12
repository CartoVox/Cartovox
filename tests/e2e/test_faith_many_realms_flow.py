"""Faiths of the realms: one faith given to every realm at once from the Lore editor."""
import json

import pytest
from playwright.sync_api import expect

from test_write_flow import _open_lore_editor, _open_lore_section, _raw_overrides_text

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


LORE_FILES = ("world_lore.generated.json", "world_lore.json")


def _with_a_faith(world):
    """The fixture's lore names no faith; give it one, as a generated world
    has (in the generated lore an edit is applied over, and the applied
    lore), and return the files as they were."""
    before = {name: (world / name).read_text() for name in LORE_FILES}
    for name, text in before.items():
        lore = json.loads(text)
        lore["religions"] = [{"id": "religion_0", "name": "The Salt Choir", "followers": []}]
        (world / name).write_text(json.dumps(lore))
    return before


def test_a_faith_is_applied_to_every_realm(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    before = _with_a_faith(world)
    try:
        _apply_to_every_realm(atlas_page, world)
    finally:
        for name, text in before.items():
            (world / name).write_text(text)


def _apply_to_every_realm(atlas_page, world):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    original = _raw_overrides_text(page)
    _open_lore_section(page, "Faiths of the realms")
    faith = page.locator("#le-faith-select")
    expect(faith.locator("option").first).to_be_attached()
    chosen = faith.input_value()
    page.locator("#le-faith-all").click()
    boxes = page.locator("#le-faith-realms input[type=checkbox]")
    count = boxes.count()
    assert count > 0 and page.locator("#le-faith-realms input:checked").count() == count
    with page.expect_response(lambda response: response.url.endswith("/lore_overrides")
                              and response.request.method == "PATCH" and response.status == 200):
        page.locator("#le-apply-faith").click()
    saved = json.loads((world / "lore_overrides.json").read_text())
    assert len(saved["religions"][chosen]["followers"]) == count
    # Leave the fixture as it was for the other viewports.
    _open_lore_section(page, "Raw JSON overrides")
    page.locator("#le-json").fill(original)
    page.get_by_role("button", name="Save JSON", exact=True).click()
    page.locator("#lore-editor-status").filter(has_text="saved & reapplied").wait_for(state="visible")
