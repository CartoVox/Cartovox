"""Author-owned Codex overrides survive reload without leaking test state."""

from __future__ import annotations

from compendium_helpers import open_compendium_section, open_compendium_transfers

import json
import hashlib
import posixpath
import re
import shutil
from pathlib import Path
from urllib.parse import quote, unquote
import zipfile
import unicodedata

import pytest


pytestmark = pytest.mark.e2e


def open_more_menu(page):
    """Reach a writing tool: the rarer marks live in the strip's Format menu."""
    if page.locator("#write-more").count():
        page.evaluate("document.getElementById('write-more').open = true")
    return page


def open_panel(page, tab):
    """Open the manuscript panel on a tab.

    The strip's one toggle opens it; the panel's own tabs switch it, and
    they are inside the panel, so it has to be showing first.
    """
    side = page.locator('#manuscript-side')
    if side.evaluate("el => el.classList.contains('hidden')"):
        page.locator('#write-panel-toggle').click()
        side.wait_for(state='visible')
    page.locator(f'#manuscript-side-tabs [data-side-tab="{tab}"]').click()
    return page


def open_chapter_menu(page):
    """Reach a chapter action: they live in the strip's Chapter menu."""
    menu = page.locator("#write-chapter-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
    return page


def open_book_menu(page):
    """Reach a book-level control: they live in the strip's Book tools menu."""
    menu = page.locator("#write-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-book-menu').open = true")
    return page


def open_manage_books(page):
    """Reach New book, Import book, Import Scrivener, Rename or Trash book.

    With a book open they live in the column's Book group, behind Manage;
    with no book they already stand open, and opening it again is harmless.
    """
    menu = page.locator("#write-rail-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-rail-book-menu').open = true")
    return page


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


def _open_lore_section(page, label: str) -> None:
    """Open the Lore editor on one section, as an author does.

    Since the 2026-10-07 workspace pass the editor shows one section at a
    time, chosen from its Section menu; the other sections stay in the DOM
    (drafts and saves keep their owners) but are hidden.
    """
    _open_lore_editor(page)
    page.locator("#lore-editor-body").get_by_role(
        "combobox", name="Jump to a Lore editor section").select_option(label=label)


def _raw_overrides_text(page) -> str:
    """The Lore editor's raw JSON once the open world's lore has arrived.

    Opening a world reads its lore after the world itself, and a reload
    restores the last world in the background after the Library shows. Until
    that read lands the box is empty, so a journey that reads it straight
    after opening the editor raced the startup restore and lost under load.
    """
    page.wait_for_function(
        "() => (document.getElementById('le-json')?.value || '').trim() !== ''")
    return page.locator("#le-json").input_value()


def test_codex_note_persists_and_can_be_cleanly_restored(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)

    raw_overrides = page.locator("#le-json")
    original_json = _raw_overrides_text(page)
    slug = f"browser-note-{atlas_page.viewport['name']}"
    note = "This note was authored through the real Codex persistence flow."

    _open_lore_section(page, "Author notes")
    page.locator("#le-note-slug").fill(slug)
    page.locator("#le-note-text").fill(note)
    page.get_by_role("button", name="Save note", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")

    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    persisted = json.loads(_raw_overrides_text(page))
    assert persisted["notes"][slug] == note

    # Restore the fixture's exact original overrides so both viewport runs and
    # local reruns remain independent.
    _open_lore_section(page, "Raw JSON overrides")
    raw_overrides.wait_for(state="visible")
    raw_overrides.fill(original_json)
    page.get_by_role("button", name="Save JSON", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")


def test_inline_answer_failure_retains_draft_then_retry_persists(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, 'questions')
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
    open_compendium_section(page, 'questions')
    page.locator('a[href^="#atlas-question-edit-"]').first.click()
    assert page.locator(".author-answer textarea").input_value() == draft
    open_compendium_section(page, 'notes')
    page.locator('#dossier-content h1').filter(
        has_text='Your canon').wait_for(state='visible')
    assert draft in page.locator('#dossier-content').inner_text()
    # Finish the author loop through the real download control. A saved
    # answer is not a usable deliverable if the exported pages lose it or
    # their image links only work while CartoVox is running.
    open_compendium_transfers(page)
    with page.expect_download() as download:
        page.locator('#btn-export-obsidian-zip').click()
    archive = tmp_path / 'reader-vault.zip'
    download.value.save_as(archive)
    with zipfile.ZipFile(archive) as vault:
        files = set(vault.namelist())
        assert draft in vault.read('Compendium/_generated/Author_Notes.md').decode()
        manifest = json.loads(vault.read('Compendium/_generated/media-manifest.json'))
        assert len(manifest['media']) >= 2  # The fixture supplies both core maps.
        for media in manifest['media']:
            payload = vault.read('Compendium/_generated/' + media['path'])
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
    _open_lore_section(page, "Raw JSON overrides")
    page.locator("#le-json").fill(json.dumps(original))
    page.get_by_role("button", name="Save JSON", exact=True).click()
    page.locator("#lore-editor-status").filter(
        has_text="saved & reapplied").wait_for(state="visible")


def test_manuscript_desk_plans_finds_recovers_and_persists(atlas_page):
    page = atlas_page.page
    book = f"Browser novel {atlas_page.viewport['name']}"
    chapter = "The Salt Gate"
    import_name = f"Browser import {atlas_page.viewport['name']}.md"
    book_import = f"Whole book {atlas_page.viewport['name']}.md"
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

        open_manage_books(page)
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

        # Collapsing chapters must give its dimension to the writing desk.
        # Exercise both supported text sizes while a real caret and saved
        # status are present; the old compact grid left its 34vh rail track
        # allocated and reduced the prose area instead of enlarging it.
        for text_scale in ("1", "1.25"):
            page.locator('html').evaluate(
                "(root, scale) => root.setAttribute('data-text-scale', scale)",
                text_scale)
            before_main = page.locator('#manuscript-main').bounding_box()
            before_editor = page.locator(
                '.manuscript-editor-pane').bounding_box()
            editor.evaluate("""element => {
              element.focus();
              const selection = getSelection();
              const range = document.createRange();
              range.selectNodeContents(element);
              range.collapse(false);
              selection.removeAllRanges();
              selection.addRange(range);
            }""")
            rail_toggle.click()
            page.locator('.manuscript-rail.is-panel-collapsed').wait_for()
            after_main = page.locator('#manuscript-main').bounding_box()
            after_editor = page.locator(
                '.manuscript-editor-pane').bounding_box()
            assert page.evaluate("""() => {
              const editor = document.querySelector('.manuscript-prose');
              const selection = getSelection();
              return selection.rangeCount > 0
                && editor.contains(selection.anchorNode);
            }"""), f"caret was lost at {text_scale} text scale"
            assert page.locator('#manuscript-status').is_visible()
            assert after_editor['height'] >= before_editor['height'] - 1
            if atlas_page.viewport['width'] <= 760:
                assert after_main['height'] > before_main['height'] + 100
            else:
                assert after_main['width'] > before_main['width'] + 100
            assert page.evaluate(
                'document.documentElement.scrollWidth <= innerWidth')
            rail_toggle.click()
            page.locator('.manuscript-rail:not(.is-panel-collapsed)').wait_for()
        page.locator('html').evaluate(
            "root => root.setAttribute('data-text-scale', '1')")

        open_panel(page, "plan")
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

        # A scene break is a marker in the prose; its title lives in the
        # manifest and shows on the marker, in the list and in the binder.
        page.locator("#manuscript-new-scene").click()
        page.locator(".manuscript-scene-break").wait_for(state="attached", timeout=10_000)
        page.locator("#manuscript-scene-title").fill("The Drowned Bell")
        page.locator("#manuscript-scenes-list").filter(
            has_text="The Drowned Bell").wait_for(state="visible", timeout=10_000)
        page.locator("#manuscript-scene-save").filter(
            has_text="Scene saved").wait_for(state="visible", timeout=10_000)
        page.locator("#manuscript-status").filter(
            has_text="Saved").wait_for(state="visible", timeout=10_000)
        assert "The Drowned Bell" in page.locator(".manuscript-scene-break").text_content()
        assert "The Drowned Bell" in page.locator("#manuscript-chapter-list").inner_text()

        open_panel(page, "search")
        page.locator("#manuscript-book-search").fill("Baraziath")
        page.locator("#manuscript-search-results .manuscript-search-result").filter(
            has_text=chapter).wait_for(state="visible", timeout=10_000)

        # Style is a first-class toolbar tool. Zoom changes only the writing
        # view, while page size is saved with the book for Read and export.
        open_panel(page, "style")
        page.locator("#manuscript-side-style").wait_for(state="visible")
        page.locator("#manuscript-zoom-reset").click()
        measured = "node => [parseFloat(getComputedStyle(node).fontSize), " \
                   "parseFloat(getComputedStyle(node).maxWidth)]"
        base_size, base_measure = editor.evaluate(measured)
        page.locator("#manuscript-zoom-in").click()
        page.locator("#manuscript-zoom-value").filter(has_text="110%").wait_for(
            state="visible")
        zoomed_size, zoomed_measure = editor.evaluate(measured)
        assert zoomed_size > base_size
        # Zoom is a view scale: the column grows with the letters, so the
        # words on a line stay the words on a line and the window is used.
        assert zoomed_measure > base_measure, (base_measure, zoomed_measure)
        # And the column's own width still saves with the book.
        with page.expect_response(lambda response:
                response.request.method == "PATCH"
                and response.url.endswith("/manuscript")
                and response.request.post_data_json.get("action") == "set_style"
                and response.request.post_data_json.get("style", {}).get("measure") == "wide") as saved_style:
            page.locator("#manuscript-side-style [data-style-key='measure']").select_option("wide")
        assert saved_style.value.ok, saved_style.value.text()
        page.wait_for_function("""before => {
          const editor = document.querySelector('#manuscript-editor-pane .manuscript-prose');
          return editor && parseFloat(getComputedStyle(editor).maxWidth) > before;
        }""", arg=zoomed_measure)
        widened = editor.evaluate("node => parseFloat(getComputedStyle(node).maxWidth)")
        assert widened > zoomed_measure, (zoomed_measure, widened)
        page.locator('[data-style-key="page_size"]').select_option("trade")
        assert page.locator('[data-style-key="page_size"]').input_value() == "trade"

        open_chapter_menu(page)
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
        assert "The Drowned Bell" in editor.text_content()
        open_panel(page, "plan")
        assert page.locator("#manuscript-plan-pov").input_value() == "Mara Venn"
        assert page.locator("#manuscript-plan-setting").input_value() == "Salt Gate"
        open_panel(page, "style")
        assert page.locator("#manuscript-zoom-value").inner_text() == "110%"
        assert page.locator('[data-style-key="page_size"]').input_value() == "trade"

        page.locator("#manuscript-import-file").set_input_files({
            "name": import_name,
            "mimeType": "text/markdown",
            "buffer": (b"# Imported scene\n\nThe courier returned to Baraziath.\n\n"
                       b"# Homecoming\n\nThe gate opened again.\n"),
        })
        modal = page.locator("#text-input-modal")
        modal.wait_for(state="visible", timeout=10_000)
        assert "Imported scene" in modal.inner_text()
        assert "Homecoming" in modal.inner_text()
        modal.get_by_role("button", name="Import 2 chapters", exact=True).click()
        modal.wait_for(state="hidden")
        page.locator("#manuscript-import-status").filter(
            has_text="Imported 2 chapters").wait_for(state="visible", timeout=10_000)
        editor.wait_for(state="visible")
        assert "courier returned" in editor.inner_text()
        assert page.locator('[data-chapter="Homecoming"]').is_visible()

        # The other door: a whole manuscript, which makes its own book and
        # keeps the chapters the reader found in it.
        open_manage_books(page)
        with page.expect_file_chooser() as chooser:
            page.locator("#manuscript-import-book").click()
        chooser.value.set_files({
            "name": book_import,
            "mimeType": "text/markdown",
            "buffer": ("# First light\n\nThe road ran east.\n\n"
                       "# Second light\n\nThe road ran west.\n\n"
                       "# Third light\n\nThe road ended.\n").encode(),
        })
        modal.wait_for(state="visible", timeout=10_000)
        assert "new book of their own" in modal.inner_text()
        modal.get_by_role("button", name="Import 3 chapters", exact=True).click()
        modal.wait_for(state="hidden")
        page.locator("#manuscript-import-status").filter(
            has_text="Imported 3 chapters").wait_for(state="visible", timeout=10_000)
        assert page.locator("#manuscript-book-select").input_value() == Path(book_import).stem
        for title in ("First light", "Second light", "Third light"):
            assert page.locator(f'[data-chapter="{title}"]').count() == 1, title
    finally:
        _remove_manuscript_fixture(atlas_page, book, import_name)
        _remove_manuscript_fixture(atlas_page, Path(book_import).stem, book_import)


def test_manuscript_read_print_and_immediate_export_keep_the_entire_book(atlas_page, tmp_path):
    """A long paragraph must flow across real PDF pages without losing text."""
    from pypdf import PdfReader

    page = atlas_page.page
    book = f"Print book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    words = [f'passage{index:04d}' for index in range(1800)]

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    figures = page.request.get(base + '/manuscript/figures').json()['figures']
    figure = figures[0]['path']
    command({'action': 'create_chapter', 'book': book, 'title': 'Arrival',
             'markdown': ' '.join(words) + f'\n\n![[{figure}|Reference map]]\n'})
    command({'action': 'create_chapter', 'book': book, 'title': 'Return',
             'markdown': 'The final chapter remains readable.\n'})
    command({'action': 'set_style', 'book': book, 'style': {
        'page_size': 'trade', 'page_margin': 'narrow', 'header': 'chapter',
        'footer': 'page-title', 'font': 'palatino', 'line_height': '2',
    }})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('.manuscript-prose').wait_for(state='visible')
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    page.locator('#manuscript-read-info').filter(has_text='2 chapters').wait_for(state='visible')
    page.screenshot(path=str(tmp_path / 'read-view.png'))
    body = page.locator('.manuscript-read-chapter').first
    assert 'passage1799' in body.inner_text()
    assert body.evaluate('node => node.scrollHeight <= node.clientHeight + 1')
    page.evaluate('window.print = () => { window.__manuscriptPrintRequested = true; }')
    page.locator('#manuscript-read-print').click()
    page.wait_for_function('window.__manuscriptPrintRequested === true')
    pdf_path = tmp_path / 'manuscript.pdf'
    page.pdf(path=str(pdf_path), prefer_css_page_size=True, print_background=True)
    pdf = PdfReader(str(pdf_path))
    assert len(pdf.pages) > 3
    texts = [unicodedata.normalize("NFKC", pdf_page.extract_text()) for pdf_page in pdf.pages]
    printed_words = re.findall(r'passage\d{4}', '\n'.join(texts))
    assert printed_words == words
    assert 'The final chapter remains readable.' in texts[-1]
    assert 'Chapter 2: Return' in texts[-1]
    assert any('Reference map' in text for text in texts)
    for pdf_page in pdf.pages:
        assert abs(float(pdf_page.mediabox.width) - 432) < 1
        assert abs(float(pdf_page.mediabox.height) - 648) < 1
    assert 'Chapter 1: Arrival' in texts[2]  # A continued page has the running header.
    assert book in texts[2]
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    assert page.locator('#manuscript-print-root').count() == 0
    page.locator('#manuscript-read-close').click()

    # Export straight from a fresh keystroke through the actual download UI.
    editor = page.locator('.manuscript-prose')
    editor.fill('The newest sentence must be in the downloaded manuscript.')
    with page.expect_download() as download:
        open_book_menu(page)
        page.locator('#manuscript-export').select_option('markdown')
    exported = tmp_path / 'manuscript.md'
    download.value.save_as(exported)
    assert 'The newest sentence must be in the downloaded manuscript.' in exported.read_text()
    assert 'The final chapter remains readable.' in exported.read_text()
    assert editor.is_visible()  # Download did not navigate away from the desk.
    # Fetched like every export: it ends with a "Saved …" notice, not an
    # aborted navigation.
    page.locator('.interaction-notice.is-completed', has_text='Saved').first.wait_for(state='visible')


def test_manuscript_removal_confirmation_cancel_and_undo(atlas_page):
    """Native insert dialogs must not make the shared confirmation inert."""
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Removal book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})
    command({'action': 'create_book', 'title': book})
    figure = page.request.get(base + '/manuscript/figures').json()['figures'][0]['path']
    command({'action': 'create_chapter', 'book': book, 'title': 'One',
             'markdown': f'Hello [words stay](https://example.com).\n\n![[{figure}|Reference map]]\n'})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        editor = page.locator('.manuscript-prose')
        editor.wait_for(state='visible')
        editor.get_by_role('button', name='Edit map & caption').click()
        panel = page.locator('#manuscript-insert-dialog')
        panel.get_by_role('button', name='Remove map', exact=True).click()
        confirm = page.locator('#text-input-modal')
        expect(confirm).to_be_visible()
        expect(confirm.get_by_role('button', name='Remove map', exact=True)).to_be_focused()
        assert not panel.evaluate("node => node.matches(':modal')")
        confirm.get_by_role('button', name='Cancel', exact=True).last.click()
        assert panel.evaluate("node => node.matches(':modal')")
        expect(panel.locator('#manuscript-caption')).to_have_value('Reference map')
        panel.get_by_role('button', name='Remove map', exact=True).click()
        confirm.get_by_role('button', name='Remove map', exact=True).click()
        expect(editor.locator('figure')).to_have_count(0)
        page.get_by_role('button', name='Undo', exact=True).click()
        expect(editor.locator('figure')).to_have_count(1)
        editor.get_by_role('link', name='words stay', exact=True).click()
        open_more_menu(page)
        page.locator('#manuscript-link-edit').click()
        panel.get_by_role('button', name='Remove link', exact=True).click()
        confirm.get_by_role('button', name='Remove link', exact=True).click()
        expect(editor.get_by_role('link', name='words stay')).to_have_count(0)
        expect(editor).to_contain_text('Hello words stay.')
        page.get_by_role('button', name='Undo', exact=True).click()
        expect(editor.get_by_role('link', name='words stay')).to_have_count(1)
        page.locator('#manuscript-status').filter(has_text='Saved').wait_for(state='visible')
    finally:
        _remove_manuscript_fixture(atlas_page, book)


def test_insights_tables_show_prose_not_markup(atlas_page):
    """Every Insights cell is text the author can read.

    The readability table wants an aside beside one of its labels, and the
    row used to carry an <em> inside the string it handed the shared table
    helper — which escapes every cell, so the angle brackets were printed
    to the reader. A cell that reads as a tag is that bug returning,
    whichever row grew the markup. A bare < is not the test: the sentence
    tiers are honestly named "<5 (1–4)".
    """
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Insights book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'The Reading',
             'markdown': ('Mara walked the drowned gate while the tide went out, and the '
                          'bells answered her slowly from the far shore.\n\n'
                          '"Go now," she said. "The water was lifted by the moon, and it '
                          'will be taken back again before morning."\n\n'
                          'He looked at the salt line. The road ran east. Nothing was said '
                          'by either of them for a long while.\n')})
    command({'action': 'set_scene', 'book': book, 'chapter': 'The Reading', 'scene': 'open',
             'details': {'pov': 'Mara'}})

    # Escaped markup reaches inner_text as a tag again, so one pattern
    # catches both the <em> that started this and any entity smuggled in.
    tag = re.compile(r'</?[a-zA-Z][^<>]*>|&[a-z]+;')

    def assert_cells_read_as_prose(scope):
        cells = page.locator(f'{scope} .ms-table td')
        expect(cells.first).to_be_visible()
        texts = cells.all_inner_texts()
        for text in texts:
            assert not tag.search(text), f'{scope}: {text!r}'
        return texts

    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')

        # The side panel renders the short tables from the same helper.
        open_panel(page, 'insights')
        page.locator('#manuscript-side-insights').wait_for(state='visible')
        assert_cells_read_as_prose('#manuscript-side-insights')

        # The full view at chapter scope is where Readability & voice lives.
        open_book_menu(page)
        page.locator('#manuscript-insights-toggle').click()
        view = page.locator('#manuscript-insights-view')
        view.locator('.ms-table').first.wait_for(state='visible', timeout=30_000)
        assert page.locator(
            '#manuscript-insights-scope-view [data-insights-scope="chapter"]'
        ).get_attribute('aria-pressed') == 'true'
        expect(view).to_contain_text('Flesch Reading Ease')
        assert len(assert_cells_read_as_prose('#manuscript-insights-view')) > 20

        # The aside is real markup, not a string the helper had to escape,
        # and it says which band the score fell in.
        note = view.locator('.ms-table td .ms-cell-note').first
        expect(note).to_be_visible()
        band = note.inner_text().strip()
        assert ' — ' in band and not tag.search(band), band
        label = view.locator('.ms-table td', has=page.locator('.ms-cell-note')).first
        assert label.inner_text().startswith('Flesch Reading Ease'), label.inner_text()

        # At book scope the Dialogue section reads the book by point of view.
        page.locator('#manuscript-insights-scope-view [data-insights-scope="book"]').click()
        expect(view).to_contain_text('By point of view', timeout=30_000)
        row = view.locator('.ms-table tr', has=page.locator('td', has_text='Mara')).first
        expect(row).to_be_visible()
        assert_cells_read_as_prose('#manuscript-insights-view')
        page.locator('#manuscript-insights-close').click()
    finally:
        _remove_manuscript_fixture(atlas_page, book)


