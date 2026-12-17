"""Mountains and foothills on the continent map's own chrome: one button asks
for the whole continent's ranges at Finest (no window), the map says it is
coming, and a continent with no ranges says so. Its fold fits the window at
desktop and at 960 by 640.

The continent described here is answered by the test, so the journey does
not build a world (world/continent_detail.py mountain_tiles and the route's
own tests cover what is built).
"""
import json

import pytest

from test_blocky_coast_flow import _DESCRIBE, _PNG, _open_world

pytestmark = pytest.mark.e2e


def _clipped(page):
    return page.evaluate("""() => [...document.querySelectorAll(
        '#continent-mountains button, #continent-mountains summary, #continent-mountains p')]
      .filter(node => node.offsetParent && (node.scrollWidth > node.clientWidth + 1))
      .map(node => node.textContent.trim())""")


@pytest.mark.viewports('desktop', 'minimum', reason='the fold and its note must fit at 960x640')
def test_mountain_detail_asks_for_the_ranges_and_says_when_there_are_none(atlas_page):
    page = atlas_page.page
    posted = []
    answer = {"ok": True}
    empty = json.dumps({"labels": [], "zooms": [0, 0], "paths": [], "categories": []})

    def gate(route):
        url = route.request.url
        if "/continents/1/detail" in url and route.request.method == "POST":
            body = json.loads(route.request.post_data or "{}")
            if body.get("estimate_only"):
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"cost": {"fits": True, "text": "a few tiles"}}))
                return
            posted.append(body)
            if answer["ok"]:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"status": "ready"}))
            else:
                route.fulfill(status=409, content_type="application/json", body=json.dumps({
                    "error": "This continent has no mountains or foothills to add finer detail to",
                    "status": "nothing_here"}))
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
    assert page.evaluate("() => window.AtlasContinentMaps.instance.openContinent(1)") is True
    page.locator("#continent-stage").wait_for(state="visible")
    menu = page.locator("#map-view-menu")
    if menu.count() and not menu.evaluate("element => element.open"):
        menu.locator(":scope > summary").click()
    fold = page.locator("#continent-mountains")
    fold.locator(":scope > summary").click()
    button = page.locator("#continent-mountains-build")
    button.wait_for(state="visible")
    assert button.text_content().strip() == "Build mountain detail"
    assert _clipped(page) == []
    box = button.bounding_box()
    view = page.viewport_size
    assert box["x"] >= -1 and box["y"] >= -1
    assert box["x"] + box["width"] <= view["width"] + 2
    assert box["y"] + box["height"] <= view["height"] + 2

    # One click: the whole continent's ranges at Finest, no window.
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "estimate_only" not in (response.request.post_data or "")):
        button.click()
    assert posted[-1] == {"level": "finest", "mountains": True}
    page.wait_for_function(
        "() => document.getElementById('continent-note')?.textContent.includes('already built')")

    # A continent of plains says it has nothing to build.
    answer["ok"] = False
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "estimate_only" not in (response.request.post_data or "")):
        button.click()
    page.wait_for_function("""() => document.getElementById('continent-note')?.textContent
      .includes('no mountains or foothills')""")
    # The refusal is the one expected failed read.
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
