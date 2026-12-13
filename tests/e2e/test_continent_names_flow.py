"""A continent map's names, cards, Find and Focus (docs/continent-maps.md,
C6 in the C10 viewer).

On a Sketch world whose smallest continent with a road between two of its
towns is generated, the continent is
opened from World › Tools › Continents. Its names come in tile by tile and
never touch at two zooms, and the names shown at the first zoom are still
shown at the second. A click on a peak opens its card with its measured
figures; a town's card offers Plan this settlement and Write a scene here.
Find flies to a name and opens its card. Focus on a region frames it and
opens its summary; Esc leaves the focus, then the continent.
"""
from pathlib import Path

import pytest
from tests.e2e.map_shell import tick, FIND

pytestmark = pytest.mark.e2e

WORLD_ID = "world_continent_names_journey"
WORLD_NAME = "Continent Names Journey"
#: Kinds whose names leave once their subject is many screens wide.
LEAVING = {"continent", "realm", "sea"}


def _build_world():
    """A Sketch world with its smallest continent that holds a road between
    two of its own towns generated; the generation job itself is
    test_continent_map_flow.py's."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=11,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rows = list_continents(str(world_dir))["continents"]
    smallest = min((row for row in rows if _roads_on(world_dir, row["bounds"]["label"])),
                   key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    if smallest["status"] != "generated":
        generate(str(world_dir), smallest["number"])
    rebuild_index()
    return world_dir, smallest["number"]


def _roads_on(world_dir, label):
    """How many of the world's roads join two towns on landmass ``label``.
    A Sketch world's smallest continent can hold a single town, with no
    road and no town card worth reading (seed 11 since generator epoch 99)."""
    import json
    import numpy as np
    with np.load(world_dir / "world_data.npz") as data:
        landmass = data["landmass_id"]
    network = json.loads((world_dir / "transport_source.json").read_text())["settlement"]
    places = network["route_places"]

    def on(place):
        row, col = places.get(place) or (-1, -1)
        return row >= 0 and int(landmass[row, col]) == label

    return sum(1 for ends in network["road_ends"] if all(on(end) for end in ends))


def _names_settled(page):
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && !stage.dataset.flying
        && stage.dataset.labels === 'ready' && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)


def _drawn(page):
    return page.evaluate("() => AtlasContinentMaps.instance.labelsDrawn()")


def _no_two_touch(drawn):
    """No box of one name overlaps a box of another."""
    clashes = []
    for index, first in enumerate(drawn):
        for second in drawn[index + 1:]:
            for a in first["boxes"]:
                for b in second["boxes"]:
                    if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                        clashes.append((first["text"], second["text"]))
    assert clashes == []


def _nothing_clipped(page, selector):
    clipped = page.evaluate("""selector => [...document.querySelectorAll(
        `${selector} button, ${selector} label, ${selector} dd, ${selector} h3, ${selector} a`)]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1
        || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""", selector)
    assert clipped == []


def _click_label(page, label):
    """Click a drawn name where it is drawn: on its mark, if it has one."""
    box = page.locator("#continent-canvas").bounding_box()
    target = label["boxes"][-1]
    page.mouse.click(box["x"] + (target[0] + target[2]) / 2, box["y"] + (target[1] + target[3]) / 2)


def _read(page, path):
    return page.evaluate("async url => (await fetch(url)).json()", path)


@pytest.mark.viewports('desktop', reason='one continent, read by name; one viewport is enough')
def test_a_continents_names_are_drawn_opened_found_and_focused(atlas_page):
    page = atlas_page.page
    _world_dir, number = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    base = f"/api/worlds/{WORLD_ID}/continents/{number}"

    # Open it from Tools › Continents: the names come in with the tiles.
    atlas_page.open_world_tool("#btn-continents")
    page.locator(f'#continents-panel .continent-card[data-continent="{number}"] '
                 '[data-continent-action="open"]').click()
    _names_settled(page)
    assert page.locator("#continent-labels-toggle").evaluate("node => node.checked")
    _nothing_clipped(page, "#continent-scope")

    # Two zooms: names never touch, and those of the first stay at the second.
    for _ in range(2):
        page.locator("#btn-zoom-in").click()
    _names_settled(page)
    first_zoom = int(page.locator("#continent-stage").get_attribute("data-label-zoom"))
    first = _drawn(page)
    assert len(first) >= 3
    _no_two_touch(first)
    for _ in range(2):
        page.locator("#btn-zoom-in").click()
    _names_settled(page)
    second_zoom = int(page.locator("#continent-stage").get_attribute("data-label-zoom"))
    assert second_zoom > first_zoom
    second = _drawn(page)
    _no_two_touch(second)
    # The camera zooms about the middle, so names near it are still on screen.
    width = page.locator("#continent-canvas").bounding_box()["width"]
    height = page.locator("#continent-canvas").bounding_box()["height"]
    middle = [label for label in first if label["kind"] not in LEAVING
              and all(abs((b[0] + b[2]) / 2 - width / 2) < width / 8
                      and abs((b[1] + b[3]) / 2 - height / 2) < height / 8 for b in label["boxes"])]
    assert {label["id"] for label in middle} <= {label["id"] for label in second}

    # The Labels switch hides them; on again, they are back.
    tick(page, "#continent-labels-toggle", False)
    page.wait_for_function("() => AtlasContinentMaps.instance.labelsDrawn().length === 0")
    tick(page, "#continent-labels-toggle", True)
    page.wait_for_function("() => AtlasContinentMaps.instance.labelsDrawn().length > 0")

    # A peak: fly near it, click its mark, read its card.
    peaks = _read(page, f"{base}/features?kind=peak")["features"]
    assert peaks
    peak = peaks[0]
    page.evaluate("([x, y]) => AtlasContinentMaps.instance.flyTo(x, y, 1e6)", peak["at"])
    _names_settled(page)
    drawn = _drawn(page)
    shown = [label for label in drawn if label["kind"] == "peak"]
    assert shown, "no peak is named at the deepest zoom near the highest peak"
    label = next((row for row in shown if row["feature"] == peak["id"]), shown[0])
    _click_label(page, label)
    card = page.locator("#continent-dossier")
    page.wait_for_function("id => document.getElementById('continent-dossier').dataset.feature === id",
                           arg=label["feature"])
    text = card.inner_text()
    assert card.get_attribute("data-kind") == "peak" and label["text"] in text
    assert "Height" in text and "Prominence" in text and "Temperature" in text
    _nothing_clipped(page, "#continent-dossier")
    page.locator("#continent-dossier [data-continent-close]").click()
    page.wait_for_function("() => document.getElementById('continent-dossier').hidden")

    # A town's card offers the city builder and Scene Studio.
    town = next(row for row in _read(page, f"{base}/features?kind=place")["places"]
                if row["class"] in ("capital", "city", "town"))
    page.evaluate("id => AtlasContinentMaps.instance.openCard(id)", town["id"])
    page.wait_for_function("id => document.getElementById('continent-dossier').dataset.feature === id",
                           arg=town["id"])
    assert card.locator('[data-place-action="city"]').get_attribute("href").startswith(
        "/city-builder.html?")
    assert card.locator('[data-place-action="write-scene"]').is_visible()
    assert not card.locator('[data-place-action="journey-to"]').count()
    _nothing_clipped(page, "#continent-dossier")

    # Find: a forest or valley by name; the camera flies to it, its card opens.
    named = _read(page, f"{base}/features")["features"]
    wanted = next(row for row in named if row["kind"] in ("valley", "forest", "marsh", "subregion"))
    # Find places searches the open map's own names.
    page.locator(FIND).click()
    page.locator("#continent-find-input").fill(wanted["name"])
    result = page.locator(f'#continent-find-results [data-continent-feature="{wanted["id"]}"]')
    result.wait_for(state="visible")
    _nothing_clipped(page, "#continent-find-results")
    result.click()
    _names_settled(page)
    assert page.locator("#continent-find-results").is_hidden()
    page.wait_for_function("id => document.getElementById('continent-dossier').dataset.feature === id",
                           arg=wanted["id"])
    camera = page.evaluate("AtlasContinentMaps.instance.camera()")
    assert abs(camera["cx"] / camera["frame"]["width"] - wanted["at"][0]) < 0.01
    assert abs(camera["cy"] / camera["frame"]["height"] - wanted["at"][1]) < 0.01

    # Focus: a region framed and its summary beside it; Esc leaves it.
    region = next(row for row in named if row["kind"] == "region")
    before = page.evaluate("AtlasContinentMaps.instance.camera()")
    page.evaluate("id => AtlasContinentMaps.instance.openCard(id)", region["id"])
    page.locator("#continent-dossier [data-continent-focus]").click()
    focus = page.locator("#continent-focus")
    focus.wait_for(state="visible")
    _names_settled(page)
    assert page.locator("#continent-stage").get_attribute("data-focus") == region["id"]
    assert page.locator("#continent-dossier").is_hidden()
    sections = focus.locator("[data-focus-section]")
    assert [sections.nth(i).get_attribute("data-focus-section") for i in range(sections.count())] == [
        "climate", "water", "ground", "life", "peoples"]
    assert region["name"] in focus.locator("h3").inner_text()
    assert focus.locator("[data-continent-map-type]").count() >= 3
    summary = _read(page, f"{base}/focus?id={region['id']}")
    x0, y0, x1, y1 = summary["frame"]["bbox"]
    framed = page.evaluate("AtlasContinentMaps.instance.camera()")
    assert framed["scale"] != before["scale"] or framed["cx"] != before["cx"]
    assert y0 <= framed["cy"] / framed["frame"]["height"] <= y1
    _nothing_clipped(page, "#continent-focus")
    # A map type that answers the climate question switches the view.
    focus.locator('[data-focus-section="climate"] [data-continent-map-type]').first.click()
    page.wait_for_function(
        "() => AtlasContinentMaps.instance.current().view !== 'relief'")

    page.locator("#continent-canvas").focus()
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.getElementById('continent-focus').hidden"
                           " && !document.getElementById('continent-stage').dataset.focus")
    assert page.evaluate("AtlasContinentMaps.instance.isOpen()")
    _names_settled(page)
    back = page.evaluate("AtlasContinentMaps.instance.camera()")
    assert abs(back["scale"] - before["scale"]) < 1e-6 * before["scale"]
    # Esc again: back to the world.
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.getElementById('continent-stage').hidden")
    assert not page.evaluate("AtlasContinentMaps.instance.isOpen()")


@pytest.mark.viewports('desktop', reason='one generated ring checks the catalog reload and both lettering layers')
def test_ring_name_background_survives_reload_and_changes_the_continent(atlas_page):
    from playwright.sync_api import expect
    from tests.e2e.test_map_names_flow import SHOWN
    from world.config import PlanetConfig
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.flat_closer import sheet_for
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.planar_grid import measuring
    from world.ringworld import settings

    world = atlas_page.server.world_dir.parent / "world_ring_lettering"
    ring = settings({"flat_width_km": 6000, "flat_height_km": 3000, "ring_rim_height_m": 0})
    build(PlanetConfig(**ring, width=180, height=90, seed=11, out_dir=str(world)))
    ensure_manifest(str(world), world_id=world.name, name="Ring lettering", seed=11, project_status="completed")
    record_revision(str(world), kind="generate", label="Ring",
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    with measuring(sheet_for(str(world))):
        number = list_continents(str(world))["continents"][0]["number"]
        generate(str(world), number, workers=1)
    rebuild_index()

    page = atlas_page.page
    background = page.locator("#map-name-background")
    opacity = page.locator("#map-name-opacity")
    plates = page.locator("#map-name-layer .map-name-background")

    def open_names():
        page.locator("#map-view-menu > summary").click()
        if page.locator("#map-name-style").get_attribute("open") is None:
            page.locator("#map-name-style > summary").click()

    def open_ring():
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world.name}"]').click()
        atlas_page.wait_for_map_ready()
        page.wait_for_function(SHOWN)
        open_names()

    open_ring()
    background.select_option("on")
    # The control is disabled until PATCH and the following /maps read finish.
    expect(opacity).to_be_enabled()
    expect(background).to_have_value("on")
    expect(plates.first).to_have_attribute("fill-opacity", "0.35")
    opacity.press("ArrowRight")
    expect(opacity).to_be_enabled()
    expect(plates.first).to_have_attribute("fill-opacity", "0.4")

    open_ring()
    expect(background).to_have_value("on")
    expect(opacity).to_have_value("40")
    expect(plates.first).to_have_attribute("fill-opacity", "0.4")
    background.select_option("off")
    expect(background).to_be_enabled()
    expect(background).to_have_value("off")
    expect(opacity).to_be_disabled()
    expect(plates).to_have_count(0)
    page.wait_for_function(SHOWN)

    page.locator("#map-view-menu > summary").click()
    atlas_page.open_world_tool("#btn-continents")
    page.locator(f'#continents-panel .continent-card[data-continent="{number}"] '
                 '[data-continent-action="open"]').click()
    _names_settled(page)
    assert _drawn(page)
    open_names()
    # At rest the names are painted directly on the ground canvas. Observe
    # a fresh text pass on each change, including the pass without plates.
    page.evaluate("""() => {
      const ctx = document.getElementById('continent-canvas').getContext('2d');
      const {fill, fillText} = ctx;
      document.addEventListener('cartovox:map-name-style', () => {
        window.namePaint = {letters: 0, plates: 0};
      }, true);
      ctx.fill = function (...args) {
        if (window.namePaint && Math.abs(this.globalAlpha - 0.4) < 0.001) window.namePaint.plates++;
        return fill.apply(this, args);
      };
      ctx.fillText = function (...args) {
        if (window.namePaint) window.namePaint.letters++;
        return fillText.apply(this, args);
      };
    }""")
    for choice in ("on", "off"):
        background.select_option(choice)
        expect(background).to_be_enabled()
        expect(background).to_have_value(choice)
        page.wait_for_function("() => window.namePaint?.letters > 0")
        assert page.evaluate("window.namePaint.plates > 0") == (choice == "on")


@pytest.mark.viewports('desktop', reason='one generated world, continent and region share a saved name style')
def test_map_name_style_is_searchable_and_applies_to_each_map(atlas_page):
    from playwright.sync_api import expect
    from tests.e2e.test_map_names_flow import SHOWN
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    page = atlas_page.page
    world, number = _build_world()
    city = next(place for place in catalogue(str(world), number)["places"]
                if place["class"] in {"capital", "city", "town"})
    region = create_region(str(world), {
        "kind": "centre", "lat": city["lat"], "lon": city["lon"],
        "width": 50, "height": 50, "unit": "mi",
    }, "Lettering test region")["id"]
    generate(str(world), region, "standard")

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    page.wait_for_function(SHOWN, timeout=60_000)
    ground = page.locator("#active-map-img").get_attribute("src")
    before = page.locator("#map-name-layer .map-name").evaluate_all(
        """nodes => Object.fromEntries(nodes.map(node => [node.dataset.name,
          Number(node.getAttribute('font-size'))]))""")

    page.keyboard.press("ControlOrMeta+k")
    palette = page.locator(".cmdk-input")
    palette.fill("text size")
    page.locator(".cmdk-row").filter(has_text="Map names").click()
    expect(page.locator("#map-name-style")).to_have_attribute("open", "")
    size = page.locator("#map-name-size")
    size.focus()
    size.press("Home")
    expect(size).to_have_value("75")
    expect(size).to_be_enabled()
    size.press("End")
    expect(size).to_have_value("200")
    font = page.locator("#map-name-font")
    font.select_option("sans")
    page.locator("#map-name-outline").select_option("none")
    background = page.locator("#map-name-background")
    background.select_option("on")
    opacity = page.locator("#map-name-opacity")
    expect(opacity).to_be_enabled()
    opacity.press("Home")
    expect(opacity).to_be_enabled()
    opacity.press("ArrowRight")

    group = page.locator("#map-name-layer .map-name").first
    expect(group).to_have_attribute("font-family", "Archivo, sans-serif")
    expect(group).to_have_attribute("stroke-width", "0.000")
    expect(group.locator(".map-name-background").first).to_have_attribute("fill-opacity", "0.05")
    after = page.locator("#map-name-layer .map-name").evaluate_all(
        """nodes => Object.fromEntries(nodes.map(node => [node.dataset.name,
          Number(node.getAttribute('font-size'))]))""")
    common = set(before) & set(after)
    assert common
    # A name is set smaller to fit the line the projection draws (3eaeb9b53,
    # 1.2), so at double size a name whose line has no room for it stops
    # short of double (this world's lake L5: 13 -> 21.5). Every name grows,
    # none past double, and most double exactly.
    assert all(before[key] < after[key] <= before[key] * 2 + .005 for key in common)
    doubled = [key for key in common if after[key] == pytest.approx(before[key] * 2, abs=.005)]
    assert len(doubled) * 2 > len(common), (before, after)
    expect(page.locator("#active-map-img")).to_have_attribute("src", ground)

    # Observe the text operations on the close-map canvas, including when it
    # letters into an offscreen stamp. Canvas has no text nodes to inspect.
    page.evaluate("""() => {
      const proto = CanvasRenderingContext2D.prototype;
      const originals = {fillText: proto.fillText, strokeText: proto.strokeText};
      window.testNamePaint = [];
      for (const [method, original] of Object.entries(originals)) {
        proto[method] = function (...args) {
          if (this.font.includes('Archivo')) window.testNamePaint.push([method, this.font]);
          return original.apply(this, args);
        };
      }
      window.restoreNamePaint = () => Object.assign(proto, originals);
    }""")
    page.locator("#map-view-menu > summary").click()
    try:
        atlas_page.open_world_tool("#btn-continents")
        page.locator(f'#continents-panel .continent-card[data-continent="{number}"] '
                     '[data-continent-action="open"]').click()
        _names_settled(page)
        assert _drawn(page)
        _no_two_touch(_drawn(page))
        _assert_plain_names_without_outline(page)

        page.evaluate("() => { window.testNamePaint.length = 0; }")
        page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", region)
        _names_settled(page)
        assert _drawn(page)
        _assert_plain_names_without_outline(page)
        page.locator("#map-view-menu > summary").click()
        if page.locator("#map-name-style").get_attribute("open") is None:
            page.locator("#map-name-style > summary").click()
        expect(font).to_have_value("sans")
        expect(size).to_have_value("200")
        expect(opacity).to_have_value("5")
    finally:
        page.evaluate("() => window.restoreNamePaint()")

    saved = _read(page, f"/api/worlds/{WORLD_ID}/presentation")["map_names"]
    assert saved == {"scale": 200, "font": "sans", "outline": "none", "background": "on", "opacity": 5}


def _assert_plain_names_without_outline(page):
    paints = page.evaluate("() => window.testNamePaint")
    assert paints
    # Geographic name stamps use an explicit weight. The canvas also draws
    # independent text such as the grid, which uses a different font string.
    name_paints = [method for method, font in paints if font.startswith(("500 ", "600 "))]
    assert name_paints and set(name_paints) == {"fillText"}


@pytest.mark.viewports('desktop', reason='one world build checks marks in all three map scopes')
def test_roads_and_settlement_symbols_are_readable_from_the_map(atlas_page):
    from playwright.sync_api import expect
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    page = atlas_page.page
    world, number = _build_world()
    town = next(place for place in catalogue(str(world), number)['places']
                if place['class'] in {'capital', 'city', 'town'})
    region = create_region(str(world), {
        'kind': 'centre', 'lat': town['lat'], 'lon': town['lon'],
        'width': 90, 'height': 90, 'unit': 'mi',
    }, 'Map marks region')['id']
    generate(str(world), region, 'standard')

    atlas_page.reload()
    page.get_by_role('button', name=f'Open {WORLD_NAME}', exact=True).click()
    atlas_page.wait_for_map_ready()
    page.wait_for_function("state.loreMapData?.worldId === state.activeWorldId")

    readout = page.locator('#map-mouse-coords')
    inspector = page.locator('#cell-inspector-title')

    def key_contains(symbol):
        toggle = page.locator('#btn-map-legend')
        expect(toggle).to_be_visible()
        if toggle.get_attribute('aria-expanded') == 'true':
            toggle.click()
        expect(toggle).to_have_text('Key')
        toggle.click()
        expect(page.locator(f'#map-layer-legend [data-map-symbol="{symbol}"]').first).to_be_visible()

    # The Settlement sheet draws the same saved roads as the World overlay.
    road = page.evaluate("""state.loreMapData.routes.filter(route => route.category === 'roads')
      .sort((a, b) => b.length_km - a.length_km)[0]""")
    segment = max(road['segments'], key=len)
    lon, lat = segment[len(segment) // 2]
    page.evaluate("([lat, lon]) => focusWorldMapCoordinate(lat, lon, 'civilization', false)", [lat, lon])
    page.wait_for_function("state.activeLayer === 'civilization' && state.mapZoom > 1")
    atlas_page.wait_for_map_ready()

    def world_point(lat, lon):
        return page.evaluate("""([lat, lon]) => AtlasMapGeometry.latLonToPoint(
          AtlasMapGeometry.geoRectForImage(document.querySelector('#active-map-img'),
            state.mapCatalog.find(row => row.id === state.activeLayer).geo_frame), lat, lon)""", [lat, lon])

    at = world_point(lat, lon)
    page.mouse.move(at['x'], at['y'])
    expect(readout).to_contain_text(road['name'])
    page.mouse.click(at['x'], at['y'])
    expect(inspector).to_contain_text(road['name'])
    page.locator('#btn-close-cell-inspector').click()
    key_contains('line')

    capital = page.evaluate("state.loreMapData.features.find(place => place.sheet_mark === 'capital')")
    page.evaluate("([lat, lon]) => focusWorldMapCoordinate(lat, lon, 'civilization', false)",
                  [capital['lat'], capital['lon']])
    atlas_page.wait_for_map_ready()
    at = world_point(capital['lat'], capital['lon'])
    page.mouse.move(at['x'], at['y'])
    expect(readout).to_contain_text(capital['name'])
    page.mouse.click(at['x'], at['y'])
    expect(page.locator('#lore-feature-name')).to_have_text(capital['name'])
    page.locator('#btn-close-lore-feature').click()

    # Political overlays use a star and the same live route reading.
    page.evaluate("([lat, lon]) => focusWorldMapCoordinate(lat, lon, 'realms', false)", [lat, lon])
    page.wait_for_function("state.activeLayer === 'realms'")
    atlas_page.wait_for_map_ready()
    key_contains('capital-star')
    at = world_point(lat, lon)
    page.mouse.move(at['x'], at['y'])
    expect(readout).to_contain_text(road['name'])

    world_path = f'/api/worlds/{WORLD_ID}'
    for scope in ('continent', 'region'):
        if scope == 'continent':
            page.evaluate("number => AtlasContinentMaps.instance.openContinent(number)", number)
            routes = _read(page, f'{world_path}/continent-overlays?number={number}')['settled']['routes']
            route = next(route for route in routes if route['category'] == 'roads')
            name = route['name']
        else:
            page.evaluate("id => AtlasContinentMaps.instance.openRegion(id, 'standard')", region)
            roads = _read(page, f'{world_path}/region-maps/{region}/roads?level=standard')['roads']
            route = max(roads, key=lambda row: row['length_km'])
            name = ' to '.join(route['endpoint_names'])

        _names_settled(page)
        place = next(label for label in _drawn(page) if label['place'])
        bounds = page.locator('#continent-canvas').bounding_box()
        x1, y1, x2, y2 = place['boxes'][-1]
        page.mouse.move(bounds['x'] + (x1 + x2) / 2, bounds['y'] + (y1 + y2) / 2)
        expect(readout).to_contain_text(place['text'])
        _click_label(page, place)
        expect(page.locator('#continent-dossier')).to_have_attribute('data-feature', place['place'])
        page.locator('#continent-dossier [data-continent-close]').click()

        page.evaluate("([x, y]) => AtlasContinentMaps.instance.flyTo(x, y, 1e6)",
                      route['path'][len(route['path']) // 2])
        _names_settled(page)
        bounds = page.locator('#continent-canvas').bounding_box()
        x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
        page.mouse.move(x, y)
        expect(readout).to_contain_text(name)
        page.mouse.click(x, y)
        expect(inspector).to_contain_text(name)
        page.locator('#btn-close-cell-inspector').click()
        key_contains('line')

        if scope == 'continent':
            from e2e.map_shell import choose

            # A projection sheet that has room for a place's name and mark:
            # since the frame took in nearby islands (eea953498, 774ffa2bb)
            # the continent's own name can crowd its one capital off the
            # equirectangular sheet, so the next projection is read too.
            for projection in ('equirectangular', 'albers'):
                geometry = _read(page, f'{world_path}/continent-tile?number={number}'
                                 f'&kind=projection-geometry&projection={projection}&symbols=1')
                if geometry['places']:
                    break
            assert geometry['places'], 'a projected sheet shows a place mark'
            choose(page, '#continent-projection-select', projection)
            page.locator('#btn-zoom-reset').click()
            expect(page.locator('#continent-stage')).to_have_attribute('data-projection', projection)
            expect(page.locator('#continent-stage')).to_have_attribute('aria-busy', 'false', timeout=60_000)
            page.wait_for_function('Boolean(AtlasContinentMaps.instance.viewCentre())')
            projected = min(geometry['places'], key=lambda mark: abs(mark['x'] - .5) + abs(mark['y'] - .5))
            page.wait_for_function('Boolean(AtlasContinentMaps.instance.sheetBox())')
            sheet = page.evaluate('AtlasContinentMaps.instance.sheetBox()')
            bounds = page.locator('#continent-canvas').bounding_box()
            x = bounds['x'] + sheet['x'] + projected['x'] * sheet['width']
            y = bounds['y'] + sheet['y'] + projected['y'] * sheet['height']
            page.mouse.move(x, y)
            expect(readout).to_contain_text(projected['name'])
            page.mouse.click(x, y)
            expect(page.locator('#continent-dossier')).to_have_attribute('data-feature', projected['id'])
            page.locator('#continent-dossier [data-continent-close]').click()


@pytest.mark.viewports("desktop", "minimum", reason="label tile coverage changes with the map window")
def test_continent_names_recover_from_a_save_conflict(atlas_page):
    page = atlas_page.page
    _world_dir, number = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    requests = []

    def conflict(route):
        requests.append(route.request.url)
        if len(requests) == 1:
            route.fulfill(status=409, json={"error": "Saving"})
        else:
            route.continue_()

    page.route(f"**/continents/{number}/labels?*", conflict)
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    _names_settled(page)
    assert requests.count(requests[0]) == 2
    assert _drawn(page)
    atlas_page.failures.console_errors.remove("Failed to load resource: the server responded with a status of 409 (Conflict)")
