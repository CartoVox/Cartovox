"""A continent map, from World › Tools to its fine cells and back
(docs/continent-maps.md, C10).

On a Sketch world, Tools › Continents lists the continents; the smallest
with a road between two of its towns is generated as a job, opened in the
World map's shell with "World · <name>" in its bar, switched between views
from the bar and from the layer browser (natural colour and biomes among
them since phase C5; a view the continent cannot draw yet is greyed out),
read cell by cell into the inspector, and left with Esc for the world
exactly as it was.
"""
from pathlib import Path

import re
import pytest
from tests.e2e.map_shell import choose, choose_view, close_on_top

pytestmark = pytest.mark.e2e

WORLD_ID = "world_continent_map_journey"
WORLD_NAME = "Continent Map Journey"


def _build_world():
    import dataclasses
    from e2e.prebuilt import build_world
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
    rebuild_index()
    return world_dir


def _roads_on(world_dir, label):
    """How many of the world's roads join two towns on landmass ``label``.
    A Sketch world's smallest continent can hold a single town, with no
    road to lay (seed 11 since generator epoch 99)."""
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


def _nothing_clipped(page, selector):
    """No text cut off in the controls and labels under ``selector``."""
    clipped = page.evaluate("""selector => [...document.querySelectorAll(
        `${selector} button, ${selector} label, ${selector} dd, ${selector} strong`)]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1
        || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""", selector)
    assert clipped == []


def _drawn(page, view):
    page.wait_for_function(
        """view => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.dataset.view === view
            && stage.getAttribute('aria-busy') === 'false';
        }""", arg=view, timeout=60_000)


