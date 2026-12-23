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
    marker.dispatch_event("dblclick")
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
        "Inspect", "Journey from here", "Journey to here", "Edit all fields", "Write lore", "Write a scene here",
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


@pytest.mark.viewports('desktop', reason='comparison needs the room of a desktop window')
def test_tools_are_grouped_by_task_and_a_pin_keeps_one_beside_the_next(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("#map-tools-menu > summary").click()
    menu = page.locator("#map-tools-menu > .map-dock-popover")
    # Closer maps follow inspection, and artwork sits beside the viewing tools.
    assert menu.locator(".world-tool-group").all_text_contents() == [
        "Inspect", "Closer maps", "Viewing", "Artwork", "Geography", "Peoples", "Simulation"]
    expect(page.locator("#btn-open-sculptor")).to_contain_text("Sculpt terrain")
    expect(page.locator("#btn-open-render")).to_contain_text("Render Studio")
    page.locator("#btn-climate-lab").click()
    lab = page.locator("#climate-lab-panel")
    expect(lab).to_be_visible()
    expect(lab.locator(".world-tool-scope")).to_have_text("Edits the world")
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


