"""UW-1 phase 2: draw and edit the Underworld on its own map."""
from __future__ import annotations

import json
import urllib.request

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import wait_until


def _wait(predicate, message):
    return wait_until(predicate, message, timeout=20)
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

FIXTURE = "world_professionalization"


def _url(atlas_page, path):
    return atlas_page.server.url.rstrip("/") + path


def _fetch(atlas_page, path):
    with urllib.request.urlopen(_url(atlas_page, path), timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def _places(atlas_page):
    return _fetch(atlas_page, f"/api/worlds/{FIXTURE}/underworld-edits?places=1")


def _screen_for(page, lat, lon):
    return page.evaluate("""([lat, lon]) => {
      const img = document.querySelector('#active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(
        img, AtlasEditorBridge.currentGeoFrame());
      const f = AtlasMapGeometry.latLonToFraction(lat, lon);
      return {x: rect.left + f.x * rect.width, y: rect.top + f.y * rect.height};
    }""", [lat, lon])


def _click_geo(page, lat, lon):
    at = _screen_for(page, lat, lon)
    page.mouse.click(at["x"], at["y"])


def _open_underworld(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    expect(page.locator("#underworld-editor")).to_be_hidden()
    button = page.locator('[data-layer="underworld"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group("terrain")
    with page.expect_response(
            lambda r: "/underworld-edits?places=1" in r.url
            and r.request.method == "GET" and r.status == 200):
        button.click()
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img?.complete && img.naturalWidth
        && new URL(img.src).searchParams.get('view') === 'underworld';
    }""")
    panel = page.locator("#underworld-editor")
    panel.wait_for(state="visible")
    w = page.wait_for_function("() => document.querySelector('#underworld-undo') && document.querySelector('#underworld-depth')")
    expect(panel.locator("#underworld-tool")).to_be_visible()
    # The layers panel stands over the west of the map, where places are drawn.
    close = page.locator("#btn-close-map-library")
    if close.is_visible():
        close.click()
    return panel


def _tool(panel, value):
    panel.locator("#underworld-tool").select_option(value)


def _canvas_click_points(page, points):
    for lat, lon in points:
        _click_geo(page, lat, lon)


def _expect_put(page, action):
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        action()
    response = info.value
    assert response.status == 200, response.text()
    return response.json()


def _select_tool_and_draw(context, tool, points, *, finish="enter", **selects):
    page, panel = context
    _tool(panel, tool)
    for key, value in selects.items():
        panel.locator(f"#underworld-{key}").select_option(value)
    if finish == "dblclick":
        for lat, lon in points[:-1]:
            _click_geo(page, lat, lon)
        at = _screen_for(page, *points[-1])
        page.mouse.dblclick(at["x"], at["y"])
    else:
        _canvas_click_points(page, points)
        page.keyboard.press("Enter")


@pytest.mark.viewports("desktop", "laptop", reason="at 960 x 640 the open editor covers the "
                       "east of the map, where this journey draws")
def test_underworld_editor_draws_saves_reloads_and_handles_conflicts(atlas_page):
    page = atlas_page.page
    panel = _open_underworld(atlas_page)
    context = (page, panel)
    before = _places(atlas_page)
    assert before["revision"] == 0 and before["edits"] == []
    land_a = (26.25, -116.25)
    land_b = (-26.25, 11.25)

    panel.locator("#underworld-depth").select_option("2")
    panel.locator("#underworld-cavern-kind").select_option("magma_hall")
    panel.locator("#underworld-name").fill("Glow Hall")
    saved = _expect_put(page, lambda: _select_tool_and_draw(
        context, "cavern", [(12, 10), (12, 25), (25, 25), (25, 10)], finish="enter"))
    assert saved["revision"] == 1
    assert saved["edits"][-1]["kind"] == "add_cavern"
    assert saved["edits"][-1]["tier"] == 2
    assert saved["edits"][-1]["name"] == "Glow Hall"
    assert saved["edits"][-1]["cavern_kind"] == "magma_hall"
    _wait(lambda: any(row.get("name") == "Glow Hall" for row in _places(atlas_page)["places"]),
               "the authored cavern appears on the Underworld map")
    _wait(lambda: "_refresh=" in (page.locator("#active-map-img").get_attribute("src") or "")
               or "_refresh=" in page.evaluate("() => state.mapDetailActiveUrl || ''"),
          "the Underworld map asks for a fresh picture after saving")

    saved = _expect_put(page, lambda: _select_tool_and_draw(
        context, "sea", [(30, 30), (30, 45), (42, 45), (42, 30)], finish="dblclick"))
    assert saved["edits"][-1]["kind"] == "add_sea"
    assert saved["edits"][-1]["tier"] == 2

    saved = _expect_put(page, lambda: _select_tool_and_draw(
        context, "tunnel", [(50, 10), (50, 25), (58, 25)], finish="enter"))
    assert saved["edits"][-1]["kind"] == "add_tunnel"
    _tool(panel, "river")
    start = _screen_for(page, 62, 20)
    end = _screen_for(page, 70, 35)
    def drag_river():
        page.mouse.move(start["x"], start["y"])
        page.mouse.down()
        page.mouse.move(end["x"], end["y"], steps=6)
        page.mouse.up()
    saved = _expect_put(page, drag_river)
    assert saved["edits"][-1]["kind"] == "add_river"
    assert len(saved["edits"][-1]["points"]) >= 2

    # A portal placed on land and then dragged to another land site.
    panel.locator("#underworld-depth").select_option("3")
    panel.locator("#underworld-portal-kind").select_option("sinkhole")
    panel.locator("#underworld-name").fill("Test Mouth")
    _tool(panel, "portal-place")
    saved = _expect_put(page, lambda: _click_geo(page, *land_a))
    placed = saved["edits"][-1]
    assert placed["kind"] == "place_portal" and placed["name"] == "Test Mouth"
    _wait(lambda: any(row.get("name") == "Test Mouth" for row in _places(atlas_page)["places"]),
               "the authored portal appears in the places read")
    mouth = next(row for row in _places(atlas_page)["places"] if row.get("name") == "Test Mouth")
    start = _screen_for(page, mouth["lat"], mouth["lon"])
    target = _screen_for(page, *land_b)
    _tool(panel, "portal-move")
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        page.mouse.move(start["x"], start["y"])
        page.mouse.down()
        page.mouse.move(target["x"], target["y"], steps=5)
        page.mouse.up()
    assert info.value.status == 200
    moved = next(row for row in _places(atlas_page)["places"] if row.get("name") == "Test Mouth")
    assert abs(moved["lat"] - mouth["lat"]) + abs(moved["lon"] - mouth["lon"]) > 0.01

    # Rename the moved portal by clicking it.
    _tool(panel, "rename")
    _click_geo(page, moved["lat"], moved["lon"])
    panel.locator("#underworld-name").fill("Test Renamed")
    saved = _expect_put(page, lambda: panel.locator("#underworld-name").press("Enter"))
    assert saved["edits"][-1]["kind"] == "rename"
    assert saved["edits"][-1]["target_id"] == mouth["id"]
    assert any(row.get("id") == mouth["id"] and row.get("name") == "Test Renamed"
               for row in _places(atlas_page)["places"])

    # Erase the cavern area and the tunnel line.
    _tool(panel, "erase-area")
    saved = _expect_put(page, lambda: _select_tool_and_draw(
        context, "erase-area", [(8, 6), (8, 29), (29, 29), (29, 6)], finish="enter"))
    # An automatic erase removes every feature kind the area touches (cavern first, then any sea),
    # and WebKit's pointer rounding can clip a sea too, so look at both edits one stroke can add.
    assert "erase_cavern" in [edit["kind"] for edit in saved["edits"][-2:]]
    _wait(lambda: not any(row.get("name") == "Glow Hall" for row in _places(atlas_page)["places"]),
               "the erased cavern leaves the Underworld map")
    saved = _expect_put(page, lambda: _select_tool_and_draw(
        context, "erase-line", [(50, 8), (58, 28)], finish="dblclick"))
    assert saved["edits"][-1]["kind"] == "erase_tunnel"

    # Undo and redo restore the erased edit.
    count = len(saved["edits"])
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        panel.locator("#underworld-undo").click()
    undone = info.value.json()
    assert undone["revision"] == saved["revision"] + 1 and len(undone["edits"]) == count - 1
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        panel.locator("#underworld-redo").click()
    redone = info.value.json()
    assert len(redone["edits"]) == count

    # Remove the renamed portal by clicking it.
    _tool(panel, "portal-remove")
    _click_geo(page, moved["lat"], moved["lon"])
    _wait(lambda: not any(row.get("id") == mouth["id"] for row in _places(atlas_page)["places"]),
               "the removed portal leaves the Underworld map")

    # Unplaced edit: a portal clicked where there is no land stays saved.
    _tool(panel, "portal-place")
    panel.locator("#underworld-portal-kind").select_option("cenote")
    ocean = (71.25, -161.25)
    _expect_put(page, lambda: _click_geo(page, *ocean))
    _wait(lambda: bool(_places(atlas_page)["unplaced"]),
               "a portal placed in the sea is reported unplaced")
    expect(page.locator("#underworld-unplaced")).to_be_visible()
    expect(page.locator("#underworld-unplaced-summary")).to_contain_text("edits have no ground")
    unplaced_id = _places(atlas_page)["unplaced"][0]["id"]
    # Move the unplaced edit onto land.
    page.locator(f'[data-underworld-move="{unplaced_id}"]').click()
    _click_geo(page, *land_a)
    _wait(lambda: not _places(atlas_page)["unplaced"],
               "moving the unplaced edit places it on land")
    # A second unplaced edit is deleted from the list.
    _tool(panel, "portal-place")
    _expect_put(page, lambda: _click_geo(page, *ocean))
    _wait(lambda: bool(_places(atlas_page)["unplaced"]),
               "the sea portal is unplaced again")
    doc = _places(atlas_page)
    assert doc["unplaced"]
    delete_id = doc["unplaced"][0]["id"]
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        page.locator(f'[data-underworld-delete="{delete_id}"]').click()
    assert info.value.status == 200
    assert not any(edit["id"] == delete_id for edit in info.value.json()["edits"])

    # The Sculptor on the Underworld map points at this editor.
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("raise")
    expect(page.locator("#underworld-sculpt-hint")).to_be_visible()
    expect(page.locator("#underworld-sculpt-hint")).to_contain_text("Sculpt changes the surface map")
    page.locator("#underworld-hint-open").click()
    expect(page.locator("#underworld-editor")).to_be_visible()
    panel.locator("#underworld-editor-close").click()
    expect(page.locator("#underworld-editor")).to_be_hidden()
    page.locator("#underworld-hint-open").click()
    expect(page.locator("#underworld-editor")).to_be_visible()

    # Conflict: another window saves first; the next action reloads and says so.
    current = _places(atlas_page)
    external = {"revision": current["revision"], "edits": [
        *current["edits"],
        {"id": "external_win", "tier": 1, "kind": "rename",
         "target_id": _places(atlas_page)["places"][0]["id"], "name": "Elsewhere Name"},
    ]}
    result = page.evaluate("""async (body) => {
      const response = await fetch('/api/worlds/' + body.world + '/underworld-edits', {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({revision: body.revision, edits: body.edits}),
      });
      return {status: response.status, body: await response.json()};
    }""", {"world": FIXTURE, **external})
    assert result["status"] == 200, result
    _tool(panel, "portal-place")
    with page.expect_response(
            lambda r: r.request.method == "PUT" and "/underworld-edits" in r.url) as info:
        _click_geo(page, *land_b)
    assert info.value.status == 409
    expected_conflict = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    _wait(lambda: "another window" in page.locator("#underworld-status").inner_text(),
               "the 409 is explained and the latest edits reloaded")
    _wait(lambda: any(edit["id"] == "external_win" for edit in _places(atlas_page)["edits"]),
               "the external edit is loaded after the conflict")
    # The browser may log the refused save a moment after the answer arrives.
    if expected_conflict in atlas_page.failures.console_errors:
        atlas_page.failures.console_errors.remove(expected_conflict)

    # Reload persistence: edits and authored places survive a page reload.
    atlas_page.reload()
    panel = _open_underworld(atlas_page)
    expect(panel.locator("#underworld-status")).to_have_text("")
    latest = _places(atlas_page)
    assert latest["revision"] >= 1 and latest["edits"]
    assert latest["places"]
    expect(panel.locator("#underworld-undo")).to_be_disabled()
    relief = page.locator('.layer-btn[data-layer="relief"]')
    if not relief.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group("terrain")
    relief.click()
    expect(panel).to_be_hidden()
    under = page.locator('.layer-btn[data-layer="underworld"]')
    if not under.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group("terrain")
    under.click()
    expect(panel).to_be_visible()


@pytest.mark.viewports("minimum", reason="the Underworld editor at 960 x 640")
def test_underworld_editor_german_at_960(atlas_page):
    page = atlas_page.page
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator("#app-settings #interface-language").select_option("de")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    page.locator("[data-app-settings-close]").click()
    panel = _open_underworld(atlas_page)
    expect(panel).to_contain_text("Unterwelt bearbeiten")
    expect(panel.locator("#underworld-tool")).to_contain_text("Kavernen zeichnen")
    box = panel.bounding_box()
    assert box and box["x"] >= 0 and box["y"] >= 0
    assert box["x"] + box["width"] <= 960 + 1
    assert box["y"] + box["height"] <= 640 + 1
