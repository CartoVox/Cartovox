"""The editable split view in a real browser: a passage dragged from one pane
into the other moves (it leaves the first chapter and lands in the second,
both saved), the right-hand pane comes back active after a reload, and the
pane beside draws its lenses from its own chapter."""

from __future__ import annotations

import re
from urllib.parse import quote

import pytest

from e2e.browser_helpers import _remove_manuscript_fixture

pytestmark = pytest.mark.e2e

BASE = "/api/worlds/world_professionalization"


def _book(atlas_page, book):
    page = atlas_page.page

    def command(body):
        return page.evaluate("""async ({url, body}) => {
          const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          const value = await r.json(); if (!r.ok) throw Error(value.error); return value;
        }""", {"url": BASE + "/manuscript", "body": body})

    _remove_manuscript_fixture(atlas_page, book)
    command({"action": "create_book", "title": book})
    command({"action": "create_chapter", "book": book, "title": "The Lantern",
             "markdown": "'Stay,' she said. 'Go on,' he said. 'No,' she said.\n\n"
                         "The lantern swung. A lantern, a lantern, another lantern, lantern light.\n\n"
                         "The dragged passage goes across.\n"})
    command({"action": "create_chapter", "book": book, "title": "The Harbour",
             "markdown": "\"Go,\" he said.\n\nThe harbour slept. The harbour, the harbour, a harbour wall, harbour light.\n"})
    manifest = page.request.get(f"{atlas_page.server.url}{BASE}/manuscript").json()
    chapters = next(row for row in manifest["books"] if row["title"] == book)["chapters"]
    return [next(row["file"] for row in chapters if row["title"] == title) for title in ("The Lantern", "The Harbour")]


def _saved(atlas_page, book, file):
    return atlas_page.page.request.get(
        f"{atlas_page.server.url}{BASE}/manuscript/chapter?book={quote(book)}&chapter={quote(file)}").json()["markdown"]


def _open_split(atlas_page, book, beside_file):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    page.locator("#manuscript-editor-pane .manuscript-prose").filter(has_text="The lantern swung.").wait_for()
    row = page.locator(f'#manuscript-chapter-list li[data-chapter-row="{beside_file}"]')
    row.hover()
    row.locator(".manuscript-chapter-beside").click()
    page.locator("#manuscript-beside-pane .manuscript-prose").filter(has_text="The harbour slept.").wait_for()


