"""Start from a template: a first campaign and first Compendium pages seeded
from the world (world/campaign_starters.py, world/lore_starters.py)."""
import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from conftest import FIXTURE_ID

pytestmark = pytest.mark.e2e


def test_a_world_without_a_campaign_starts_one_from_a_template(atlas_page):
    page = atlas_page.page
    (atlas_page.server.data_root / "worlds" / FIXTURE_ID / "campaigns.json").unlink()
    template_reads = []
    page.on("request", lambda request: template_reads.append(request.url)
            if request.url.endswith("/campaigns/starters") else None)
    atlas_page.open_fixture_world()
    assert not template_reads
    atlas_page.open_tab("campaign")
    starters = page.locator("#campaign-starters")
    card = starters.locator('[data-campaign-starter-card="intrigue"]')
    expect(card).to_contain_text("City intrigue")
    assert len(template_reads) == 1
    atlas_page.open_tab("studio")
    atlas_page.open_tab("campaign")
    expect(card).to_be_visible()
    assert len(template_reads) == 1
    expect(card).to_contain_text("Starts at Westhaven")
    card.get_by_role("button", name="Start this campaign", exact=True).click()
    page.locator("#text-input-title").filter(has_text="A campaign from").wait_for(state="visible")
    page.locator("#text-input-value").fill("The Harbour Plot")
    page.locator("#text-input-submit").click()
    expect(page.locator("#campaign-status")).to_contain_text("“The Harbour Plot” started at Westhaven")
    expect(page.locator("#campaign-select")).to_contain_text("The Harbour Plot")
    expect(starters).to_have_count(0)


def test_a_compendium_with_only_generated_pages_starts_from_a_lore_set(atlas_page):
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page = atlas_page.page
    open_compendium_section(page, "lore")
    panel = page.locator("#lore-starters")
    panel.get_by_role("button", name="Preview the pages of the GM’s world book", exact=True).click()
    secrets = panel.get_by_label("Make Secrets", exact=True)
    expect(secrets).to_be_checked()
    secrets.uncheck()
    panel.locator("[data-lore-starter-make]").click()
    expect(page.locator("#lore-starters-status")).to_contain_text("pages made")
    expect(page.locator("#lore-category-faction")).to_contain_text("The court at Westhaven")
    expect(page.locator(".lore-catalog")).not_to_contain_text("Secrets")
    page.locator("#lore-catalog-several").click()
    panel.get_by_label("Names, one on each line", exact=True).fill("Grey Tower\nRed Mill")
    panel.get_by_label("What kind of page to make", exact=True).select_option("place")
    panel.get_by_role("button", name="Preview the pages", exact=True).click()
    expect(panel.locator("[data-lore-starter-make]")).to_have_text("Make 2 pages")
    panel.locator("[data-lore-starter-make]").click()
    expect(page.locator("#lore-category-place")).to_contain_text("Red Mill")
