"""One map shell (docs/design/one-map-shell.md; the owner, 12 November 2026:
"go with one map shell").

The World map, a continent's map, a region's map and a disc world's disc
show in the same chrome: the top rail with Map layers and Find places, the
dock with Map appearance, Sculpt terrain, Export and Tools, the key and the
scale at the bottom left, zoom at the bottom right, the resolution line at
the top right. Each control stands in the same place on all four, and on a
closer map it acts on the map that is showing: zoom moves its camera, Map
layers chooses its view and lists only its own layers, Find places searches
its own names, Export opens its own exports, Split view is its Compare and
Sculpt terrain its own Sculpt. On a disc the Sculpt panel names the disc.
"""
import shutil

from e2e.map_shell import show_tasks
import pytest

from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world

pytestmark = pytest.mark.e2e

#: The shell's controls that must stand where the World map has them.
SLOTS = {
    "map layers": '.world-task-button[data-world-task="maps"]',
    "find places": "#btn-place-finder",
    "map appearance": "#map-view-menu > summary",
    "sculpt terrain": "[data-world-edit-map]",
    "export": "#btn-export-dropdown",
    "tools": "#map-tools-menu > summary",
    "zoom": "#map-viewport .zoom-controls",
    "key": "#map-layer-legend",
}


def _boxes(page):
    return page.evaluate("""slots => Object.fromEntries(Object.entries(slots).map(([name, selector]) => {
      const node = document.querySelector(selector);
      const box = node?.checkVisibility() ? node.getBoundingClientRect() : null;
      return [name, box && [Math.round(box.left), Math.round(box.bottom), Math.round(box.width)]];
    }))""", SLOTS)


def _resolution_right(page):
    return page.evaluate("""() => {
      const line = document.querySelector('#map-viewport > .map-dock-resolution');
      return line?.checkVisibility() ? Math.round(line.getBoundingClientRect().right) : null;
    }""")


def _stage_ready(page, view=None):
    page.wait_for_function("""view => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false'
        && (!view || stage.dataset.view === view);
    }""", arg=view, timeout=120_000)


def _same_places(page, world, kind):
    boxes = _boxes(page)
    for name, box in world.items():
        assert box, (kind, name, "not on the World map")
        actual = boxes[name]
        assert actual, (kind, name, "not on screen")
        # The key uses the same left and bottom anchors, with width fitted
        # to this map's own classes and controls inside the shared readout.
        if name == "key":
            readout = page.locator("#map-dock-readout").bounding_box()
            assert readout is not None
            left, _, width = actual
            assert 0 < width and left + width <= readout["x"] + readout["width"] + 2
            actual = actual[:2]
        assert all(abs(a - b) <= 2 for a, b in zip(box, actual)), (kind, name, box, boxes[name])
    # Nothing of the old bar is left.
    assert page.locator("#continent-bar").count() == 0
    # The open key shows every row it has: the roads, sea lanes and towns
    # under a relief scale were cut off below its one line.
    cut = page.evaluate("""() => {
      const key = document.getElementById('map-layer-legend');
      const foot = key.getBoundingClientRect().bottom + .5;
      return [...key.querySelectorAll('span')]
        .filter(node => !node.children.length && node.textContent.trim() && node.getClientRects().length)
        .filter(node => node.getBoundingClientRect().bottom > foot).map(node => node.textContent);
    }""")
    assert cut == [], (kind, cut)


