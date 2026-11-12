"""A game master's page with a secret, shared with the players, and a realm's
page that rolls on its own rumours table.

The secret block is written from the composer, kept apart on the page and
counted on its card; sharing the page says what the players get, and a pinned
page waits on the gazetteer's front page. The realm makes a rumours table from
its page and rolls on it there.
"""
import re

import pytest
from playwright.sync_api import expect

from test_lore_writing_tools_flow import composer

pytestmark = pytest.mark.e2e


def test_a_secret_stays_the_authors_and_a_realm_rolls_its_rumours(atlas_page):
    # The fixture world was made before continent maps, so a realm's page
    # asking for them hears the documented "needs update" 409
    # (studio_routes/world_reference_reads.get_continents); the browser logs
    # each one as a console error, and those are this journey's.
    needs_update = []
    atlas_page.page.on("response", lambda response: needs_update.append(response.url)
                       if response.status == 409 and response.request.method == "GET"
                       and response.url.endswith("/continents") else None)
    page, draft = composer(atlas_page)
    draft.get_by_label("Title of the new entry", exact=True).fill("The Salt Guild")
    text = draft.get_by_label("Text of the new entry", exact=True)
    text.fill("The guild weighs every cart that enters the town.")
    draft.get_by_role("button", name="Add a secret", exact=True).click()
    expect(text).to_be_focused()
    page.keyboard.type("The guildmaster sells the short weights.")
    expect(text).to_have_value(re.compile(r"town\.\n\n> \[!secret\]\n> The guildmaster sells"))
    draft.get_by_role("button", name="Save entry", exact=True).click()

    entry = page.locator("article.lore-entry", has_text="The Salt Guild")
    expect(entry).to_contain_text("1 secret, kept from players")
    expect(entry.locator(".lore-entry-excerpt")).not_to_contain_text("guildmaster")
    share = entry.get_by_role("button", name="Share with players", exact=True)
    share.click()
    expect(page.locator("#lore-catalog-status")).to_contain_text(
        "The Salt Guild is shared with players, without its secrets.")
    entry = page.locator("article.lore-entry", has_text="The Salt Guild")
    expect(entry).to_contain_text("Shared with players · 1 secret, kept from players")
    expect(entry.get_by_role("button", name="Stop sharing with players", exact=True)).to_have_attribute(
        "aria-pressed", "true")

    # Its page keeps the secret apart from what everybody may read.
    entry.get_by_role("button", name="Open the dossier of The Salt Guild", exact=True).click()
    article = page.locator(".gazetteer-article")
    secrets = article.locator('[data-ms-section="secrets"]')
    expect(secrets).to_contain_text("The guildmaster sells the short weights.")
    expect(article.locator('[data-ms-section="lore-text"]')).not_to_contain_text("guildmaster")

    # Pinned, it waits on the gazetteer's front page.
    page.locator("#gazetteer-more-button").click()
    page.get_by_role("menuitem", name="Pin this page", exact=True).click()
    page.locator("#gazetteer-more-button").click()
    expect(page.get_by_role("menuitem", name="Unpin this page", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    article.locator(".gazetteer-crumbs").get_by_role("button", name="Gazetteer", exact=True).click()
    expect(page.locator(".gazetteer-pins")).to_contain_text("The Salt Guild")

    # A realm makes a rumours table from its page and rolls on it there.
    kind = page.locator('.gazetteer-kinds .gazetteer-kind[data-gazetteer-kind="realms"]')
    kind.wait_for(state="visible")
    kind.click()
    page.locator(".gazetteer-az .gazetteer-az-entry", has_text="Westreach").first.click()
    tables = article.locator('[data-ms-section="roll-tables"]')
    tables.get_by_role("button", name="Make a rumours table", exact=True).click()
    roll = tables.get_by_role("button", name=re.compile(r"^Roll on .*Rumours"))
    expect(roll).to_be_visible()
    expect(tables.get_by_role("button", name="Make a rumours table", exact=True)).to_have_count(0)
    roll.click()
    expect(tables.locator(".ms-roll-result").first).to_have_text(re.compile(r"^Rolled \d+ of \d+: \S"))

    # At most one console line per such reply is this journey's; any other
    # 409 still fails it at teardown.
    refused = "Failed to load resource: the server responded with a status of 409 (Conflict)"
    for _ in needs_update:
        if refused in atlas_page.failures.console_errors:
            atlas_page.failures.console_errors.remove(refused)
