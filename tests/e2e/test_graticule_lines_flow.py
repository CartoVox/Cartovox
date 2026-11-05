"""Finer grid lines and lines of your own (Delta V14 tester).

"can i get 1º grid lines or like options. i need to be able to mark my polar
circle ... i cant measure this island cus the 5º lines are too small. i cant
tell where my polar circle is cus theres no way to draw a specific latitude
line."

The grid offers 1° squares, thinned while they would crowd; its Lines
popover marks the world's tropics and polar circles from its own tilt and the
author's own parallels, and the world keeps them when it is opened again.
"""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.e2e

MARKS = """() => Object.fromEntries(['equator', 'tropic', 'polar', 'own'].map(kind =>
  [kind, document.querySelectorAll(`#map-container .map-grid-overlay .map-grid-mark.is-${kind}`).length]))"""


def _open_lines(page):
    page.locator("#map-viewport .map-grid-lines-toggle").click()
    page.locator("#map-grid-lines-panel").wait_for(state="visible")


def test_fine_grid_tropics_and_an_own_line_are_kept_with_the_world(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    card = page.locator("#map-viewport .map-grid-card")
    card.locator(".map-grid-pick").first.select_option("1")
    # The whole world fitted to the window: 1° lines would be a grey wash,
    # so they are thinned and the card says so.
    page.wait_for_function("""() => /Showing every \\d+°: zoom in for 1°/.test(
      document.querySelector('#map-viewport .map-grid-note')?.textContent || '')""")

    _open_lines(page)
    panel = page.locator("#map-grid-lines-panel")
    assert "23.4°" in panel.locator(".map-grid-hint").first.inner_text()
    panel.get_by_label("Tropics and polar circles").check()
    page.wait_for_function(f"() => {{ const m = ({MARKS})(); return m.tropic === 2 && m.polar === 2 && m.equator === 1; }}")
    page.locator("#map-viewport .map-grid-label", has_text="Tropic 23.4° N").wait_for(state="visible")

    panel.locator("input.map-grid-degrees").fill("45")
    panel.locator("input.map-grid-name").fill("Mid-latitudes")
    panel.get_by_label("Line colour").select_option("blue")
    panel.get_by_role("button", name="Add line").click()
    panel.locator(".map-grid-line-name", has_text="45° N · Mid-latitudes").wait_for(state="visible")
    page.wait_for_function(f"() => ({MARKS})().own === 1")
    # Nothing in the popover runs off a phone-width window.
    box = panel.bounding_box()
    width = page.evaluate("window.innerWidth")
    assert box["x"] >= 0 and box["x"] + box["width"] <= width + 0.5, (box, width)

    atlas_page.reload()
    atlas_page.open_fixture_world()
    # The grid's spacing is this window's; the lines are the world's.
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    assert page.locator("#map-viewport .map-grid-card .map-grid-pick").first.input_value() == "1"
    page.wait_for_function(f"() => {{ const m = ({MARKS})(); return m.tropic === 2 && m.own === 1; }}")
    _open_lines(page)
    assert page.locator("#map-grid-lines-panel").get_by_label("Tropics and polar circles").is_checked()
    page.locator("#map-grid-lines-panel .map-grid-line-name", has_text="Mid-latitudes").wait_for(state="visible")
    # Removing it takes it off the map and out of the world.
    page.locator("#map-grid-lines-panel").get_by_role("button", name="Remove 45° N · Mid-latitudes").click()
    page.wait_for_function(f"() => ({MARKS})().own === 0")