def test_a_passage_dragged_across_moves_and_the_right_hand_pane_comes_back_active(atlas_page):
    page = atlas_page.page
    book = f"Drag novel {atlas_page.viewport['name']}"
    lantern, harbour = _book(atlas_page, book)
    _open_split(atlas_page, book, harbour)
    main = page.locator("#manuscript-editor-pane .manuscript-prose")
    beside = page.locator("#manuscript-beside-pane .manuscript-prose")

    # Select the last paragraph of the page and drag it to the end of the
    # chapter beside. Headless Chromium starts no native drag from a text
    # selection, so the drag's own events are dispatched where the pointer
    # would be, carrying one DataTransfer from dragstart to drop, as the
    # browser does; ProseMirror and the pane exchange handle them as real.
    passage = main.locator("p").filter(has_text="The dragged passage goes across.")
    passage.scroll_into_view_if_needed()
    passage.click(click_count=3)
    # ProseMirror handles each of these events synchronously: dragstart puts
    # the selection on the DataTransfer, the drop dispatches the insertion and
    # dragend (the pane exchange's plugin) the deletion. So each step waits
    # on what it changes -- the drag data, then each pane's text -- rather
    # than on a clock.
    page.evaluate("""async (passage) => {
      const src = document.querySelector('#manuscript-editor-pane .manuscript-prose');
      const dst = document.querySelector('#manuscript-beside-pane .manuscript-prose');
      const until = (node, test, what) => test() ? Promise.resolve() : new Promise((resolve, reject) => {
        const watch = new MutationObserver(() => { if (test()) { watch.disconnect(); resolve(); } });
        watch.observe(node, { childList: true, subtree: true, characterData: true });
        setTimeout(() => { watch.disconnect(); reject(new Error(what)); }, 10000);
      });
      const from = getSelection().getRangeAt(0).getClientRects()[0];
      const last = dst.lastElementChild.getBoundingClientRect();
      const data = new DataTransfer();
      const at = (x, y) => ({ clientX: x, clientY: y, bubbles: true, cancelable: true, dataTransfer: data });
      const grab = at(from.left + Math.min(20, from.width / 2), from.top + from.height / 2);
      src.dispatchEvent(new MouseEvent('mousedown', grab));
      src.dispatchEvent(new DragEvent('dragstart', grab));
      if (!data.getData('text/html').includes(passage)) throw new Error('The drag did not carry the passage');
      const drop = at(last.right - 2, last.bottom - 3);
      dst.dispatchEvent(new DragEvent('dragenter', drop));
      dst.dispatchEvent(new DragEvent('dragover', drop));
      dst.dispatchEvent(new DragEvent('drop', drop));
      await until(dst, () => dst.textContent.includes(passage), 'The drop did not land beside');
      src.dispatchEvent(new DragEvent('dragend', grab));
      await until(src, () => !src.textContent.includes(passage), 'The drag end did not take it off the page');
    }""", "The dragged passage goes across.")
    beside.filter(has_text="The dragged passage goes across.").wait_for()
    page.wait_for_function("""() => !document.querySelector('#manuscript-editor-pane .manuscript-prose')
        .textContent.includes('The dragged passage goes across.')""")
    for head in ("#manuscript-main-status", "#manuscript-beside-status"):
        page.locator(head).filter(has_text=re.compile(r"^Saved with this book$")).wait_for(state="visible", timeout=10_000)
    assert "The dragged passage goes across." not in _saved(atlas_page, book, lantern)
    assert "The dragged passage goes across." in _saved(atlas_page, book, harbour)
    # Once, not twice: a drag between panes is a move, not a copy.
    assert _saved(atlas_page, book, harbour).count("The dragged passage goes across.") == 1

    # Write in the right-hand pane, reload: it comes back on the right, active.
    beside.locator("p").first.click()
    page.wait_for_function("document.getElementById('manuscript-beside-head').classList.contains('is-active')")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    # Reload must restore the lazy writing workspace and both chapter panes.
    # Use the normal interaction budget while parallel shards share the host.
    page.locator("#manuscript-beside-pane .manuscript-prose").wait_for(state="visible", timeout=30_000)
    page.wait_for_function("document.getElementById('manuscript-beside-head').classList.contains('is-active')")
    assert page.locator("#manuscript-main-pick").input_value() == lantern
    assert page.locator("#manuscript-beside-pick").input_value() == harbour
    assert page.locator("#manuscript-title").inner_text() == "The Harbour"
    page.locator("#manuscript-beside-close").click()
    page.locator("#manuscript-beside-pane").wait_for(state="hidden")


def test_the_pane_beside_marks_its_own_reused_words(atlas_page):
    page = atlas_page.page
    book = f"Lens novel {atlas_page.viewport['name']}"
    _lantern, harbour = _book(atlas_page, book)
    _open_split(atlas_page, book, harbour)
    # The Lenses menu's own box (it can sit in a folded toolbar on a small window).
    page.evaluate("""() => { const box = document.getElementById('manuscript-lens-overused');
        box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }""")
    main = page.locator("#manuscript-editor-pane .ms-lens-overused")
    beside = page.locator("#manuscript-beside-pane .ms-lens-overused")
    main.first.wait_for()
    beside.first.wait_for()
    main_words = {text.lower() for text in main.all_inner_texts()}
    beside_words = {text.lower() for text in beside.all_inner_texts()}
    assert "lantern" in main_words and "harbour" not in main_words
    assert "harbour" in beside_words and "lantern" not in beside_words
    page.evaluate("""() => { const box = document.getElementById('manuscript-lens-overused');
        box.checked = false; box.dispatchEvent(new Event('change', { bubbles: true })); }""")
    page.locator("#manuscript-beside-close").click()
    page.locator("#manuscript-beside-pane").wait_for(state="hidden")
