"""Enochian in one click: the Lexicon adds a shipped tongue with its whole dictionary."""
import json

from clipped_text import CANDIDATES, SCAN, format_rows
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def test_lexicon_adds_enochian_in_one_click(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")

    lexicon = page.locator("[data-lexicon]")
    add = lexicon.locator('[data-lexicon-shipped="enochian"]')
    expect(add).to_be_visible()
    expect(add).to_have_text("Add Enochian")
    add.click()

    expect(lexicon.locator(".lexicon-status")).to_contain_text("Enochian added:")
    expect(add).to_have_count(0)
    expect(lexicon.locator("[data-lexicon-family]")).to_have_value("tongue:enochian")
    expect(lexicon.locator(".lexicon-tongue-head h2")).to_contain_text("Enochian")

    # The table fills with Dee's words, said by the tongue's own rules.
    lexicon.locator("[data-lexicon-search]").fill("righteousness")
    row = lexicon.locator('[data-lexicon-row="baeovib"]')
    expect(row).to_be_visible()
    expect(row).to_contain_text("bay-O-vib")
    expect(row).to_contain_text("Key 15")
    expect(row.locator("[data-tongue-voice]")).to_have_count(1)
    lexicon.locator("[data-lexicon-search]").fill("28th Aethyr")
    expect(lexicon.locator('[data-lexicon-row="bag"]')).to_contain_text("BAG")

    brief = json.loads((world / "world_brief.json").read_text())
    tongues = brief["naming"]["tongues"]
    assert [row.get("shipped") for row in tongues].count("enochian") == 1

    clipped = page.evaluate(
        SCAN, {"candidates": f"[data-lexicon] :is({CANDIDATES})", "userText": []})
    assert not clipped, format_rows(clipped)

    # German at the largest text: the button and the new rows keep their words.
    page.evaluate("() => atlasAppSettings.set({appearance: {language: 'de', textScale: 1.25}})")
    page.wait_for_function("() => document.documentElement.lang === 'de'")
    try:
        lexicon.locator("[data-lexicon-search]").fill("")
        expect(lexicon.locator('[data-lexicon-row="bag"]')).to_be_visible()
        clipped = page.evaluate(
            SCAN, {"candidates": f"[data-lexicon] :is({CANDIDATES})", "userText": []})
        assert not clipped, format_rows(clipped)
        # With a root chosen, its detail pane sits beside the table or folds
        # above it: never over a column, and the table never scrolls sideways.
        lexicon.locator('[data-lexicon-select="bag"]').click()
        expect(lexicon.locator(".lexicon-detail h3")).to_contain_text("bag", ignore_case=True)
        overlaps = page.evaluate("""() => {
          const pane = document.querySelector('[data-lexicon] .lexicon-detail').getBoundingClientRect();
          const table = document.querySelector('[data-lexicon] .lexicon-table');
          const out = [];
          if (table.parentElement.scrollWidth > table.parentElement.clientWidth + 1)
            out.push(`table scrolls ${table.parentElement.scrollWidth} in ${table.parentElement.clientWidth}`);
          for (const cell of table.querySelectorAll('th, td')) {
            const r = cell.getBoundingClientRect();
            if (!r.width || !r.height) continue;
            if (r.left < pane.right - 1 && r.right > pane.left + 1
                && r.top < pane.bottom - 1 && r.bottom > pane.top + 1)
              out.push(`${cell.className || cell.textContent.trim()} under the detail pane`);
          }
          return out.slice(0, 5);
        }""")
        assert not overlaps, overlaps
    finally:
        page.evaluate("() => atlasAppSettings.set({appearance: {language: 'en', textScale: 1}})")


def test_create_adds_enochian_as_a_tongue_card(atlas_page):
    from tests.e2e.test_v082_flow import open_create
    page = open_create(atlas_page)
    page.locator('#brief-tab-tongues').click()
    add = page.locator('#brief-shipped-tongues [data-shipped-tongue="enochian"]')
    expect(add).to_have_text("Add Enochian")
    with page.expect_response('**/api/tongues/preview') as response:
        add.click()
    card = page.locator('#brief-tongues .tongue-card[data-tongue-id="enochian"]')
    expect(card.locator('[data-tongue-field="name"]')).to_have_value("Enochian")
    expect(add).to_have_count(0)
    payload = response.value.json()
    sent = response.value.request.post_data_json['tongue']
    assert sent['shipped'] == 'enochian' and sent['flavours'] == {'enochian': 3}
    assert len(payload['names']) >= 8 and all(row['say'] for row in payload['names'])
    # Removing the card offers the button again.
    card.locator('[data-tongue-remove]').click()
    page.get_by_role("button", name="Remove tongue", exact=True).click()
    expect(card).to_have_count(0)
    expect(add).to_have_count(1)