def test_a_chapter_journey_calendar_and_weather_are_drawn_and_placed(atlas_page):
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Figures book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'Crossing',
             'markdown': 'Leaving Westhaven.\n\n<!-- atlas:scene id=s1 -->\n\nReaching Eastmere.\n'})
    for scene, details in (('open', {'location_id': 'cities:C1', 'day': 20}),
                           ('s1', {'location_id': 'cities:s1', 'day': 34})):
        command({'action': 'set_scene', 'book': book, 'chapter': 'Crossing', 'scene': scene, 'details': details})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_panel(page, 'plan')
        prose = page.locator('.manuscript-prose')
        page.locator('#manuscript-figure-journey').click()
        expect(prose).to_contain_text('The journey of Crossing: Westhaven → Eastmere, days 20–34', timeout=20_000)
        expect(prose.locator('img[src*="journey-crossing.png"]')).to_have_count(1)
        page.locator('#manuscript-figure-calendar').click()
        expect(prose).to_contain_text('Crossing on the year: days 20, 34', timeout=20_000)
        expect(prose.locator('img[src*="calendar-crossing.png"]')).to_have_count(1)
        page.locator('#manuscript-figure-weather').click()
        expect(prose).to_contain_text('Weather in Crossing: 2 scenes', timeout=20_000)
        expect(prose.locator('img[src*="weather-crossing.png"]')).to_have_count(1)
    finally:
        _remove_manuscript_fixture(atlas_page, book)


