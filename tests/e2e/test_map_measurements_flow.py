"""Several measurements on the world map at once.

Delta V2 tester: "need the ability to put multiple measuring lines on the
map at once". Finishing a route keeps it on the map in its own colour with
its total, the next click starts another, and the finished ones come back
with the world after a reload.
"""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect
from browser_helpers import wait_for_answer

pytestmark = pytest.mark.e2e

SHOTS = Path("/tmp/measure-ui")


def _free_row(page, fxs, fys):
    """The first height, of those offered, at which every one of the
    fractions across the drawn map is the map itself rather than a panel
    lying over it. Phones put the measure panel at the top, desktops at the
    bottom, so the journey asks rather than assumes."""
    return page.evaluate("""([fxs, fys]) => {
      const box = window.AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'),
        window.AtlasEditorBridge.currentGeoFrame());
      return fys.find(fy => fxs.every(fx => {
        const x = box.left + box.width * fx, y = box.top + box.height * fy;
        return x > 0 && y > 0 && x < innerWidth && y < innerHeight
          && document.elementFromPoint(x, y)?.id === 'active-map-img';
      })) ?? null;
    }""", [fxs, fys])


def _drawn(page):
    return page.evaluate("""() => window.AtlasMapGeometry.geoRectForImage(
      document.getElementById('active-map-img'),
      window.AtlasEditorBridge.currentGeoFrame())""")


def _map_click(page, fx, fy):
    """Click the map picture at a fraction of its box, as an author would,
    after checking nothing else is lying on that spot."""
    # The drawn map, not the image's box: on a phone the picture is
    # letterboxed inside a taller box, and a fraction of the box can land
    # in the empty band above the drawing.
    box = _drawn(page)
    x = box["left"] + box["width"] * fx
    y = box["top"] + box["height"] * fy
    hit = page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y)?.id || ''", [x, y])
    assert hit == "active-map-img", f"({fx}, {fy}) lands on #{hit}, not the map"
    page.mouse.click(x, y)


