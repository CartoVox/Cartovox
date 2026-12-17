"""Blocky coasts on the continent map's own chrome: a scan lists stair-stepped
shore, checkboxes draw it, and Regenerate selected asks for only those tiles.

The continent described here is answered by the test, so the journey does
not build a world. Desktop and the 960 by 640 window both open the same
controls.
"""
import base64
import json

import pytest

pytestmark = pytest.mark.e2e

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")

_DESCRIBE = {
    "name": "Ostmark",
    "revision": "r0001",
    "status": "generated",
    "views": [{"id": "relief", "title": "Relief", "group": "land"}],
    "groups": [{"id": "land", "title": "Land"}],
    "base_pixels_per_cell": 1,
    "max_level": 0,
    "tile_size": 256,
    "screen_levels": 0,
    "seasons": [],
    "frame": {
        "width": 48, "height": 32, "cell_km": 20, "lat0": 0, "lon0": 0,
        "radius_km": 6371, "x_min_km": -480, "y_max_km": 320,
    },
    "detail": {
        "status": "none", "revision": "", "disk_bytes": 0, "budget_bytes": 1,
        "coverage": {}, "levels": {},
    },
}

_SHORES = {"level": "fine", "count": 2, "tiles": [
    {"tile_id": "fine-0-0", "score": 4.2, "coast_cells": 12, "stair_corners": 6,
     "straight_runs": 4, "fx0": 0.2, "fy0": 0.25, "fx1": 0.45, "fy1": 0.55},
    {"tile_id": "fine-1-0", "score": 2.1, "coast_cells": 8, "stair_corners": 4,
     "straight_runs": 3, "fx0": 0.55, "fy0": 0.3, "fx1": 0.8, "fy1": 0.6},
]}


def _open_world(atlas_page):
    page = atlas_page.page
    page.get_by_role("button", name="Open Meridian Test World", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.wait_for_map_ready()


def test_a_coast_scan_lists_tiles_and_rebuilds_the_ones_checked(atlas_page):
    page = atlas_page.page
    posted = []
    empty = json.dumps({"labels": [], "zooms": [0, 0], "paths": [], "categories": []})

    def gate(route):
        url = route.request.url
        if "/continents/1/detail" in url and route.request.method == "POST":
            body = json.loads(route.request.post_data or "{}")
            if body.get("estimate_only"):
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"cost": {"fits": True, "text": "one tile"}}))
                return
            posted.append(body)
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"status": "ready"}))
            return
        if "continent-blocky-shores" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(_SHORES))
            return
        if "continent-map" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(_DESCRIBE))
            return
        if "continent-tile" in url and not any(
                flag in url for flag in ("kind=geography", "kind=key", "kind=projection")):
            route.fulfill(status=200, content_type="image/png", body=_PNG)
            return
        if "continent-" in url or "/continents/" in url:
            route.fulfill(status=200, content_type="application/json", body=empty)
            return
        route.fallback()

    page.route("**/api/worlds/**", gate)
    _open_world(atlas_page)
    page.wait_for_function("() => window.AtlasContinentMaps?.instance?.openContinent")
    opened = page.evaluate("() => window.AtlasContinentMaps.instance.openContinent(1)")
    assert opened is True
    page.locator("#continent-stage").wait_for(state="visible")
    menu = page.locator("#map-view-menu")
    if menu.count() and not menu.evaluate("element => element.open"):
        menu.locator(":scope > summary").click()
    page.locator("#continent-shores > summary").click()
    page.locator("#continent-shore-scan").click()
    boxes = page.locator("#continent-shore-list input[type=checkbox]")
    boxes.nth(1).wait_for(state="visible")
    assert boxes.count() == 2
    assert boxes.nth(0).is_checked() and boxes.nth(1).is_checked()
    boxes.nth(1).uncheck()
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "estimate_only" not in (response.request.post_data or "")):
        page.locator("#continent-shore-rebuild").click()
    assert posted and posted[-1]["tile_ids"] == ["fine-0-0"]
    assert "window" not in posted[-1]
    clipped = page.evaluate("""() => [...document.querySelectorAll(
        '#continent-shores button, #continent-shores summary, #continent-shores label')]
      .filter(node => node.offsetParent && (node.scrollWidth > node.clientWidth + 1))
      .map(node => node.textContent.trim())""")
    assert clipped == []
    box = page.locator("#continent-shore-scan").bounding_box()
    view = page.viewport_size
    assert box["x"] >= -1 and box["y"] >= -1
    assert box["x"] + box["width"] <= view["width"] + 2
    assert box["y"] + box["height"] <= view["height"] + 2