def _record_lore_status(page):
    """Every line the Lore editor's status says, kept as it is said.

    "saved & reapplied" stands for 2.5 s and then the badge goes back to
    its resting words. Renaming the world moves its folder and redraws the
    map, and on a loaded machine the page was busy past those 2.5 s, so a
    wait for the words on screen could miss them although the save had
    worked. A MutationObserver records each line before the reset can run.
    """
    page.evaluate("""() => {
      const node = document.getElementById('lore-editor-status');
      window.__loreStatusSaid = [];
      new MutationObserver(() => window.__loreStatusSaid.push(node.textContent))
        .observe(node, {childList: true, characterData: true, subtree: true});
    }""")

    def said(text, action):
        page.evaluate("() => { window.__loreStatusSaid.length = 0; }")
        action()
        page.wait_for_function(
            "text => window.__loreStatusSaid.some(line => line.includes(text))", arg=text)
    return said


def test_a_canon_edit_is_undone_and_redone_from_the_lore_editor(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    raw_overrides = page.locator("#le-json")
    original_json = raw_overrides.input_value()
    said = _record_lore_status(page)
    try:
        assert page.locator("#le-undo").is_disabled()
        name = f"Undo World {atlas_page.viewport['name']}"
        _open_lore_section(page, "World name")
        page.locator("#le-world-name").fill(name)
        said("saved & reapplied", page.locator("#le-apply-world-name").click)
        assert json.loads(raw_overrides.input_value())["renames"]["world"] == name
        assert page.locator("#le-undo").get_attribute("aria-description") == f"Undo renaming the world to {name}"
        said(f"undid renaming the world to {name}", page.locator("#le-undo").click)
        assert json.loads(raw_overrides.input_value()).get("renames", {}).get("world") != name
        said(f"redid renaming the world to {name}", page.locator("#le-redo").click)
        assert json.loads(raw_overrides.input_value())["renames"]["world"] == name
    finally:
        _open_lore_section(page, "Raw JSON overrides")
        raw_overrides.wait_for(state="visible")
        raw_overrides.fill(original_json)
        said("saved & reapplied", page.get_by_role("button", name="Save JSON", exact=True).click)


def test_insights_credit_dialogue_to_the_characters_tags_name(atlas_page):
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Speakers book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    character = atlas_page.server.world_dir / 'codex' / 'characters' / 'Mara Venn.md'

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_character', 'name': 'Mara Venn', 'fields': {'aliases': 'the Captain'}})
    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'At the gate',
             'markdown': ('"We sail at dawn," said Mara. "All of us."\n\n'
                          '"Not I," the ferryman answered.\n\n'
                          '"Then stay," replied the Captain.\n')})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_book_menu(page)
        page.locator('#manuscript-insights-toggle').click()
        view = page.locator('#manuscript-insights-view')
        page.locator('#manuscript-insights-scope-view [data-insights-scope="book"]').click()
        expect(view).to_contain_text('By speaker', timeout=30_000)
        row = view.locator('.ms-table tr', has=page.locator('td', has_text='Mara Venn')).first
        expect(row).to_be_visible()
        cells = row.locator('td').all_inner_texts()
        assert cells[:3] == ['Mara Venn', '3', '9'], cells
        expect(view).to_contain_text('of the dialogue has a named speaker')
        page.locator('#manuscript-insights-close').click()
    finally:
        _remove_manuscript_fixture(atlas_page, book)
        character.unlink(missing_ok=True)


