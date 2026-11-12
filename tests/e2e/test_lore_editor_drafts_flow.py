"""Words typed in the Lore editor and never saved come back after a reload."""
import pytest
from playwright.sync_api import expect

from test_write_flow import _open_lore_editor, _open_lore_section, _raw_overrides_text

pytestmark = pytest.mark.e2e


def test_an_unsaved_author_note_survives_closing_the_app(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    _raw_overrides_text(page)
    _open_lore_section(page, "Author notes")
    words = f"Half a thought about the salt road ({atlas_page.viewport['name']})."
    page.locator("#le-note-text").fill(words)

    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    _raw_overrides_text(page)
    _open_lore_section(page, "Author notes")
    expect(page.locator("#le-note-text")).to_have_value(words)
    expect(page.locator("#lore-editor-status")).to_contain_text("kept from last time")
    # Setting it aside is the author's choice: Reload the latest lore.
    page.locator("#le-reload-latest").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("reloaded the latest lore")
    assert page.evaluate("Object.keys(localStorage).filter(key => key.startsWith('cartovox.loreEditorDraft.v1:')).length") == 0
