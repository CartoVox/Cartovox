"""Browser journeys for B8 structured worldbuilding editors: magic, pantheon, faction org chart."""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

from tests.e2e.compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def _open_your_lore(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lore")
    page.locator("#lore-chart-types").click()
    expect(page.locator("#lore-structured-magic")).to_be_visible(timeout=15_000)
    return page


def test_magic_system_structured_editor_journey(atlas_page):
    page = _open_your_lore(atlas_page)
    page.locator("#lore-structured-magic").click()
    expect(page.locator("#lore-structured-editor[data-structured-kind='magic_system']")).to_be_visible()

    page.locator("#ls-title").fill("Tideweaving")
    page.locator("#ls-summary").fill("Salt-resonance magic drawn from ocean tides.")
    page.locator("[data-ls-source-name='0']").fill("Lunar Tides")
    page.locator("[data-ls-source-detail='0']").fill("Peaks during spring tide.")
    page.locator("[data-ls-rule='0']").fill("Fails far from salt water.")
    page.locator("[data-ls-cost='0']").fill("Frost-rime creeps up the caster's arms.")
    page.locator("[data-ls-practitioner-name='0']").fill("Brinewrights")
    page.locator("[data-ls-practitioner-role='0']").fill("Harbour navigators and storm-wardens.")

    # Scope / link to the whole world or an entry.
    page.locator("#ls-scope-mode").select_option("world")
    page.locator("#ls-save").click()

    card = page.locator("[data-lore-entry='lore:note:tideweaving']")
    expect(card).to_be_visible(timeout=15_000)
    card.get_by_role("button", name="Dossier").click()

    view = page.locator("[data-structured-view='magic_system']")
    expect(view).to_be_visible(timeout=15_000)
    expect(view).to_contain_text("Lunar Tides")
    expect(view).to_contain_text("Brinewrights")
    expect(view).to_contain_text("Frost-rime")


def test_pantheon_structured_editor_and_tree_journey(atlas_page):
    page = _open_your_lore(atlas_page)
    page.locator("#lore-structured-pantheon").click()
    expect(page.locator("#lore-structured-editor[data-structured-kind='pantheon']")).to_be_visible()

    page.locator("#ls-title").fill("The Twelve Tides")
    page.locator("[data-ls-deity-name='0']").fill("Thalassa")
    page.locator("[data-ls-deity-domains='0']").fill("Sea, Storms")
    page.locator("[data-ls-deity-epithet='0']").fill("Mother of Tides")

    page.locator("[data-ls-deity-name='1']").fill("Kaelen")
    page.locator("[data-ls-deity-domains='1']").fill("Harbours, Trade")
    page.locator("[data-ls-deity-epithet='1']").fill("Keeper of Beacons")

    # Add a relationship and confirm live tree preview updates.
    page.locator("#ls-add-relationship").click()
    page.locator("[data-ls-rel-kind='0']").select_option("created")

    preview = page.locator("#ls-preview [data-structured-view='pantheon']")
    expect(preview).to_be_visible()
    expect(preview.locator(".lore-org-children .lore-tree-node")).to_contain_text("Kaelen")
    expect(preview.locator(".lore-tree-relations")).to_contain_text("Thalassa")

    page.locator("#ls-save").click()
    card = page.locator("[data-lore-entry='lore:note:the-twelve-tides']")
    expect(card).to_be_visible(timeout=15_000)
    card.get_by_role("button", name="Dossier").click()

    dossier_tree = page.locator("[data-structured-view='pantheon']")
    expect(dossier_tree).to_be_visible(timeout=15_000)
    expect(dossier_tree.locator(".lore-tree-node.is-root")).to_contain_text("Thalassa")
    expect(dossier_tree.locator(".lore-org-children .lore-tree-node")).to_contain_text("Kaelen")


def test_faction_org_chart_structured_editor_journey(atlas_page):
    page = _open_your_lore(atlas_page)
    page.locator("#lore-structured-faction").click()
    expect(page.locator("#lore-structured-editor[data-structured-kind='faction_chart']")).to_be_visible()

    page.locator("#ls-title").fill("The Iron Admiralty")
    page.locator("[data-ls-office-rank='0']").fill("High Command")
    page.locator("[data-ls-office-title='0']").fill("First Sea Lord")
    page.locator("[data-ls-office-holder='0']").fill("Admiral Veyra")

    page.locator("[data-ls-office-rank='1']").fill("Fleet Officer")
    page.locator("[data-ls-office-title='1']").fill("Harbour Master")
    page.locator("[data-ls-office-holder='1']").fill("Captain Orin")

    preview = page.locator("#ls-preview [data-structured-view='faction_chart']")
    expect(preview).to_be_visible()
    expect(preview.locator(".lore-org-node.is-root")).to_contain_text("First Sea Lord")
    expect(preview.locator(".lore-org-children .lore-org-node")).to_contain_text("Harbour Master")

    page.locator("#ls-save").click()
    card = page.locator("[data-lore-entry='lore:note:the-iron-admiralty']")
    expect(card).to_be_visible(timeout=15_000)
    card.get_by_role("button", name="Dossier").click()

    dossier_chart = page.locator("[data-structured-view='faction_chart']")
    expect(dossier_chart).to_be_visible(timeout=15_000)
    expect(dossier_chart.locator(".lore-org-node.is-root")).to_contain_text("Admiral Veyra")
    expect(dossier_chart.locator(".lore-org-children .lore-org-node")).to_contain_text("Captain Orin")


def test_studio_palette_has_one_direct_door_per_structured_kind(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    for label, kind, door in [("Magic system", "magic_system", "magic"), ("Pantheon", "pantheon", "pantheon"),
                              ("Faction org chart", "faction_chart", "factions")]:
        page.keyboard.press("ControlOrMeta+k")
        field = page.locator(".cmdk-input")
        field.fill(label)
        rows = page.locator(f'.cmdk-row[data-cmd-id="lore:{kind}"], '
                            f'.cmdk-row[data-cmd-id="compendium:btn-open-{door}"]')
        expect(rows).to_have_count(1)
        rows.click()
        expect(page.locator("#lore-structured-editor")).to_have_attribute("data-structured-kind", kind)
        expect(page.locator("#ls-title")).to_be_focused()
        page.locator("#ls-cancel").click()


@pytest.mark.parametrize("retry_catalog", [False, True], ids=["direct", "after-read-error"])
def test_saved_chart_opens_on_its_slug_from_search_and_stays_open_from_studios(atlas_page, retry_catalog):
    from tests.test_structured_lore_editors import _save_structured
    from world import author_tags
    from world.lore_override import get_lore_overrides, save_lore_overrides

    from compendium_helpers import open_gazetteer_entry
    from test_world_authoring_flow import open_tool

    world = atlas_page.server.world_dir
    _save_structured(str(world), "the-old-court", "The Old Court", {
        "kind": "pantheon", "summary": "Before the flood",
        "deities": [{"id": "d1", "name": "Aster"}],
    })
    author_tags.update(str(world), {"action": "create", "name": "coast", "revision": 0})
    author = get_lore_overrides(str(world))
    author["note_meta"]["the-old-court"]["fields"]["Festival"] = "Lantern walk"
    save_lore_overrides(str(world), author)
    saved = (world / "lore_overrides.json").read_bytes()
    page = atlas_page.page
    if retry_catalog:
        # Keep the server healthy while modelling a truncated catalogue response.
        def truncated(route):
            if (route.request.post_data_json or {}).get("action") == "catalog":
                route.fulfill(content_type="application/json", body="{")
            else:
                route.continue_()

        page.route("**/lore-import", truncated)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_gazetteer_entry(page, "lore:note:the-old-court", "The Old Court")
    page.locator("#gazetteer-more-button").click()
    page.locator('[data-gazetteer-action="edit"]').click()
    if retry_catalog:
        retry = page.locator("#dossier-content").get_by_role("button", name="Try again")
        expect(retry).to_be_visible()
        page.unroute("**/lore-import", truncated)
        retry.click()
    expect(page.locator("#ls-title")).to_have_value("The Old Court")
    expect(page.locator("[data-ls-deity-name='0']")).to_have_value("Aster")
    page.locator("#ls-summary").fill("Draft for the old court")
    open_tool(page, "pantheon")
    expect(page.locator("#ls-title")).to_have_value("The Old Court")
    expect(page.locator("#ls-summary")).to_have_value("Draft for the old court")
    expect(page.locator("#lore-structured-editor")).to_have_count(1)
    page.locator("#ls-cancel").click()
    assert (world / "lore_overrides.json").read_bytes() == saved

    # Filing from the card is the same chart editor. Keep custom fields while
    # refreshing the infobox fact derived from the chart, on its original slug.
    card = page.locator('[data-lore-entry="lore:note:the-old-court"]')
    card.get_by_role("button", name="Change the category or scope of The Old Court").click()
    chart = page.locator("#lore-structured-editor")
    expect(chart.locator("#lore-filing-category")).to_be_focused()
    expect(chart.locator('[data-lore-field="Festival"]')).to_have_value("Lantern walk")
    chart.locator("#lore-filing-category").select_option("era")
    chart.locator("[data-ls-deity-name='0']").fill("Vesper")
    chart.locator("#ls-tags").focus()
    expect(chart.locator('#ls-tags-known option[value="coast"]')).to_have_count(1)
    chart.locator("#ls-tags").fill("coast")
    chart.locator("#ls-save").click()
    expect(card).to_be_visible()
    meta = json.loads((world / "lore_overrides.json").read_bytes())["note_meta"]["the-old-court"]
    assert meta["fields"]["Festival"] == "Lantern walk" and meta["fields"]["Worshipped"] == "Vesper"
    assert meta["category"] == "era" and meta["tags"] == ["coast"]


def test_lore_section_picker_opens_each_studio_home_in_both_tool_depths(atlas_page):
    from test_tongue_studio_flow import _seed_vahlen

    page = atlas_page.page
    _seed_vahlen(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page.emulate_media(reduced_motion="reduce")
    editor = page.locator("#lore-editor")
    jump = editor.locator(".lore-desk-jump select").first
    for depth, theme in [("essentials", "light"), ("everything", "dark")]:
        page.evaluate("depth => surfaceDepthDomain.set(depth)", depth)
        atlas_page.set_theme(theme)
        for target, home in [("le-arms", "#le-arms"), ("le-flags", "#le-flags"),
                             ("le-lineages", "#le-lineages"), ("btn-open-import-export-arms", "#import-export-page"),
                             ("btn-open-token-composer", "#token-composer-dialog"),
                             ("btn-open-dynasty", "#dynasty-dialog"), ("btn-open-tongue-studio", "#tongue-studio")]:
            if editor.get_attribute("open") is None:
                editor.locator(":scope > summary").click()
            jump.select_option(value=target)
            expect(page.locator(home)).to_be_visible()
            if target.startswith("le-"):
                expect(jump).to_have_value(target)
            else:
                page.locator(home).locator("[data-panel-close]").first.click()
        # Magic systems, pantheons and faction charts are lore entries: one
        # home, under Your writing, and no second door in the Studios (UF23).
        for door, kind in [("btn-open-magic", "magic_system"), ("btn-open-pantheon", "pantheon"),
                           ("btn-open-factions", "faction_chart")]:
            assert page.evaluate("""id => document.getElementById(id)
                .closest('[data-codex-group]').dataset.codexGroup""", door) == "writing"
            assert jump.locator(f'option[value="{door}"]').count() == 0
            page.evaluate("id => document.getElementById(id).click()", door)
            expect(page.locator(f'[data-structured-kind="{kind}"]')).to_be_visible()
            page.locator("#ls-cancel").click()


def test_translated_finder_and_folded_sidebar_keep_the_editor_doors(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    finder = page.locator("#compendium-section-search")
    door = page.locator("#btn-open-arms")
    for language in ["de", "fr", "es", "pl", "pt", "en"]:
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", language)
        expect(page.locator("html")).to_have_attribute("lang", language)
        label, title = page.evaluate("""() => ['Arms', 'Edit the selected realm’s arms in the Lore editor.']
            .map(key => AtlasInterfaceLanguage.t(key))""")
        finder.fill(label)
        expect(door).to_be_visible()
        finder.hover()
        door.hover()
        expect(page.locator("#ui-tip.is-visible")).to_contain_text(title)
        door.press("Enter")
        expect(page.locator("#le-arms")).to_be_visible()
        page.keyboard.press("Escape")
        expect(door).to_be_focused()

    # A closed sidebar and a finder left on another tool must not hide a
    # palette command or its destination. Both historical ids remain callable.
    page.locator("#tab-dossier .side-panel .panel-collapse-toggle").click()
    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("Pantheon")
    page.locator('[data-cmd-id="compendium:btn-open-pantheon"]').click()
    expect(page.locator("#lore-structured-editor")).to_have_attribute("data-structured-kind", "pantheon")
    page.evaluate("AtlasCommand.instance.run('lore:faction_chart')")
    expect(page.locator("#lore-structured-editor")).to_have_attribute("data-structured-kind", "faction_chart")
    page.evaluate("AtlasCommand.instance.run('ctl:le-flags')")
    expect(page.locator("#le-flags")).to_be_visible()
