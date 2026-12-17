"""Sheet appearance survives both catalogue refreshes and reopening the world."""
import hashlib
import time

import pytest
from playwright.sync_api import expect

from tests.e2e.test_continent_map_flow import _drawn
from tests.e2e.test_continent_zoom_seamless_flow import SETTLED

pytestmark = pytest.mark.e2e


def _sheet(atlas_page, kind):
    from world.colour_ramps import save
    from world.config import PlanetConfig
    from world.continent_gazetteer import catalogue
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.flat_closer import sheet_for
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.planar_grid import measuring
    from world.region_generation import generate as generate_region, level_fields
    from world.region_maps import create_region
    from world.ringworld import settings

    world = atlas_page.server.world_dir.parent / f"world_colours_{kind}"
    options = dict(flat_width_km=6000, flat_height_km=3000, world_shape="flat")
    if kind == "ring":
        options = settings({**options, "ring_rim_height_m": 0})
    # Keep visible rivers even on this small sheet.
    build(PlanetConfig(**options, width=180, height=90, seed=11, out_dir=str(world),
                       river_convergence_min=0.0, river_threshold_km2=1000, river_min_mean_discharge_m3s=0.0))
    ensure_manifest(str(world), world_id=world.name, name=kind, seed=11, project_status="completed")
    record_revision(str(world), kind="generate", label=kind,
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    with measuring(sheet_for(str(world))):
        number = list_continents(str(world))["continents"][0]["number"]
        generate(str(world), number, workers=1)
        # A port, so the region's frame holds a shore for Shallows to show:
        # the first town can sit far inland (all land on some builds).
        town = next(row for row in catalogue(str(world), number)["places"]
                    if row["class"] in {"capital", "city", "town"} and row["port"]
                    and abs(row["lat"]) < 60)
        region = create_region(str(world), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                                            "width": 500, "height": 500, "unit": "km"}, "Harbour")["id"]
        generate_region(str(world), region, "standard", workers=1)
        land = level_fields(str(world), region, "standard", ["land"], step=0)["land"] > 0
        assert 0.05 < land.mean() < 0.95, ("the region must show sea and land", kind, land.mean())
    save(str(world), [{"kind": "realms", "name": "Orchard", "id": "orchard", "colours": ["#e30046", "#1ee995"]}])
    rebuild_index()
    return world, number, region


def _open(atlas_page, world):
    # Since c9c847b47 (FK-6) the window reopens the last closer map with its
    # world; this journey reads each sheet's appearance on the whole map.
    atlas_page.page.evaluate("sessionStorage.removeItem('cartovox.lastSubmap')")
    atlas_page.reload()
    atlas_page.page.locator(f'#archive-grid button.card-media-open[data-world-id="{world.name}"]').click()
    atlas_page.wait_for_map_ready()


@pytest.mark.viewports("desktop", "minimum", reason="appearance and the gallery must fit both menu layouts")
@pytest.mark.parametrize("kind", ["ring", "flat"])
def test_sheet_appearance(atlas_page, kind, monkeypatch):
    from world import region_maps
    # As in the location journey, draw a small real region for the browser.
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, "standard", 200)
    page = atlas_page.page
    world, number, region = _sheet(atlas_page, kind)
    _open(atlas_page, world)
    closer = False
    menu = page.locator("#map-view-menu")

    def panel(show=True):
        if (menu.get_attribute("open") is not None) != show:
            menu.locator(":scope > summary").click()

    def pixels():
        if closer:
            page.wait_for_function(SETTLED, timeout=120000)
        else:
            atlas_page.wait_for_map_ready()
        selector = "#continent-canvas" if closer else "#active-map-img"
        return hashlib.sha256(page.locator(selector).first.evaluate("""async el => {
            if (el.decode) await el.decode();
            const c = document.createElement('canvas');
            c.width = 480; c.height = 240;
            c.getContext('2d').drawImage(el, 0, 0, c.width, c.height);
            return c.toDataURL();
        }""").encode()).digest()

    def change(control, choice, gallery=False):
        panel()
        locator = page.locator("#" + control)
        before = pixels()
        with page.expect_response(lambda r: r.request.method == "PATCH" and r.url.endswith("/presentation")) as saved:
            if gallery:
                page.locator('[data-look-gallery-for="map-style-select"]').click()
                page.locator(f'#map-style-select-gallery [data-look="{choice}"]').click()
            elif control == "btn-map-rivers":
                locator.click()
            else:
                locator.select_option(choice)
        assert saved.value.ok
        expect(locator).to_be_enabled(timeout=60000)
        if control == "btn-map-rivers":
            expect(locator).to_have_attribute("aria-pressed", choice)
        else:
            expect(locator).to_have_value(choice)
        # A repaint lands after the save answers; give it the time a tile
        # rebuild takes on a loaded machine before calling it unchanged.
        deadline = time.monotonic() + 30
        while before == pixels() and time.monotonic() < deadline:
            page.wait_for_timeout(500)
        assert before != pixels(), (kind, control, choice)

    def check(style, shallows, rivers, palette):
        panel()
        expect(page.locator("#map-style-select")).to_have_value(style)
        expect(page.locator("#map-shallows-select")).to_have_value(shallows)
        expect(page.locator("#btn-map-rivers")).to_have_attribute("aria-pressed", rivers)
        expect(page.locator("#map-realm-palette-select")).to_have_value(palette)
        planet = page.locator("#map-planet-palette-select")
        if closer:
            expect(planet).to_be_hidden()
            expect(page.locator("#map-meridian-control")).to_be_hidden()
        else:
            expect(planet).to_be_visible()
            expect(planet).to_have_value("red_leaf")
        panel(False)

    change("map-style-select", "dusk")
    change("map-style-select", "parchment", gallery=True)
    change("map-planet-palette-select", "red_leaf")
    change("map-shallows-select", "ripples")
    change("btn-map-rivers", "false")
    panel(False)
    page.evaluate("selectMapView('flat_realms')")
    change("map-realm-palette-select", "orchard")

    _open(atlas_page, world)
    check("parchment", "ripples", "false", "orchard")
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    closer = True
    _drawn(page, "relief")
    check("parchment", "ripples", "false", "orchard")
    change("map-style-select", "dusk")
    change("map-style-select", "natural", gallery=True)
    change("map-shallows-select", "flat")
    change("btn-map-rivers", "true")
    panel(False)
    page.evaluate("AtlasContinentMaps.instance.setView('realms')")
    _drawn(page, "realms")
    change("map-realm-palette-select", "")

    _open(atlas_page, world)
    page.evaluate("id => AtlasContinentMaps.instance.openRegion(id, 'standard')", region)
    _drawn(page, "relief")
    check("natural", "flat", "true", "")
    change("map-style-select", "dusk", gallery=True)
    change("map-shallows-select", "ripples")
    change("btn-map-rivers", "false")
    panel(False)
    page.evaluate("AtlasContinentMaps.instance.setView('realms')")
    _drawn(page, "realms")
    change("map-realm-palette-select", "orchard")
    _open(atlas_page, world)
    closer = False
    check("dusk", "ripples", "false", "orchard")
