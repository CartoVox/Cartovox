"""Author-owned Codex overrides survive reload without leaking test state."""

from __future__ import annotations

import json
import hashlib
import posixpath
import re
import shutil
from pathlib import Path
from urllib.parse import unquote
import zipfile

import pytest


pytestmark = pytest.mark.e2e


def _submit_text(page, label: str, value: str) -> None:
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    field = modal.locator("#text-input-value")
    field.fill(value)
    modal.get_by_role("button", name=label, exact=True).click()
    modal.wait_for(state="hidden")


def _remove_manuscript_fixture(atlas_page, book: str, import_name: str = "") -> None:
    """Keep the shared disposable world identical across viewport runs."""
    novels = atlas_page.server.world_dir / "codex" / "novels"
    shutil.rmtree(novels / book, ignore_errors=True)
    trash = novels / ".trash"
    if trash.is_dir():
        for item in trash.iterdir():
            meta_path = item / "trash.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if meta.get("book") == book:
                shutil.rmtree(item, ignore_errors=True)
    if not import_name:
        return
    stem = Path(import_name).stem
    for path in (
        atlas_page.server.world_dir / "codex" / "Author imports" / f"{stem}.md",
        atlas_page.server.world_dir / "writing_imports" / "originals" / import_name,
    ):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    manifest_path = atlas_page.server.world_dir / "writing_imports" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    manifest["imports"] = [row for row in manifest.get("imports", [])
                           if row.get("original_name") != import_name]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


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


def test_manuscript_desk_plans_finds_recovers_and_persists(atlas_page):
    page = atlas_page.page
    book = f"Browser novel {atlas_page.viewport['name']}"
    chapter = "The Salt Gate"
    import_name = f"Browser import {atlas_page.viewport['name']}.md"
    _remove_manuscript_fixture(atlas_page, book, import_name)
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "manuscript")

        rail_toggle = page.locator(
            ".manuscript-rail > .panel-collapse-bar .panel-collapse-toggle")
        rail_toggle.wait_for(state="visible")
        assert rail_toggle.inner_text().strip() == ""
        assert rail_toggle.get_attribute("aria-label") == "Hide Manuscript chapters"
        rail_toggle.click()
        assert "is-panel-collapsed" in page.locator(".manuscript-rail").get_attribute("class")
        assert rail_toggle.get_attribute("aria-label") == "Show Manuscript chapters"
        rail_toggle.click()

        page.locator("#manuscript-new-book").click()
        _submit_text(page, "Create book", book)
        page.locator("#manuscript-book-select").wait_for(state="visible")
        assert page.locator("#manuscript-book-select").input_value() == book

        page.locator("#manuscript-new-chapter").click()
        _submit_text(page, "Create chapter", chapter)
        editor = page.locator(".manuscript-prose")
        editor.wait_for(state="visible")
        editor.fill("Mara reached Baraziath before the tide.\n\nThe bells answered.")
        page.locator("#manuscript-status").filter(
            has_text="Unsaved changes").wait_for(state="visible")
        page.locator("#manuscript-status").filter(
            has_text="Saved").wait_for(state="visible", timeout=10_000)

        page.locator("#manuscript-plan-toggle").click()
        page.locator("#manuscript-side-plan").wait_for(state="visible")
        page.locator("#manuscript-plan-pov").fill("Mara Venn")
        page.locator("#manuscript-plan-setting").fill("Salt Gate")
        page.locator("#manuscript-plan-labels").fill("Act I, arrival")
        page.locator("#manuscript-plan-synopsis").fill(
            "Mara crosses the drowned gate and hears the warning bell.")
        page.locator("#manuscript-target").fill("1200")
        page.locator("#manuscript-target").press("Tab")
        page.locator("#manuscript-chapter-status").select_option("revising")
        page.locator("#manuscript-plan-save").filter(
            has_text="Plan saved").wait_for(state="visible", timeout=10_000)

        page.locator("#manuscript-new-scene").click()
        _submit_text(page, "Add scene", "The Drowned Bell")
        page.locator("#manuscript-scenes-list").filter(
            has_text="The Drowned Bell").wait_for(state="visible")
        page.locator("#manuscript-status").filter(
            has_text="Saved").wait_for(state="visible", timeout=10_000)

        page.locator("#manuscript-search-toggle").click()
        page.locator("#manuscript-book-search").fill("Baraziath")
        page.locator("#manuscript-search-results .manuscript-search-result").filter(
            has_text=chapter).wait_for(state="visible", timeout=10_000)

        # Style is a first-class toolbar tool. Zoom changes only the writing
        # view, while page size is saved with the book for Read and export.
        page.locator("#manuscript-style-toggle").click()
        page.locator("#manuscript-side-style").wait_for(state="visible")
        page.locator("#manuscript-zoom-reset").click()
        base_size = float(editor.evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize)"))
        page.locator("#manuscript-zoom-in").click()
        page.locator("#manuscript-zoom-value").filter(has_text="110%").wait_for(
            state="visible")
        zoomed_size = float(editor.evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize)"))
        assert zoomed_size > base_size
        page.locator('[data-style-key="page_size"]').select_option("trade")
        assert page.locator('[data-style-key="page_size"]').input_value() == "trade"

        page.locator("#manuscript-plan-toggle").click()
        page.locator("#manuscript-delete-chapter").click()
        modal = page.locator("#text-input-modal")
        modal.wait_for(state="visible")
        modal.get_by_role("button", name="Move to trash", exact=True).click()
        modal.wait_for(state="hidden")
        page.locator("#manuscript-trash-open").click()
        restore = page.locator("#manuscript-trash-list").get_by_role(
            "button", name="Restore", exact=True)
        restore.wait_for(state="visible")
        restore.click()
        editor.wait_for(state="visible")
        assert "Baraziath" in editor.inner_text()

        atlas_page.reload()
        atlas_page.open_workspace("write", "manuscript")
        page.locator("#manuscript-book-select").select_option(book)
        page.locator('[data-chapter="The Salt Gate"]').click()
        editor.wait_for(state="visible")
        assert "The Drowned Bell" in editor.inner_text()
        page.locator("#manuscript-plan-toggle").click()
        assert page.locator("#manuscript-plan-pov").input_value() == "Mara Venn"
        assert page.locator("#manuscript-plan-setting").input_value() == "Salt Gate"
        page.locator("#manuscript-style-toggle").click()
        assert page.locator("#manuscript-zoom-value").inner_text() == "110%"
        assert page.locator('[data-style-key="page_size"]').input_value() == "trade"

        page.locator("#manuscript-import-file").set_input_files({
            "name": import_name,
            "mimeType": "text/markdown",
            "buffer": (b"# Imported scene\n\nThe courier returned to Baraziath.\n\n"
                       b"# Homecoming\n\nThe gate opened again.\n"),
        })
        page.locator("#manuscript-import-status").filter(
            has_text="Imported 2 chapters").wait_for(state="visible", timeout=10_000)
        editor.wait_for(state="visible")
        assert "courier returned" in editor.inner_text()
        assert page.locator('[data-chapter="Homecoming"]').is_visible()
    finally:
        _remove_manuscript_fixture(atlas_page, book, import_name)
