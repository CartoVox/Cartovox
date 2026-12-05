"""Long selects open a searchable picker that stays inside the window.

A Delta tester's screenshot: Scene Studio's "Mapped lore place" and "Codex
article" lists every place in the world, and the desktop app drew the native
menu for it far past the window's edges. A select holding more than forty
options now opens the shared picker (web/select-picker.js): type to filter,
choose with the keyboard, and the select's own value and change event carry
the choice, so the page and select_option-driven tests work as before.

The fixture world has a handful of articles; a world of a few hundred is
simulated by answering the scene targets with extra ones.
"""
import json
import re
import shutil

import pytest
from playwright.sync_api import expect
from test_standalone_scene_flow import navigating, open_scene_sections

pytestmark = pytest.mark.e2e

EXTRA = 150


def _many_articles(page):
    def targets(route):
        response = route.fetch()
        body = response.json()
        body["articles"] = (body.get("articles") or []) + [
            {"id": f"cities:X{n}", "name": f"Harbour {n:03d} · Settlement"} for n in range(EXTRA)]
        body["features"] = (body.get("features") or []) + [
            {"id": f"feature:X{n}", "name": f"Cairn {n:03d}"} for n in range(EXTRA)]
        route.fulfill(response=response, body=json.dumps(body))
    page.route(re.compile(r"/api/scenes/targets\?"), targets)


def _scene_with_long_lists(atlas_page):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    _many_articles(page)
    atlas_page.open_fixture_world()
    world = page.evaluate("state.activeWorldId")
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip("/") + "/scene-studio.html?world_id=" + world)
    page.locator("#scene-name").fill("Harbour survey")
    page.get_by_role("button", name="Create scene", exact=True).click()
    page.wait_for_function(f"document.querySelector('#scene-link-article').options.length > {EXTRA}")
    open_scene_sections(page)
    select = page.locator("#scene-link-article")
    select.scroll_into_view_if_needed()
    # Count the change events the page would react to.
    select.evaluate("""select => { window.__changes = [];
      select.addEventListener('change', () => window.__changes.push(select.value)); }""")
    return page, select


def _picker(page):
    return page.locator(".select-picker")


def _inside_viewport(page, locator):
    box = locator.bounding_box()
    size = page.viewport_size
    assert box, "the picker has no box"
    assert box["x"] >= 0 and box["y"] >= 0, box
    assert box["x"] + box["width"] <= size["width"] + 0.5, (box, size)
    assert box["y"] + box["height"] <= size["height"] + 0.5, (box, size)


def test_a_long_select_opens_a_searchable_picker_inside_the_window(atlas_page):
    page, select = _scene_with_long_lists(atlas_page)
    select.click()
    picker = _picker(page)
    expect(picker).to_be_visible()
    field = picker.get_by_role("combobox", name="Linked Compendium article")
    expect(field).to_be_focused()
    expect(field).to_have_attribute("aria-expanded", "true")
    _inside_viewport(page, picker)
    listbox = picker.get_by_role("listbox")
    # The list scrolls inside its own bounded box.
    assert listbox.evaluate("list => list.scrollHeight > list.clientHeight")

    field.press_sequentially("harbour 12")
    options = listbox.get_by_role("option")
    # Harbour 012, 112 and 120 to 129, in the select's own order.
    expect(options).to_have_count(12)
    expect(options.first).to_have_attribute("aria-selected", "true")
    expect(field).to_have_attribute("aria-activedescendant", re.compile(r"-row-0$"))
    field.press("ArrowDown")
    expect(options.nth(1)).to_have_attribute("aria-selected", "true")
    expect(field).to_have_attribute("aria-activedescendant", options.nth(1).get_attribute("id"))
    field.press("Enter")

    expect(picker).to_be_hidden()
    expect(select).to_have_value("cities:X112")
    expect(select).to_be_focused()
    assert page.evaluate("window.__changes") == ["cities:X112"]
    # Choose a real article the same way; the page's own save reads the
    # select, exactly as it did with the native menu.
    article = next(row for row in select.locator("option").evaluate_all(
        "rows => rows.map(row => ({id: row.value, name: row.textContent}))")
        if row["id"].startswith("realms:"))
    select.click()
    field = _picker(page).get_by_role("combobox")
    field.fill(article["name"])
    field.press("Enter")
    expect(select).to_have_value(article["id"])
    page.locator("#scene-link-save").click()
    page.locator("#scene-link-status").get_by_text(
        "Meridian Test World → " + article["name"], exact=True).wait_for()


def test_type_ahead_opens_the_picker_and_escape_leaves_the_choice_alone(atlas_page):
    page, select = _scene_with_long_lists(atlas_page)
    before = select.input_value()
    select.focus()
    page.keyboard.press("h")
    picker = _picker(page)
    field = picker.get_by_role("combobox")
    expect(field).to_have_value("h")
    expect(field).to_be_focused()
    field.press("Escape")
    expect(picker).to_be_hidden()
    expect(select).to_be_focused()
    expect(select).to_have_value(before)
    assert page.evaluate("window.__changes") == []

    # Arrow keys on the closed select open it too; the other long list, the
    # mapped lore places, gets the same picker.
    feature = page.locator("#scene-link-feature")
    feature.focus()
    page.keyboard.press("ArrowDown")
    expect(picker.get_by_role("combobox", name="Linked lore place")).to_be_focused()
    _inside_viewport(page, picker)
    page.keyboard.type("cairn 149")
    page.keyboard.press("Enter")
    expect(feature).to_have_value("feature:X149")


def test_a_short_select_keeps_its_native_menu_and_clicking_away_closes(atlas_page):
    page, select = _scene_with_long_lists(atlas_page)
    select.click()
    expect(_picker(page)).to_be_visible()
    # A click anywhere else dismisses the picker without choosing.
    page.locator("#scene-title").click()
    expect(_picker(page)).to_be_hidden()
    assert page.evaluate("window.__changes") == []
    # The world select holds one world: its menu is the native one.
    page.locator("#scene-link-world").focus()
    page.keyboard.press("ArrowDown")
    expect(_picker(page)).to_be_hidden()


