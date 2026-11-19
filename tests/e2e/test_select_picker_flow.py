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


def test_select_option_still_drives_an_enhanced_select(atlas_page):
    page, select = _scene_with_long_lists(atlas_page)
    select.select_option("cities:X7")
    expect(select).to_have_value("cities:X7")
    expect(_picker(page)).to_be_hidden()
    assert page.evaluate("window.__changes") == ["cities:X7"]


def test_groups_disabled_rows_and_the_window_edge(atlas_page):
    page, _ = _scene_with_long_lists(atlas_page)
    # A grouped select pinned to the bottom of the window: the picker has to
    # open upwards and keep its groups.
    page.evaluate("""() => {
      const label = document.createElement('label');
      label.textContent = 'Probe place ';
      label.style.cssText = 'position:fixed;left:4px;bottom:4px;z-index:5;background:var(--bg-panel)';
      const select = document.createElement('select');
      select.id = 'picker-probe';
      for (const realm of ['North', 'South']) {
        const group = document.createElement('optgroup');
        group.label = realm + ' reach';
        for (let n = 0; n < 30; n += 1) {
          const option = new Option(`${realm} hold ${n}`, `${realm}:${n}`);
          if (n === 1) option.disabled = true;
          group.append(option);
        }
        select.append(group);
      }
      label.append(select);
      document.body.append(label);
      select.addEventListener('change', () => { window.__probe = select.value; });
    }""")
    probe = page.locator("#picker-probe")
    probe.click()
    picker = _picker(page)
    expect(picker).to_be_visible()
    _inside_viewport(page, picker)
    assert "is-above" in (picker.get_attribute("class") or "")
    expect(picker.get_by_role("group")).to_have_count(2)
    expect(picker.get_by_role("group").first).to_have_accessible_name("North reach")
    field = picker.get_by_role("combobox", name="Probe place")
    field.fill("hold 1")
    # Every word must appear: hold 1, 10 to 19 and 21, in both reaches.
    expect(picker.get_by_role("option")).to_have_count(24)
    expect(picker.get_by_role("option").first).to_have_attribute("aria-disabled", "true")
    # The keyboard starts on the first row it can choose, past the disabled one.
    expect(picker.get_by_role("option").nth(1)).to_have_attribute("aria-selected", "true")
    field.press("Enter")
    assert page.evaluate("window.__probe") == "North:10"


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


def test_the_main_app_journey_lists_and_a_dialog_get_the_picker(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    start = page.locator("#travel-start")
    page.wait_for_function("!document.querySelector('#travel-start').disabled")
    # A world of a few hundred settlements, as the journey lists hold them.
    start.evaluate("""select => { for (let n = 0; n < 120; n += 1) select.append(new Option(`Harbour ${n}`, `X${n}`));
      window.__journey = []; select.addEventListener('change', () => window.__journey.push(select.value)); }""")
    start.scroll_into_view_if_needed()
    start.click()
    picker = _picker(page)
    field = picker.get_by_role("combobox", name="From")
    expect(field).to_be_focused()
    _inside_viewport(page, picker)
    field.press_sequentially("harbour 99")
    field.press("Enter")
    expect(start).to_have_value("X99")
    assert page.evaluate("window.__journey") == ["X99"]

    # Inside a modal dialog the picker joins the dialog's top layer, or it
    # would sit behind it, inert.
    page.evaluate("""() => {
      const dialog = document.createElement('dialog');
      dialog.id = 'picker-dialog';
      dialog.innerHTML = '<label>Chapter <select id="picker-dialog-select"></select></label>';
      const select = dialog.querySelector('select');
      for (let n = 0; n < 60; n += 1) select.append(new Option(`Chapter ${n + 1}`, String(n)));
      document.body.append(dialog);
      dialog.showModal();
    }""")
    page.locator("#picker-dialog-select").click()
    expect(picker).to_be_visible()
    assert picker.evaluate("node => node.parentElement.id") == "picker-dialog"
    _inside_viewport(page, picker)
    picker.get_by_role("combobox").fill("chapter 42")
    picker.get_by_role("option", name="Chapter 42").click()
    expect(page.locator("#picker-dialog-select")).to_have_value("41")
    # Escape in the picker closes the picker, not the dialog.
    page.locator("#picker-dialog-select").focus()
    page.keyboard.press("ArrowDown")
    expect(picker).to_be_visible()
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    assert page.evaluate("document.getElementById('picker-dialog').open") is True