def _acts_on_the_map(atlas_page, kind):
    """Zoom, Map layers, Find places, Export and Split view act on the map
    that is showing, not on the World map behind it."""
    page = atlas_page.page
    world_view = page.evaluate("() => state.activeLayer")
    scale = page.evaluate("() => AtlasContinentMaps.instance.camera().scale")
    page.locator("#btn-zoom-in").click()
    page.wait_for_function("s => AtlasContinentMaps.instance.camera().scale > s * 1.2", arg=scale)
    page.locator("#btn-zoom-reset").click()
    _stage_ready(page)

    # Map layers: only this map's own layers, all of them drawable here.
    atlas_page.open_map_library()
    count = page.locator("#map-view-count").inner_text()
    listed = page.evaluate("""() => [...document.querySelectorAll('#generated-map-library .layer-btn[data-layer]')]
      .map(node => node.dataset.layer)""")
    assert listed and "globes" not in listed or kind != "disc", (kind, listed)
    assert page.locator("#generated-map-library .layer-btn.continent-unavailable").count() == 0, kind
    atlas_page.select_map_group("life_society")
    page.locator('#generated-map-library .layer-btn[data-layer="biomes"]').click()
    _stage_ready(page, "biomes")
    assert page.locator("#active-map-view-title").inner_text() == "Biomes", kind
    # The World map behind keeps its own view.
    assert page.evaluate("() => state.activeLayer") in (world_view, "biomes"), kind
    page.locator("#btn-close-map-library").click()

    # Escape puts a panel over the map away before the map itself.
    for name, panel in (("Map layers", "#generated-map-library"),
                        ("World overview", "#world-context-panel")):
        page.locator("#world-task-rail").get_by_role("button", name=name, exact=True).click()
        page.locator(panel).wait_for(state="visible")
        page.keyboard.press("Escape")
        page.locator(panel).wait_for(state="hidden")
        assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()"), (kind, name)

    # Find places: this map's own names, under the rail's button.
    page.locator("#btn-place-finder").click()
    page.locator("#continent-find-input").wait_for(state="visible")
    assert not page.evaluate("() => document.getElementById('place-finder').open"), kind
    finder = page.locator("#btn-place-finder").bounding_box()
    search = page.locator("#continent-find").bounding_box()
    assert search["y"] >= finder["y"] + finder["height"] - 1, (kind, finder, search)
    finder = page.locator("#continent-find")
    grip = finder.locator(".map-panel-grip")
    grip.press("Enter")
    page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemradio', name='Bottom center', exact=True).click()
    assert finder.get_attribute("data-panel-dock") == "bottom", kind
    grip.press("Home")
    page.locator("#continent-find-input").press("Escape")
    page.locator("#continent-find").wait_for(state="hidden")

    # Export: the map's own exports, from the dock's Export.
    page.locator("#btn-export-dropdown").click()
    page.locator("#continent-export-items").wait_for(state="visible")
    assert page.locator("#export-dropdown-menu").is_hidden(), kind
    page.locator("#btn-export-dropdown").click()
    page.locator("#continent-export-items").wait_for(state="hidden")

    # Split view: the map's own Compare.
    page.locator("#map-view-menu > summary").click()
    page.locator("#btn-map-split").click()
    page.locator("#continent-swipe-grip").wait_for(state="visible")
    assert page.locator("#btn-map-split").get_attribute("aria-pressed") == "true", kind
    if page.evaluate("() => !document.getElementById('map-view-menu').open"):
        page.locator("#map-view-menu > summary").click()
    page.locator("#btn-map-split").click()
    page.locator("#continent-swipe-grip").wait_for(state="hidden")
    # The World sheet's own detail, time strip and symbols wait on the World
    # map. A disc has no other map, so its time strip plays on this one.
    for name in ("#map-detail-control", "#btn-map-hd", "#map-political-layers",
                 ".map-symbols-control", ".map-symbols-drawing-control"):
        assert page.locator(name).is_hidden(), (kind, name)
    assert page.locator("#btn-map-timeline").is_visible() == (kind == "disc"), kind
    page.locator("#map-view-menu > summary").click()

    # The world's own exports open over the map, which stays open; a disc,
    # whose world is the disc, does not offer them, nor (since 1.1.5,
    # e1c2d2250) the whole world's Sea chart poster beside them.
    page.locator("#btn-export-dropdown").click()
    world_items = page.locator('#continent-export-items [data-continent-export="world"]')
    world_exports = page.locator('#continent-export-items [data-continent-export="world"]:not([data-world-format])')
    if kind == "disc":
        assert world_items.count() == 2
        assert all(item.is_hidden() for item in world_items.all())
        page.locator("#btn-export-dropdown").click()
    else:
        world_exports.click()
        page.locator("#export-dropdown-menu").wait_for(state="visible")
        assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()"), kind
        page.keyboard.press("Escape")
        page.locator("#export-dropdown-menu").wait_for(state="hidden")
        assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()"), kind
    page.locator("#continent-export-items").wait_for(state="hidden")

    # Render Studio draws this map's own sheet, with a live preview.
    atlas_page.open_world_tool("#btn-open-render")
    sheet = page.locator("#continent-export")
    sheet.wait_for(state="visible")
    assert page.locator("#large-map-start").inner_text() == "Render this sheet", kind
    # A link in this map's dark panels wears the dock's ink, not the page's.
    link, ink = sheet.locator(".map-look-browse").evaluate("""link => {
      const probe = link.parentElement.appendChild(document.createElement('i'));
      probe.style.color = 'var(--dock-info)';
      const ink = getComputedStyle(probe).color;
      probe.remove();
      return [getComputedStyle(link).color, ink];
    }""")
    assert link == ink, (kind, link, ink)
    assert not page.evaluate("() => document.getElementById('render-studio').open"), kind
    page.wait_for_function("() => document.getElementById('large-map-preview')?.dataset.state === 'ready'",
                           timeout=120_000)
    assert page.locator("#large-map-round").count() == (1 if kind == "disc" else 0), kind
    page.locator("#large-map-style").select_option("night")
    page.wait_for_function("() => document.getElementById('large-map-preview')?.dataset.state === 'ready'"
                           " && document.getElementById('large-map-style').value === 'night'", timeout=120_000)
    page.locator("[data-large-map-close]").click()
    sheet.wait_for(state="hidden")
    assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()"), kind


