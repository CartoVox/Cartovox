"""A two-sided disc, from Create to flipping its faces (docs/design/disc-worlds.md §6).

Create › A disc world: 2,000 km across, Two-sided with the coin-flip light and
the two sides unaware of each other. The candidate card previews both faces;
Build makes the front the world's home map. The face switch turns the map to
the back (its own region, read on its own plane), shows both faces side by
side and the rim unrolled, and turns back to the front.
"""
import json
import shutil

from PIL import Image
import pytest

pytestmark = pytest.mark.e2e


def _stage_ready(page):
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=90_000)


def _picture_loaded(page):
    page.wait_for_function("""() => {
      const image = document.getElementById('disc-faces-image');
      return !document.getElementById('disc-faces-picture').hidden
        && image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)


@pytest.mark.viewports('desktop', reason='a real two-sided build is the point; one viewport is enough')
def test_a_two_sided_disc_is_built_and_its_faces_flipped(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A disc world").first.click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)

    # Two-sided: the sun and ring controls give way to the faces' light,
    # their climate and the unaware flag.
    page.locator("#disc-face-count").select_option("two")
    page.locator("#disc-light-field").wait_for(state="visible")
    assert page.locator("#disc-lean-field").is_visible()
    assert page.locator("#disc-band-field").is_hidden()
    page.locator("#disc-unaware").check()

    def pin_host(route):
        body = route.request.post_data_json
        assert body["disc"]["faces"] == "two" and body["disc"]["unaware"] is True, body
        route.continue_(post_data=json.dumps({**body, "seed": 760038990}))

    page.route("**/api/region-world/host", pin_host, times=1)
    page.locator("#btn-region-find").click()
    card = page.locator("#region-candidates .region-candidate")
    card.first.wait_for(state="visible", timeout=400_000)
    # The card previews both faces.
    assert card.first.locator(".disc-face-previews img").count() == 2
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")

    card.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=900_000)
    _stage_ready(page)

    switch = page.locator("#disc-faces")
    switch.wait_for(state="visible", timeout=30_000)
    front = page.evaluate("() => AtlasContinentMaps.instance.current().region")
    assert switch.locator('[data-disc-face="front"]').get_attribute("aria-pressed") == "true"

    # The back is its own map, read on its own plane.
    switch.locator('[data-disc-face="back"]').click()
    page.wait_for_function("front => AtlasContinentMaps.instance.current()?.region !== front",
                           arg=front, timeout=120_000)
    _stage_ready(page)
    assert page.evaluate("() => AtlasContinentMaps.instance.disc()?.face") == "back"
    assert switch.locator('[data-disc-face="back"]').get_attribute("aria-pressed") == "true"

    # Both faces side by side, then the rim unrolled.
    switch.locator('[data-disc-face="both"]').click()
    _picture_loaded(page)
    width, height = page.evaluate("""() => {
      const image = document.getElementById('disc-faces-image');
      return [image.naturalWidth, image.naturalHeight];
    }""")
    assert width > 1.8 * height, (width, height)
    switch.locator('[data-disc-face="rim"]').click()
    page.wait_for_function("() => document.getElementById('disc-faces-image').src.includes('view=rim')")
    _picture_loaded(page)
    page.locator("#disc-faces-close").click()
    page.locator("#disc-faces-picture").wait_for(state="hidden")

    # And back to the front.
    switch.locator('[data-disc-face="front"]').click()
    page.wait_for_function("front => AtlasContinentMaps.instance.current()?.region === front",
                           arg=front, timeout=120_000)
    _stage_ready(page)
    assert page.evaluate("() => AtlasContinentMaps.instance.disc()?.face") == "front"

    # Travel's map turns too: a line drawn on the back is a journey there,
    # and each side keeps its own line.
    atlas_page.open_workspace("world", "travel")
    page.locator("#travel-face").wait_for(state="visible", timeout=60_000)
    if not page.locator("#travel-way-draw").is_visible():
        page.locator("#travel-setup-toggle").click()
    page.locator("#travel-way-draw").click()
    with page.expect_response(lambda r: "region-world/sheet" in r.url and "face=back" in r.url, timeout=120_000):
        page.locator("#travel-face-back").click()
    page.locator("#travel-map-canvas").scroll_into_view_if_needed()
    page.locator("#travel-zoom-fit").click()
    page.wait_for_function("getComputedStyle(document.querySelector('#travel-map-stage')).transform === 'matrix(1, 0, 0, 1, 0, 0)'")
    box = page.locator("#travel-map-stage").bounding_box()
    for x, y in ((.45, .4), (.5, .5), (.55, .45)):
        page.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
    with page.expect_response(lambda r: "/travel/route" in r.url, timeout=120_000) as answered:
        page.locator("#travel-draw-finish").click()
    drawn = answered.value.json()
    assert drawn["face"] == "back" and all(lat < 0 for _lon, lat in drawn["drawn"]["points"])
    page.locator("#travel-overview").wait_for(state="visible")
    # A scene can be set there: the back's places are the manuscript's too.
    page.locator("#travel-write-scene").click()
    page.wait_for_function("() => !document.getElementById('scene-start-confirm').disabled", timeout=60_000)
    assert f"regionplaces:{drawn['end']['nearest']['id']}" in page.locator("#scene-start-place").inner_text()
    assert drawn["end"]["nearest"]["id"].startswith("back:")
    page.screenshot(path="out/two-sided-scene.png")
    page.locator("#scene-start-cancel").click()
    page.locator("#travel-face-front").click()
    page.wait_for_function("() => document.getElementById('travel-draw-count').textContent === '0 points'")
    assert page.locator("#travel-overview").is_hidden()
    page.locator("#travel-face-back").click()
    page.locator("#travel-overview").wait_for(state="visible", timeout=60_000)
    assert page.locator("#travel-draw-count").inner_text() == "3 points"

    # Over the Edge from a port on the front: no land leg there, and still
    # the weather of the whole way is read, both sides and the sea between.
    ends = page.evaluate("""() => ['front', 'back'].map(face =>
      state.travelCatalog.places.find(p => p.face === face && p.port)?.id)""")
    assert all(ends) and ends[1].startswith("back:"), ends
    if not page.locator("#travel-way-find").is_visible():
        page.locator("#travel-setup-toggle").click()
    page.locator("#travel-way-find").click()
    page.locator("#travel-start").select_option(ends[0], force=True)
    page.locator("#travel-end").select_option(ends[1], force=True)
    page.locator("#travel-mode").select_option("ship", force=True)
    with page.expect_response(lambda r: "/weather-year/route" in r.url
                              and (r.request.post_data_json or {}).get("face") == "edge", timeout=180_000) as read:
        page.locator("#travel-solve").click()
    assert read.value.status == 200, read.value.text()
    asked, weather = read.value.request.post_data_json, read.value.json()
    assert asked["face"] == "edge" and asked["route"]["stages"][0]["sea"] is True
    assert weather["available"], weather
    rows = weather["chosen"]["timeline"]
    assert rows[0]["lat"] > 0 > rows[-1]["lat"] and all(row["at_sea"] for row in rows[:-1])
    page.wait_for_function("() => document.querySelector('.travel-weather-verdict')")
    assert page.locator("#travel-write-scene").is_visible()
    # The map draws the way on the side shown: the sea leg out to the rim on
    # the front, and in from it on the back, joined at one longitude.
    ends_at_rim = []
    for face, point, other in (("front", "start", "end"), ("back", "end", "start")):
        page.locator(f"#travel-face-{face}").click()
        page.wait_for_function("face => document.querySelector(`#travel-face-${face}`).getAttribute('aria-pressed') === 'true'",
                               arg=face)
        sea = page.locator("#travel-route-overlay .travel-route-line.is-sea")
        sea.first.wait_for(state="attached")
        assert sea.count() == 1
        assert page.locator(f"#travel-route-overlay .travel-route-{point}").count() == 1
        assert page.locator(f"#travel-route-overlay .travel-route-{other}").count() == 0
        points = [[float(v) for v in p.split(",")] for p in sea.get_attribute("points").split()]
        ends_at_rim.append(points[-1] if face == "front" else points[0])
        # On the disc's sheet, 1000 by 500, the rim stands well away from the middle.
        x, y = ends_at_rim[-1]
        assert ((x / 1000 - .5) ** 2 + (y / 500 - .5) ** 2) ** .5 > .4, (face, x, y)
        page.wait_for_timeout(600)
        page.screenshot(path=f"out/two-sided-edge-{face}.png")
    _whole_world_maps(atlas_page, front)


def _whole_world_maps(atlas_page, front):
    """The maps that draw a whole world at once draw the face shown, never
    the hidden globe: 3D terrain, the season map, the time strip and the
    Chronicle's map, which turns by itself."""
    page = atlas_page.page
    atlas_page.open_workspace("world", "studio")
    _stage_ready(page)
    page.locator('#disc-faces [data-disc-face="back"]').click()
    page.wait_for_function("front => AtlasContinentMaps.instance.current()?.region !== front", arg=front,
                           timeout=120_000)
    _stage_ready(page)

    with page.expect_response(lambda r: "voxel" in r.url and "face=back" in r.url, timeout=120_000) as sampled:
        page.evaluate("() => document.getElementById('btn-open-voxels').click()")
    # The ground comes as bytes behind a header that names its shape.
    header = sampled.value.body()[:8192].replace(b" ", b"")
    assert sampled.value.ok and b'"shape":"disc"' in header
    page.wait_for_function("() => document.getElementById('voxel-dialog').dataset.ready === 'true'", timeout=120_000)
    page.keyboard.press("Escape")
    page.locator("#voxel-dialog").wait_for(state="hidden")

    # The time strip is offered on a disc's own map and stands over it.
    page.evaluate("() => document.getElementById('btn-map-timeline').click()")
    page.locator(".map-timeline").wait_for(state="visible")
    assert page.locator(".map-timeline-overlay").is_hidden(), "the globe's own overlay stays away"
    page.locator(".map-timeline-close").click()

    # The season map is a round of the face shown, its seasons that side's.
    page.evaluate("() => document.getElementById('btn-weather-year').click()")
    page.wait_for_function("""() => !document.getElementById('btn-weather-year-season-map').disabled
      && document.querySelector('#weather-year-summary strong')""", timeout=180_000)
    with page.expect_download(timeout=180_000) as saved:
        page.evaluate("() => document.getElementById('btn-weather-year-season-map').click()")
    assert "-back-" in saved.value.suggested_filename
    saved.value.save_as("out/two-sided-season.png")
    with Image.open("out/two-sided-season.png") as image:
        assert image.size == (1440, 1512)
        assert max(image.convert("RGB").getpixel((20, 20))) < 40, "dark past the rim"

    # One thing that happened under the disc, near the back's hub.
    page.evaluate("""async world => {
      for (const body of [{action: 'add_era', era: {id: 'faces', title: 'The first years', start_year: 1, end_year: 100}},
          {action: 'save_event', era_id: 'faces', event: {id: 'faces-e', title: 'A hall is raised', type: 'settlement',
            year: 50, geometry: {type: 'point', coordinates: [0, -80]}}}]) {
        const said = await fetch(`/api/worlds/${world}/historical-map`, {method: 'PATCH',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        if (!said.ok) throw Error(await said.text());
      }
    }""", page.evaluate("() => state.activeWorldId"))
    atlas_page.open_workspace("write", "chronicle")
    drawn = """face => { const image = document.getElementById('chronicle-map-image');
      return image.src.includes(`/disc-sheet?face=${face}`) && image.complete && image.naturalWidth === image.naturalHeight
        && image.naturalWidth > 0; }"""
    page.wait_for_function(drawn, arg="back", timeout=180_000)
    marks = page.locator("#chronicle-map-overlay [data-chronicle-marker]")
    assert marks.count() == 1 and "on the back" in page.locator("#chronicle-events").inner_text()
    page.locator('[data-chronicle-face="front"]').click()
    page.wait_for_function(drawn, arg="front", timeout=180_000)
    assert marks.count() == 0, "it happened on the other face"
    box = page.locator("#chronicle-map").bounding_box()
    assert abs(box["width"] - box["height"]) < 3
    assert page.locator("#chronicle-map-overlay").get_attribute("viewBox") == "0 0 720 720"