def test_a_scrivener_project_imports_as_a_book_both_ways(atlas_page, tmp_path):
    """A tester's .scriv was refused; now the binder itself becomes the book.

    macOS uploads a picked .scriv package zipped; Windows keeps it a folder,
    which the Import Scrivener button picks. Both must make the same book.
    """
    from tests.test_scrivener_import import _scrivener3_project, _zip

    page = atlas_page.page
    name = f"Salt Roads {atlas_page.viewport['name']}"
    zipped_name = f"Zipped Roads {atlas_page.viewport['name']}"
    world = atlas_page.server.world_dir
    project = tmp_path / f"{name}.scriv"
    for path, data in _scrivener3_project().items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_bytes(data)

    def clean():
        for book in (name, zipped_name):
            _remove_manuscript_fixture(atlas_page, book)
            for kept in (world / "writing_imports" / "originals").glob(f"{book}*.zip"):
                kept.unlink()

    def import_and_check(book):
        modal = page.locator("#text-input-modal")
        modal.wait_for(state="visible", timeout=10_000)
        text = modal.inner_text()
        assert "The Salt Road" in text and "Epilogue" in text
        modal.get_by_role("button", name="Import 3 chapters", exact=True).click()
        modal.wait_for(state="hidden")
        page.locator("#manuscript-import-status").filter(
            has_text="Imported 3 chapters").wait_for(state="visible", timeout=10_000)
        assert page.locator("#manuscript-book-select").input_value() == book
        for title in ("The Salt Road", "Chapter 2", "Epilogue"):
            assert page.locator(f'[data-chapter="{title}"]').count() == 1, title
        editor = page.locator(".manuscript-prose")
        editor.wait_for(state="visible")
        assert "caravan came in at dusk" in editor.inner_text()

    clean()
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "manuscript")
        open_manage_books(page)
        button = page.locator("#manuscript-import-scrivener")
        button.wait_for(state="visible")
        assert button.inner_text().strip() == "Import Scrivener"
        page.locator("#manuscript-import-folder").set_input_files(project)
        import_and_check(name)

        # "Import book" with a zipped project, as a Mac's file dialog sends it.
        open_manage_books(page)
        with page.expect_file_chooser() as chooser:
            page.locator("#manuscript-import-book").click()
        chooser.value.set_files({
            "name": f"{zipped_name}.scriv.zip", "mimeType": "application/zip",
            "buffer": _zip(_scrivener3_project(), folder=f"{zipped_name}.scriv")})
        import_and_check(zipped_name)
        chapters = json.loads((world / "codex" / "novels" / zipped_name / "manuscript.json")
                              .read_text(encoding="utf-8"))["chapters"]
        assert chapters[0]["synopsis"] == "The arrival at Saltmere."
        assert [scene["title"] for scene in chapters[0]["scenes"]] == ["Arrival", "Night market"]
    finally:
        clean()


