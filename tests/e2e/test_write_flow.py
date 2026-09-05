"""Author-owned Codex overrides survive reload without leaking test state."""

from __future__ import annotations

import json
import hashlib
import posixpath
import re
from urllib.parse import unquote
import zipfile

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


def test_inline_answer_failure_retains_draft_then_retry_persists(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page.locator('.codex-nav-link[data-view="questions"]').click()
    page.locator('a[href^="#atlas-question-edit-"]').first.click()
    form = page.locator(".author-answer")
    draft = "The pilgrims elect the keepers of the old well."
    form.locator("textarea").fill(draft)
    pattern = "**/lore_overrides"
    original = page.request.get(
        atlas_page.server.url.rstrip("/") + "/api/worlds/world_professionalization/lore_overrides").json()["overrides"]

    def fail_save(route):
        if route.request.method == "PATCH":
            route.fulfill(status=500, content_type="application/json",
                          body=json.dumps({"error": "Injected disk write failure"}))
        else:
            route.continue_()

    page.route(pattern, fail_save)
    form.get_by_role("link", name="Save answer", exact=True).click()
    form.locator("[data-author-answer-status]").filter(
        has_text="Not saved.").wait_for(state="visible")
    assert form.locator("textarea").input_value() == draft
    assert "is-answered" not in form.locator("..").get_attribute("class")
    # The deliberately failed HTTP request is part of the scenario.
    atlas_page.failures.console_errors[:] = [
        message for message in atlas_page.failures.console_errors if "500" not in message]
    page.unroute(pattern, fail_save)
    form.get_by_role("link", name="Save answer", exact=True).click()
    form.locator("[data-author-answer-status]").filter(
        has_text="Saved with the world").wait_for(state="visible", timeout=30_000)
    atlas_page.reload()
    atlas_page.open_workspace("write", "dossier")
    page.locator('.codex-nav-link[data-view="questions"]').click()
    page.locator('a[href^="#atlas-question-edit-"]').first.click()
    assert page.locator(".author-answer textarea").input_value() == draft
    page.locator('.codex-nav-link[data-view="notes"]').click()
    page.locator('#dossier-content h1').filter(
        has_text='Your canon').wait_for(state='visible')
    assert draft in page.locator('#dossier-content').inner_text()
    # Finish the author loop through the real download control. A saved
    # answer is not a usable deliverable if the exported pages lose it or
    # their image links only work while Atlas is running.
    with page.expect_download() as download:
        page.locator('#btn-export-obsidian-zip').click()
    archive = tmp_path / 'reader-vault.zip'
    download.value.save_as(archive)
    with zipfile.ZipFile(archive) as vault:
        files = set(vault.namelist())
        assert draft in vault.read('codex/_generated/Author_Notes.md').decode()
        manifest = json.loads(vault.read('codex/_generated/media-manifest.json'))
        assert len(manifest['media']) >= 2  # The fixture supplies both core maps.
        for media in manifest['media']:
            payload = vault.read('codex/_generated/' + media['path'])
            assert hashlib.sha256(payload).hexdigest() == media['sha256']
        references = []
        for name in sorted(files):
            if not name.endswith('.md'):
                continue
            for target in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', vault.read(name).decode()):
                resolved = posixpath.normpath(posixpath.join(
                    posixpath.dirname(name), unquote(target)))
                assert resolved in files, (name, target)
                references.append(resolved)
        assert len(references) >= 2
    _open_lore_editor(page)
    page.get_by_text("Advanced: raw JSON overrides", exact=True).click()
    page.locator("#le-json").fill(json.dumps(original))
    page.get_by_role("button", name="Save JSON", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")
