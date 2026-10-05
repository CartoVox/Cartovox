"""Switching back to a map already seen is instant: no request, no redraw.

Tester report: "it says that it should not take long when you switch map
views after the first time, but it doesn't actually save it ... it seems to
be a long load every time". Every visit re-requested the picture; in any
projection but the plain one a data map was warped again on the server each
time (1-2.5 s on a 1440x720 world), and a look or projection change threw
every kept drawing away.
"""
import time

import pytest

pytestmark = pytest.mark.e2e

SHOWN = """id => {
  const img = document.getElementById('active-map-img');
  return state.activeLayer === id && img.complete && img.naturalWidth > 0
    && !state.mapDetailPending && !state.mapDetailDebounceTimer;
}"""


def _views(page):
    return page.evaluate("""() => {
      const views = state.mapCatalog.filter(view => view.available && view.layout === 'world-map');
      // Author-editable readings are deliberately revalidated. Exercise this
      // unchanged-picture contract on catalog entries with a permanent revision.
      const dynamic = views.filter(view => view.dynamic
        && String(view.dynamic.endpoint).includes('rev=')).map(view => view.id);
      const saved = views.filter(view => !view.dynamic && view.id !== 'relief'
        && String(view.url).includes('/file/')).map(view => view.id);
      return { dynamic, saved };
    }""")


def _show(page, view_id):
    started = time.perf_counter()
    page.evaluate("id => selectMapView(id)", view_id)
    page.wait_for_function(SHOWN, arg=view_id, timeout=90_000)
    # Let an automatic denser drawing, if any, start and settle.
    page.wait_for_timeout(250)
    page.wait_for_function(SHOWN, arg=view_id, timeout=90_000)
    return time.perf_counter() - started, page.evaluate(
        "document.getElementById('active-map-img').getAttribute('src')")


def test_a_second_visit_to_each_map_asks_the_server_for_nothing(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    # In a projection, where a data map is warped on the way out.
    page.locator('#map-projection-select').select_option('equal-earth')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'equal-earth'
        && document.getElementById('map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=90_000)
    views = _views(page)
    assert views["dynamic"], "the fixture world has data maps drawn on request"
    rotation = ["relief", *views["dynamic"][:2], *views["saved"][:1]]

    requested = []
    page.on("request", lambda request: requested.append(request.url)
            if "/api/worlds/" in request.url and request.resource_type == "image" else None)
    headers = {}
    page.on("response", lambda response: headers.__setitem__(
        response.url, response.headers.get("cache-control", ""))
        if "/dynamic-map" in response.url else None)

    first = {view_id: _show(page, view_id) for view_id in rotation}
    dynamic_headers = [value for url, value in headers.items() if "rev=" in url]
    assert dynamic_headers and all("immutable" in value for value in dynamic_headers), headers

    requested.clear()
    for view_id in rotation:
        elapsed, src = _show(page, view_id)
        # The same picture, at the same density, without asking for it.
        assert src == first[view_id][1], (view_id, src, first[view_id][1])
        fetched = {url[url.index("/api/"):] for url in requested}
        assert src not in fetched, f"{view_id} was fetched again on a second visit"
        assert elapsed < 2.0, (view_id, elapsed)

    # The note shown while a projection is drawn says what is true.
    detail = page.evaluate("document.querySelector('#map-loading-state small')?.textContent")
    assert detail == "Each map is drawn once per look and projection, then kept."
