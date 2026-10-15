"""A lost chapter file leaves Insights measuring the rest and naming it."""
from __future__ import annotations

import shutil

import pytest

from e2e.test_write_flow import open_book_menu

pytestmark = pytest.mark.e2e


def test_insights_names_a_chapter_whose_file_is_missing(atlas_page):
    from playwright.sync_api import expect
    page = atlas_page.page
    base = f"/api/worlds/{atlas_page.server.world_dir.name}/manuscript"
    book = "Skipped Chapter Book"

    def command(body):
        return page.evaluate("""async ({url,body}) => {
          const response = await fetch(url, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
          const value = await response.json(); if (!response.ok) throw new Error(value.error); return value;
        }""", {"url": base, "body": body})

    command({"action": "create_book", "title": book})
    command({"action": "create_chapter", "book": book, "title": "Kept", "markdown": "Mara saw the sea.\n"})
    command({"action": "create_chapter", "book": book, "title": "Lost", "markdown": "Mara slept.\n"})
    (atlas_page.server.world_dir / "codex/novels" / book / "Lost.md").unlink()
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "manuscript")
        page.locator("#manuscript-book-select").select_option(book)
        page.locator(".manuscript-prose").wait_for(state="visible")
        open_book_menu(page)
        page.locator("#manuscript-insights-toggle").click()
        page.locator('#manuscript-insights-scope-view [data-insights-scope="book"]').click()
        note = page.locator("#manuscript-insights-view .ms-insights-note", has_text="Not measured")
        expect(note).to_have_text("Not measured: “Lost”. Its chapter file is missing or unreadable.", timeout=30_000)
        expect(page.locator("#manuscript-insights-view h3", has_text="Overview")).to_be_visible()
    finally:
        shutil.rmtree(atlas_page.server.world_dir / "codex/novels" / book, ignore_errors=True)
