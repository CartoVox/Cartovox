"""World tools say what they act on; places carry one row of actions; Travel
picks its endpoints by name or on the map (design audit, 2026-10-02)."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_town_card(atlas_page, name):
    page = atlas_page.page
    atlas_page.open_world_tool("#btn-lore-overlay")
    marker = page.locator(f'.lore-marker[aria-label="{name}"]')
    marker.wait_for(state="attached")
    marker.dispatch_event("click")
    card = page.locator("#lore-feature-card")
    expect(card.locator("#lore-feature-name")).to_have_text(name)
    return card


def test_a_town_card_journeys_to_travel_and_the_other_end_is_picked_on_the_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    card = _open_town_card(atlas_page, "Westhaven")
    row = card.locator(".place-actions")
    assert row.get_attribute("aria-label") == "What to do with Westhaven"
    assert [text.strip() for text in row.locator(".place-action").all_inner_texts()] == [
        "Inspect", "Journey from here", "Journey to here", "Write lore", "Write a scene here",
        "Services and townsfolk", "Open city"]
    # A view's line carries no words, only the pin.
    expect(card.locator(".world-tool-scope")).to_have_text("")

    row.get_by_role("button", name="Journey to here", exact=True).click()
    page.locator("#tab-travel.active").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelector('#travel-end').value === 'C1'")
    expect(page.locator("#travel-end option:checked")).to_contain_text("Westhaven")
    expect(page.locator("#travel-note")).to_contain_text("To Westhaven.")

    # The start is chosen on the map: its settlements are drawn while armed.
    pick = page.locator("#travel-pick-start")
    pick.scroll_into_view_if_needed()
    pick.click()
    expect(pick).to_have_attribute("aria-pressed", "true")
    dots = page.locator("#travel-route-overlay .travel-pick-dot")
    assert dots.count() >= 2
    eastmere = dots.filter(has=page.locator("title", has_text="Eastmere"))
    eastmere.scroll_into_view_if_needed()
    box = eastmere.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(page.locator("#travel-start")).to_have_value("s1")
    expect(page.locator("#travel-start option:checked")).to_contain_text("Eastmere")
    assert 'Eastmere' not in page.locator('#travel-start-name').inner_text()
    expect(pick).to_have_attribute("aria-pressed", "false")
    assert dots.count() == 0
    expect(page.locator("#travel-solve")).to_be_enabled()


@pytest.mark.viewports('desktop', reason="one viewport proves the inspector's row")
def test_the_cell_inspector_offers_the_row_without_inspect(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    card = _open_town_card(atlas_page, "Westhaven")
    card.locator(".place-actions").get_by_role(
        "button", name="Inspect", exact=True).click()
    inspector = page.locator("#cell-inspector")
    expect(inspector).to_be_visible()
    row = inspector.locator("#cell-section-place .place-actions")
    expect(row).to_be_visible()
    assert [text.strip() for text in row.locator(".place-action").all_inner_texts()] == [
        "Journey from here", "Journey to here", "Write lore", "Write a scene here",
        "Services and townsfolk", "Open city"]
    expect(inspector.locator(".world-tool-state")).to_have_text("")


@pytest.mark.viewports('desktop', reason='comparison needs the room of a desktop window')
def test_tools_are_grouped_by_task_and_a_pin_keeps_one_beside_the_next(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("#map-tools-menu > summary").click()
    menu = page.locator("#map-tools-menu > .map-dock-popover")
    # Peoples holds the nations and the political hierarchy (0ded011b).
    assert menu.locator(".world-tool-group").all_text_contents() == [
        "Inspect", "Viewing", "Closer maps", "Geography", "Peoples", "Simulation", "Artwork"]
    expect(page.locator("#btn-open-sculptor")).to_contain_text("Sculpt terrain")
    expect(page.locator("#btn-open-render")).to_contain_text("Render Studio")
    page.locator("#btn-climate-lab").click()
    lab = page.locator("#climate-lab-panel")
    expect(lab).to_be_visible()
    expect(lab.locator(".world-tool-scope")).to_have_text("")
    lab.get_by_role("button", name="Keep open", exact=True).click()
    expect(lab.locator(".world-tool-pin")).to_have_attribute("aria-pressed", "true")

    # The dock's own Sculpt terrain opens the Sculptor beside the pinned lab.
    page.locator(".world-dock-edit").click()
    sculptor = page.locator("#editor-toolbar")
    expect(sculptor).to_have_attribute("open", "")
    expect(sculptor.locator(".world-tool-scope")).to_have_text("Edits the world")
    expect(sculptor.locator(".world-tool-state")).to_have_text("nothing pending")
    expect(lab).to_be_visible()
    first, second = lab.bounding_box(), sculptor.bounding_box()
    assert first["x"] + first["width"] <= second["x"], (first, second)

    # Closing the pinned panel lets go; the next tool replaces the open one.
    page.locator("#btn-close-climate-lab").click()
    expect(lab).to_be_hidden()
    assert page.evaluate("pinnedWorldPanel()") is None
    page.locator("#map-tools-menu > summary").click()
    page.locator("#btn-weather-year").click()
    expect(page.locator("#weather-year-panel")).to_be_visible()
    expect(sculptor).not_to_have_attribute("open", "")


@pytest.mark.viewports('laptop', reason='the fold is a laptop-width default')
def test_the_planet_starts_folded_at_laptop_width_and_remembers_the_author(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    planet = page.locator("#world-planet")
    assert "is-folded" in (planet.get_attribute("class") or "")
    expect(page.locator("#globe-container")).to_be_hidden()
    fold = page.locator("#btn-fold-planet")
    expect(fold).to_have_attribute("aria-expanded", "false")
    # Folded, the planet is one pill on the stage's top row, level with the
    # task rail, and the resolution line stands beside it rather than under.
    pill = page.locator("#btn-unfold-planet")
    expect(pill).to_be_visible()
    expect(pill).to_have_attribute("aria-expanded", "false")
    expect(fold).to_be_hidden()
    rail = page.locator(".world-task-rail").bounding_box()
    card = planet.bounding_box()
    assert abs(card["y"] - rail["y"]) <= 1 and abs(card["height"] - rail["height"]) <= 1, (card, rail)
    assert card["width"] < 160, card
    line = page.locator("#map-viewport > .map-dock-resolution").bounding_box()
    assert line["x"] + line["width"] <= card["x"], (line, card)
    pill.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#globe-container")).to_be_visible()
    expect(fold).to_have_attribute("aria-expanded", "true")
    expect(pill).to_be_hidden()
    # The keyboard stays on the planet: its fold control takes the focus.
    expect(fold).to_be_focused()
    # Remembered for the next start at this width.
    assert page.evaluate(
        "localStorage.getItem('cartovox.worldPlanetFolded')") == "false"
    page.keyboard.press("Enter")
    expect(pill).to_be_focused()
    expect(page.locator("#globe-container")).to_be_hidden()


def test_pending_artwork_header_keeps_its_whole_label(atlas_page):
    from clipped_text import scan, format_rows

    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-open-render")
    page.locator("#render-studio[open]").wait_for(state="attached")
    page.wait_for_function("""() => document.getElementById('map-document-status')
      ?.textContent.startsWith('Saved with')""")
    for message in ("Changes not saved yet · saving…", "Saving map document…"):
        # Drive the real status observer, keeping this transient state stable
        # long enough to measure it instead of racing an actual save. The
        # header reads the line's state, not its words (map-documents.js).
        page.locator("#map-document-status").evaluate(
            "(el, text) => { el.textContent = text; el.dataset.saveState = 'pending'; }", message)
        expect(page.locator("#render-studio .world-tool-state")).to_have_text(
            "saving changes")
        rows = [row for row in scan(page)
                if row["selector"] == "#render-studio-summary"]
        assert not rows, format_rows(rows)
