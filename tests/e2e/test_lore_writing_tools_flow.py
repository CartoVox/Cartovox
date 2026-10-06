"""Templates and reviewed links in the actual Compendium writing flow."""
from compendium_helpers import open_compendium_section
import re
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def composer(atlas_page):
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page = atlas_page.page
    open_compendium_section(page, "lore")
    expect(page.locator(".lore-catalog .empty-state, .lore-catalog .lore-category").first).to_be_visible()
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    return page, page.locator("#lore-catalog-new")


def test_template_prompts_preserve_prose_and_return_after_reload(atlas_page):
    page, draft = composer(atlas_page)
    title = draft.get_by_label("Title of the new entry", exact=True)
    text = draft.get_by_label("Text of the new entry", exact=True)
    title.fill("The Salt Guild")
    text.fill("My opening sentence.")
    draft.get_by_text("Templates", exact=True).click()
    tools = draft.locator(".lore-writing-tools")
    expect(tools.get_by_role("status")).to_have_text("Templates ready.")
    tools.get_by_label("Entry template").select_option("builtin-faction")
    expect(tools.get_by_label("Template preview")).to_contain_text("Purpose and beliefs")
    tools.get_by_role("button", name="Use template", exact=True).click()
    expect(text).to_have_value(re.compile(r"^My opening sentence\.\n\n## Purpose and beliefs"))
    expect(draft.get_by_label("Category of the new entry")).to_have_value("faction")
    expect(draft.get_by_label("Applies to for the new entry")).to_have_value("map")
    tools.get_by_label("New template name").fill("Guild prompts")
    tools.get_by_role("button", name="Save text as template").click()
    expect(tools.get_by_role("status")).to_have_text("Template saved in this world’s Compendium.")
    selected = tools.get_by_label("Entry template").input_value()
    draft.get_by_role("button", name="Save entry", exact=True).click()
    expect(page.locator("#lore-category-faction")).to_contain_text("The Salt Guild")
    atlas_page.reload()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lore")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    draft = page.locator("#lore-catalog-new")
    draft.get_by_text("Templates", exact=True).click()
    tools = draft.locator(".lore-writing-tools")
    expect(tools.get_by_role("status")).to_have_text("Templates ready.")
    tools.get_by_label("Entry template").select_option(selected)
    tools.get_by_role("button", name="Use template", exact=True).click()
    expect(draft.get_by_label("Text of the new entry")).to_have_value(re.compile(r"^My opening sentence\."))
    tools.get_by_role("button", name="Remove selected template").click()
    tools.get_by_role("button", name="Confirm template removal").click()
    expect(tools.get_by_role("status")).to_have_text("Template removed. Your draft stays.")
    expect(draft.get_by_label("Text of the new entry")).to_have_value(re.compile(r"^My opening sentence\."))
