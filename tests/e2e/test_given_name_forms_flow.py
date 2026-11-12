"""Given-name forms: a tongue's page shows its feminine, masculine and
neutral given names, a name added from one is a character with its
pronouns, and Suggest a name on that character's page offers names in
the form their pronouns ask for, or in the form the author picks."""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one naming workflow; the Write layout is covered elsewhere')]

WORLD_ID = "world_professionalization"


def _seed_vahlen(world):
    """The fixture's peoples speak no tongue the naming engine knows; give
    it Vahlen, the way a generated world records its tongues."""
    from world.manifest import atomic_write_json
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["tongues"] = {"vahlen": {"blurb": "Hard consonants and long compounds.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_a_tongue_page_shows_forms_and_suggest_a_name_filters_by_them(atlas_page):
    from world.given_forms import classify, forms_of
    from world.manuscript import create_book, create_chapter
    from world.names import family_specs
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen(world)
    forms = forms_of("vahlen", family_specs()["vahlen"])
    book = f"Forms {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'One', markdown='Someone crossed the river.\n')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('[data-gazetteer-id="tongues:vahlen"]').first.click()

    # The tongue's page: a few names in each form, each saying its form.
    marked = page.locator('[data-person-forms="marked"]')
    expect(marked.locator("[data-person-form]")).to_have_count(3)
    feminine = marked.locator('[data-person-form="feminine"]')
    expect(feminine.locator("h4")).to_contain_text("ends in")
    expect(feminine.locator("li")).to_have_count(4)
    shown = {form: marked.locator(f'[data-person-form="{form}"] li b').all_inner_texts()
             for form in ("feminine", "masculine", "neutral")}
    for form, names in shown.items():
        assert names and all(classify(name, forms) == form for name in names), (form, names)
    chosen = shown["feminine"][0]
    feminine.locator("li").first.get_by_role("button", name="Add as character").click()
    expect(page.locator(".gazetteer-article h3")).to_have_text(chosen)
    assert "pronouns: she/her" in (world / "codex" / "characters" / f"{chosen}.md").read_text()

    # Suggest a name on her page offers feminine names, as her pronouns say.
    atlas_page.open_workspace("write", "manuscript")
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='One').wait_for()
    open_panel(page, 'world')
    page.locator('#manuscript-side-search').fill(chosen)
    page.locator(f'#manuscript-side-results [data-gazetteer-id="characters:{chosen}"]').click()
    page.locator('#manuscript-side-names').click()
    picker = page.locator('.ms-name-picker')
    gender = picker.locator('[data-name-gender]')
    expect(gender).to_have_value('feminine')
    picks = picker.locator('[data-name-pick] b')
    expect(picks.first).to_be_visible(timeout=20_000)
    speakers = picker.locator('[data-name-speakers]')
    if speakers.input_value() != 'tongue:vahlen':
        speakers.select_option('tongue:vahlen')
    expect(picks.first).to_be_visible(timeout=20_000)
    names = picks.all_inner_texts()
    assert names and all(classify(name, forms) == 'feminine' for name in names), names

    # The author picks another form and the list follows it.
    gender.select_option('masculine')
    page.wait_for_function(
        "(old) => { const rows = [...document.querySelectorAll('.ms-name-picker [data-name-pick] b')]"
        ".map(node => node.textContent); return rows.length && rows[0] !== old; }", arg=names[0])
    masculine = picks.all_inner_texts()
    assert masculine and all(classify(name, forms) == 'masculine' for name in masculine), masculine
    picker.locator('[data-name-close]').click()
    expect(picker).to_have_count(0)


def test_the_lexicon_writes_a_built_in_tongues_endings_and_the_forge_follows(atlas_page):
    """A built-in tongue's endings, written in the Lexicon, are the ones the
    name forge's Form choice gives; the fixture world predates the switch,
    so its people keep their names until the author turns it on."""
    from world.given_forms import cast_on, family_forms
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    lexicon = page.locator("[data-lexicon]")
    expect(lexicon.locator("[data-lexicon-family]")).to_contain_text("Vahlen")
    box = lexicon.locator("[data-lexicon-forms]")
    box.locator("summary").click()
    # The fields show the tongue's own endings until the author writes any.
    feminine = box.locator('[data-lexicon-forms-field="feminine"]')
    expect(feminine).to_have_value("")
    assert feminine.get_attribute("placeholder")
    feminine.fill("hild")
    box.get_by_role("button", name="Save", exact=True).click()
    restore = page.locator("[data-lexicon-forms]").get_by_role("button", name="Use the tongue’s own endings")
    expect(restore).to_be_visible()
    assert family_forms(str(world)) == {"vahlen": {"marks": True, "feminine": ["hild"]}}

    atlas_page.open_workspace('world', 'studio')
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool('#btn-name-forge')
    forge = page.locator('#name-forge')
    page.locator('#name-forge-list li').first.wait_for(state='visible')
    expect(page.locator('#name-forge-cast')).not_to_be_checked()
    page.locator('#name-forge-tongue').select_option('vahlen')
    page.locator('#name-forge-gender').select_option('feminine')
    page.locator('#name-forge-go').click()
    page.wait_for_function(
        "() => { const rows = [...document.querySelectorAll('#name-forge-list .name-forge-name')];"
        " return rows.length && rows.every(node => node.textContent.endsWith('hild')); }")
    # Turning the switch on is the author's to do, and it keeps the endings.
    page.locator('#name-forge-cast').check()
    expect(page.locator('#name-forge-status')).to_contain_text('now have a feminine')
    assert cast_on(str(world)) and family_forms(str(world))["vahlen"]["feminine"] == ["hild"]
    page.get_by_role('button', name='Close name forge').click()
    forge.wait_for(state='hidden')
