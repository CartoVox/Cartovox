"""Browser journeys for B8 structured worldbuilding editors: magic, pantheon, faction org chart."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def _open_your_lore(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lore")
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
