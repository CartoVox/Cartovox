"""German Submaps on the World strip: open, generate and manage submaps."""
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.clipped_text import SCAN
from tests.e2e.test_world_panel_docking_flow import overlaps

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.viewports("desktop", "minimum", reason="Clearance from movable map controls and German labels"),
]


def _prepare(atlas_page):
    page = atlas_page.page
    if atlas_page.viewport["name"] == "desktop":
        page.set_viewport_size({"width": 1440, "height": 900})
    atlas_page.set_theme("light" if atlas_page.viewport["name"] == "minimum" else "dark")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator("#btn-submaps")).to_have_text("Teilkarten")
    # The Tools menu is the one list of map tools; the strip copied it as
    # a Tool sheet until the owner retired it (20 Dec).
    expect(page.locator("#btn-tool-sheet")).to_have_count(0)
    return page.locator("#world-map-sheet")


def _check(page, sheet, path):
    expect(sheet).to_be_visible()
    if path:
        page.screenshot(path=str(path))
    # The sheet follows the page theme, even though map instruments stay navy by day.
    assert sheet.evaluate("""el => {
      const rgb = getComputedStyle(el).backgroundColor.match(/\\d+/g).map(Number);
      return (rgb[0] > 128) === (document.documentElement.dataset.appTheme === 'atlas-light');
    }""")
    box = sheet.bounding_box()
    planet = page.locator("#world-planet")
    if planet.is_visible():
        assert not overlaps(page.locator("#world-task-rail").bounding_box(), planet.bounding_box())
    for item in ("world-task-rail", "map-dock", "map-distance-scale", "map-dock-corner", "btn-zoom-in", "btn-zoom-out"):
        control = page.locator("#" + item)
        if control.is_visible():
            assert not overlaps(box, control.bounding_box()), (item, box, control.bounding_box())
    assert not page.evaluate(SCAN, {"candidates": "#world-task-rail button, #world-map-sheet :is(button,h2,h3,strong,span)",
                                    "userText": []})


def test_submaps_open_continent_and_region(atlas_page, tmp_path, monkeypatch):
    from tests.e2e.test_continent_names_flow import _build_world, WORLD_NAME
    from tests.e2e.test_continent_map_flow import _drawn
    from world.region_generation import generate
    from world import region_maps

    world_dir, number = _build_world()
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, "standard", 200)
    extent = {"kind": "centre", "lat": 25, "lon": 13, "width": 50, "height": 50, "unit": "mi"}
    region = region_maps.create_region(str(world_dir), extent, "Nord <Küste>")["id"]
    generate(str(world_dir), region, "standard", workers=1)
    region_maps.create_region(str(world_dir), dict(extent, lat=35), "Südostküstengebirgslandschaft")
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    sheet = _prepare(atlas_page)
    trigger = page.locator("#world-task-rail #btn-submaps")
    trigger.click()
    expect(sheet.locator('[data-status="not_generated"]').filter(has_text="Südost")).to_contain_text("Nicht gebaut")
    coast = sheet.get_by_role("button", name="Nord <Küste>")
    expect(coast).to_contain_text("Zellen")
    _check(page, sheet, tmp_path / "submaps.png")
    # Continents & regions reads as a button, not as one more row of text.
    manage = sheet.locator(".map-sheet-manage")
    expect(manage).to_have_text("Kontinente & Regionen")
    assert manage.evaluate("""el => {
      const style = getComputedStyle(el);
      return parseFloat(style.borderTopWidth) > 0 && style.display === 'inline-flex'
        && el.getBoundingClientRect().width < el.parentElement.getBoundingClientRect().width / 2;
    }""")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    for button, field, value in [(sheet.locator("button.map-sheet-row").first, "number", number),
                                 (coast, "region", region)]:
        trigger.click()
        button.click()
        expect(sheet).to_be_hidden()
        _drawn(page, "relief")
        assert page.evaluate("AtlasContinentMaps.instance.current()")[field] == value
        page.keyboard.press("Escape")
        page.wait_for_function("!AtlasContinentMaps.instance.isOpen()")


def test_submaps_generate_a_continent_from_its_row(atlas_page):
    """A continent not built yet offers the Continents panel's own Generate
    on its Submaps row (owner, 20 Dec: 'Not generated' with no way on)."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    posted = []

    def answer(route):
        posted.append(route.request.url)
        route.fulfill(status=200, content_type="application/json", body='{"status": "ready"}')

    page.route("**/api/worlds/*/continents/*/generate", answer)
    # The fixture world predates continent maps: answer its listing with
    # one continent that has no map yet.
    listing = {"continents": [{"number": 3, "name": "Nordmark", "status": "not_generated",
                               "area_km2": 2_400_000, "levels": {"standard": {
                                   "cell_km": 6.7, "tile_count": 4,
                                   "estimate": {"disk_bytes": 80_000_000, "seconds": 90}}}}]}
    page.route("**/api/worlds/*/continents", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(listing)))
    sheet = _prepare(atlas_page)
    page.locator("#world-task-rail #btn-submaps").click()
    row = sheet.locator('.map-sheet-row.can-generate[data-status="not_generated"]').first
    generate = row.locator(".map-sheet-generate")
    expect(row).to_contain_text("Nordmark")
    expect(generate).to_have_text("Erzeugen")
    _check(page, sheet, None)
    generate.click()
    expect(sheet).to_be_hidden()
    for _ in range(50):
        if posted:
            break
        page.wait_for_timeout(100)
    assert len(posted) == 1 and posted[0].endswith("/generate")
