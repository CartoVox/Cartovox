"""The author's lore pages as a wiki keeps them: tags to group and filter
them, a page tree, an infobox of fields for each kind, the page's web of
relations, what a rebuild changed under it and its attachments.
"""
import re

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from test_lore_writing_tools_flow import composer

pytestmark = pytest.mark.e2e


def write_entry(page, draft, title, text, *, tags="", category=None):
    draft.get_by_label("Title of the new entry", exact=True).fill(title)
    if category:
        draft.get_by_label("Category of the new entry", exact=True).select_option(category)
    if tags:
        draft.get_by_label("Tags of the new entry", exact=True).fill(tags)
    draft.get_by_label("Text of the new entry", exact=True).fill(text)
    draft.get_by_role("button", name="Save entry", exact=True).click()
    expect(page.locator("#lore-catalog-status")).to_contain_text(f"{title} is written.")


def test_a_page_sits_under_another_in_the_page_tree(atlas_page):
    page, draft = composer(atlas_page)
    write_entry(page, draft, "The Kingdoms", "Every crown of the west.")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    draft = page.locator("#lore-catalog-new")
    draft.get_by_label("Parent page of the new entry", exact=True).select_option(label="The Kingdoms · Note")
    write_entry(page, draft, "The Salt Court", "Where the kings meet.")
    entry = page.locator("article.lore-entry", has_text="The Salt Court")
    expect(entry.get_by_role("button", name="Under The Kingdoms", exact=True)).to_be_visible()
    tree = page.locator("#lore-page-tree")
    expect(tree.locator("li li")).to_contain_text("The Salt Court")

    # Its page has breadcrumbs up the tree; its parent lists it.
    tree.get_by_role("button", name="The Salt Court", exact=True).click()
    crumbs = page.locator(".gazetteer-article .gazetteer-crumbs")
    crumbs.get_by_role("button", name="The Kingdoms", exact=True).click()
    expect(page.locator(".gazetteer-article h3")).to_have_text("The Kingdoms")
    under = page.locator('.gazetteer-article [data-ms-section="children"]')
    expect(under).to_contain_text("The Salt Court")


def test_a_character_page_has_its_kinds_infobox(atlas_page):
    page, draft = composer(atlas_page)
    draft.get_by_label("Category of the new entry", exact=True).select_option("character")
    draft.get_by_label("Born of the new entry", exact=True).fill("Year 12 of the Tide")
    draft.get_by_label("New field name for the new entry", exact=True).fill("Sword")
    draft.get_by_label("New field value for the new entry", exact=True).fill("Gull")
    draft.get_by_role("button", name="Add a field", exact=True).click()
    expect(draft.get_by_label("Sword of the new entry", exact=True)).to_be_focused()
    write_entry(page, draft, "Ada Brightwater", "A captain of the salt fleet.")
    entry = page.locator("article.lore-entry", has_text="Ada Brightwater")
    entry.get_by_role("button", name="Open the dossier of Ada Brightwater", exact=True).click()
    infobox = page.locator(".gazetteer-article .gazetteer-infobox")
    expect(infobox).to_contain_text("Born")
    expect(infobox).to_contain_text("Year 12 of the Tide")
    expect(infobox).to_contain_text("Gull")


def test_a_page_draws_its_own_web_of_relations(atlas_page):
    page, draft = composer(atlas_page)
    write_entry(page, draft, "The Kingdoms", "Every crown of the west.")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    draft = page.locator("#lore-catalog-new")
    draft.get_by_label("Parent page of the new entry", exact=True).select_option(label="The Kingdoms · Note")
    write_entry(page, draft, "The Salt Court", "Where the kings meet.")
    entry = page.locator("article.lore-entry", has_text="The Kingdoms").first
    entry.get_by_role("button", name="Open the dossier of The Kingdoms", exact=True).click()
    web = page.locator('.gazetteer-article [data-ms-section="relations"]')
    expect(web.locator("svg.ms-web")).to_be_visible()
    expect(web.locator(".ms-web-node.is-page")).to_have_count(1)
    web.locator(".ms-chips").get_by_role("button", name=re.compile(r"^The Salt Court")).click()
    expect(page.locator(".gazetteer-article h3")).to_have_text("The Salt Court")


def test_a_page_says_what_the_rebuild_changed_under_it(atlas_page):
    from compendium_helpers import open_compendium_section
    from world.gazetteer import build_gazetteer_index
    from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
    from world.rebuild_follow import write_lore_changes
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    town = next(row for row in build_gazetteer_index(str(world))["entries"] if row["kind"] == "cities")
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {**(overrides.get("notes") or {}),
                          "harbour": f"# The Harbour Guild\n\nIt trades at [[{town['name']}]].\n"}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    # What a rebuild that renamed the town writes (world/override.py).
    write_lore_changes(str(world), [{"id": town["id"], "was_id": town["id"], "kind": "cities",
                                     "was_name": "Old Brine", "name": town["name"], "changes": ["renamed"]}])

    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page = atlas_page.page
    open_compendium_section(page, "lore")
    entry = page.locator("article.lore-entry", has_text="The Harbour Guild")
    note = entry.locator(".lore-entry-changes")
    expect(note).to_contain_text(f"Old Brine is now called {town['name']}")
    entry.get_by_role("button", name="Open the dossier of The Harbour Guild", exact=True).click()
    changes = page.locator('.gazetteer-article [data-ms-section="rebuild-changes"]')
    expect(changes).to_contain_text(f"Old Brine is now called {town['name']}")
    changes.get_by_role("button", name=town["name"], exact=True).click()
    expect(page.locator(".gazetteer-article h3")).to_have_text(town["name"])
    # Read and put away: the note leaves this page until the next rebuild.
    open_compendium_section(page, "lore")
    entry.get_by_role("button", name="Dismiss the changes noted on The Harbour Guild", exact=True).click()
    expect(entry.locator(".lore-entry-changes")).to_have_count(0)
    from world.rebuild_follow import dismissed_lore_changes
    assert dismissed_lore_changes(str(world)) == {"lore:note:harbour"}