def test_chapter_rows_show_whole_titles_and_open_beside_from_their_own_gutter(atlas_page):
    """A long chapter title wraps in the narrow rail instead of ending in "…",
    and the hover action sits in a gutter of its own beside it."""
    from clipped_text import format_rows, scan
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Long titles {atlas_page.viewport['name']}"
    base = "/api/worlds/world_professionalization"
    _remove_manuscript_fixture(atlas_page, book)

    def command(body):
        return page.evaluate("""async ({url, body}) => {
          const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          const value = await r.json(); if (!r.ok) throw Error(value.error); return value;
        }""", {"url": base + "/manuscript", "body": body})

    title = "The Long Night Before the Bells of Harrowgate Rang"
    command({"action": "create_book", "title": book})
    command({"action": "create_chapter", "book": book, "title": "The Gate", "markdown": "The gate stood open.\n"})
    command({"action": "create_chapter", "book": book, "title": title, "markdown": "The bell tower.\n"})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    page.locator("#manuscript-editor-pane .manuscript-prose").wait_for(state="visible")
    row = page.locator("#manuscript-chapter-list li[data-chapter-row]").filter(has_text=title)
    row.hover()
    expect(row.locator(".manuscript-chapter-title")).to_have_text(title)
    cut = [hit for hit in scan(page) if "manuscript-chapter" in hit["selector"]]
    assert not cut, format_rows(cut)
    beside = row.locator(".manuscript-chapter-beside")
    if beside.evaluate("el => getComputedStyle(el).position") == "absolute":
        expect(beside).to_have_css("opacity", "1")
        button = beside.bounding_box()
        for part in (".manuscript-chapter-title", ".manuscript-chapter-meta"):
            text = row.locator(part).bounding_box()
            assert text["x"] + text["width"] <= button["x"] + 1, (part, text, button)
    expect(beside).to_have_accessible_name("Open beside")


