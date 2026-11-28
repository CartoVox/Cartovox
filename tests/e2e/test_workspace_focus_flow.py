"""A workspace focus puts one kind of work first and hides nothing.

Owner idea #15 (1.0.2). Picking Novelist, Game master, Cartographer or
Worldbuilder leads the World Tools menu with that work's tools and tucks the
task groups behind "Other tools", leads the section strip and the export
menu with its own, and pins its Compendium sections; Everything puts the
page back exactly as it was. At 1280 x 800 and at a phone's width no word is
cut off under any focus.
"""

from __future__ import annotations

import pytest

from clipped_text import format_rows, scan


pytestmark = pytest.mark.e2e

FOCI = ("novelist", "gm", "cartographer", "worldbuilder")
SIZES = ((1280, 800), (390, 844))


def _set_focus(page, focus):
    page.evaluate("focus => atlasAppSettings.set({ workspace: { focus } })", focus)
    page.wait_for_function("focus => AtlasWorkspaceFocus.instance.current() === focus", arg=focus)


def _tool_menu(page):
    return page.evaluate("""() => {
      const shown = el => el && el.getClientRects().length > 0;
      const focus = document.querySelector('#map-tools-menu .world-tool-focus');
      return {
        heading: focus && shown(focus) ? focus.querySelector('.world-tool-group').textContent : '',
        pinned: focus ? [...focus.querySelectorAll(':scope > .world-task-action')]
          .filter(shown).map(el => el.id) : [],
        groups: [...document.querySelectorAll('#map-tools-menu .world-tool-section:not(.world-tool-focus)')]
          .filter(shown).length,
        more: shown(document.querySelector('#map-tools-menu [data-focus-more]'))
          ? document.querySelector('#map-tools-menu [data-focus-more]').textContent : '',
      };
    }""")


def _clipped(page, where):
    rows = [row for row in scan(page) if not row.get("userText")]
    for row in rows:
        row["surface"] = where
    return rows


def test_each_focus_leads_with_its_own_work_and_tucks_without_hiding(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    tools = page.locator("#map-tools-menu > summary")
    before = page.evaluate("""() => [...document.querySelectorAll('#map-tools-menu .world-task-action')]
      .map(el => el.id).sort()""")
    tabs_before = page.evaluate("""() => [...document.querySelectorAll('.context-nav-row .nav-tabs > .tab-btn')]
      .map(el => el.dataset.tab)""")
    problems = []
    for focus in FOCI:
        _set_focus(page, focus)
        leads = page.evaluate("() => AtlasWorkspaceFocus.instance.lead('tools')")
        tools.click()
        menu = _tool_menu(page)
        assert menu["heading"], focus
        assert menu["pinned"] and set(menu["pinned"]) <= set(leads), (focus, menu)
        assert menu["groups"] == 0 and menu["more"], (focus, menu)
        # Tucked to one column, the menu narrows to it: no empty columns
        # beside the focus's tools (owner, 27 Nov).
        assert page.evaluate("""() => getComputedStyle(document.querySelector(
          '#map-tools-menu > .map-dock-tool-list')).getPropertyValue('--world-tool-shown').trim()""") == "1"
        # Tucked, never gone: the same tools are in the menu, and one click
        # shows every group.
        assert page.evaluate("""() => [...document.querySelectorAll('#map-tools-menu .world-task-action')]
          .map(el => el.id).sort()""") == before
        page.locator("#map-tools-menu [data-focus-more]").click()
        assert page.locator("#map-tools-menu").evaluate("el => el.open")
        assert _tool_menu(page)["groups"] > 0
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            problems += _clipped(page, f"{focus} tools {width}")
        page.set_viewport_size({"width": atlas_page.viewport["width"],
                                "height": atlas_page.viewport["height"]})
        page.keyboard.press("Escape")
        # The strip leads with the focus's sections; the map stays first.
        tabs = page.evaluate("""() => [...document.querySelectorAll('.context-nav-row .nav-tabs > .tab-btn')]
          .map(el => el.dataset.tab)""")
        assert sorted(tabs) == sorted(tabs_before)
        world = [tab for tab in tabs if tab in {"studio", "atlas", "travel", "campaign", "scenes"}]
        assert world[0] == "studio", (focus, tabs)
        rail = page.evaluate("() => AtlasWorkspaceFocus.instance.lead('rail')")
        assert world[1] == next(tab for tab in rail if tab in world[1:]), (focus, tabs)
        # The export menu leads with the card holding the focus's first format.
        first = page.evaluate("""() => document.querySelector(
          '#export-dropdown-menu .export-intents > details').dataset.focusLead""")
        assert first == "true", focus
    # The Compendium pins the focus's sections above its groups.
    page.evaluate("switchTab('dossier')")
    pins = page.locator("#codex-category-list .compendium-focus-link")
    pins.first.wait_for(state="visible")
    view = pins.first.get_attribute("data-focus-view")
    pins.first.click()
    page.wait_for_function("view => state.codexView === view || document.querySelector("
                           "`.codex-nav-link.active[data-view='${view}']`)", arg=view)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        problems += _clipped(page, f"worldbuilder compendium {width}")
    # Everything is CartoVox as it was: no focus section, no pins, the
    # strip in its first order.
    _set_focus(page, "everything")
    assert page.locator("#map-tools-menu .world-tool-focus").count() == 0
    assert page.locator("#codex-category-list .compendium-focus").is_hidden()
    assert page.evaluate("""() => [...document.querySelectorAll('.context-nav-row .nav-tabs > .tab-btn')]
      .map(el => el.dataset.tab)""") == tabs_before
    assert not problems, "Clipped under a focus:\n" + format_rows(problems)



@pytest.mark.viewports("desktop", reason="ordering and saved preferences are viewport independent")
def test_pair_orders_maps_and_campaign_panels_and_restores_everything(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    panels = page.locator(".campaign-editor-body > [data-focus-panel]")
    order = lambda: panels.evaluate_all("nodes => nodes.map(n => n.dataset.focusPanel)")
    original = order()
    assert "table" in original
    atlas_page.open_map_library()
    layers = page.locator("#layer-bar [data-map-entry]")
    original_layers = layers.evaluate_all("nodes => nodes.map(n => n.dataset.mapEntry)")
    page.locator("#focus-switch").select_option("novelist+gm")
    page.wait_for_function("document.querySelector('.campaign-editor-body > [data-focus-panel]').dataset.focusPanel === 'characters'")
    assert order()[:2] == ["characters", "table"]
    page.wait_for_function("document.querySelector('#app').dataset.focus === 'novelist+gm'")
    ordered = layers.evaluate_all("nodes => nodes.map(n => n.dataset.mapEntry)")
    assert sorted(ordered) == sorted(original_layers)
    preferred = page.evaluate("AtlasWorkspaceFocus.instance.lead('maps')")
    assert ordered[:len(set(ordered) & set(preferred))] == [key for key in preferred if key in original_layers]
    assert page.evaluate("atlasAppSettings.get().workspace.focus") == "novelist+gm"
    page.locator("#focus-switch").select_option("everything")
    assert order() == original
    assert layers.evaluate_all("nodes => nodes.map(n => n.dataset.mapEntry)") == original_layers
