"""Saved tectonics, Weather icon and usable class controls in the real app."""

from tests.e2e.map_shell import open_world_export_formats
import json
import shutil

from e2e.map_shell import show_tasks
import pytest


pytestmark = pytest.mark.e2e


def test_generated_tectonics_and_weather_icon(atlas_page):
    world = atlas_page.server.world_dir
    # Supply the same saved products as a normal generated world, without intent.
    shutil.copyfile(world / "01_relief.png", world / "04_tectonics.png")
    (world / "tectonic_provenance.json").write_text(json.dumps({
        "model_scope": {"kind": "single kinematic snapshot"},
        "plates": [{"id": 3, "angular_speed_deg_per_myr": 0.25,
                    "continental_crust_share": 0.4}],
        "boundaries": [{"type": "ridge", "cells": 24,
                        "approx_length_km": 850}],
    }))
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("#map-tools-menu > summary").click()
    weather = page.locator("#btn-weather-year")
    assert weather.is_visible()
    assert weather.evaluate("el => getComputedStyle(el, '::before').maskImage") != "none"
    atlas_page.open_world_tool('#btn-director-audit')
    overview = page.locator("#director-world-tectonics")
    # The saved model's scope reads in plain words, its own terms one
    # click away; no provenance sentence.
    origin = overview.get_by_text("How these plates were made", exact=True)
    origin.wait_for()
    # Folded under its heading, so the panel stays short; one click reads it.
    assert "caught in one moment" not in overview.inner_text()
    origin.click()
    assert "caught in one moment" in overview.inner_text()
    assert "Recorded when this world was generated." not in overview.inner_text()
    assert "ridge" in overview.inner_text()
    assert "850 km" in overview.inner_text()
    page.wait_for_function("""() => {
      const image = document.querySelector('.director-world-map');
      return image?.complete && image.naturalWidth > 0;
    }""")
    overview.locator(".director-model-details summary").click()
    overview.get_by_text("single kinematic snapshot", exact=True).wait_for()
    overview.locator(".director-plate-motions summary").click()
    assert "0.25°/Myr" in overview.inner_text()
    assert overview.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    overview.get_by_role("button", name="Show tectonic plates on map").click()
    page.wait_for_function("state.activeLayer === 'tectonics'")


