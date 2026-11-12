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

    # The card keeps clear of the folded Planet pill (on a phone it sat on Off).
    assert page.evaluate("""() => {
      const card = document.querySelector('#map-viewport .map-grid-card').getBoundingClientRect();
      const pill = document.getElementById('world-planet');
      if (!pill?.getClientRects().length) return true;
      const p = pill.getBoundingClientRect();
      return card.right <= p.left || p.right <= card.left || card.bottom <= p.top || p.bottom <= card.top;
    }""")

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


GRID_ON_SCREEN = """() => {
  const svg = document.querySelector('#map-container .map-grid-overlay');
  const img = document.getElementById('active-map-img');
  if (!svg?.getClientRects().length || !img?.naturalWidth) return null;
  const grid = svg.getBoundingClientRect(), box = img.getBoundingClientRect();
  const ratio = img.naturalWidth / img.naturalHeight;
  let width = box.width, height = width / ratio;
  if (height > box.height) { height = box.height; width = height * ratio; }
  const line = svg.querySelector('.map-grid-major') || svg.querySelector('path');
  // A non-scaling stroke is drawn in the overlay's own laid-out pixels:
  // on screen it is that times what the zoom does to the overlay.
  const shown = grid.width / parseFloat(svg.style.width);
  return { zoom: state.mapZoom, stroke: parseFloat(getComputedStyle(line).strokeWidth) * shown,
    effect: getComputedStyle(line).vectorEffect,
    off: Math.max(Math.abs(grid.left - (box.left + (box.width - width) / 2)),
      Math.abs(grid.top - (box.top + (box.height - height) / 2)),
      Math.abs(grid.width - width), Math.abs(grid.height - height)) };
}"""

LABELS_CLEAR = """() => {
  const panel = document.getElementById('editor-toolbar').getBoundingClientRect();
  const view = document.getElementById('map-viewport').getBoundingClientRect();
  const labels = [...document.querySelectorAll('#map-viewport .map-grid-label:not([hidden])')]
    .map(node => node.getBoundingClientRect());
  const meets = r => r.left < panel.right && panel.left < r.right && r.top < panel.bottom && panel.top < r.bottom;
  const inside = r => r.left >= view.left - 1 && r.right <= view.right + 1 && r.top >= view.top - 1 && r.bottom <= view.bottom + 1;
  return { shown: labels.length, under: labels.filter(meets).length, outside: labels.filter(r => !inside(r)).length };
}"""


def test_grid_lines_stay_hairlines_at_any_zoom_and_their_degrees_clear_the_sculptor(atlas_page):
    """Delta V16 tester: "the latitude lines are all blurry" -- the grid was
    laid out at the plate's unzoomed size and the zoom magnified lines
    already drawn -- and "the sculpt terrain box covers up the latitude
    markings". The grid is laid out at its size on screen, so a line is as
    thin at 12x as at 1x and the grid still covers the picture exactly; its
    degrees stand clear of the Sculpt terrain panel."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    seen = []
    for zoom in (1, 4, 12):
        page.evaluate("zoom => { state.mapZoom = zoom; updateMapTransform(); }", zoom)
        page.wait_for_function(f"""zoom => {{ const g = ({GRID_ON_SCREEN})();
          return g && Math.abs(g.zoom - zoom) < 1e-6 && g.off <= 1.5 && g.stroke < 2; }}""", arg=zoom)
        seen.append(page.evaluate(GRID_ON_SCREEN))
    assert all(row["effect"] == "non-scaling-stroke" for row in seen), seen
    strokes = [row["stroke"] for row in seen]
    assert max(strokes) - min(strokes) < 0.05, seen

    if page.viewport_size["width"] < 900:
        return  # On a phone the Sculpt terrain panel is a sheet over the whole map.
    page.evaluate("document.getElementById('editor-toolbar').open = true")
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    page.wait_for_function(f"() => {{ const l = ({LABELS_CLEAR})(); return l.shown > 0 && l.under === 0; }}")
    clear = page.evaluate(LABELS_CLEAR)
    assert clear["under"] == 0 and clear["outside"] == 0 and clear["shown"] > 0, clear
