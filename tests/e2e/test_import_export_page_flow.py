"""Each old export entry opens the one Import/Export page with that kind ticked."""

import re

import pytest
from playwright.sync_api import expect

from e2e.compendium_helpers import open_compendium_transfers

pytestmark = pytest.mark.e2e


def _page(atlas_page):
    atlas_page.open_fixture_world()
    return atlas_page.page


def _expect_open(page, kinds):
    dialog = page.locator("#import-export-page")
    expect(dialog).to_be_visible()
    expect(dialog.locator("h3")).to_have_text("Import and export")
    for kind in kinds:
        expect(dialog.locator(f'input[data-kind="{kind}"]')).to_be_checked()
    return dialog


@pytest.mark.viewports("desktop", reason="the shortcuts sit in side panels the phone collapses")
def test_layer_zip_opens_the_page_on_files(atlas_page):
    page = _page(atlas_page)
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-engine").click()
    page.locator('[data-export-format="btn-dl-layer-zip"]').click()
    dialog = _expect_open(page, [])
    expect(dialog.locator('[data-layer-preset="files"]')).to_have_attribute("aria-pressed", "true")
    expect(dialog.locator('input[name="layer"][value="heightmap"]')).to_be_checked()
    expect(dialog.locator("#import-export-why-layers")).to_be_visible()
    expect(dialog.locator('[data-import-target="btn-import-project"]')).to_be_hidden()
    dialog.locator('[data-transfer="import"]').click()
    expect(dialog.locator('[data-import-target="btn-import-project"]')).to_be_visible()
    expect(dialog.locator("#export-layers-download")).to_be_hidden()
    dialog.locator('[data-transfer="export"]').click()
    expect(dialog.locator('input[name="layer"][value="heightmap"]')).to_be_checked()
    dialog.locator('[data-layer-preset="tabletop"]').click()
    expect(dialog.locator('input[name="layer"][value="heightmap"]')).not_to_be_checked()
    expect(dialog.locator('input[name="layer"][value="land"]')).to_be_checked()
    dialog.locator("#export-layers-close").click()
    expect(dialog).to_be_hidden()


@pytest.mark.viewports("desktop", reason="the shortcuts sit in side panels the phone collapses")
def test_writing_manuscript_atlas_seasonal_arms_and_recipe_open_pre_ticked(atlas_page):
    page = _page(atlas_page)
    atlas_page.open_workspace("write", "dossier")
    open_compendium_transfers(page)
    page.locator("#btn-open-import-export-writing").click()
    dialog = _expect_open(page, ["obsidian", "scrivener", "ellipsus"])
    expect(dialog.locator('input[name="layer"]:checked')).to_have_count(0)
    dialog.locator("#export-layers-close").click()

    studios = page.locator('.codex-nav-group[data-codex-group="studios"] details.compendium-section')
    if studios.get_attribute("open") is None:
        studios.locator("summary").click()
    page.locator("#btn-open-import-export-arms").click()
    dialog = _expect_open(page, ["arms", "flags"])
    expect(dialog.locator("#import-export-why-blazon")).to_be_visible()
    dialog.locator("#export-layers-close").click()

    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-new-book").click()
    expect(page.locator("#text-input-modal")).to_be_visible()
    page.locator("#text-input-submit").click()
    expect(page.locator("#text-input-modal")).to_be_hidden()
    chapter = page.locator("#manuscript-new-chapter")
    if chapter.is_visible():
        chapter.click()
    else:
        page.locator("[data-manuscript-empty-action='new-chapter']").click()
    expect(page.locator("#text-input-modal")).to_be_visible()
    page.locator("#text-input-submit").click()
    expect(page.locator("#manuscript-workspace")).to_be_visible()
    book_menu = page.locator("#write-book-menu")
    expect(book_menu).to_be_visible()
    if book_menu.get_attribute("open") is None:
        book_menu.locator("summary").click()
    page.locator("#btn-open-import-export-manuscript").click()
    dialog = _expect_open(page, ["manuscript"])
    expect(dialog.locator("#import-export-why-book")).to_be_visible()
    dialog.locator('[data-transfer="import"]').click()
    expect(dialog.locator('[data-import-target="manuscript-import-book"]')).to_be_visible()
    dialog.locator("#export-layers-close").click()

    atlas_page.open_workspace("world", "atlas")
    page.locator("#btn-open-import-export-atlas").click()
    dialog = _expect_open(page, ["atlas"])
    expect(dialog.locator("#import-export-why-atlas")).to_be_visible()
    dialog.locator("#export-layers-close").click()

    atlas_page.open_workspace("world", "studio")
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-share").click()
    page.locator('[data-export-format="btn-dl-seasonal-plates"]').click()
    expect(page.locator("#seasonal-plates-dialog")).to_be_visible()
    page.locator("#btn-open-import-export-seasonal").click()
    dialog = _expect_open(page, ["seasonal"])
    expect(page.locator("#seasonal-plates-dialog")).to_be_hidden()
    expect(dialog.locator("#import-export-why-seasonal")).to_be_visible()
    dialog.locator("#export-layers-close").click()

    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.locator("#create-start-skip").click()
    page.locator("#brief-tab-advanced").click()
    recipes = page.locator('#settings-group-nav [data-settings-group-link="recipes"]')
    if recipes.is_visible():
        recipes.click()
    else:
        page.locator("#settings-group-select").select_option("recipes")
    page.locator("#btn-open-import-export-recipe").click()
    _expect_open(page, ["recipe"])