def test_many_classes_wrap_without_horizontal_scrolling(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator(
        '#world-task-rail button[data-world-task="maps"]').click()
    page.evaluate("selectMapView('biomes')")
    options = page.locator("#map-filter-class-options")
    options.wait_for(state="attached")
    toggle = page.locator('[data-map-filter-action="collapse"]')
    if toggle.get_attribute("aria-expanded") == "true":
        toggle.click()
    toggle.click()
    options.wait_for(state="visible")
    more = page.locator('[data-map-filter-action="expand"]')
    if more.count():
        more.click()
    # Exercise long generated/custom class labels as well as many normal ones.
    options.locator('.map-filter-chip span').last.evaluate(
        "el => el.textContent = 'Very long geological province and coastal transition class'")
    legend = page.locator("#map-layer-legend")
    assert legend.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    for action in ["all", "none", "collapse"]:
        button = page.locator(f'[data-map-filter-action="{action}"]')
        button.scroll_into_view_if_needed()
        assert button.is_visible()
        assert button.evaluate("""el => {
          const box = el.getBoundingClientRect();
          const panel = el.closest('#map-layer-legend').getBoundingClientRect();
          return box.left >= panel.left && box.right <= panel.right;
        }""")
    options.locator('.map-filter-chip').last.scroll_into_view_if_needed()
    assert options.locator('.map-filter-chip').last.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.viewports('desktop', 'laptop', reason='compact World uses a bounded bottom sheet')
def test_map_library_and_hover_reading_survive_class_legend_changes(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    library = page.locator("#generated-map-library")
    if not library.is_visible():
        show_tasks(page)
        page.locator(
            '#world-task-rail button[data-world-task="maps"]').click()
        library.wait_for(state="visible")

    def choose(view_id):
        page.evaluate("view => selectMapView(view)", view_id)
        page.wait_for_function(
            "view => state.activeLayer === view", arg=view_id)
        page.wait_for_function("""() => {
          const image = document.getElementById('active-map-img');
          return image?.complete && image.naturalWidth > 0
            && !state.mapDetailPending;
        }""")
        page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
          () => requestAnimationFrame(resolve)))""")

    def frame():
        return page.evaluate("""() => {
          const box = document.getElementById('generated-map-library')
            .getBoundingClientRect();
          const layout = document.querySelector('.studio-layout');
          return {
            top: Math.round(box.top), bottom: Math.round(box.bottom),
            left: Math.round(box.left), right: Math.round(box.right),
            width: Math.round(box.width), height: Math.round(box.height),
            dockClearance: layout.style.getPropertyValue('--world-bar-clearance'),
          };
        }""")

    choose("relief")
    baseline = frame()
    choose("biomes")
    toggle = page.locator('[data-map-filter-action="collapse"]')
    classes_open = toggle.get_attribute("aria-expanded") == "true"
    if not classes_open:
        toggle.click()
    expanded = frame()

    def same_column(now, then):
        # The drawer keeps its column and top edge; only its foot moves,
        # because it stops above the key, which grows with a class list.
        return all(now[key] == then[key] for key in ("top", "left", "right", "width"))

    def clear_of_readout():
        return page.evaluate("""() => {
          const readout = document.getElementById('map-dock-readout')
            .getBoundingClientRect();
          const library = document.getElementById('generated-map-library')
            .getBoundingClientRect();
          return readout.right <= library.left || library.right <= readout.left
            || readout.bottom <= library.top || library.bottom <= readout.top;
        }""")

    assert same_column(expanded, baseline), {
        "simple_map": baseline, "class_map": expanded}
    assert clear_of_readout()
    map_box = page.locator("#active-map-img").bounding_box()
    page.mouse.move(
        map_box["x"] + map_box["width"] * 0.52,
        map_box["y"] + map_box["height"] * 0.45,
    )
    page.wait_for_function("""() => {
      const reading = document.getElementById('map-hover-reading');
      return reading && !reading.hidden && reading.textContent
        && reading.textContent !== '…';
    }""")
    reading = page.locator("#map-hover-reading")
    reading_text = reading.text_content()
    expanded_reading = reading.bounding_box()
    expanded_readout = page.locator("#map-dock-readout").bounding_box()
    toggle.click()
    page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
      () => requestAnimationFrame(resolve)))""")
    collapsed = frame()
    collapsed_reading = reading.bounding_box()
    collapsed_readout = page.locator("#map-dock-readout").bounding_box()
    assert reading.is_visible()
    assert reading.text_content() == reading_text
    assert same_column(collapsed, baseline), {
        "simple_map": baseline, "collapsed_classes": collapsed}
    assert clear_of_readout()
    assert collapsed_reading["width"] == expanded_reading["width"]
    assert collapsed_reading["height"] == expanded_reading["height"]
    assert collapsed_readout["width"] == expanded_readout["width"]
    assert page.evaluate("""() => {
      const readout = document.getElementById('map-dock-readout')
        .getBoundingClientRect();
      const library = document.getElementById('generated-map-library')
        .getBoundingClientRect();
      return readout.right <= library.left || library.right <= readout.left
        || readout.bottom <= library.top || library.bottom <= readout.top;
    }""")
    library_box = library.bounding_box()
    page.mouse.move(
        library_box["x"] + library_box["width"] / 2,
        library_box["y"] + min(40, library_box["height"] / 2),
    )
    assert reading.is_visible()
    assert reading.text_content() == reading_text
    title_box = page.locator("#world-task-rail").bounding_box()
    page.mouse.move(
        title_box["x"] + title_box["width"] / 2,
        title_box["y"] + title_box["height"] / 2,
    )
    page.wait_for_function(
        "document.getElementById('map-hover-reading').hidden")