@pytest.mark.viewports('desktop', reason='a real continent build is the point; one viewport is enough')
def test_a_continent_is_generated_opened_read_and_left_for_the_world(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    world_view = page.evaluate("() => JSON.stringify([state.mapZoom, state.mapPan, state.activeLayer])")

    # Tools › Continents lists every continent with its size and estimate.
    atlas_page.open_world_tool("#btn-continents")
    cards = page.locator("#continents-panel .continent-card")
    cards.first.wait_for(state="visible", timeout=120_000)
    listing = page.evaluate(
        "async id => (await (await fetch(`/api/worlds/${id}/continents`)).json()).continents",
        WORLD_ID)
    assert cards.count() == len(listing) >= 2
    # The smallest continent with a road between two of its towns.
    smallest = min((row for row in listing if _roads_on(world_dir, row["bounds"]["label"])),
                   key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    number = smallest["number"]
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    assert card.locator(".continent-card-status").get_attribute("data-status") == "not_generated"
    assert "Estimate" in card.inner_text() and smallest["name"] in card.inner_text()
    assert card.locator('[data-continent-action="generate"]').get_attribute("data-tip")
    cost = smallest["levels"]["standard"]["cost"]
    # The estimate ends with the memory free *now* (d58cf8a99, 1.2), read
    # again when the card draws: 17.3 GiB in the listing can be 17.4 by then.
    def steady(text):
        return re.sub(r"\d+(?:[.,]\d+)? GiB free now", "GiB free now", text)
    assert steady(cost["text" if cost["fits"] else "error"]) in steady(card.inner_text())
    _nothing_clipped(page, "#continents-panel")

    # Generate runs as a job: the card says it is building and offers no
    # second Generate meanwhile; then it turns generated and offers Open.
    card.locator('[data-continent-action="generate"]').click()
    card.locator('.continent-card-status[data-status="building"]').wait_for(timeout=30_000)
    assert card.locator('[data-continent-action="generate"]').count() == 0
    card.locator('.continent-card-status[data-status="generated"]').wait_for(timeout=600_000)
    assert (world_dir / "continents" / str(number) / "standard").is_dir()
    assert "On disk" in card.inner_text()
    for control in card.locator("button, select, option").all():
        assert control.evaluate("el => AtlasUiHints.instance.explanationFor(el).trim()")

    # Open: the World map's busy card while it is read, then the continent
    # in the World map's shell, "World · <name>".
    held = []
    page.route(f"**/continent-map?number={number}", lambda route: held.append(route))
    card.locator('[data-continent-action="open"]').click()
    page.locator("#map-loading-state:not(.hidden)").wait_for(timeout=10_000)
    assert "Opening the continent map" in page.locator("#map-loading-state").inner_text()
    held[0].continue_()
    page.unroute(f"**/continent-map?number={number}")
    _drawn(page, "relief")
    assert page.locator("#map-loading-state").is_hidden()
    assert page.locator("#continents-panel").is_hidden()
    current = page.locator('#continent-scope [aria-current=page]')
    assert current.inner_text() == smallest["name"]
    assert current.evaluate('el => el.tabIndex') == -1
    assert page.locator("#continent-scope-world").is_visible()
    _nothing_clipped(page, "#continent-scope")

    # Its own borders and roads, laid on the fine ground when it was built
    # (C6), drawn in place of the world's; the Roads and Borders switches
    # hide them.
    overlays = page.evaluate(
        "async ([id, n]) => (await (await fetch(`/api/worlds/${id}/continent-overlays?number=${n}`)).json())",
        [WORLD_ID, number])
    settled = overlays["settled"]
    assert settled["borders"]["realm"] and overlays["borders"] == []
    assert settled["routes"], "the continent's roads are laid on its fine ground"
    assert all(len(route["path"]) >= 2 for route in settled["routes"])
    page.wait_for_function(
        "() => Number(document.getElementById('continent-stage').dataset.routesDrawn) > 0")
    assert int(page.locator("#continent-stage").get_attribute("data-routes")) == len(settled["routes"])
    assert int(page.locator("#continent-stage").get_attribute("data-borders-drawn")) > 0
    # Map appearance › Borders and places holds the map's own switches.
    page.locator("#map-view-menu > summary").click()
    page.locator("#continent-overlay-layers .continent-overlays > summary").click()
    roads = page.locator('#continent-overlay-layers input[data-overlay="roads"]')
    roads.uncheck()
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.routesDrawn === '0'")
    roads.check()
    page.locator('#continent-overlay-layers input[data-overlay="borders"]').uncheck()
    page.wait_for_function(
        """() => document.getElementById('continent-stage').dataset.bordersDrawn === '0'
          && Number(document.getElementById('continent-stage').dataset.routesDrawn) > 0""")
    page.locator('#continent-overlay-layers input[data-overlay="borders"]').check()
    page.locator("#map-view-menu > summary").click()

    # The year's temperature, then a season of it (Map layers' Season).
    choose_view(page, "temperature")
    _drawn(page, "temperature")
    choose(page, "#continent-season-select", "midwinter")
    page.wait_for_function(
        "() => AtlasContinentMaps.instance.current()?.season === 'midwinter'")
    _drawn(page, "temperature")

    # The layer browser chooses too; every map type draws on the continent
    # since C7 (test_continent_all_views_flow.py goes through them all).
    atlas_page.open_map_library()
    globes = page.locator('#generated-map-library .layer-btn[data-layer="globes"]')
    globes.wait_for(state="attached")
    assert "continent-unavailable" not in (globes.get_attribute("class") or "")
    # The surface and life the tiles keep (C5) draw: natural colour, biomes.
    atlas_page.select_map_group("terrain")
    natural = page.locator('#generated-map-library .layer-btn[data-layer="natural_colour"]')
    assert "continent-unavailable" not in (natural.get_attribute("class") or "")
    natural.click()
    _drawn(page, "natural_colour")
    atlas_page.select_map_group("life_society")
    biomes = page.locator('#generated-map-library .layer-btn[data-layer="biomes"]')
    assert "continent-unavailable" not in (biomes.get_attribute("class") or "")
    biomes.click()
    _drawn(page, "biomes")
    atlas_page.select_map_group("climate")
    page.locator('#generated-map-library .layer-btn[data-layer="koppen"]').click()
    _drawn(page, "koppen")
    page.locator("#btn-close-map-library").click()

    # Zoom in past the first level; deeper tiles come in.
    for _ in range(3):
        page.locator("#btn-zoom-in").click()
    page.wait_for_function(
        "() => Number(document.getElementById('continent-stage').dataset.level) > 0")
    _drawn(page, "koppen")

    # A click reads the fine cell, and the world cell it lies in: on open
    # ground near the middle, since a click on a name opens its card.
    box = page.locator("#continent-canvas").bounding_box()
    spot = page.evaluate("""([width, height]) => {
      const boxes = AtlasContinentMaps.instance.labelsDrawn().flatMap(label => label.boxes);
      const clear = (x, y) => boxes.every(([x0, y0, x1, y1]) =>
        x < x0 - 24 || x > x1 + 24 || y < y0 - 24 || y > y1 + 24);
      for (let ring = 0; ring < 12; ring += 1) {
        for (let k = 0; k < 8; k += 1) {
          const x = width / 2 + Math.cos(k * Math.PI / 4) * ring * 30;
          const y = height / 2 + Math.sin(k * Math.PI / 4) * ring * 30;
          if (clear(x, y)) return [x, y];
        }
      }
      return [width / 2, height / 2];
    }""", [box["width"], box["height"]])
    page.mouse.dblclick(box["x"] + spot[0], box["y"] + spot[1])
    page.wait_for_function(
        "() => document.getElementById('cell-inspector-body')?.dataset.continentCell")
    # A double-click selects twice; its hint is said once.
    assert page.locator("#map-mouse-coords").inner_text().count("Double-click to open") <= 1
    reading = page.locator("#cell-inspector-body").inner_text()
    assert "Height" in reading and "Temperature" in reading
    assert "world cell it lies in" in reading.lower()

    # Esc: back to the world exactly where it was. The first Esc clears the
    # place the double-click selected (a click selects, a double-click opens).
    page.locator("#continent-canvas").focus()
    page.keyboard.press("Escape")
    # The second puts away the place's reading, which lies over the map.
    page.keyboard.press("Escape")
    page.locator("#cell-inspector-body").wait_for(state="hidden")
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.getElementById('continent-stage').hidden")
    assert not page.evaluate("AtlasContinentMaps.instance.isOpen()")
    assert page.locator("#active-map-img").is_visible()
    assert page.evaluate(
        "() => JSON.stringify([state.mapZoom, state.mapPan, state.activeLayer])") == world_view
    assert not page.locator("#generated-map-library .continent-unavailable").count()

    # The finished continent's notice belongs to the map. In Create › Deep Time
    # its "Open the map" read as Deep Time's own result and took the author
    # back to this continent (YouTube stream, 54:11).
    atlas_page.open_workspace("create", "history")
    page.wait_for_function(
        "() => document.getElementById('generation-dock').classList.contains('hidden')")


@pytest.mark.viewports('desktop', reason='one layout is enough for a camera check')
def test_closeup_previews_the_world_or_zooms_the_closer_map(atlas_page):
    """The map says what the next click will do and acts on the open scope."""
    from playwright.sync_api import expect
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    page = atlas_page.page
    tool = page.locator("#btn-region-lens")
    readout = page.locator("#map-mouse-coords")
    world_dir = _build_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    world_view = page.evaluate("() => JSON.stringify([state.mapZoom, state.mapPan, state.activeLayer])")
    atlas_page.open_world_tool("#btn-continents")
    page.locator("#continents-panel .continent-card").first.wait_for(state="visible", timeout=120_000)
    listing = page.evaluate(
        "async id => (await (await fetch(`/api/worlds/${id}/continents`)).json()).continents", WORLD_ID)
    number = min((row for row in listing if _roads_on(world_dir, row["bounds"]["label"])),
                 key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))["number"]
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    if card.locator('[data-continent-action="generate"]').count():
        card.locator('[data-continent-action="generate"]').click()
    card.locator('.continent-card-status[data-status="generated"]').wait_for(timeout=600_000)
    card.locator('[data-continent-action="open"]').click()
    _drawn(page, "relief")
    page.locator("#btn-zoom-in").click()
    _drawn(page, "relief")

    def arm_with_keyboard():
        if not tool.is_visible():
            page.locator("#map-tools-menu > summary").press("Enter")
        tool.press("Enter")

    def zoom_to_spot(x_fraction, y_fraction, *, keyboard=False):
        if keyboard:
            arm_with_keyboard()
        else:
            atlas_page.open_world_tool("#btn-region-lens")
        expect(tool).to_have_text("Zoom to a spot")
        expect(tool).to_have_attribute("aria-controls", "continent-stage")
        expect(readout).to_have_text("Click the map to zoom to that spot")
        canvas = page.locator("#continent-canvas")
        expect(canvas).to_have_css("cursor", "zoom-in")
        if keyboard:
            expect(canvas).to_be_focused()
            expect(canvas).to_have_attribute("aria-description", "Use the arrow keys to pan. Press Enter to zoom to the centre of the map.")
            canvas.press("ArrowLeft")
        box = canvas.bounding_box()
        x, y = box["x"] + box["width"] * x_fraction, box["y"] + box["height"] * y_fraction
        clicked = page.evaluate("([x, y]) => AtlasContinentMaps.instance.placeAt(x, y)", [x, y])
        scale = page.evaluate("AtlasContinentMaps.instance.camera().scale")
        if keyboard:
            canvas.press("Enter")
        else:
            page.mouse.click(x, y)
        page.wait_for_function(
            "() => !document.getElementById('continent-stage').hasAttribute('data-flying')")
        centre = page.evaluate("""() => {
          const r = document.getElementById('continent-canvas').getBoundingClientRect();
          return AtlasContinentMaps.instance.placeAt(r.left + r.width / 2, r.top + r.height / 2);
        }""")
        assert page.evaluate("AtlasContinentMaps.instance.isOpen()")
        # A second zoom on the continent can reach its scale limit.
        assert page.evaluate("AtlasContinentMaps.instance.camera().scale") > (scale if keyboard else scale * 2)
        assert centre["lat"] == pytest.approx(clicked["lat"], abs=0.03)
        assert centre["lon"] == pytest.approx(clicked["lon"], abs=0.05)
        expect(page.locator("#region-explorer")).to_be_hidden()
        expect(tool).to_have_attribute("aria-pressed", "false")

    page.evaluate("window.atlasAppSettings.set({appearance:{language:'fr'}})")
    expect(tool).to_have_text("Zoomer sur un point")
    page.evaluate("window.atlasAppSettings.set({appearance:{language:'en'}})")
    expect(tool).to_have_text("Zoom to a spot")
    zoom_to_spot(0.6, 0.55)
    zoom_to_spot(0.5, 0.5, keyboard=True)
    town = next(row for row in catalogue(str(world_dir), number)["places"]
                if row["class"] in {"capital", "city", "town"})
    region = create_region(str(world_dir), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                           "width": 50, "height": 50, "unit": "mi"}, "Zoom region")["id"]
    generate(str(world_dir), region, "standard")

    # An armed click belongs to this map, even when switching to another local map.
    atlas_page.open_world_tool("#btn-region-lens")
    page.evaluate("region => AtlasContinentMaps.instance.openRegion(region, 'standard')", region)
    _drawn(page, "relief")
    expect(tool).to_have_attribute("aria-pressed", "false")
    zoom_to_spot(0.5, 0.5, keyboard=True)

    # Returning to the World restores its camera and Area preview tool.
    atlas_page.open_world_tool("#btn-region-lens")
    page.locator("#continent-scope-world").click()
    page.wait_for_function("() => document.getElementById('continent-stage').hidden")
    assert not page.evaluate("state.regionLensArmed")
    assert page.evaluate(
        "() => JSON.stringify([state.mapZoom, state.mapPan, state.activeLayer])") == world_view
    expect(page.locator("#region-explorer")).to_be_hidden()
    arm_with_keyboard()
    expect(page.locator("#keyboard-map-surface")).to_be_focused()
    expect(tool).to_have_text("Preview area")
    expect(tool).to_have_attribute("aria-controls", "region-explorer")
    expect(readout).to_have_text("Click the map to preview an area")
    page.locator("#keyboard-map-surface").press("Enter")
    expect(page.locator("#region-explorer")).to_be_visible()
    page.wait_for_function("state.activeRegion !== null")
    assert page.evaluate(
        "() => JSON.stringify([state.mapZoom, state.mapPan, state.activeLayer])") == world_view


