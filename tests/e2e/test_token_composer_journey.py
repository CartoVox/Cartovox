"""Browser journey for B16: Token and medallion composer."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_token_composer_compose_save_preview_and_close(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")

    trigger = page.locator("#btn-open-token-composer")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    expect(trigger).to_be_visible(timeout=15_000)
    trigger.click()

    dialog = page.locator("#token-composer-dialog")
    expect(dialog).to_be_visible(timeout=15_000)

    page.locator("#tok-name").fill("Captain Veyra")
    page.locator("#tok-content").select_option("monogram")
    page.locator("#tok-monogram").fill("CV")
    page.locator("#tok-ring").select_option("gold")
    page.locator("#tok-banner").fill("Veyra")
    page.locator("#tok-facing-on").check()
    page.locator("#tok-facing-deg").fill("45")
    page.locator("#tok-save").click()

    expect(page.locator("#tok-status")).to_contain_text("Token saved.", timeout=15_000)
    expect(page.locator("#tok-saved-list .tok-chip")).to_have_count(1, timeout=15_000)
    expect(page.locator("#tok-preview")).to_have_attribute("src", re.compile(r"/api/worlds/.+/export/token-png\?.+"))

    page.locator("#tok-close").click()
    expect(dialog).not_to_be_visible()


def test_dossier_bestiary_and_prop_open_their_subject_in_one_composer(atlas_page):
    from compendium_helpers import open_compendium_section, open_gazetteer_entry
    from test_species_religion_tabs_flow import _seed_species
    from world.manuscript.characters import create_character
    from world.token_composer import save_token

    world = atlas_page.server.world_dir
    _seed_species(world)
    character = create_character(str(world), "Nerea")
    bindings = [("realm", "Westreach", "The royal seal"), ("character", character["id"], "Captain’s token"),
                ("creature", "fenhound1", "The reed hunter")]
    for kind, key, title in bindings:
        save_token(str(world), {"subject_kind": kind, "subject_key": key, "name": title})
    saved = (world / "tokens.json").read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page = atlas_page.page

    def check(kind, title):
        composer = page.locator("#token-composer-dialog")
        expect(composer.locator("#tok-save")).to_be_enabled()
        expect(composer.locator("#tok-name")).to_have_value(title)
        expect(composer.locator("#tok-subject-kind")).to_have_value(kind)
        composer.locator("#tok-close").click()

    for entry, name, kind, title in [("realms:C1", "Westreach", "realm", "The royal seal"),
                                     ("characters:" + character["id"], "Nerea", "character", "Captain’s token")]:
        open_gazetteer_entry(page, entry, name)
        page.locator("#gazetteer-more-button").click()
        page.locator('[data-gazetteer-action="token-composer"]').click()
        check(kind, title)

    page.locator("#gazetteer-more-button").click()
    page.locator('[data-gazetteer-action="props"]').click()
    props = page.locator("#props-studio")
    props.locator("#props-studio-kind").select_option("letter")
    props.locator("#props-studio-subject").select_option(label="Nerea")
    props.locator("#props-studio-token").click()
    check("character", "Captain’s token")
    props.locator("[data-panel-close]").click()

    open_compendium_section(page, "species")
    page.locator('[data-species-creature="fenhound1"]').click()
    page.locator("[data-species-edit-creature]").click()
    beast = page.locator("#codex-creature-editor")
    beast.locator("[data-bestiary-token]").click()
    check("creature", "The reed hunter")
    beast.locator('[data-bestiary-prop="field_plate"]').click()
    props.locator("#props-studio-token").click()
    check("creature", "The reed hunter")
    assert (world / "tokens.json").read_bytes() == saved