@pytest.mark.viewports("desktop", "laptop")
def test_picture_import_from_world_opens_the_selected_realm_designer(atlas_page):
    page = _page(atlas_page)
    for door, section in [("arms", "le-arms"), ("flags", "le-flags")]:
        atlas_page.open_workspace("world", "atlas")
        page.locator("#btn-open-import-export-atlas").click()
        dialog = page.locator("#import-export-page")
        dialog.locator('[data-transfer="import"]').click()
        dialog.locator(f'[data-import-target="btn-open-{door}"]').click()
        expect(dialog).to_be_hidden()
        expect(page.locator("#tab-dossier")).to_have_class(re.compile(r"\bactive\b"))
        desk = page.locator("#lore-editor")
        expect(desk.locator(f"#{section}")).to_be_visible()
        expect(desk.locator(".lore-desk-jump select").first).to_have_value(section)
        expect(desk.locator("#le-flag-realm" if door == "flags" else "#le-arms-realm")).to_contain_text("Westreach")


@pytest.mark.viewports("desktop", reason="the shared transfer page starts over the World map")
def test_manuscript_export_reaches_the_writing_desk_from_the_world(atlas_page):
    page = _page(atlas_page)
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-engine").click()
    page.locator('[data-export-format="btn-dl-layer-zip"]').click()
    dialog = _expect_open(page, [])
    for layer in dialog.locator('input[name="layer"]').all():
        layer.uncheck()
    dialog.locator('[data-kind="manuscript"]').check()
    dialog.locator("#export-layers-download").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#tab-manuscript")).to_be_visible()
    expect(page.locator("#manuscript-new-book")).to_be_focused()


@pytest.mark.viewports("desktop")
def test_import_page_opens_the_lexicon_and_book_import_from_world(atlas_page):
    page = _page(atlas_page)
    for kind in ("lexicon", "manuscript"):
        atlas_page.open_workspace("world", "atlas")
        page.locator("#btn-open-import-export-atlas").click()
        dialog = page.locator("#import-export-page")
        dialog.locator('[data-transfer="import"]').click()
        row = dialog.locator(f'[data-import-kind="{kind}"]')
        if kind == "lexicon":
            row.get_by_role("button").click()
            expect(page.locator("#tab-dossier")).to_be_visible()
            page.wait_for_function("state.activeCodexView === 'lexicon'")
            expect(page.locator("#tab-dossier").get_by_role("heading", name=re.compile(r"^Lexicon\b"))).to_be_visible()
        else:
            with page.expect_file_chooser() as picker:
                row.get_by_role("button").click()
            assert picker.value.element.get_attribute("id") == "manuscript-import-file"
            expect(page.locator("#tab-manuscript")).to_be_visible()