@pytest.mark.viewports("desktop", "compact", reason="the dock moves Tools on compact maps")
def test_tools_shows_the_way_back_after_close(atlas_page):
    from playwright.sync_api import expect
    from tests.e2e.test_continent_names_flow import _build_world as named_world, WORLD_NAME as NAMED_WORLD
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number = named_world()
    town = next(row for row in catalogue(str(world_dir), number)["places"]
                if row["class"] in {"capital", "city", "town"})
    region = create_region(str(world_dir), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                           "width": 50, "height": 50, "unit": "mi"}, "Tools reentry")["id"]
    generate(str(world_dir), region, "standard")

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {NAMED_WORLD}", exact=True).click()
    atlas_page.wait_for_map_ready()
    trigger = page.locator("#map-tools-menu > summary")
    cue = page.locator("#map-tools-menu.is-reopen-cued > summary")
    # Climate adjusts the whole planet, so it is World-map only; Weather year
    # works at every scale and shares the same Tools reopen cue.
    panel = page.locator("#weather-year-panel")
    for scope in ("world", "continent", "region"):
        if scope == "continent":
            page.evaluate("number => AtlasContinentMaps.instance.openContinent(number)", number)
        elif scope == "region":
            page.evaluate("region => AtlasContinentMaps.instance.openRegion(region, 'standard')", region)
        if scope != "world":
            _drawn(page, "relief")
        capture = """() => AtlasContinentMaps.instance.isOpen()
          ? AtlasContinentMaps.instance.captureMap() : [state.mapZoom, state.mapPan, state.activeLayer]"""
        before = page.evaluate(capture)
        trigger.click()
        trigger.click()
        expect(cue).to_be_visible()
        trigger.click()
        expect(cue).to_have_count(0)
        page.locator("#btn-weather-year").click()
        expect(panel).to_be_visible()
        page.locator("#btn-close-weather-year").click()
        expect(panel).to_be_hidden()
        expect(cue).to_be_visible()
        assert page.evaluate(capture) == before