def test_two_measurements_stay_drawn_and_survive_a_reload(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function(
        "() => document.getElementById('active-map-img')?.naturalWidth > 0")
    atlas_page.open_world_tool("#btn-map-measure")
    panel = page.locator("#map-measure-panel")
    expect(panel).to_be_visible()
    expect(page.locator("#map-measure-saved")).to_be_hidden()

    overlay = page.locator("#measure-map-overlay")
    rows = page.locator("#map-measure-list .map-measure-item")
    tags = overlay.locator("g.measure-tag")

    # First: a three-point route, finished from the panel.
    first_row = _free_row(page, [0.36, 0.46, 0.56],
                          [round(0.30 + 0.02 * step, 2) for step in range(19)])
    assert first_row is not None
    for fx in (0.36, 0.46, 0.56):
        _map_click(page, fx, first_row)
    page.locator("#btn-measure-finish").click()
    expect(tags).to_have_count(1)
    expect(rows).to_have_count(1)
    expect(page.locator("#map-measure-total")).to_contain_text("total")

    # Second: a new route starts on the next click, finished with Enter.
    # On a phone the map is a narrow band between the panels, so look below
    # the first route, then above it.
    second_row = _free_row(page, [0.40, 0.58], [
        round(first_row + sign * 0.01 * step, 2)
        for sign in (1, -1) for step in range(4, 26)])
    assert second_row is not None
    _map_click(page, 0.40, second_row)
    _map_click(page, 0.58, second_row)
    expect(page.locator("#map-measure-total")).not_to_contain_text("another")
    page.keyboard.press("Enter")
    expect(tags).to_have_count(2)
    expect(rows).to_have_count(2)
    expect(overlay.locator("g.measure-saved")).to_have_count(2)
    colours = rows.evaluate_all(
        "nodes => nodes.map(n => n.style.getPropertyValue('--measure-colour'))")
    assert len(set(colours)) == 2, colours
    for tag in tags.all():
        assert tag.text_content().strip()
    expect(rows.nth(0)).to_contain_text("Route 1")
    expect(rows.nth(1)).to_contain_text("Route 2")
    expect(rows.nth(1)).to_contain_text("1 leg")

    SHOTS.mkdir(parents=True, exist_ok=True)
    page.locator("#map-viewport").screenshot(
        path=str(SHOTS / f"{atlas_page.viewport['name']}-two-measurements.png"))

    # Another lens redraws both from their degrees; back on the flat lens
    # the label sits exactly on its route's saved end point.
    tag_one = overlay.locator('g.measure-tag[data-measure-id="m1"]')
    flat = tag_one.get_attribute("transform")
    lens = page.locator("#map-projection-select")

    def choose_lens(value, marker):
        if not lens.is_visible():
            page.locator("#map-view-menu > summary").click()
        lens.select_option(value)
        page.wait_for_function("""([marker]) => {
          const img = document.getElementById('active-map-img');
          const src = img.getAttribute('src') || '';
          return (marker ? src.includes(marker) : !src.includes('projection=mollweide'))
            && img.complete && img.naturalWidth > 0;
        }""", arg=[marker])
        if page.locator("#map-view-menu").evaluate("menu => menu.open"):
            page.locator("#map-view-menu > summary").click()

    choose_lens("mollweide", "projection=mollweide")
    expect(tags).to_have_count(2)
    expect(tag_one).not_to_have_attribute("transform", flat)
    choose_lens("equirectangular", "")
    wait_for_answer(page, """async world => {
      const saved = await (await fetch(`/api/worlds/${world}/map-measurements`)).json();
      const route = saved.items
        .find(item => item.id === 'm1');
      if (!route) return false;
      const end = route.points[route.points.length - 1];
      const svg = document.getElementById('measure-map-overlay');
      const [, , width, height] = svg.getAttribute('viewBox').split(' ').map(Number);
      const tag = svg.querySelector('g.measure-tag[data-measure-id="m1"]');
      const [x, y] = tag.getAttribute('transform').match(/[-\\d.]+/g).map(Number);
      return Math.abs(x - (end.lon + 180) / 360 * width) < 0.01
        && Math.abs(y - ((90 - end.lat) / 180 * height)) < 0.01;
    }""", atlas_page.server.world_dir.name, timeout=10)

    # Select the first by its label (on a phone the planet card can lie over
    # it, so there by its row), then Delete removes just that one.
    if atlas_page.viewport["name"] == "compact":
        rows.nth(0).locator(".map-measure-pick").click()
    else:
        overlay.locator('g.measure-tag[data-measure-id="m1"]').click()
    expect(rows.nth(0)).to_have_class(re.compile(r"\bis-selected\b"))
    expect(page.locator("#map-measure-detail")).to_contain_text("Route 1 · 3 points · 2 legs")
    page.keyboard.press("Delete")
    expect(rows).to_have_count(1)
    expect(tags).to_have_count(1)
    expect(overlay.locator('g.measure-tag[data-measure-id="m2"]')).to_have_count(1)

    # Its × puts the tool away, as every map tool window's does (no Done
    # beside it); the finished route stays with the world.
    close = page.locator("#map-measure-panel .map-measure-copy #btn-measure-done")
    expect(close).to_have_text("×")
    expect(close).to_have_attribute("data-panel-close", "")
    expect(page.locator("#map-measure-panel").get_by_role("button", name="Done", exact=True)).to_have_count(0)
    close.click()
    expect(panel).to_be_hidden()

    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function(
        "() => document.getElementById('active-map-img')?.naturalWidth > 0")
    atlas_page.open_world_tool("#btn-map-measure")
    expect(panel).to_be_visible()
    expect(rows).to_have_count(1)
    expect(rows.nth(0)).to_contain_text("Route 2")
    expect(overlay.locator('g.measure-tag[data-measure-id="m2"]')).to_have_count(1)
    expect(overlay.locator("g.measure-saved")).to_have_count(1)

    # Clear all asks first; a yes empties the list.
    page.locator("#btn-measure-clear-all").click()
    dialog = page.locator("#text-input-modal")
    expect(dialog).to_be_visible()
    dialog.locator("#text-input-submit").click()
    expect(rows).to_have_count(0)
    expect(page.locator("#map-measure-saved")).to_be_hidden()
    wait_for_answer(page, """async world => {
      const saved = await (await fetch(`/api/worlds/${world}/map-measurements`)).json();
      return saved.exists && saved.items.length === 0
        && !Object.keys(localStorage).some(key => key.startsWith('cartovox.mapMeasurements.v1.'));
    }""", atlas_page.server.world_dir.name, timeout=30)
    assert page.evaluate(
        "Object.keys(localStorage).filter(k => k.startsWith('cartovox.mapMeasurements.v1.'))"
    ) == []


@pytest.mark.viewports('laptop', reason='A translated setup instruction shares the map readout with coordinates')
def test_measurement_instruction_fits_the_readout(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.open_world_tool('#btn-map-measure')
    instruction = page.locator('#map-mouse-coords')
    expect(instruction).to_contain_text('Messung')
    assert instruction.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