@pytest.mark.viewports("desktop", reason="the transfer picker dispatches the World heightmap shortcut")
def test_body_picker_localizes_and_exports_the_submitted_ring(atlas_page):
    from urllib.parse import parse_qs, urlsplit

    page = _page(atlas_page)
    # The fixture supplies the saved terrain. Give the picker a planet and a ring
    # and inspect the request before it reaches that single-body fixture.
    page.evaluate("""() => {
      state.activeWorldData.ring_system = {
        planet: {id: 'planet', name: 'Meridian'}, rings: [{id: 'halo', name: 'Halo'}],
        active_ring_id: 'planet'
      };
      atlasAppSettings.set({appearance: {language: 'de'}});
    }""")
    page.route("**/export/heightmap?*", lambda route: route.fulfill(
        status=200, content_type="image/png", body=b""))
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-engine").click()
    page.locator('[data-export-format="btn-dl-layer-zip"]').click()
    dialog = page.locator("#import-export-page")
    picker = dialog.get_by_role("combobox", name="Zu exportierender Himmelskörper")
    expect(picker).to_have_value("planet")
    expect(picker).to_have_attribute("data-tip", re.compile("Habitatring"))
    formats = dialog.locator('input[data-kind]:is([data-kind="gpkg"], [data-kind="fgu"], '
                             '[data-kind="owlbear"], [data-kind="roll20"])')
    expect(formats).to_have_count(4)
    for box in formats.all():
        expect(box).to_be_enabled()
    dialog.locator("#import-export-more > summary").click()
    formats.first.check()
    picker.select_option("halo")
    for box in formats.all():
        expect(box).to_be_disabled()
        expect(box).not_to_be_checked()
        expect(box.locator("..")).to_have_attribute("data-tip", re.compile("flachen Welten"))
    picker.select_option("planet")
    for box in formats.all():
        expect(box).to_be_enabled()
    picker.select_option("halo")
    for layer in dialog.locator('input[name="layer"]').all():
        layer.uncheck()
    dialog.locator('[data-kind="heightmap"]').check()
    with page.expect_request("**/export/heightmap?*") as request:
        dialog.locator("#export-layers-download").click()
    assert parse_qs(urlsplit(request.value.url).query)["ring"] == ["halo"]
    expect(dialog).to_be_hidden()
    assert not page.evaluate("AtlasImportExport.selectedBody()")


@pytest.mark.viewports("desktop", reason="World and the original file forms are different workspaces")
def test_file_imports_show_their_status_and_retry_controls_from_world(atlas_page):
    page = _page(atlas_page)
    for kind, status in (("scrivener", "#writing-import-status"), ("ellipsus", "#writing-import-status"),
                         ("obsidian", "#vault-sync-status"), ("recipe", "#settings-recipe-status")):
        atlas_page.open_workspace("world", "atlas")
        page.locator("#btn-open-import-export-atlas").click()
        dialog = page.locator("#import-export-page")
        dialog.locator('[data-transfer="import"]').click()
        row = dialog.locator(f'[data-import-kind="{kind}"]')
        with page.expect_file_chooser() as chooser:
            row.get_by_role("button").click()
        if kind == "recipe":
            chooser.value.set_files({"name": "draft.json", "mimeType": "application/json", "buffer": b"{"})
            expect(page.locator(status)).to_have_text("That file is not valid JSON.")
        else:
            chooser.value.set_files([])
            if kind in ("scrivener", "ellipsus"):
                expect(page.locator("#writing-import-source")).to_have_value(kind)
        expect(page.locator(status)).to_be_visible()
