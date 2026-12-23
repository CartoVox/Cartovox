"""The map's panels leave the dock where it is and keep their words whole."""
from __future__ import annotations

from clipped_text import format_rows, scan
from playwright.sync_api import expect
import pytest

pytestmark = pytest.mark.e2e


def test_the_time_strip_does_not_lift_the_dock_off_the_bottom_edge(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    dock = page.locator("#map-viewport > .map-dock-layout")
    before = dock.bounding_box()
    atlas_page.open_world_tool("btn-tool-time-strip")
    strip = page.locator(".map-timeline")
    expect(strip).to_be_visible()
    expect(strip.locator(".map-timeline-event").first).to_be_visible()
    page.wait_for_timeout(500)
    after, box = dock.bounding_box(), strip.bounding_box()
    assert after["y"] + after["height"] == pytest.approx(before["y"] + before["height"], abs=2)
    assert box["y"] + box["height"] <= after["y"] + 1
    # The strip shows all it says.
    assert strip.evaluate("node => node.scrollHeight - node.clientHeight") <= 2
    strip.locator(".map-timeline-close").click()
    expect(strip).to_be_hidden()


def test_a_narrow_map_panel_keeps_its_buttons_words_whole(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("btn-open-render")
    undo = page.locator("#render-studio #btn-object-undo")
    expect(undo).to_be_visible()
    # The width two panels side by side leave each other in the smallest window.
    page.locator("#render-studio").evaluate(
        "node => node.style.setProperty('width', '290px', 'important')")
    lines = undo.evaluate("""node => {
      const range = document.createRange();
      range.selectNodeContents(node);
      return new Set([...range.getClientRects()].map(rect => Math.round(rect.top))).size;
    }""")
    assert lines == 1, "Undo is broken over two lines"


def test_the_contagion_map_shows_a_long_town_and_realm_whole(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("btn-contagion-map")
    origin = page.locator("#travel-contagion-origin")
    expect(origin.locator("option").first).to_be_attached()
    origin.evaluate("""node => {
      node.options[node.selectedIndex].textContent = "Kolggund · Dominion of Uzbad'Sotha";
    }""")
    rows = [row for row in scan(page) if "contagion" in row["selector"]]
    assert not rows, format_rows(rows)