@pytest.mark.viewports('desktop', reason='one zoomed continent and one built region exercise the shared Tools menu')
def test_tools_use_the_open_continent_and_region(atlas_page):
    from playwright.sync_api import expect
    from tests.e2e.test_continent_names_flow import _build_world as named_world, WORLD_NAME as NAMED_WORLD
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number = named_world()
    town = next(row for row in catalogue(str(world_dir), number)["places"]
                if row["class"] in {"capital", "city", "town"})
    region = create_region(str(world_dir), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                           "width": 50, "height": 50, "unit": "mi"}, "Tools region")["id"]
    generate(str(world_dir), region, "standard")

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {NAMED_WORLD}", exact=True).click()
    atlas_page.wait_for_map_ready()

    for scope in ("continent", "region"):
        page.evaluate("""([kind, number, region]) => kind === 'region'
          ? AtlasContinentMaps.instance.openRegion(region, 'standard')
          : AtlasContinentMaps.instance.openContinent(number)""", [scope, number, region])
        _drawn(page, "relief")
        page.locator('#btn-zoom-in').click()
        _drawn(page, "relief")
        local = page.evaluate("AtlasContinentMaps.instance.captureMap()")
        world = page.evaluate("JSON.stringify([state.activeLayer, state.mapZoom, state.mapPan])")

        def stayed():
            assert page.evaluate("AtlasContinentMaps.instance.captureMap()") == local
            assert page.evaluate("JSON.stringify([state.activeLayer, state.mapZoom, state.mapPan])") == world

        # Each of the existing compatible tools opens on the closer map.
        for trigger, panel, close in [
            ('btn-lore-overlay', 'lore-overlay-panel', '#btn-close-lore-overlay'),
            ('btn-deposits', 'deposits-panel', '#btn-close-deposits'),
            ('btn-world-facts', 'world-facts-panel', '#btn-close-world-facts'),
            ('btn-continents', 'continents-panel', '#btn-close-continents'),
            ('btn-open-render', 'continent-export', '#continent-export [data-large-map-close]'),
            ('btn-regions', 'regions-panel', '#btn-close-regions'),
            ('btn-erosion-lab', 'erosion-lab-panel', '#btn-close-erosion-lab'),
            ('btn-coast-lab', 'coast-lab-panel', '#btn-close-coast-lab'),
            ('btn-weather-year', 'weather-year-panel', '#btn-close-weather-year'),
            ('btn-cataclysm-lab', 'cataclysm-lab-panel', '#btn-close-cataclysm-lab'),
            ('btn-name-forge', 'name-forge', '#name-forge [data-panel-close]'),
            ('btn-contagion-map', 'travel-contagion', '#travel-contagion [data-panel-close]'),
            ('btn-trade-flows', 'trade-flows', '#trade-flows [data-panel-close]'),
            ('btn-nations', 'nations-panel', '#btn-close-nations'),
            ('btn-planet-advisor', 'planet-advisor-panel', '#btn-close-planet-advisor'),
        ]:
            atlas_page.open_world_tool(f"#{trigger}")
            expect(page.locator(f"#{panel}")).to_be_visible(timeout=60_000)
            stayed()
            close_on_top(page, close)
        atlas_page.open_world_tool('#btn-map-measure')
        expect(page.locator('#btn-map-measure')).to_have_attribute('aria-pressed', 'true')
        page.keyboard.press('Escape')
        stayed()
        atlas_page.open_world_tool('#btn-region-lens')
        page.keyboard.press('Escape')
        stayed()

        # The first corner and Escape both belong to this map.
        atlas_page.open_world_tool('#btn-atlas-rectangle')
        canvas = page.locator('#continent-canvas')
        box = canvas.bounding_box()
        px, py = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.click(px, py)
        expect(page.locator('#btn-atlas-rectangle')).to_contain_text('Choose opposite atlas corner')
        page.keyboard.press('Escape')
        stayed()

        atlas_page.open_world_tool('#btn-climate-explain')
        with page.expect_response(lambda reply: f'/{scope}-cell?' in reply.url, timeout=90_000):
            page.mouse.click(px, py)
        expect(page.locator('#cell-why')).to_contain_text('Why is the climate here?', timeout=90_000)
        expect(page.locator('#cell-inspector-body')).to_contain_text('world climate model')
        page.keyboard.press('Escape')
        page.locator('#btn-close-cell-inspector').click()
        stayed()

        atlas_page.open_world_tool('#btn-add-hotspot')
        page.mouse.click(px, py)
        expect(page.locator('#hotspot-label')).to_be_visible(timeout=60_000)
        page.locator('#btn-close-lore-feature').click()
        stayed()

        atlas_page.open_world_tool('#btn-saved-child-maps')
        expect(page.locator('#map-working-maps')).to_contain_text('Working maps in this view')
        page.locator('#map-working-maps [data-working-maps-close]').click()
        stayed()

        with page.expect_response(lambda reply: f'/{scope}-weather?' in reply.url
                                  and 'kind=night' in reply.url, timeout=90_000):
            atlas_page.open_world_tool('#btn-day-night')
        page.locator('#sky-observatory [data-panel-close]').click()
        stayed()

        with page.expect_request(lambda request: '/voxels?' in request.url
                                 and all(key + '=' in request.url for key in ('span', 'lat', 'lon')),
                                 timeout=90_000):
            atlas_page.open_world_tool('#btn-open-voxels')
        page.locator('#voxel-close').click()
        stayed()

        atlas_page.open_world_tool('#btn-report-map')
        expect(page.locator('#report-modal')).to_be_visible()
        expect(page.locator('#report-place')).to_contain_text(local['name'])
        page.locator('[data-report-section="screenshot"]').check()
        page.locator('#btn-report-shot-capture').click()
        assert page.locator('#report-shot-canvas').evaluate("""canvas =>
          Math.abs(canvas.width / canvas.height -
            document.getElementById('continent-canvas').width /
            document.getElementById('continent-canvas').height) < .02
          && canvas.getContext('2d').getImageData(0, 0, 1, 1).data[3] > 0""")
        page.locator('#btn-close-report').click()
        stayed()

        # Climate includes whole-planet rain and warmth. The explanation
        # and Weather year above still belong to the open map.
        page.locator('#map-tools-menu > summary').click()
        expect(page.locator('#btn-climate-lab')).to_be_disabled()
        expect(page.locator('#btn-climate-lab')).to_have_attribute(
            'aria-description', 'Open the World map to adjust the whole planet’s climate.')
        expect(page.locator('#btn-turn-world')).to_be_disabled()
        expect(page.locator('#btn-turn-world')).to_have_attribute(
            'aria-description', 'Open the World map to turn the planet.')
        page.locator('#map-tools-menu > summary').click()
        stayed()

    page.locator('#continent-canvas').press('Escape')
    expect(page.locator('#continent-stage')).to_be_hidden()
    atlas_page.open_world_tool('#btn-climate-lab')
    expect(page.locator('#climate-lab-panel')).to_be_visible()
    page.locator('#btn-close-climate-lab').click()