@pytest.mark.parametrize("text_scale", [1, 1.25])
@pytest.mark.viewports('desktop', 'laptop', reason='phone layout does not show a hover readout')
def test_readout_frame_stays_fixed_as_pointer_readings_load_and_clear(atlas_page, text_scale):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("scale => atlasAppSettings.set({appearance:{textScale:scale}})", text_scale)
    page.mouse.move(0, 0)
    page.wait_for_function("""() => {
      const ruler = document.getElementById('map-distance-scale');
      return ruler && !ruler.hidden;
    }""")

    def frames():
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        return {selector: page.locator(selector).bounding_box() for selector in (
            '#world-readout-line', '#map-viewport', '#map-dock', '#map-dock-corner')}

    baseline = frames()

    def assert_stable():
        current = frames()
        for selector, expected in baseline.items():
            assert all(abs(current[selector][key] - expected[key]) <= 1 for key in expected), (selector, expected, current[selector])

    pending = []
    page.route('**/api/worlds/*/reading?*', lambda route: pending.append(route))
    map_box = page.locator('#active-map-img').bounding_box()
    reading = page.locator('#map-hover-reading')
    for fraction, description in [
        (0.56, 'Open ocean'),
        (0.64, 'Wetland / marsh with an unusually long saved biome description ' * 12),
    ]:
        page.mouse.move(map_box['x'] + map_box['width'] * fraction,
                        map_box['y'] + map_box['height'] * 0.45)
        page.wait_for_function("document.getElementById('map-hover-reading')?.textContent === '…'")
        assert_stable()
        assert pending, "moving to another map cell requests its saved reading"
        pending.pop(0).fulfill(json={"land": False, "elevation_m": -3777,
                                   "biome": {"name": description}})
        expected = 'sea floor -3777 m · ' + description
        page.wait_for_function("text => document.getElementById('map-hover-reading').textContent === text", arg=expected)
        assert_stable()
        page.wait_for_function("text => document.getElementById('map-hover-reading').dataset.tip === text", arg=expected)
        # The full-text tooltip can be reached without clearing the reading.
        reading.hover()
        page.get_by_role('tooltip', name=expected, exact=True).wait_for(state='visible')
        assert reading.is_visible()
        assert reading.text_content() == expected
        assert_stable()
        page.mouse.move(0, 0)
        page.wait_for_function("document.getElementById('map-hover-reading').hidden && !document.getElementById('map-hover-reading').dataset.tip")
        assert_stable()


