"""A world name in the manuscript has its own menu (G-4)."""

import pytest

from tests.e2e.test_write_flow import _remove_manuscript_fixture, _submit_text, open_manage_books


pytestmark = pytest.mark.e2e


def test_a_mention_opens_a_menu_of_what_the_name_can_do(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    book = f"Mention menu {atlas_page.viewport['name']}"
    _remove_manuscript_fixture(atlas_page, book)
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "manuscript")
        open_manage_books(page)
        page.locator("#manuscript-new-book").click()
        _submit_text(page, "Create book", book)
        page.locator("#manuscript-new-chapter").click()
        _submit_text(page, "Create chapter", "The road west")
        editor = page.locator(".manuscript-prose")
        editor.wait_for(state="visible")
        editor.fill("Riders left Westhaven before the bells.")

        mention = editor.locator(".ms-mention", has_text="Westhaven")
        expect(mention).to_have_count(1, timeout=10_000)
        # The hint is the mention's tooltip (data-tip), not a native title (69a0e30a9).
        assert "right-click for more" in (mention.get_attribute("data-tip") or "")

        mention.click(button="right")
        menu = page.locator(".ms-mention-menu")
        expect(menu).to_be_visible()
        items = menu.get_by_role("menuitem")
        # Every mention also offers a name from the world's tongues (9078a93df).
        expect(items).to_have_text([
            "Open its dossier", "Find every mention in the book", "Make it a link",
            "Suggest a name in its place"])
        expect(items.first).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(items.nth(1)).to_be_focused()
        page.keyboard.press("ArrowUp")
        page.keyboard.press("ArrowUp")
        expect(items.last).to_be_focused()
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)

        mention.click(button="right")
        menu.get_by_role("menuitem", name="Make it a link").click()
        expect(editor).to_contain_text("Riders left [[Westhaven]] before the bells.")

        # Written as a link already, so the menu no longer offers to make one.
        editor.locator(".ms-mention", has_text="Westhaven").click(button="right")
        expect(menu.get_by_role("menuitem")).to_have_text([
            "Open its dossier", "Find every mention in the book", "Suggest a name in its place"])
        menu.get_by_role("menuitem", name="Open its dossier").click()
        expect(menu).to_have_count(0)
        expect(page.locator("#manuscript-side")).to_contain_text("Westhaven", timeout=10_000)
    finally:
        _remove_manuscript_fixture(atlas_page, book)
