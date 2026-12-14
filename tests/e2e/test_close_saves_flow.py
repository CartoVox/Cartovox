"""Desktop close checks the live editor queues, including a delayed write."""
import pytest
from playwright.sync_api import expect

from desktop.launcher import _AUTHOR_DOCUMENT_FLUSH
from e2e.test_manuscript_drafting_flow import setup_book, saved

pytestmark = pytest.mark.e2e


def edit(page):
    page.locator("#manuscript-editor-pane .manuscript-prose p").first.click()
    page.keyboard.insert_text("Quiet harbour ")


def test_autosaved_chapter_closes_quietly(atlas_page):
    page = atlas_page.page
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    book = setup_book(atlas_page)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url.endswith("/manuscript")):
        edit(page)
    assert "Quiet harbour" in saved(atlas_page, book, "First")["markdown"]
    page.wait_for_function("!CartoVoxClose.remaining().length")
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []


def test_close_names_a_pending_chapter_and_retries(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page)
    held = []
    page.route("**/manuscript", lambda route: held.append(route) if route.request.method == "PATCH"
               else route.continue_())
    edit(page)
    items = page.evaluate(_AUTHOR_DOCUMENT_FLUSH)
    assert items == ["1 chapter in Write"] and len(held) == 1
    page.evaluate("items => { window.answer = CartoVoxClose.ask(items, false); }", items)
    expect(page.get_by_role("dialog", name="Save before closing?")).to_contain_text(items[0])
    page.get_by_role("button", name="Save and close", exact=True).click()
    assert page.evaluate("window.answer") == "save"
    held.pop().continue_()
    assert page.evaluate("CartoVoxClose.check(true)") == []
    assert "Quiet harbour" in saved(atlas_page, book, "First")["markdown"]
