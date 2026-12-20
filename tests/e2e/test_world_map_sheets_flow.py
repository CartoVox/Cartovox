"""German World map shortcuts use the real submaps and map tools."""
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
    expect(page.locator("#btn-tool-sheet")).to_have_text("Werkzeugübersicht")
    return page.locator("#world-map-sheet")


def _check(page, sheet, path):
    expect(sheet).to_be_visible()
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
    if sheet.evaluate("el => el.classList.contains('tool-sheet')"):
        assert sheet.locator(".map-sheet-content").evaluate("el => el.scrollHeight <= el.clientHeight + 1")
    for item in ("world-task-rail", "map-dock", "map-distance-scale", "map-dock-corner", "btn-zoom-in", "btn-zoom-out"):
        control = page.locator("#" + item)
        if control.is_visible():
            assert not overlaps(box, control.bounding_box()), (item, box, control.bounding_box())
    assert not page.evaluate(SCAN, {"candidates": "#world-task-rail button, #world-map-sheet :is(button,h2,h3,strong,span)",
                                    "userText": []})


def test_tool_sheet_from_strip_and_palette(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    sheet = _prepare(atlas_page)
    trigger = page.locator("#world-task-rail #btn-tool-sheet")
    trigger.click()
    expect(sheet.locator("h3")).to_have_count(7)
    _check(page, sheet, tmp_path / "tools.png")
    page.keyboard.press("Escape")
    expect(sheet).to_be_hidden()
    expect(trigger).to_be_focused()

    page.keyboard.press("Control+k")
    page.locator(".cmdk-input").fill("Werkzeugübersicht")
    page.locator('[data-cmd-id="tool:btn-tool-sheet"]').click(timeout=5000)
    sheet.locator('[data-sheet-tool="btn-map-measure"]').click(timeout=5000)
    expect(sheet).to_be_hidden()
    expect(page.locator("#btn-map-measure")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")

    page.evaluate("AtlasSurfaceDepth.instance.set('essentials')")
    trigger.click()
    lab = sheet.locator('[data-sheet-tool="btn-erosion-lab"]')
    expect(lab).to_have_count(0)
    sheet.get_by_role("button", name="Weitere Werkzeuge").click(timeout=5000)
    expect(lab).to_be_visible()
    sheet.get_by_role("button", name="Schließen").click()
    expect(sheet).to_be_hidden()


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