def _shown_on_the_open_map(atlas_page, world_dir, number):
    """Show on map from the place finder moves the continent map that is open
    when the place lies on it; the World map behind keeps its camera."""
    from world import continents as cn
    from world.continent_features import frame_cell
    from world.lore_map import build_lore_overlay
    from world.document_lock import DocumentBusy
    from browser_helpers import wait_until
    page = atlas_page.page
    frame = next(row for row in cn.analyse(str(world_dir))["continents"]
                 if row["number"] == number)["frames"]["standard"].frame
    overlay = wait_until(lambda: build_lore_overlay(str(world_dir), prepare=False),
                         'the saved places after the map opens', timeout=20, ignore=(DocumentBusy,))
    towns = [f for f in overlay["features"]
             if f.get("category") in ("capitals", "cities", "settlements", "ports")
             and frame_cell(frame, float(f["lat"]), float(f["lon"])) is not None]
    if not towns:
        return
    world_zoom = page.evaluate("() => state.mapZoom")
    before = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    page.locator("#btn-place-finder").click()
    page.locator("#continent-find-world").click()
    page.locator("#place-finder[open]").wait_for(state="visible")
    page.locator("#finder-query").fill(towns[0]["name"])
    row = page.locator("#finder-results .finder-place").filter(
        has=page.get_by_text(towns[0]["name"], exact=True)).first
    row.wait_for(state="visible", timeout=30_000)
    row.locator('[data-place-action="map"]').click()
    page.wait_for_function("""before => {
      const camera = AtlasContinentMaps.instance.camera();
      return camera && (camera.cx !== before.cx || camera.scale !== before.scale);
    }""", arg=before)
    assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()")
    assert page.evaluate("() => state.mapZoom") == world_zoom
    # The way back to the results stands in the rail until it is taken; the
    # rail's own places are measured without it.
    page.locator("#finder-return").click()
    page.locator("#finder-close").click()
    page.locator("#finder-return").wait_for(state="hidden")