def test_two_chapters_write_side_by_side_and_a_passage_moves_across(atlas_page):
    """The chapter beside is a second whole editor, not a reading pane.

    Both panes save their own chapter; the pane with focus is the one the
    strip, the chapter list and the status line describe; a passage cut
    from one lands in the other with its emphasis and a fresh id for the
    scene marker it carried; the split survives a reload; on a narrow
    window the panes stack.
    """
    page = atlas_page.page
    book = f"Split novel {atlas_page.viewport['name']}"
    base = "/api/worlds/world_professionalization"
    _remove_manuscript_fixture(atlas_page, book)

    def command(body):
        return page.evaluate("""async ({url, body}) => {
          const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          const value = await r.json(); if (!r.ok) throw Error(value.error); return value;
        }""", {"url": base + "/manuscript", "body": body})

    def saved(file):
        return page.request.get(
            f"{atlas_page.server.url}{base}/manuscript/chapter?book={quote(book)}&chapter={quote(file)}"
        ).json()["markdown"]

    command({"action": "create_book", "title": book})
    command({"action": "create_chapter", "book": book, "title": "The Gate",
             "markdown": "The gate stood open.\n\n**A bold move.**\n\n<!-- atlas:scene id=s1 -->\n\nThe bell rang twice.\n"})
    command({"action": "create_chapter", "book": book, "title": "The Bell",
             "markdown": "The bell tower.\n\n<!-- atlas:scene id=s1 -->\n\nA scene of its own.\n"})
    manifest = page.request.get(f"{atlas_page.server.url}{base}/manuscript").json()
    chapters = next(row for row in manifest["books"] if row["title"] == book)["chapters"]
    gate, bell = (next(row["file"] for row in chapters if row["title"] == title) for title in ("The Gate", "The Bell"))

    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    main = page.locator("#manuscript-editor-pane .manuscript-prose")
    main.wait_for(state="visible")
    main.filter(has_text="The gate stood open.").wait_for(state="visible")

    # The chapter row offers "Open beside"; it comes up with the pointer.
    row = page.locator(f'#manuscript-chapter-list li[data-chapter-row="{bell}"]')
    row.hover()
    # Over a row it keeps a gutter of its own: laid over the chapter's text it
    # caught clicks meant for the chapter (where there is a pointer to hover).
    beside_button = row.locator(".manuscript-chapter-beside")
    if beside_button.evaluate("el => getComputedStyle(el).position") == "absolute":
        button = beside_button.bounding_box()
        for part in (".manuscript-chapter-title", ".manuscript-chapter-meta"):
            text = row.locator(part).bounding_box()
            assert text["x"] + text["width"] <= button["x"] + 1, (part, text, button)
    beside_button.click()
    beside = page.locator("#manuscript-beside-pane .manuscript-prose")
    beside.wait_for(state="visible")
    beside.filter(has_text="The bell tower.").wait_for(state="visible")
    # The caret stays where it was; the page's head is the marked one, and
    # the row of the chapter beside is marked rather than offered again.
    assert "is-active" in page.locator("#manuscript-main-head").get_attribute("class")
    assert "beside" in row.locator(".manuscript-chapter").get_attribute("class")
    assert row.locator(".manuscript-chapter-beside").count() == 0
    assert page.locator("#manuscript-beside-pick").input_value() == bell
    assert page.locator("#manuscript-main-pick").locator(f'option[value="{bell}"]').count() == 0

    # Side by side where there is room; stacked, page above, on a narrow window.
    main_box = page.locator("#manuscript-editor-pane").bounding_box()
    beside_box = page.locator("#manuscript-beside-pane").bounding_box()
    if atlas_page.viewport["width"] <= 760:
        assert beside_box["y"] >= main_box["y"] + main_box["height"] - 1
        assert abs(beside_box["x"] - main_box["x"]) < 1
    else:
        assert beside_box["x"] >= main_box["x"] + main_box["width"] - 1
        assert abs(beside_box["y"] - main_box["y"]) < 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    # Focus makes a pane active: the strip title, the list and the plan follow it.
    beside.locator("p").first.click()
    page.wait_for_function("document.getElementById('manuscript-beside-head').classList.contains('is-active')")
    assert page.locator("#manuscript-title").inner_text() == "The Bell"
    assert page.locator("#manuscript-chapter-list .manuscript-chapter.active").get_attribute("data-chapter") == bell
    page.keyboard.press("End")
    page.keyboard.type(" Revised beside.")
    main.locator("p").first.click()
    page.wait_for_function("document.getElementById('manuscript-main-head').classList.contains('is-active')")
    assert page.locator("#manuscript-title").inner_text() == "The Gate"
    page.keyboard.press("End")
    page.keyboard.type(" Revised on the page.")
    for head in ("#manuscript-main-status", "#manuscript-beside-status"):
        page.locator(head).filter(has_text=re.compile(r"^Saved$")).wait_for(state="visible", timeout=10_000)
    assert "Revised on the page." in saved(gate) and "Revised beside." in saved(bell)

    # Cut the bold paragraph and the scene after it from the page, paste
    # them at the end of the chapter beside. The scene marker arrives with
    # an id the chapter beside already uses, so it gets the next free one.
    # ProseMirror reads a selection set from script on the document's
    # selectionchange, a task that runs after this script yields; its own
    # listener was added first, so once ours hears the event the editor has
    # the selection. Cut and paste are handled synchronously; each is then
    # checked by the text it changed.
    clipboard = page.evaluate("""async ({source, target}) => {
      const src = document.querySelector(source + ' .manuscript-prose');
      const dst = document.querySelector(target + ' .manuscript-prose');
      const selection = getSelection();
      const select = range => {
        const read = new Promise(resolve => document.addEventListener('selectionchange', resolve, { once: true }));
        selection.removeAllRanges(); selection.addRange(range);
        return read;
      };
      const para = [...src.querySelectorAll('p')].find(p => p.querySelector('strong'));
      src.focus();
      const range = document.createRange();
      range.setStartBefore(para);
      range.setEndAfter(src.lastChild);
      await select(range);
      const data = new DataTransfer();
      src.dispatchEvent(new ClipboardEvent('cut', { clipboardData: data, bubbles: true, cancelable: true }));
      if (src.textContent.includes('A bold move.')) throw new Error('The cut left the passage on the page');
      dst.focus();
      const end = document.createRange();
      end.selectNodeContents(dst.lastChild); end.collapse(false);
      await select(end);
      dst.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
      if (!dst.textContent.includes('A bold move.')) throw new Error('The paste did not land beside');
      return data.getData('text/html');
    }""", {"source": "#manuscript-editor-pane", "target": "#manuscript-beside-pane"})
    assert "<strong>A bold move.</strong>" in clipboard and "data-scene-id" in clipboard
    assert "A bold move." not in main.inner_text()
    assert beside.locator("strong").filter(has_text="A bold move.").count() == 1
    assert page.evaluate(
        "[...document.querySelectorAll('#manuscript-beside-pane .manuscript-scene-break')].map(n => n.dataset.sceneId)"
    ) == ["s1", "s2"]
    for head in ("#manuscript-main-status", "#manuscript-beside-status"):
        page.locator(head).filter(has_text=re.compile(r"^Saved$")).wait_for(state="visible", timeout=10_000)
    gate_text, bell_text = saved(gate), saved(bell)
    assert "**A bold move.**" not in gate_text and "The bell rang twice." not in gate_text
    assert "Revised on the page." in gate_text
    assert "**A bold move.**" in bell_text and "The bell rang twice." in bell_text
    assert bell_text.count("<!-- atlas:scene id=s1 -->") == 1 and "<!-- atlas:scene id=s2 -->" in bell_text

    # A reload brings both back: the chapter last written in on the page,
    # the other beside it.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-beside-pane .manuscript-prose").wait_for(state="visible", timeout=10_000)
    assert {page.locator("#manuscript-main-pick").input_value(),
            page.locator("#manuscript-beside-pick").input_value()} == {gate, bell}
    assert page.locator("#manuscript-beside-pane .manuscript-prose, #manuscript-editor-pane .manuscript-prose").filter(
        has_text="A bold move.").count() == 1

    # Closing the pane beside keeps the page and forgets the split.
    page.locator("#manuscript-beside-close").click()
    page.locator("#manuscript-beside-pane").wait_for(state="hidden")
    assert page.locator("#manuscript-editor-pane .manuscript-prose").is_visible()
    assert page.evaluate("localStorage.getItem('cartovox.manuscriptBeside.v1:world_professionalization')") is None


