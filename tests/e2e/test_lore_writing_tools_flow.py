"""Templates and reviewed links in the actual Compendium writing flow."""
from compendium_helpers import open_compendium_section
import re
import pytest
from playwright.sync_api import expect
from test_lore_import_flow import open_import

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
    tools = draft.locator(".lore-template-tools")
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
    page.get_by_role("button", name="Write in this world", exact=True).click()
    open_compendium_section(page, "lore")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    draft = page.locator("#lore-catalog-new")
    draft.get_by_text("Templates", exact=True).click()
    tools = draft.locator(".lore-template-tools")
    expect(tools.get_by_role("status")).to_have_text("Templates ready.")
    tools.get_by_label("Entry template").select_option(selected)
    tools.get_by_role("button", name="Use template", exact=True).click()
    expect(draft.get_by_label("Text of the new entry")).to_have_value(re.compile(r"^My opening sentence\."))
    tools.get_by_role("button", name="Remove selected template").click()
    tools.get_by_role("button", name="Confirm template removal").click()
    expect(tools.get_by_role("status")).to_have_text("Template removed. Your draft stays.")
    expect(draft.get_by_label("Text of the new entry")).to_have_value(re.compile(r"^My opening sentence\."))


def test_reviewed_links_are_draft_only_can_be_undone_and_open_the_world_entry(atlas_page, tmp_path):
    page, draft = composer(atlas_page)
    draft.get_by_label("Title of the new entry").fill("Road report")
    text = draft.get_by_label("Text of the new entry")
    original = "Westreach trades with Eastmark. `Westreach` and [[Eastmark]] stay as written."
    text.fill(original)
    draft.get_by_text("Wiki links", exact=True).click()
    tools = draft.locator(".lore-link-tools")
    tools.get_by_role("button", name="Find wiki links").click()
    expect(tools.get_by_role("status")).to_contain_text("2 links proposed")
    expect(text).to_have_value(original)
    expect(tools.get_by_label("Linked draft preview")).to_contain_text("[[Westreach]] trades with [[Eastmark]]")
    assert tools.evaluate("""panel=>Array.from(panel.querySelectorAll('.btn-row > button')).every(button=>
      button.getBoundingClientRect().right <= panel.getBoundingClientRect().right + 1)""")
    tools.screenshot(path=str(tmp_path / "link-review.png"))
    # An edit after the review invalidates it rather than discarding the edit.
    text.fill(original + " A new sentence.")
    expect(tools.get_by_role("button", name="Apply reviewed links")).to_be_disabled()
    text.fill(original)
    tools.get_by_role("button", name="Apply reviewed links").click()
    linked = "[[Westreach]] trades with [[Eastmark]]. `Westreach` and [[Eastmark]] stay as written."
    expect(text).to_have_value(linked)
    tools.get_by_role("button", name="Undo link insertions").click()
    expect(text).to_have_value(original)
    tools.get_by_role("button", name="Find wiki links").click()
    expect(tools.get_by_role("status")).to_contain_text("2 links proposed")
    tools.get_by_role("button", name="Apply reviewed links").click()
    # No note was saved by either review or application.
    rows = page.evaluate("""fetch('/api/worlds/world_professionalization/lore-import', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({action:'catalog'})
    }).then(r=>r.json()).then(d=>d.entries)""")
    assert not any(row["title"] == "Road report" for row in rows)
    draft.get_by_role("button", name="Save entry", exact=True).click()
    expect(page.locator("#lore-category-note")).to_contain_text("Road report")
    page.get_by_role("button", name="Read Road report", exact=True).click()
    content = page.locator("#dossier-content")
    content.locator('.wikilink[data-wikilink="Westreach"]').first.click()
    realm = content.locator(".gazetteer-article header")
    expect(realm.get_by_role("heading", name=re.compile(r"^Westreach\b"))).to_be_visible()
    expect(realm.locator('[data-dossier-edit="realms:C1"]')).to_be_visible()


def test_imported_page_links_keep_sources_ambiguity_and_saved_page_history(atlas_page, tmp_path):
    page = open_import(atlas_page)
    diary = tmp_path / "diary.md"
    diary.write_text("# Road diary\n\nWestreach met the Ford. Watch waited.\n", encoding="utf-8")
    records = tmp_path / "ports.csv"
    records.write_text("title,body,aliases\nAshford,A harbour.,the Ford\nWatch,One watch.,\nWatch,Another watch.,\n", encoding="utf-8")
    page.get_by_label("Choose lore files").set_input_files([diary, records])
    status = page.locator("#lore-import-status")
    expect(status).to_contain_text("Review ready")
    page.get_by_role("button", name="Import selected lore pages", exact=True).click()
    expect(status).to_contain_text("Lore imported.")
    page.get_by_role("button", name="Read Road diary", exact=True).click()
    article = page.locator("#lore-import-page")
    article.get_by_role("button", name="Edit page text", exact=True).click()
    text = article.get_by_label("Page text for Road diary", exact=True)
    original = text.input_value()
    article.get_by_text("Wiki links", exact=True).click()
    tools = article.locator(".lore-link-tools")
    tools.get_by_role("button", name="Find wiki links").click()
    expect(tools.get_by_role("status")).to_contain_text("2 links proposed. 1 ambiguous mention left alone.")
    expect(text).to_have_value(original)
    tools.get_by_role("button", name="Apply reviewed links").click()
    expect(text).to_have_value(original.replace("Westreach met the Ford", "[[Westreach]] met [[the Ford]]"))
    article.get_by_role("button", name="Save page text", exact=True).click()
    expect(status).to_contain_text("Page text saved.")
    article.locator('.wikilink[data-wikilink="the Ford"]').click()
    expect(article.get_by_role("heading", name="Ashford", level=3, exact=True)).to_be_visible()
    page.get_by_role("button", name="Undo page edit", exact=True).click()
    expect(status).to_contain_text("Page edit undone.")
    page.get_by_role("button", name="Read Road diary", exact=True).click()
    article.get_by_role("button", name="Edit page text", exact=True).click()
    expect(article.get_by_label("Page text for Road diary", exact=True)).to_have_value(original)
    # Originals have their exact incoming bytes after application and undo.
    batches = page.evaluate("""fetch('/api/worlds/world_professionalization/lore-import', {
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'list'})
    }).then(r=>r.json()).then(d=>d.batches)""")
    originals = page.evaluate("""id=>fetch('/api/worlds/world_professionalization/lore-import', {
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'originals',id})
    }).then(r=>r.json()).then(d=>d.files)""", batches[0]["id"])
    import base64
    assert next(base64.b64decode(item["data"]) for item in originals if item["name"] == "diary.md") == diary.read_bytes()
