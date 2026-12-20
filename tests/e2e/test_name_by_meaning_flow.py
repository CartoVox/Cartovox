"""A name asked for by what it should mean: the Naming studio's *Name it by
meaning* offers names in the place's own tongue built from roots for the
author's words, says which root carries which word, and the one chosen is
locked with that meaning."""
import json
import re

from name_meaning_helpers import submit_name
from compendium_helpers import open_compendium_section, open_gazetteer_entry
from test_write_flow import _open_lore_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _seed_vahlen_name(world):
    """The fixture's names carry no tongue; name Westhaven in Vahlen the way
    a generated world does, so it has a dictionary to be named from."""
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["etymology"] = {"realms": {"C1": {
        "name": "Westreach", "stem": "Westreach", "kind": "realm", "lang": "vahlen",
        "roots": [{"form": "west", "meaning": "west"}, {"form": "reach", "meaning": "land"}]}}, "cities": {
        "C1": {"name": "Westhaven", "stem": "Westhaven", "kind": "city", "lang": "vahlen",
               "roots": [{"form": "west", "meaning": "west"}, {"form": "haven", "meaning": "haven"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_a_name_is_found_by_what_it_means_and_kept_with_that_meaning(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "names")

    card = page.locator("article.name-record:visible").filter(
        has=page.locator("h3", has_text="Westhaven")).first
    card.get_by_role("button", name="Name it by meaning").click()
    dialog = page.locator("#name-meaning-modal")
    expect(dialog).to_be_visible()
    expect(page.locator("#name-meaning-title")).to_have_text("A new name for Westhaven")
    page.locator("#name-meaning-words").fill("wolf harbour north")
    page.locator("#name-meaning-find").click()

    first = dialog.locator("article.name-meaning-card").first
    expect(first).to_be_visible()
    expect(dialog).to_contain_text("is a town named in Vahlen")
    # Each word is carried by a root, or said to be the nearest, or left out.
    expect(first).to_contain_text("for “wolf”")
    expect(dialog).to_contain_text("has nothing for “north”")
    chosen = first.locator("h3").inner_text()
    # Exercise the copy action without writing the tester's clipboard.
    page.evaluate("""Object.defineProperty(navigator, 'clipboard', {
        value: {writeText: async value => {window.copiedName = value}}, configurable: true
    })""")
    first.locator("[data-copy-name]").click()
    expect(first.get_by_role("status")).to_have_text("Name copied")
    assert page.evaluate("window.copiedName") == chosen
    roots = first.locator("p").nth(1).inner_text()
    assert roots.startswith(("Varg ‘wolf’", "Ulf ‘wolf")), roots
    dialog.locator(".modal-content").screenshot(path=str(tmp_path / "name-by-meaning.png"))

    pick = first.get_by_role("button", name="Preview")
    pick.click()
    preview = page.locator("#name-preview-dialog")
    expect(preview.locator("#name-preview-map-label")).to_have_text(chosen)
    preview.get_by_role("button", name="Cancel", exact=True).click()
    expect(dialog).to_be_visible()
    expect(pick).to_be_focused()
    pick.click()
    submit_name(page, preview.get_by_role("button", name="Apply", exact=True))
    expect(preview).to_be_hidden()
    expect(dialog).to_be_hidden()
    renamed = page.locator("article.name-record:visible").filter(
        has=page.locator("h3", has_text=chosen)).first
    expect(renamed).to_contain_text("(your meaning)")
    atlas_page.finish_label_refresh()

    choice = json.loads((world / "name_choices.json").read_text())["entities"]["cities:C1"]
    assert choice["selected"] == chosen and choice["locked"] is True
    assert choice["meaning"].startswith("wolf")


def test_suggestions_fill_the_canonical_rename_form_before_saving(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "names")
    card = page.locator("article.name-record:visible").filter(has=page.locator("h3", has_text="Westhaven")).first
    card.get_by_role("button", name="Write my own & lock").click()
    dialog = page.locator("#text-input-modal")
    dialog.get_by_role("button", name="Suggest names", exact=True).click()
    suggestions = page.locator("#name-meaning-modal")
    first = suggestions.locator("article.name-meaning-card").first
    expect(first).to_be_visible()
    expect(dialog).to_have_attribute("aria-hidden", "true")
    assert dialog.evaluate("node => node.inert")
    # Escape dismisses only the suggestions; the author's rename stays open.
    page.locator("#name-meaning-words").press("Escape")
    expect(suggestions).to_be_hidden()
    expect(dialog).to_be_visible()
    assert not dialog.evaluate("node => node.inert")
    dialog.get_by_role("button", name="Suggest names", exact=True).click()
    expect(first).to_be_visible()
    page.locator("#name-meaning-style").select_option("short")
    with page.expect_response("**/names/by-meaning?**") as pending:
        page.locator("#name-meaning-generate").click()
    body = pending.value.json()
    assert body["candidates"] and all(len(row["stem"]) <= 9 for row in body["candidates"])
    expect(first.locator("h3")).to_have_text(body["candidates"][0]["name"])
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(suggestions).to_be_hidden()
    expect(page.locator("#text-input-value")).to_have_value(chosen)
    expect(page.locator("#text-input-second")).to_have_value(body["candidates"][0]["meaning"])
    page.locator("#text-input-value").fill("My own name")
    expect(page.locator("#text-input-second")).to_have_value("")
    page.locator("#text-input-value").fill(chosen)
    page.locator("#text-input-second").fill(body["candidates"][0]["meaning"])
    choices = world / "name_choices.json"
    assert not choices.exists() or "cities:C1" not in json.loads(choices.read_text()).get("entities", {})
    page.locator("#text-input-submit").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("article.name-record:visible").filter(has=page.locator("h3", has_text=chosen)).first).to_be_visible()
    choice = json.loads(choices.read_text())["entities"]["cities:C1"]
    assert choice["selected"] == chosen and choice["meaning"] == body["candidates"][0]["meaning"]
    atlas_page.finish_label_refresh()


def test_suggestions_fill_bulk_edits_without_saving_other_rows(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "renames")
    page.locator('[data-rename-entity="cities:s1"]').fill("Author Town")
    suggest = page.locator('[data-rename-suggest="cities:C1"]')
    expect(suggest).to_have_attribute('data-tip', 'Suggest a name and meaning for this entry to review before saving.')
    suggest.click()
    dialog = page.locator("#name-meaning-modal")
    first = dialog.locator("article.name-meaning-card").first
    expect(first).to_be_visible()
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(page.locator('[data-rename-entity="cities:C1"]')).to_have_value(chosen)
    expect(page.locator('[data-rename-entity="cities:s1"]')).to_have_value("Author Town")
    expect(page.locator('[data-rename-meaning="cities:C1"]')).not_to_have_value("")
    choices = world / "name_choices.json"
    assert not choices.exists() or "cities:C1" not in json.loads(choices.read_text()).get("entities", {})
    page.locator("[data-rename-apply]").click()
    expect(page.locator(".bulk-rename-count")).to_have_text("No changes yet")
    kept = json.loads(choices.read_text())["entities"]
    assert kept["cities:C1"]["selected"] == chosen and kept["cities:C1"]["meaning"]
    assert kept["cities:s1"]["selected"] == "Author Town"
    atlas_page.finish_label_refresh()


def test_inline_rename_saves_the_suggestion_meaning_on_the_same_page(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    land = open_gazetteer_entry(page, "realms:C1", "Westreach")
    page.get_by_role("button", name="Rename the realm Westreach", exact=True).click()
    form = page.locator(".codex-rename-form")
    form.get_by_role("button", name="Suggest names", exact=True).click()
    first = page.locator("#name-meaning-modal article.name-meaning-card").first
    expect(first).to_be_visible()
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(form.get_by_role("textbox", name="New name", exact=True)).to_have_value(chosen)
    expect(land.locator("header h3")).to_contain_text("Westreach")
    submit_name(page, form.get_by_role("button", name="Save", exact=True))
    expect(page.get_by_role("button", name=f"Rename the realm {chosen}", exact=True)).to_be_visible()
    expect(land.locator("header h3")).to_contain_text(chosen)
    kept = json.loads((world / "name_choices.json").read_text())["entities"]["realms:C1"]
    assert kept["selected"] == chosen and kept["meaning"]
    atlas_page.finish_label_refresh()


def test_world_and_lore_names_are_optional_drafts_with_preferences(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    for filename in ("world_lore.generated.json", "world_lore.json"):
        lore = json.loads((world / filename).read_text())
        lore["religions"] = [{"id": "religion_0", "name": "Old Faith"}]
        (world / filename).write_text(json.dumps(lore))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_section(page, "World name")
    old_name = page.locator("#le-world-name").input_value()
    page.locator("#le-suggest-world-name").click()
    suggestions = page.locator("#name-meaning-modal")
    first = suggestions.locator("article.name-meaning-card").first
    expect(first).to_be_visible()
    expect(page.locator("#name-meaning-language")).to_be_visible()
    page.locator("#name-meaning-language").select_option("shen")
    with page.expect_response("**/names/by-meaning?**") as pending:
        page.locator("#name-meaning-generate").click()
    assert pending.value.json()["language"] == "shen"
    expect(first).to_be_visible()
    # Suggestions do not write the world name. Selection still needs Save.
    expect(page.locator("#le-world-name")).to_have_value(old_name)
    assert json.loads((world / "world_lore.json").read_text())["world_name"] == old_name
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(page.locator("#le-world-name")).to_have_value(chosen)
    assert json.loads((world / "world_lore.json").read_text())["world_name"] == old_name
    with page.expect_response(lambda reply: reply.url.endswith("/lore_overrides")
                              and reply.request.method == "PATCH") as saved:
        page.locator("#le-apply-world-name").click()
    assert saved.value.ok
    receipt = saved.value.json()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    # Its folder followed the new name, and that canon save owns the redraw.
    page.wait_for_function("old => state.activeWorldId !== old", arg=WORLD_ID)
    world = atlas_page.world_dir_now()
    assert receipt["folder"]["world_id"] == receipt["atlas_label_job"] == world.name
    assert json.loads((world / "world_lore.json").read_text())["world_name"] == chosen
    atlas_page.finish_label_refresh()

    _open_lore_section(page, "Author notes")
    note = page.locator("#le-note-text")
    note.fill("The keeper UNKNOWN waits.")
    note.evaluate("node => node.setSelectionRange(11, 18)")
    page.locator("#le-insert-name").click()
    expect(first).to_be_visible()
    replacement = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(note).to_have_value(f"The keeper {replacement} waits.")

    # A faith has no registry tongue: offer an explicit language choice and
    # save through its ordinary lore identity, rather than inventing a canon id.
    _open_lore_section(page, "Rename a place or people")
    page.locator("#le-rename-kind").select_option("religion")
    page.locator("#le-suggest-name").click()
    expect(first).to_be_visible()
    expect(page.locator("#name-meaning-language")).to_be_visible()
    faith_name = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    page.locator("#le-apply-rename").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    assert json.loads((world / "world_lore.json").read_text())["religions"][0]["name"] == faith_name

    open_compendium_section(page, "lore")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    composer = page.locator("#lore-catalog-new")
    text = composer.get_by_label("Text of the new entry")
    text.fill("My lore draft stays intact.")
    composer.get_by_role("button", name="Suggest names", exact=True).click()
    expect(first).to_be_visible()
    page.locator("#name-meaning-language").select_option("vahlen")
    page.locator("#name-meaning-starts").fill("Va")
    page.locator("#name-meaning-style").select_option("short")
    page.locator("#name-meaning-words").fill("wolf")
    with page.expect_response("**/names/by-meaning?**") as pending:
        page.locator("#name-meaning-find").click()
    body = pending.value.json()
    assert body["candidates"] and all(row["stem"].startswith("Va") and len(row["stem"]) <= 9 for row in body["candidates"])
    expect(first.locator("h3")).to_have_text(body["candidates"][0]["name"])
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(composer.get_by_label("Title of the new entry")).to_have_value(chosen)
    expect(text).to_have_value("My lore draft stays intact.")
    text.evaluate("node => node.setSelectionRange(3, 7)")
    composer.get_by_role("button", name="Insert a name", exact=True).click()
    expect(first).to_be_visible()
    inserted = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(text).to_have_value(f"My {inserted} draft stays intact.")
    expect(composer.get_by_label("Title of the new entry")).to_have_value(chosen)
    composer.get_by_role("button", name="Save entry", exact=True).click()
    expect(page.locator(".lore-entry", has_text=chosen)).to_contain_text(f"My {inserted} draft stays intact.")
    assert any(chosen in row for row in json.loads((world / "lore_overrides.json").read_text())["notes"].values())
    atlas_page.finish_label_refresh()


def test_lore_description_name_insertion_keeps_other_draft_edits(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    active_map = page.locator("#active-map-img")
    initial_map = active_map.get_attribute("src")
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "descriptions")
    content = page.locator("#dossier-content")
    content.get_by_label("Find", exact=True).fill("Westreach")
    history = content.get_by_label("History for Westreach", exact=True)
    history.fill("The keeper UNKNOWN returns.")
    history.evaluate("node => node.setSelectionRange(11, 18)")
    motto = content.get_by_label("Motto for Westreach", exact=True)
    motto.fill("Keep this other draft.")
    content.get_by_role("button", name="Insert a name into History for Westreach", exact=True).click()
    first = page.locator("#name-meaning-modal article.name-meaning-card").first
    expect(first).to_be_visible()
    chosen = first.locator("h3").inner_text()
    first.get_by_role("button", name="Put in name field").click()
    expect(history).to_have_value(f"The keeper {chosen} returns.")
    expect(motto).to_have_value("Keep this other draft.")
    # Leaving the motto saved it. Its refresh replaces the map image even
    # while Compendium is visible. Let that image arrive before saving again.
    expect(active_map).not_to_have_attribute("src", initial_map, timeout=30_000)
    atlas_page.wait_for_map_ready()
    # The name is saved with the save button.
    content.get_by_role("button", name=re.compile(r"^Save \d+ changes? now$")).click()
    expect(content.get_by_role("button", name="Saved", exact=True)).to_be_disabled()
    saved = json.loads((world / "world_lore.json").read_text())["realms"][0]
    assert saved["history"] == f"The keeper {chosen} returns." and saved["motto"] == "Keep this other draft."
    atlas_page.wait_for_map_ready()