def test_a_misspelt_world_name_is_found_and_its_scene_opens(atlas_page):
    """Checks read the prose: a slip of a world name, written once, is
    reported with the name the world uses, and its label opens the scene."""
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Slips book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'Opening',
             'markdown': 'The road was long.\n'})
    command({'action': 'create_chapter', 'book': book, 'title': 'Arrival',
             'markdown': 'Rain.\n\n<!-- atlas:scene id=s1 -->\n\nThe gates of Westhavn were shut.\n'})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_panel(page, 'insights')
        page.locator('#manuscript-checks-run').click()
        finding = page.locator('#manuscript-checks-body .ms-check-spelling')
        expect(finding).to_have_count(1, timeout=20_000)
        expect(finding).to_contain_text('writes “Westhavn”; this world spells it Westhaven.')
        finding.locator('[data-scene-jump]').click()
        expect(page.locator('.manuscript-prose')).to_contain_text('The gates of Westhavn were shut.',
                                                                  timeout=20_000)
    finally:
        _remove_manuscript_fixture(atlas_page, book)


def test_a_finding_can_be_accepted_and_low_confidence_waits_to_be_asked_for(atlas_page):
    """A place put in the wrong realm is reported with the sentence it is
    in; Accept keeps it out (and Restore brings it back) without rebuilding
    the list; a regional centre called a village is low confidence, folded
    behind a count until the author asks for it."""
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Canon book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'Borders',
             'markdown': 'Eastmere belongs to Westreach. The village of Eastmere slept.\n'})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_panel(page, 'insights')
        page.locator('#manuscript-checks-run').click()
        body = page.locator('#manuscript-checks-body')
        realm = body.locator('.ms-check-realm')
        expect(realm).to_have_count(1, timeout=20_000)
        expect(realm).to_contain_text('puts Eastmere in Westreach, but Eastmere is in Eastmark.')
        expect(realm.locator('.ms-check-excerpt')).to_contain_text('Eastmere belongs to Westreach.')
        expect(body.locator('.ms-check-kind')).to_have_count(0)
        body.locator('[data-checks-low]').check()
        expect(body.locator('.ms-check-kind.ms-check-low')).to_have_count(1)
        expect(body.locator('.ms-check-kind')).to_contain_text('calls Eastmere a village')

        realm.locator('[data-check-accept]').click()
        expect(body.locator('.ms-check-realm')).to_have_count(0, timeout=20_000)
        kept = body.locator('details.manuscript-checks-kept', has_text='you accepted')
        expect(kept).to_have_count(1)
        kept.locator('summary').click()
        kept.locator('[data-check-restore]').click()
        expect(body.locator('.ms-check-realm')).to_have_count(1, timeout=20_000)
        expect(body.locator('details.manuscript-checks-kept', has_text='you accepted')).to_have_count(0)
    finally:
        _remove_manuscript_fixture(atlas_page, book)


