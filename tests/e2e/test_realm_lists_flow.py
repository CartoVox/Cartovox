"""Realms and cultures as lists you can fold and search.

Realms & geopolitics is retired into the gazetteer: a realm's name opens its
own gazetteer page, and the realm shelf is the gazetteer's Realm, A to Z
list. The Cultures tree folds branch by branch and answers the same search.
"""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e
WORLD_ID = "world_professionalization"


def _seed_cultures(world) -> None:
    from world.manifest import atomic_write_json

    cultures = [
        {"id": "culture_1", "name": "Seed People", "demonym": "Seeder",
         "archetype": "fishers", "philosophy": "The tide decides.",
         "environment": "coast", "primary_hearth": "Westhaven"},
        {"id": "culture_2", "name": "Harbour Kin", "demonym": "Kin",
         "archetype": "traders", "philosophy": "Every quay has a cousin.",
         "environment": "port", "primary_hearth": "Westhaven"},
    ]
    for filename in ("world_lore.json", "world_lore.generated.json"):
        path = world / filename
        lore = json.loads(path.read_text()) if path.exists() else {}
        lore["cultures"] = cultures
        atomic_write_json(str(path), lore)
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    if isinstance(summary.get("lore"), dict):
        summary["lore"]["cultures"] = cultures
    atomic_write_json(str(summary_path), summary)


def test_a_realm_is_a_gazetteer_list_that_filters_folds_and_opens_its_page(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    expect(page.locator('.codex-nav-link[data-view="realms"]')).to_have_count(0)

    open_compendium_section(page, "gazetteer")
    page.locator('.gazetteer-kind[data-gazetteer-kind="realms"]').click()
    listing = page.locator(".gazetteer-az")
    expect(listing).to_be_visible()
    entries = listing.locator(".gazetteer-az-entry")
    expect(entries).to_have_count(2)

    # A letter folds away and opens again.
    letter = listing.locator('.gazetteer-az-letter[data-letter="W"]')
    expect(letter).to_have_count(1)
    letter.locator(":scope > summary").click()
    expect(letter).not_to_have_attribute("open", "")
    letter.locator(":scope > summary").click()
    expect(letter).to_have_attribute("open", "")

    # The list's own filter keeps matching realms and hides the rest.
    listing.locator("[data-gazetteer-az-filter]").fill("west")
    expect(entries.filter(has_text="Westreach")).to_be_visible()
    expect(entries.filter(has_text="Eastmark")).to_be_hidden()
    listing.locator("[data-gazetteer-az-filter]").fill("zzz")
    expect(listing.locator("[data-gazetteer-az-status]")).to_contain_text("Nothing matches that.")
    listing.locator("[data-gazetteer-az-filter]").fill("")
    expect(entries.filter(has_text="Eastmark")).to_be_visible()

    entries.filter(has_text="Westreach").click()
    article = page.locator(".gazetteer-article")
    expect(article.locator("header h3")).to_contain_text("Westreach")

    # A realm name read elsewhere now opens that same page.
    open_compendium_section(page, "overview")
    page.locator('#dossier-content [data-wikilink="Eastmark"]').first.click()
    expect(article.locator("header h3")).to_contain_text("Eastmark")


def test_cultures_fold_branch_by_branch_and_answer_the_search(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_cultures(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "cultures")
    expect(page.get_by_role("heading", name="Culture tree")).to_be_visible()

    cultures = page.locator('[data-culture-list="cultures"]')
    seed = cultures.locator(".culture-tree-branch", has_text="Seed People")
    harbour = cultures.locator(".culture-tree-branch", has_text="Harbour Kin")
    expect(seed).to_be_visible()
    expect(harbour).to_be_visible()
    expect(harbour.locator(".culture-tree-body")).to_be_visible()

    # A branch folds its fields away and opens again.
    harbour.locator(".culture-tree-toggle").click()
    expect(harbour.locator(".culture-tree-body")).to_be_hidden()
    harbour.locator(".culture-tree-toggle").click()
    expect(harbour.locator(".culture-tree-body")).to_be_visible()

    # The search keeps the match and the branch that holds it.
    search = page.locator("[data-culture-tree-search]")
    search.fill("harbour")
    expect(harbour).to_be_visible()
    expect(seed).to_have_count(0)
    search.fill("")
    expect(seed).to_be_visible()

    # The whole list folds and opens at once.
    page.locator('[data-tree-fold="close"]').click()
    expect(cultures.locator(".culture-tree-body:visible")).to_have_count(0)
    page.locator('[data-tree-fold="open"]').click()
    expect(harbour.locator(".culture-tree-body")).to_be_visible()