def test_distance_scale_follows_zoom_on_this_worlds_radius(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("""() => {
      const scale = document.getElementById('map-distance-scale');
      return scale && !scale.hidden && Number(scale.dataset.km) > 0;
    }""")
    before = page.evaluate("AtlasMapScale.instance.reading()")
    scale = page.locator("#map-distance-scale")
    assert "km on the ground" in scale.get_attribute("aria-label")
    bar = page.locator("#map-distance-scale .map-distance-bar").bounding_box()
    if atlas_page.viewport["width"] >= 900:
        assert scale.is_visible()
        assert abs(bar["width"] - before["pixels"]) <= 1.5
        # The scale leads the coordinate line, inside it.
        line = page.locator("#world-readout-line").bounding_box()
        box = scale.bounding_box()
        assert box["x"] + box["width"] <= line["x"] + line["width"] + 0.5
    # Measured through the same geometry the pointer uses, on the saved radius.
    radius = page.evaluate("state.activeWorldData.planet_radius_km || state.activeWorldData.summary?.planet?.radius_km")
    assert radius and before["kmPerPixel"] > 0
    zoom_before = page.evaluate("state.mapZoom")
    page.evaluate("""() => {
      state.mapZoom = state.mapZoom * 2;
      document.getElementById('map-container').style.transform =
        `translate(${state.mapPan.x}px, ${state.mapPan.y}px) scale(${state.mapZoom})`;
    }""")
    page.wait_for_function(
        "km => Number(document.getElementById('map-distance-scale').dataset.km) < km",
        arg=before["km"])
    after = page.evaluate("AtlasMapScale.instance.reading()")
    assert page.evaluate("state.mapZoom") == zoom_before * 2
    assert after["kmPerPixel"] < before["kmPerPixel"] * 0.6


def test_printable_terrain_setup_downloads_a_closed_solid(atlas_page):
    import struct
    from collections import Counter

    import numpy as np

    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-print-stl").click()
    modal = page.locator("#print-stl-modal")
    modal.wait_for(state="visible")
    plan = page.locator("#print-stl-plan")
    assert "About 200 × 100 × 15 mm" in plan.inner_text()
    page.locator("#print-stl-width").fill("20")
    assert plan.inner_text() == "Model width must be between 50 and 500 mm"
    assert page.locator("#btn-print-stl-export").is_disabled()
    page.locator("#print-stl-width").fill("120")
    page.locator("#print-stl-sea").select_option("floor")
    page.locator("#print-stl-detail").select_option("quarter")
    assert "About 120 × 60 × 15 mm" in plan.inner_text()
    # Saved from the app's own window (a new window reaches the system
    # browser in the desktop app, which has no session): watch the request
    # it makes and the file it saves.
    with page.expect_request(lambda request: "/export/stl?" in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator("#btn-print-stl-export").click()
    modal.wait_for(state="hidden")
    url = sent.value.url
    assert "/export/stl?print=solid&" in url and "width_mm=120" in url and "sea=floor" in url
    assert page.context.pages == [page], "no second window"
    with open(saved.value.path(), "rb") as handle:
        data = handle.read()
    assert data[:80].startswith(b"CartoVox print; mm; 120x60x15;")
    (count,) = struct.unpack("<I", data[80:84])
    records = np.frombuffer(data[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    assert len(records) == count
    corners = records["v"].reshape(-1, 3)
    keys = [tuple(row) for row in np.round(corners, 4).tolist()]
    directed = Counter()
    for i in range(0, len(keys), 3):
        a, b, c = keys[i:i + 3]
        directed.update(((a, b), (b, c), (c, a)))
    assert all(value == 1 for value in directed.values())
    assert all((b, a) in directed for a, b in directed)

def test_printable_globe_downloads_a_closed_sphere(atlas_page):
    """The tester, 2026-09-27: "i was very surprised that it did a flat map
    and not a globe!! we need a globe option for 3d printing"."""
    import re
    import struct

    import numpy as np

    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-print-stl").click()
    modal = page.locator("#print-stl-modal")
    modal.wait_for(state="visible")
    assert page.locator("#print-stl-width").is_visible()
    assert not page.locator("#print-stl-diameter").is_visible()
    page.locator("#print-stl-shape").select_option("globe")
    assert page.locator("#print-stl-diameter").is_visible()
    assert not page.locator("#print-stl-width").is_visible()
    plan = page.locator("#print-stl-plan")
    text = plan.inner_text()
    # The file's size is claimed only when the library knows the world's
    # grid; the fixture world does not say, so the plan does not guess.
    assert text.startswith("A 150 mm globe, hollow with a 2.4 mm wall")
    # The world's own highest peak when the library knows it, an
    # Everest-high one when it does not (the fixture world).
    assert re.search(r"At 20× (the highest peak \([\d,]+ m\)|an Everest-high peak) rises [\d.]+ mm "
                     r"from a smooth sea\.$", text), text
    page.locator("#print-stl-diameter").fill("400")
    assert plan.inner_text() == "Globe diameter must be between 50 and 300 mm"
    assert page.locator("#btn-print-stl-export").is_disabled()
    page.locator("#print-stl-diameter").fill("100")
    page.locator("#print-stl-detail").select_option("quarter")
    with page.expect_request(lambda request: "/export/stl?" in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator("#btn-print-stl-export").click()
    modal.wait_for(state="hidden")
    url = sent.value.url
    assert "print=solid&shape=globe&diameter_mm=100&" in url and "detail=quarter" in url
    with open(saved.value.path(), "rb") as handle:
        data = handle.read()
    assert data[:80].startswith(b"CartoVox globe; 100 mm; 20x relief; flat sea; hollow, 2.4 mm wall")
    (count,) = struct.unpack("<I", data[80:84])
    records = np.frombuffer(data[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    assert len(records) == count and len(data) == 84 + 50 * count
    # The count the server's own builder gives for this world's saved grid.
    import json as _json
    import os

    from world.terrain_interchange import globe_bytes
    name = saved.value.suggested_filename
    # Named after the world, not its folder, since efdb28fd.
    assert name == "meridian-test-world_terrain_globe_100mm_hollow_quarter.stl", name
    world_dir = str(atlas_page.server.world_dir)
    with np.load(os.path.join(world_dir, "world_data.npz")) as saved_world:
        with open(os.path.join(world_dir, "world_config.json"), encoding="utf-8") as stream:
            radius = float(_json.load(stream).get("radius_km") or 6371.0)
        land = saved_world["land"] if "land" in saved_world.files else None
        _data, report = globe_bytes(saved_world["elevation"], "stl", land, radius, "quarter",
                                    {"shape": "globe", "diameter_mm": 100})
    assert count == report["triangles"]
    # Watertight after float32: weld corners by position, then every directed
    # edge is used once and its reverse once.
    corners = np.round(records["v"].reshape(-1, 3).astype(float), 4)
    _unique, index = np.unique(corners, axis=0, return_inverse=True)
    faces = index.reshape(-1, 3).astype(np.int64)
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    keys = edges[:, 0] * len(_unique) + edges[:, 1]
    used, uses = np.unique(keys, return_counts=True)
    assert uses.max() == 1
    assert np.isin(edges[:, 1] * len(_unique) + edges[:, 0], used).all()
    size = corners.max(axis=0) - corners.min(axis=0)
    assert 99.0 < size[0] < 104.0 and 99.0 < size[1] < 104.0


def test_hexcrawl_setup_downloads_the_sheet(atlas_page):
    import io
    import zipfile

    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-hexcrawl").click()
    page.locator("#hexcrawl-modal").wait_for(state="visible")
    plan = page.locator("#hexcrawl-plan")
    assert "the whole world" in plan.inner_text()   # the fixture map shows all of it
    page.locator("#hexcrawl-size").fill("0")
    assert plan.inner_text() == "A hex must be 1 to 2,000 km across"
    assert page.locator("#btn-hexcrawl-export").is_disabled()
    page.locator("#hexcrawl-size").fill("800")
    page.locator("#hexcrawl-region").select_option("world")
    with page.expect_request(lambda request: "/export/hexcrawl?" in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator("#btn-hexcrawl-export").click()
    page.locator("#hexcrawl-modal").wait_for(state="hidden")
    assert "/export/hexcrawl?size_km=800" in sent.value.url
    with open(saved.value.path(), "rb") as handle:
        body = handle.read()
    with zipfile.ZipFile(io.BytesIO(body)) as bundle:
        assert "hexmap.svg" in bundle.namelist()
        rows = bundle.read("hexes.csv").decode().splitlines()
    assert rows[0].startswith("hex,column,row,latitude,longitude,terrain") and len(rows) > 10


def test_hexcrawl_setup_paints_the_illustrated_hex_map(atlas_page):
    import io
    import re

    from PIL import Image

    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-hexcrawl").click()
    page.locator("#hexcrawl-modal").wait_for(state="visible")
    assert page.locator("#hexcrawl-illustrated").is_hidden()
    page.locator("#hexcrawl-region").select_option("world")
    page.locator("#hexcrawl-size").fill("800")
    page.locator("#hexcrawl-format").select_option("png")
    page.locator("#hexcrawl-illustrated").wait_for(state="visible")
    page.locator("#hexcrawl-pixels").select_option("2048")
    page.locator("#hexcrawl-stamps").select_option("painted")
    plan = page.locator("#hexcrawl-plan")
    stated = re.search(r"Picture ([\d,]+) × ([\d,]+) px; set a VTT's hex grid to (\d+) px", plan.inner_text())
    assert stated, plan.inner_text()
    width, height, hex_px = (int(value.replace(",", "")) for value in stated.groups())
    assert max(width, height) <= 2048 and "VTT" in plan.inner_text()
    assert page.locator("#btn-hexcrawl-export").inner_text() == "Download hex map"
    # The preview paints a moment after the last change.
    page.wait_for_function("""() => {
      const image = document.getElementById('hexcrawl-preview');
      return image && !image.hidden && image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)
    with page.expect_request(lambda request: "/export/hexcrawl?" in request.url and "preview" not in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator("#btn-hexcrawl-export").click()
    page.locator("#hexcrawl-modal").wait_for(state="hidden")
    assert "format=png" in sent.value.url and "px=2048" in sent.value.url and "stamps=painted" in sent.value.url
    with open(saved.value.path(), "rb") as handle:
        image = Image.open(io.BytesIO(handle.read()))
        image.load()
    assert saved.value.suggested_filename.endswith("_hexmap_800km.png")
    assert image.size == (width, height)
    assert int(image.text["cartovox:hex_width_px"]) == hex_px