def test_checks_explain_unavailable_inputs_retry_and_notice_external_edits(atlas_page):
    """A partial report preserves references and never calls the chapter clear."""
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Coverage book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            if (!response.ok) throw new Error(await response.text());
            return response.json();
        }""", {'url': base + '/manuscript', 'body': body})
    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'Opening',
             'markdown': 'The gates of Westhavn were shut. [[No such page]]\n'})
    registry = atlas_page.server.world_dir / 'name_registry.json'
    original = registry.read_bytes() if registry.exists() else None
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_panel(page, 'insights')
        registry.write_text('{broken', encoding='utf-8')
        page.locator('#manuscript-checks-run').click()
        body = page.locator('#manuscript-checks-body')
        expect(body).to_contain_text('Checks are incomplete', timeout=20_000)
        expect(body).to_contain_text('not fully checked')
        expect(body).to_contain_text('No such page')
        expect(body).to_contain_text('Not checked')
        if original is None:
            registry.unlink()
        else:
            registry.write_bytes(original)
        body.locator('[data-check-retry]').click()
        expect(body).to_contain_text('Checks completed', timeout=20_000)
        expect(body.locator('.ms-check-spelling')).to_have_count(1)
        chapter = atlas_page.server.world_dir / 'codex' / 'novels' / book / 'Opening.md'
        chapter.write_text('External edit.\n', encoding='utf-8')
        expect(body).to_contain_text('Checks are out of date', timeout=15_000)
        expect(body.locator('[data-check-accept]')).to_have_count(0)
        body.locator('[data-check-retry]').click()
        expect(body).to_contain_text('Checks completed', timeout=20_000)
        expect(body.locator('.ms-check-spelling')).to_have_count(0)
    finally:
        if original is None:
            registry.unlink(missing_ok=True)
        else:
            registry.write_bytes(original)
        _remove_manuscript_fixture(atlas_page, book)


def test_scene_journey_matches_checks_travel_and_keeps_its_mode(atlas_page):
    """The scene card follows its viewpoint across chapters, and its correction is undoable."""
    from playwright.sync_api import expect
    page = atlas_page.page
    book = f"Journeys book {atlas_page.viewport['name']}"
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
            if (!response.ok) throw new Error(await response.text());
            return response.json();
        }""", {'url':base+'/manuscript','body':body})
    command({'action':'create_book','title':book})
    for title, place in [('Departure','cities:C1'), ('Arrival','cities:s1')]:
        command({'action':'create_chapter','book':book,'title':title,'markdown':'The gates were shut.\n'})
        command({'action':'set_scene','book':book,'chapter':title,'scene':'open',
                 'details':{'location_id':place,'location':'Westhaven' if title=='Departure' else 'Eastmere',
                            'pov':'Mara','day':150,'hour':2,'year':400,'travel_mode':'horse','chronology':'continuous'}})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        # The chapter's name, not the row's middle: at laptop width the row's
        # hover action "Open beside" reaches the centre of the 224 px rail.
        page.locator('#manuscript-chapter-list [data-chapter="Arrival"] .manuscript-chapter-title').click()
        open_panel(page,'plan')
        card = page.locator('#manuscript-scene-world')
        expect(card).to_contain_text('From Westhaven',timeout=20_000)
        expect(card).to_contain_text('Not enough days pass')
        page.locator('#manuscript-scene-travel-mode').select_option('courier')
        page.locator('#manuscript-scene-travel-profile').select_option('safer')
        page.locator('#manuscript-scene-travel-party-size').fill('17')
        page.locator('#manuscript-scene-travel-season').select_option('midwinter')
        expect(page.locator('#manuscript-scene-save')).to_contain_text('Scene saved',timeout=20_000)
        expect(card).to_contain_text('Relay courier',timeout=20_000)
        open_panel(page,'insights')
        page.locator('#manuscript-checks-run').click()
        issue = page.locator('#manuscript-checks-body .ms-check-travel')
        expect(issue).to_have_count(1,timeout=20_000)
        expect(issue).to_contain_text('relay courier')
        with page.expect_response(lambda response:'/travel/route' in response.url) as response:
            issue.locator('[data-check-route]').click()
        solved = response.value.json()
        assert solved['mode']=='courier' and solved['season']=='midwinter' and solved['profile']=='safer'
        assert solved['party_size'] == 17
        atlas_page.open_workspace('write','manuscript')
        open_panel(page,'insights')
        issue.locator('[data-check-days]').click()
        expect(issue).to_have_count(0,timeout=20_000)
        page.locator('[data-check-undo]').click()
        expect(issue).to_have_count(1,timeout=20_000)
        open_panel(page,'plan')
        page.locator('#manuscript-scene-pov').fill('Tam')
        expect(page.locator('#manuscript-scene-save')).to_contain_text('Scene saved',timeout=20_000)
        open_panel(page,'insights')
        page.locator('#manuscript-checks-run').click()
        expect(issue).to_have_count(0,timeout=20_000)
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('#manuscript-chapter-list [data-chapter="Arrival"] .manuscript-chapter-title').click()
        open_panel(page,'plan')
        expect(page.locator('#manuscript-scene-travel-mode')).to_have_value('courier')
        expect(page.locator('#manuscript-scene-travel-profile')).to_have_value('safer')
        expect(page.locator('#manuscript-scene-travel-party-size')).to_have_value('17')
        expect(page.locator('#manuscript-scene-travel-season')).to_have_value('midwinter')
        expect(page.locator('#manuscript-scene-pov')).to_have_value('Tam')
    finally:
        _remove_manuscript_fixture(atlas_page,book)