def test_a_written_page_takes_a_picture_and_a_pdf(atlas_page):
    from test_lore_import import _png_bytes
    page, draft = composer(atlas_page)
    write_entry(page, draft, "The Salt Court", "Where the kings meet.")
    entry = page.locator("article.lore-entry", has_text="The Salt Court")
    entry.locator('input[type="file"]').set_input_files(
        {"name": "hall.png", "mimeType": "image/png", "buffer": _png_bytes()})
    expect(page.locator("#lore-catalog-status")).to_contain_text("hall.png attached.")
    entry = page.locator("article.lore-entry", has_text="The Salt Court")
    entry.locator('input[type="file"]').set_input_files(
        {"name": "rules.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 rules"})
    expect(page.locator("#lore-catalog-status")).to_contain_text("rules.pdf attached.")
    files = page.locator("article.lore-entry", has_text="The Salt Court").locator(".lore-entry-files li")
    expect(files).to_have_count(2)

    page.locator("article.lore-entry", has_text="The Salt Court").get_by_role(
        "button", name="Open the dossier of The Salt Court", exact=True).click()
    article = page.locator(".gazetteer-article")
    expect(article.locator('[data-ms-section="figures"] img')).to_have_count(1)
    expect(article.locator('[data-ms-section="attachments"] a')).to_have_text("rules.pdf")


def test_tags_group_pages_in_your_lore_and_the_compendium(atlas_page):
    page, draft = composer(atlas_page)
    write_entry(page, draft, "The Salt Guild", "The guild weighs every cart.", tags="coast, #trade")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    write_entry(page, page.locator("#lore-catalog-new"), "The Grey Blight", "A mould on the fields.", tags="coast plague")

    bar = page.locator("#lore-catalog-tags")
    expect(bar.locator('[data-lore-tag="coast"]')).to_contain_text("2")
    bar.locator('[data-lore-tag="trade"]').click()
    expect(page.locator("article.lore-entry")).to_have_count(1)
    expect(page.locator("article.lore-entry")).to_contain_text("The Salt Guild")
    expect(bar.locator('[data-lore-tag="trade"]')).to_have_attribute("aria-pressed", "true")
    bar.get_by_role("button", name="All pages", exact=True).click()
    expect(page.locator("article.lore-entry")).to_have_count(2)

    # The page says its tags; the gazetteer's front page filters by them.
    entry = page.locator("article.lore-entry", has_text="The Grey Blight")
    entry.get_by_role("button", name="Open the dossier of The Grey Blight", exact=True).click()
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text("#coast #plague")
    article.locator(".gazetteer-crumbs").get_by_role("button", name="Gazetteer", exact=True).click()
    tags = page.locator(".gazetteer-tags")
    tags.locator('[data-compendium-tag="plague"]').click()
    expect(page.locator(".gazetteer-az .gazetteer-az-entry")).to_have_count(1)
    expect(page.locator(".gazetteer-az")).to_contain_text("The Grey Blight")
    expect(page.locator('.gazetteer-tags [data-gazetteer-tag="plague"]')).to_have_attribute("aria-pressed", "true")


def test_an_entry_is_kept_unsaved_over_a_reload_then_edited_deleted_and_undone(atlas_page):
    page, draft = composer(atlas_page)
    draft.get_by_label("Title of the new entry", exact=True).fill("The Glass War")
    draft.get_by_label("Text of the new entry", exact=True).fill("Nobody won it.")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lore")
    draft = page.locator("#lore-catalog-new")
    expect(draft.get_by_label("Text of the new entry", exact=True)).to_have_value("Nobody won it.", timeout=30_000)
    draft.get_by_role("button", name="Save entry", exact=True).click()
    entry = page.locator("article.lore-entry", has_text="The Glass War")
    expect(entry).to_contain_text("Nobody won it.", timeout=30_000)

    # Its words can be changed where they were written.
    entry.get_by_role("button", name="Edit The Glass War", exact=True).click()
    expect(page.locator("#lore-new-title")).to_be_focused()
    draft.get_by_label("Text", exact=True).fill("Everybody lost it.")
    draft.get_by_role("button", name="Save entry", exact=True).click()
    expect(entry).to_contain_text("Everybody lost it.", timeout=30_000)
    expect(page.locator("article.lore-entry")).to_have_count(1)

    entry.get_by_role("button", name="Delete The Glass War", exact=True).click()
    page.locator("#text-input-modal").get_by_role("button", name="Delete", exact=True).click()
    expect(entry).to_have_count(0, timeout=30_000)
    page.locator("#le-undo").evaluate("node => node.click()")
    expect(entry).to_contain_text("Everybody lost it.", timeout=30_000)
