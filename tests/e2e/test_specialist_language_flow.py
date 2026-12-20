"""Runtime Campaign and City Builder localization preserves open state."""
import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def test_campaign_and_city_language_changes_keep_open_fields(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab("campaign")
    expect(page.locator("#campaign-player-summary")).to_be_visible()
    clock = page.locator("#campaign-clock-label")
    expect(clock).to_contain_text("Day 1")
    panel = page.locator("#campaign-table-panel")
    panel.locator("summary", has_text="Quests").click()
    page.locator("#campaign-quest-title").fill("The lantern at Duskfall")
    page.get_by_role("button", name="Add quest", exact=True).click()
    status = page.locator("#campaign-table-status")
    expect(status).to_contain_text("Quest added.")
    draft = panel.locator('[data-quest-field="notes"]').first
    draft.fill("Keep this unfinished note.")
    page.screenshot(path=tmp_path / "campaign-en.png")
    page.evaluate("""() => {
      const button = document.createElement('button');
      button.id = 'native-language-proof';
      button.title = 'Navigate: Pan, zoom, fit and undo';
      document.querySelector('#campaign-table-panel').append(button);
    }""")
    native_title = page.locator("#native-language-proof")
    expect(native_title).to_have_attribute("aria-label", "Navigate")
    page.evaluate("window.atlasAppSettings.set({appearance:{language:'fr'}})")
    expect(clock).to_contain_text("Jour 1")
    expect(clock).to_contain_text("an 1")
    expect(status).not_to_contain_text("Quest added.")
    expect(draft).to_be_focused()
    expect(draft).to_have_value("Keep this unfinished note.")
    expect(native_title).to_have_attribute("aria-label", "Naviguer")
    expect(native_title).to_have_attribute("aria-description", "déplacer, zoomer, ajuster et annuler")
    page.evaluate("document.querySelector('#native-language-proof').remove()")
    page.screenshot(path=tmp_path / "campaign-fr.png")
    rows = [row for row in scan(page) if "campaign-table" in row["selector"]]
    assert not rows, format_rows(rows)

    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip("/") + "/city-builder.html")
    expect(page.locator("html")).to_have_attribute("lang", "fr")
    page.locator('#city-settings-toggle').click()
    # Hamlet now leads the presets (9d5b6ef57), so the Market town button is
    # found by its source label rather than its position.
    preset = page.locator('#city-population-presets button[data-i18n="Market town"]')
    expect(preset).to_have_text("Bourg")
    page.locator("#city-name").fill("Duskfall")
    page.screenshot(path=tmp_path / "city-fr.png")
    compare_feature(atlas_page, "city-builder-fr")
    page.evaluate("window.__atlasInterfaceLanguage.set('en')")
    expect(preset).to_have_text("Market town")
    expect(page.locator("#city-name")).to_have_value("Duskfall")
    page.screenshot(path=tmp_path / "city-en.png")
