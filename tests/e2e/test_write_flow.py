"""Author-owned Codex overrides survive reload without leaking test state."""

from __future__ import annotations

import json

import pytest


pytestmark = pytest.mark.e2e


def _open_lore_editor(page) -> None:
    editor = page.locator("#lore-editor")
    editor.wait_for(state="visible")
    if editor.get_attribute("open") is None:
        editor.locator(":scope > summary").click()
    page.locator("#lore-editor-body").wait_for(state="visible")


def test_codex_note_persists_and_can_be_cleanly_restored(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)

    raw_overrides = page.locator("#le-json")
    original_json = raw_overrides.input_value()
    slug = f"browser-note-{atlas_page.viewport['name']}"
    note = "This note was authored through the real Codex persistence flow."

    page.locator("#le-note-slug").fill(slug)
    page.locator("#le-note-text").fill(note)
    page.get_by_role("button", name="Save note", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")

    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    persisted = json.loads(raw_overrides.input_value())
    assert persisted["notes"][slug] == note

    # Restore the fixture's exact original overrides so both viewport runs and
    # local reruns remain independent.
    page.get_by_text("Advanced: raw JSON overrides", exact=True).click()
    raw_overrides.wait_for(state="visible")
    raw_overrides.fill(original_json)
    page.get_by_role("button", name="Save JSON", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")
