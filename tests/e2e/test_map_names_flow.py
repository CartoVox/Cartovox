"""Geographic names on the World map: lettered at the fit apart from one
another, and the switch under Text and symbols hides and restores them."""
import json

import numpy as np
import pytest

pytestmark = pytest.mark.e2e

SHOWN = """() => {
  const layer = document.getElementById('map-name-layer');
  return Boolean(layer && !layer.classList.contains('hidden') && Number(layer.dataset.count) > 0);
}"""

HIDDEN = """() => {
  const layer = document.getElementById('map-name-layer');
  return !layer || layer.classList.contains('hidden');
}"""

# Each name drawn: its kind, text and box on screen.
NAMES = """() => Array.from(document.querySelectorAll('#map-name-layer g.map-name')).map(group => {
  const box = group.getBoundingClientRect();
  return {kind: group.dataset.kind, text: group.textContent,
          box: [box.left, box.top, box.right, box.bottom]};
})"""


def _overlap(a, b, slack=2.0):
    return not (a[2] - slack <= b[0] or b[2] - slack <= a[0]
                or a[3] - slack <= b[1] or b[3] - slack <= a[1])


def _name_the_fixture(world):
    """The browser fixture names no seas or lands: give it an ocean and its
    continents, as a generated world's summary holds them."""
    with np.load(world / "world_data.npz") as data:
        land = np.asarray(data["land"], dtype=bool)
    rows, cols = np.nonzero(~land)
    middle = len(rows) // 2
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["names"].update({
        "continents": {"L1": "Westmark", "L2": "Eastholm"},
        "ocean_sites": [{"row": int(rows[middle]), "col": int(cols[middle]),
                         "name": "The Long Sea", "shore_distance_km": 4000.0}],
    })
    path.write_text(json.dumps(summary), encoding="utf-8")


def test_the_world_map_letters_its_seas_and_lands_and_the_switch_hides_them(atlas_page):
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.data_root / "worlds" / "world_professionalization")
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.wait_for_function(SHOWN, timeout=60_000)
    names = page.evaluate(NAMES)
    assert names and all(name["text"].strip() for name in names)
    # The largest subjects are named first: oceans, seas and continents.
    big = [name for name in names if name["kind"] in ("ocean", "sea", "continent")]
    assert big
    for i, a in enumerate(big):
        for b in big[i + 1:]:
            assert not _overlap(a["box"], b["box"]), (a, b)
    page.evaluate("document.getElementById('map-names-toggle').click()")
    page.wait_for_function(HIDDEN)
    assert page.evaluate("localStorage.getItem('cartovox.mapNames')") == "off"
    page.evaluate("document.getElementById('map-names-toggle').click()")
    page.wait_for_function(SHOWN, timeout=60_000)


def test_a_world_drawn_from_new_ground_reads_its_names_again(atlas_page):
    """A Quick build opens as a Sketch and is redrawn when it is finer. The
    sheet changed under the Sketch's names, which stayed out at sea."""
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.wait_for_function(SHOWN, timeout=60_000)
    page.wait_for_function("/world_revision=/.test(document.getElementById('active-map-img').src)")
    path = atlas_page.server.world_dir / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["names"]["continents"] = {"L1": "Refinedmark", "L2": "Finerholm"}
    path.write_text(json.dumps(summary), encoding="utf-8")
    # The refined world's catalogue, as the publication strip reads it.
    page.evaluate("""() => {
      const image = document.getElementById('active-map-img');
      image.src = image.src.replace(/world_revision=[^&]+/, 'world_revision=refined');
    }""")
    page.wait_for_function("""() => /Refinedmark|Finerholm/i.test(
      document.getElementById('map-name-layer').textContent)""", timeout=30_000)
    assert "WESTMARK" not in page.locator("#map-name-layer").text_content().upper()


def test_letters_are_neither_crowded_nor_dropped(atlas_page):
    """A capital's bold face is wider than the placement's estimate: its
    letters were pushed over one another ("Namimachi" could not be read)."""
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.world_dir)
    style = {"tracking_em": 0.0, "upper": False}

    def answer(route):
        body = route.fetch().json()
        body["labels"] = [
            {"id": "place:C1", "text": "Namimachi", "kind": "place", "class": "capital", "rank": 1,
             "priority": 70, "at": [0.4, 0.5], "offset_px": [6.5, -4.9], "align": "lm", "mark": True,
             "style": {**style, "size_px": 14.0, "bold": True, "italic": False}},
            {"id": "sea:1", "text": "Mammwen Sea", "kind": "sea", "rank": 2, "priority": 60,
             "at": [0.7, 0.4], "slide_px": [0, 0],
             "style": {**style, "size_px": 14.0, "bold": False, "italic": True}},
        ]
        route.fulfill(json=body)

    page.route("**/map-names?z=*", answer)
    atlas_page.open_fixture_world()
    page.wait_for_function("document.getElementById('map-name-layer')?.dataset.count === '2'", timeout=60_000)
    page.evaluate("document.fonts.ready")
    rows = page.evaluate("""() => [...document.querySelectorAll('#map-name-layer textPath')].map(path => {
      const set = Number(path.getAttribute('textLength'));
      path.removeAttribute('textLength');
      return [path.textContent, set, path.getComputedTextLength()];
    })""")
    assert len(rows) == 2
    for text, width, needed in rows:
        assert width >= needed * 0.97, (text, width, needed)