@pytest.fixture(autouse=True)
def shell_worlds(atlas_server, isolated_library):
    """Own only the worlds added by this journey, after the browser closes."""
    from conftest import _stop_active_jobs
    from world.manager import rebuild_index

    worlds = atlas_server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    yield
    leaked = _stop_active_jobs()
    with atlas_server.request_lifecycle.quiesce():
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path)
        rebuild_index()
    if leaked:
        pytest.fail(f'This journey left active jobs (cancelled them): {leaked}', pytrace=False)


@pytest.mark.viewports('desktop', reason='the four maps are the point; one viewport is enough')
@pytest.mark.merge_on_demand
def test_world_continent_region_and_disc_share_one_map_shell(atlas_page):
    _journey(atlas_page)


def _journey(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    smallest = min(rows, key=lambda c: c["frames"]["standard"].frame.w * c["frames"]["standard"].frame.h)
    number = smallest["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    frame = smallest["frames"]["standard"].frame
    region = rm.create_region(str(world_dir), {"kind": "centre", "lat": frame.lat0, "lon": frame.lon0,
                                               "width": 30, "height": 30, "unit": "mi"}, "Shell region")["id"]
    rg.generate(str(world_dir), region, "standard")
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()

    show_tasks(page)
    world = _boxes(page)
    world_right = _resolution_right(page)
    assert all(world.values()), world

    # A continent: the World's controls where they were, acting on it.
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    _stage_ready(page)
    _same_places(page, world, "continent")
    assert _resolution_right(page) == world_right
    assert page.locator("#continent-scope").is_visible()
    assert page.locator("#continent-cells").is_visible()
    _acts_on_the_map(atlas_page, "continent")
    _shown_on_the_open_map(atlas_page, world_dir, number)

    # A region, the same.
    assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", region)
    _stage_ready(page)
    _same_places(page, world, "region")
    assert _resolution_right(page) == world_right
    _acts_on_the_map(atlas_page, "region")
    page.locator("#continent-scope-world").click()
    page.wait_for_function("() => !AtlasContinentMaps.instance.isOpen()")
    # The World map's own states come back.
    assert page.locator("#btn-map-split").get_attribute("aria-pressed") == "false"
    assert page.locator("#continent-scope").is_hidden()

    # A disc world, built from Create.
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A disc world").first.click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    page.locator("#btn-region-find").click()
    card = page.locator("#region-candidates .region-candidate")
    card.first.wait_for(state="visible", timeout=600_000)
    card.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.disc", timeout=600_000)
    _stage_ready(page)
    # The build's card under the map is put away, as the map stands when
    # the disc is opened from the Library.
    if page.locator("#btn-dock-dismiss").is_visible():
        page.locator("#btn-dock-dismiss").click()
        page.locator("#generation-dock").wait_for(state="hidden")
    show_tasks(page)
    _same_places(page, world, "disc")
    assert page.locator("#continent-scope-world").is_hidden()
    assert page.locator("#btn-map-minimap").is_hidden()
    _acts_on_the_map(atlas_page, "disc")

    # Sculpt terrain is the disc's own Sculpt, in the disc's words.
    page.locator("[data-world-edit-map]").click()
    panel = page.locator("#continent-sculpt")
    panel.wait_for(state="visible")
    grip = panel.locator(".map-panel-grip")
    grip.press("Enter")
    page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemradio', name='Right', exact=True).click()
    assert panel.get_attribute("data-panel-dock") == "right"
    grip.press("Home")
    assert page.locator("#continent-sculpt-title").inner_text() == "Sculpt the disc"
    panel.locator('[data-sculpt-tool="reterrace"]').click()
    terrace = panel.locator('#continent-sculpt-terrace-pass')
    assert terrace.inner_text() == "Stage whole-map pass"
    assert terrace.get_attribute("data-tip") == "Queue this terrace tool for the entire map."
    words = panel.inner_text().lower()
    assert "region" not in words and "world’s edit" not in words and "equator" not in words, words
    page.locator("[data-world-edit-map]").click()
    panel.wait_for(state="hidden")
