"""Neo-inspired drafting tools through the real split-capable writing desk."""
from urllib.parse import quote

import pytest

from e2e.browser_helpers import _remove_manuscript_fixture, open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e
BASE = "/api/worlds/world_professionalization"


def setup_book(atlas_page, with_notes=False, with_empty_placeholders=False):
    page = atlas_page.page
    book = "Draft recovery " + atlas_page.viewport["name"]
    _remove_manuscript_fixture(atlas_page, book)
    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json(); if (!response.ok) throw Error(result.error); return result;
        }""", {"url": BASE + "/manuscript", "body": body})
    command({"action": "create_book", "title": book})
    passage = "A **beautiful** café passage."
    if with_notes:
        passage = "<!-- atlas:note id=n1 -->" + passage + "<!-- /atlas:note -->"
    if with_empty_placeholders:
        passage = '[TODO: ] ' + passage + ' [TODO: arrival tide]'
    command({"action": "create_chapter", "book": book, "title": "First",
             "markdown": "Before the vow.\n\n" + passage + "\n\nAfter the vow. [TODO: captain name]\n"})
    command({"action": "create_chapter", "book": book, "title": "Second",
             "markdown": "<!-- atlas:note id=n1 -->Destination words<!-- /atlas:note -->\n" if with_notes else "A new home. [TODO: arrival date]\n"})
    if with_notes:
        command({"action": "set_note", "book": book, "chapter": "First", "note": "n1", "text": "Source reminder"})
        command({"action": "set_note", "book": book, "chapter": "Second", "note": "n1", "text": "Destination reminder"})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    page.locator("#manuscript-editor-pane .manuscript-prose").filter(has_text="Before the vow.").wait_for()
    open_panel(page, "draft")
    return book


def saved(atlas_page, book, chapter):
    url = atlas_page.server.url + BASE + f"/manuscript/chapter?book={quote(book)}&chapter={quote(chapter)}"
    return atlas_page.page.request.get(url).json()


def select_passage(page, pane="#manuscript-editor-pane"):
    if page.locator("#manuscript-side").is_visible():
        page.locator("#manuscript-side-close").click()
    passage = page.locator(pane + " .manuscript-prose p").filter(has_text="A beautiful café passage.")
    passage.click(click_count=3)


def test_darling_survives_reload_and_restores_formatted_prose(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page)
    original = saved(atlas_page, book, "First")["markdown"]
    select_passage(page)
    open_panel(page, "draft")
    page.locator("#manuscript-darling-keep").click()
    page.locator("#manuscript-darlings-list .ms-darling").wait_for()
    page.wait_for_function("!document.querySelector('#manuscript-editor-pane .manuscript-prose').textContent.includes('beautiful')")
    assert "beautiful" not in saved(atlas_page, book, "First")["markdown"]
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    open_panel(page, "draft")
    row = page.locator("#manuscript-darlings-list .ms-darling")
    row.filter(has_text="beautiful").wait_for()
    row.get_by_role("button", name="Restore original").click()
    page.locator("#manuscript-editor-pane .manuscript-prose strong").filter(has_text="beautiful").wait_for()
    page.locator("#manuscript-darlings-list .ms-darling").wait_for(state="hidden")
    assert saved(atlas_page, book, "First")["markdown"] == original
    assert page.locator("#manuscript-side-draft").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    # Cutting only part of a formatted paragraph must round-trip its marks.
    if page.locator("#manuscript-side").is_visible():
        page.locator("#manuscript-side-close").click()
    page.locator("#manuscript-editor-pane .manuscript-prose strong").click(click_count=2)
    page.keyboard.press("ControlOrMeta+Shift+d")
    row = page.locator("#manuscript-darlings-list .ms-darling")
    row.wait_for()
    row.get_by_role("button", name="Restore original").click()
    page.locator("#manuscript-editor-pane .manuscript-prose strong").wait_for()
    assert saved(atlas_page, book, "First")["markdown"] == original


def test_revisit_navigates_across_chapters_and_resolving_updates_binder(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page)
    assert page.locator("#manuscript-placeholder-count").inner_text() == "2 unfinished details"
    page.locator("#manuscript-placeholders-list").get_by_role("button", name="arrival date", exact=True).click()
    page.locator("#manuscript-title").filter(has_text="Second").wait_for()
    page.keyboard.type("the third day")
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("document.getElementById('manuscript-placeholder-count').textContent === '1 unfinished detail'")
    assert "the third day" in saved(atlas_page, book, "Second")["markdown"]
    second = page.locator('#manuscript-chapter-list [data-chapter-row="Second"]')
    assert second.locator(".ms-placeholder-badge").count() == 0
    if page.locator("#manuscript-side").is_visible():
        page.locator("#manuscript-side-close").click()
    page.locator("#manuscript-editor-pane .manuscript-prose p").first.click()
    page.keyboard.press("ControlOrMeta+Shift+x")
    page.keyboard.type("[TODO: weather]")
    page.keyboard.press("ControlOrMeta+s")
    open_panel(page, "draft")
    page.locator("#manuscript-placeholders-list").get_by_role("button", name="weather", exact=True).wait_for()
    assert page.locator("#manuscript-placeholder-count").inner_text() == "2 unfinished details"
    assert second.locator(".ms-placeholder-badge").inner_text() == "1 to revisit"


def test_empty_placeholder_does_not_shift_later_navigation(atlas_page):
    page = atlas_page.page
    setup_book(atlas_page, with_empty_placeholders=True)
    # The empty marker precedes arrival tide and captain name in the prose.
    page.locator('#manuscript-placeholders-list').get_by_role('button', name='captain name', exact=True).click()
    assert page.evaluate('window.getSelection().toString()') == '[TODO: captain name]'


def test_right_pane_cut_and_cursor_insertion_follow_the_active_chapter(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page)
    page.locator("#manuscript-side-close").click()
    # The right-hand pane holds the source; the left holds the destination.
    page.locator('#manuscript-chapter-list [data-chapter="Second"] .manuscript-chapter-title').click()
    page.locator("#manuscript-title").filter(has_text="Second").wait_for()
    row = page.locator('#manuscript-chapter-list [data-chapter-row="First"]')
    row.hover()
    row.locator(".manuscript-chapter-beside").click()
    page.locator("#manuscript-beside-pane .manuscript-prose").wait_for()
    select_passage(page, "#manuscript-beside-pane")
    page.keyboard.press("ControlOrMeta+Shift+d")
    page.locator("#manuscript-darlings-list .ms-darling").wait_for()
    assert "beautiful" not in saved(atlas_page, book, "First")["markdown"]
    assert saved(atlas_page, book, "Second")["markdown"] == "A new home. [TODO: arrival date]\n"
    prose = page.locator("#manuscript-editor-pane .manuscript-prose")
    page.locator("#manuscript-side-close").click()
    prose.locator("p").first.click()
    page.keyboard.press("ControlOrMeta+End")
    open_panel(page, "draft")
    page.locator("#manuscript-darlings-list").get_by_role("button", name="Insert at cursor").click()
    prose.locator("strong").filter(has_text="beautiful").wait_for()
    page.locator("#manuscript-darlings-list .ms-darling").wait_for(state="hidden")
    assert "**beautiful**" in saved(atlas_page, book, "Second")["markdown"]
    assert "beautiful" not in saved(atlas_page, book, "First")["markdown"]


def test_inserted_private_note_keeps_its_own_body_beside_an_existing_note(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page, with_notes=True)
    select_passage(page)
    page.keyboard.press("ControlOrMeta+Shift+d")
    page.locator("#manuscript-darlings-list .ms-darling").wait_for()
    page.locator("#manuscript-side-close").click()
    # Click the chapter's name, as an author does: in the 224 px laptop rail
    # the row's hover action "Open beside" reaches the middle of the row.
    page.locator('#manuscript-chapter-list [data-chapter="Second"] .manuscript-chapter-title').click()
    page.locator("#manuscript-title").filter(has_text="Second").wait_for()
    page.locator("#manuscript-editor-pane .manuscript-prose p").click()
    page.keyboard.press("ControlOrMeta+End")
    open_panel(page, "draft")
    page.locator("#manuscript-darlings-list").get_by_role("button", name="Insert at cursor").click()
    page.locator("#manuscript-editor-pane .manuscript-prose strong").filter(has_text="beautiful").wait_for()
    restored = saved(atlas_page, book, "Second")
    notes = {row["id"]: row["text"] for row in restored["annotations"]}
    assert notes["n1"] == "Destination reminder"
    assert "Source reminder" in notes.values()
    copied_id = next(key for key, value in notes.items() if value == "Source reminder")
    assert copied_id != "n1"
    assert f"id={copied_id}" in restored["markdown"]
    assert "id=n1" in restored["markdown"]
