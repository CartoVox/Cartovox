"""High detail on a region map, where the author looks (world/region_generation.py
plan_window).

On a Sketch world, a 50-mile region built at Standard opens in the map
viewer. Zoomed in, Finer detail here builds High under the view only, as a
job; Standard then draws it there (its tiles asked for with the finer
revision, the map one level deeper), the card says High is partly built,
and Free finer detail moves it to the Trash and Standard is as it was. With
the Planet open the map's bar keeps its fields and buttons whole.
"""
import shutil

import pytest

from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world, _nothing_clipped

pytestmark = pytest.mark.e2e


def _describe(page, region):
    return page.evaluate(
        "async ([id, r]) => (await (await fetch(`/api/worlds/${id}/region-view?region=${r}&level=standard`)).json())",
        [WORLD_ID, region])


def _settled(page):
    page.wait_for_function(
        """() => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
        }""", timeout=120_000)


def _region(world_dir):
    """A 50-mile region at the middle of the world's smallest continent, built
    at Standard."""
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    analysis = cn.analyse(str(world_dir))
    smallest = min(analysis["continents"], key=lambda c: c["frames"]["standard"].frame.w
                   * c["frames"]["standard"].frame.h)
    # The middle of the continent's own land: since eea953498 its map frame
    # also takes in nearby islands, and the frame's centre can lie offshore.
    lat, lon = cn.frame_centre(analysis["grid"], analysis["labels"] == smallest["label"])
    extent = {"kind": "centre", "lat": round(lat, 6), "lon": round(lon, 6), "width": 50,
              "height": 50, "unit": "mi"}
    rid = rm.create_region(str(world_dir), extent, "Finer test")["id"]
    rg.generate(str(world_dir), rid, "standard")
    return rid


@pytest.mark.viewports('desktop', reason='a real finer build is the point; one viewport is enough')
def test_high_detail_is_built_where_the_author_looks_on_a_region_and_freed(atlas_page):
    world_dir = _build_world()
    rid = _region(world_dir)
    try:
        _journey(atlas_page, world_dir, rid)
    finally:
        shutil.rmtree(world_dir / "regions" / rid, ignore_errors=True)


def _journey(atlas_page, world_dir, rid):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", rid)
    _settled(page)
    before = _describe(page, rid)
    assert before["detail"]["status"] == "none"
    assert before["max_level"] == before["standard_max_level"]

    # The resolution line offers it, and with the Planet open keeps it whole
    # and clear of the Planet.
    finer = page.locator("#continent-finer")
    # Read against the map's dark surround, not in the page's own link ink.
    assert finer.evaluate("""button => {
      const channel = value => { const v = value / 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
      const pen = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
      const light = colour => {
        pen.fillStyle = colour; pen.fillRect(0, 0, 1, 1);
        const [r, g, b] = pen.getImageData(0, 0, 1, 1).data;
        return .2126 * channel(r) + .7152 * channel(g) + .0722 * channel(b);
      };
      const stage = getComputedStyle(document.getElementById('continent-stage') || document.querySelector('.continent-stage'));
      const [a, b] = [light(getComputedStyle(button).color), light(stage.backgroundColor)].sort((x, y) => y - x);
      return (a + .05) / (b + .05);
    }""") >= 4.5
    assert finer.is_visible()
    assert page.locator("#world-planet").is_visible()
    _nothing_clipped(page, "#continent-resolution")
    line = page.locator("#continent-resolution").bounding_box()
    planet = page.locator("#world-planet").bounding_box()
    assert line["y"] + line["height"] <= planet["y"] or line["x"] + line["width"] <= planet["x"]

    # Zoomed in on the middle, Finer detail here builds High under the view.
    page.evaluate("() => AtlasContinentMaps.instance.flyTo(0.5, 0.5, 6)")
    _settled(page)
    finer.click()
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.finer === 'building'",
        timeout=60_000)
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.finer === 'idle'",
        timeout=900_000)
    assert "ready" in page.locator("#continent-note").inner_text()
    after = _describe(page, rid)
    assert after["detail"]["status"] == "current"
    assert after["detail"]["coverage"]["high"]
    assert after["max_level"] > after["standard_max_level"]
    high = after["detail"]["levels"]["high"]
    assert 0 < high["tiles"] < high["tile_count"]

    # Standard draws it: its tiles are asked for with the finer revision.
    page.evaluate("() => AtlasContinentMaps.instance.zoomBy(2)")
    _settled(page)
    asked = page.evaluate("""revision => performance.getEntriesByType('resource')
      .some(entry => entry.name.includes('region-tile') && entry.name.includes(`detail=${revision}`))""",
                          after["detail"]["revision"])
    assert asked

    # The card says High is partly built and frees it.
    page.keyboard.press("Escape")
    atlas_page.open_world_tool("#btn-continents")
    row = page.locator(f'#region-maps-body [data-region-map="{rid}"] .region-level-row[data-level="high"]')
    row.wait_for(state="visible", timeout=120_000)
    assert "Partly built" in row.inner_text()
    assert page.locator(f'#region-maps-body [data-region-budget="{rid}"]').is_visible()
    _nothing_clipped(page, "#region-maps-body")
    row.locator('[data-region-action="free"]').click()
    page.wait_for_function(
        "() => document.getElementById('region-maps-status').textContent.includes('Trash')",
        timeout=60_000)
    freed = _describe(page, rid)
    assert freed["detail"]["status"] == "none"
    assert freed["max_level"] == freed["standard_max_level"]
    assert not (world_dir / "regions" / rid / "high").exists()
    assert (world_dir / "regions" / rid / "standard").is_dir()