def test_fit_keeps_existing_names_until_the_fit_band_is_ready(atlas_page):
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.wait_for_function(SHOWN, timeout=60_000)
    layer = page.locator("#map-name-layer")
    fit_band = int(layer.get_attribute("data-zoom"))
    # Zoom about an existing name, so a real named feature stays in view.
    name = next(item for item in page.evaluate(NAMES) if item["kind"] in ("sea", "ocean", "continent"))
    left, top, right, bottom = name["box"]
    page.mouse.move((left + right) / 2, (top + bottom) / 2)
    page.mouse.wheel(0, -900)
    page.wait_for_function("""band => Number(document.getElementById('map-name-layer')?.dataset.zoom) > band
      && Number(document.getElementById('map-name-layer')?.dataset.count) > 0""", arg=fit_band)
    # Clear the earlier Fit cache with the same invalidation a name edit uses.
    page.evaluate("document.dispatchEvent(new Event('cartovox:regions-changed'))")
    held = []
    holding = True

    def hold_fit(route):
        if holding:
            held.append(route)
            page.evaluate("window.__testFitNamesHeld = true")
        else:
            route.continue_()

    match = f"**/map-names?z={fit_band}*"
    page.route(match, hold_fit)
    try:
        with page.expect_request(match, timeout=15_000):
            page.locator("#btn-zoom-reset").click()
        page.wait_for_function("window.__testFitNamesHeld === true")
        page.evaluate("""() => {
          const toggle = document.getElementById('map-names-toggle');
          toggle.dispatchEvent(new Event('change'));
          toggle.dispatchEvent(new Event('change'));
          return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        assert len(held) == 1
        assert not page.evaluate(HIDDEN)
        assert int(layer.get_attribute("data-count")) > 0
        assert int(layer.get_attribute("data-zoom")) > fit_band
    finally:
        holding = False
        for route in held:
            route.continue_()
        page.unroute(match)
    page.wait_for_function("""band => Number(document.getElementById('map-name-layer')?.dataset.zoom) === band
      && Number(document.getElementById('map-name-layer')?.dataset.count) > 0""", arg=fit_band)


@pytest.mark.viewports("desktop", reason="one saved picture, whatever the window")
def test_the_saved_map_picture_holds_the_names_on_the_map(atlas_page):
    """"Current map image" saves the map as shown, and left every name out."""
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.wait_for_function(SHOWN, timeout=60_000)
    save = """async () => {
      let saved = null;
      const real = HTMLCanvasElement.prototype.toBlob;
      HTMLCanvasElement.prototype.toBlob = function (...rest) {
        const data = this.getContext('2d').getImageData(0, 0, this.width, this.height).data;
        saved = Uint32Array.from({length: data.length / 4}, (_, i) =>
          data[4 * i] | data[4 * i + 1] << 8 | data[4 * i + 2] << 16);
        return real.apply(this, rest);
      };
      const names = window.AtlasMapNames.instance;
      const before = document.querySelectorAll('.map-name-layer').length;
      const picture = window.AtlasMapViewPicture.create({document, window, state,
        currentMapView: () => state.mapCatalog.find(row => row.id === state.activeLayer),
        geometry: window.AtlasMapGeometry, projection: window.AtlasMapProjection,
        density: window.AtlasMapDensity, names: () => names});
      const withNames = await picture.save(); const lettered = saved;
      names.setEnabled(false);
      const plain = await picture.save(); const bare = saved;
      names.setEnabled(true);
      HTMLCanvasElement.prototype.toBlob = real;
      return {named: withNames.overlays, plain: plain.overlays,
        inked: lettered.reduce((sum, value, i) => sum + (value !== bare[i]), 0),
        left: document.querySelectorAll('.map-name-layer').length - before};
    }"""
    found = page.evaluate(save)
    assert "map-name-layer" in found["named"] and "map-name-layer" not in found["plain"]
    # The fixture's own sheet is 144 pixels wide.
    assert found["inked"] > 40
    assert found["left"] == 0
