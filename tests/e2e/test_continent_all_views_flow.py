"""Every map type on a continent (docs/continent-maps.md, C7).

On a Sketch world's smallest continent: every view and style in the bar's
View list draws (no blank picture, no console error), the views drawn at
world detail say so, each projection draws its sheet, the layer browser
offers every map type the world has, and nothing in the bar or the browser
is cut off. Three continent screens are held to visual baselines (Relief,
Biomes with its key, and a view at world detail with its badge); the World
map's key filters the continent's classes; the continent's own views have
keys too; a projection sheet reads the map's own cell under a click; Export
lists the continent's atlas plates.
"""
import pytest

from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world, _nothing_clipped
from tests.e2e.test_visual_baselines import compare_screen, settle

pytestmark = pytest.mark.e2e

#: Views that are rightly two or three flat colours on a small continent.
FLAT = {"style_political", "style_realms", "waterways", "sea_level_scenario", "style_ink"}


def _settled(page, view, projection="laea"):
    page.wait_for_function(
        """([view, projection]) => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.dataset.view === view
            && stage.dataset.projection === projection
            && stage.getAttribute('aria-busy') === 'false';
        }""", arg=[view, projection], timeout=120_000)


def _photograph(atlas_page, view, name):
    """A continent screen against its visual baseline: the view drawn, its
    names placed, the page settled."""
    page = atlas_page.page
    page.locator("#continent-view-select").select_option(view)
    _settled(page, view)
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.labels === 'ready'",
        timeout=120_000)
    settle(page)
    page.add_style_tag(content=(
        "#world-planet canvas, #globe-canvas, .planet-globe canvas, .globe-canvas, "
        "#globe-coords { visibility: hidden !important; }"))
    compare_screen(atlas_page, name)


def _colours(page) -> int:
    """Distinct colours on the map's canvas, sampled on a grid."""
    return page.evaluate("""() => {
      const canvas = document.getElementById('continent-canvas');
      const ctx = canvas.getContext('2d');
      const { width, height } = canvas;
      const seen = new Set();
      for (let y = 0; y < 24; y += 1) {
        for (let x = 0; x < 24; x += 1) {
          const px = ctx.getImageData(Math.floor((x + 0.5) * width / 24),
            Math.floor((y + 0.5) * height / 24), 1, 1).data;
          seen.add(`${px[0]},${px[1]},${px[2]},${px[3]}`);
        }
      }
      return seen.size;
    }""")


@pytest.mark.viewports('desktop', reason='every view on one continent; one viewport is enough')
def test_every_view_style_and_projection_draws_on_a_continent(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    _settled(page, "relief")

    # Three continent screens, before anything else is opened over them.
    _photograph(atlas_page, "relief", "continent-relief")
    _photograph(atlas_page, "biomes", "continent-biomes")
    _photograph(atlas_page, "currents", "continent-world-detail")

    info = page.evaluate(
        "async ([id, n]) => (await (await fetch(`/api/worlds/${id}/continent-map?number=${n}`)).json())",
        [WORLD_ID, number])
    views = info["views"]
    assert len(views) >= 85
    assert sum(1 for row in views if row["id"].startswith("style_")) == 8
    # The View list is grouped as on the World map.
    groups = page.evaluate("""() => [...document.querySelectorAll(
        '#continent-view-select optgroup')].map(node => node.label)""")
    assert len(groups) == len(info["groups"]) >= 5

    blank = []
    for row in views:
        page.locator("#continent-view-select").select_option(row["id"])
        _settled(page, row["id"])
        detail = page.locator("#continent-detail")
        assert detail.is_visible() == (row["detail"] == "world"), row["id"]
        if row["id"] not in FLAT and _colours(page) < 4:
            blank.append(row["id"])
    assert blank == []

    # Shown at world detail, the bar says so and nothing in it is cut off.
    page.locator("#continent-view-select").select_option("currents")
    _settled(page, "currents")
    assert page.locator("#continent-detail").is_visible()
    _nothing_clipped(page, "#continent-bar")

    # Each projection draws its sheet; back to the map's own frame.
    for projection in ("albers", "equirectangular", "orthographic"):
        page.locator("#continent-projection-select").select_option(projection)
        _settled(page, "currents", projection)
        assert _colours(page) > 4, projection
    page.locator("#continent-projection-select").select_option("laea")
    _settled(page, "currents")

    # The layer browser: every map type the world has draws on the
    # continent; the globes become a globe centred on it.
    atlas_page.open_map_library()
    for group in ("terrain", "climate", "water_air", "life_society", "cartography"):
        # The world behind settles on the group's first map meanwhile.
        atlas_page.select_map_group(group)
        page.locator("#generated-map-library .layer-btn").first.wait_for(state="attached")
        greyed = page.evaluate("""() => [...document.querySelectorAll(
            '#generated-map-library .layer-btn.continent-unavailable:not(:disabled)')]
            .map(node => node.dataset.layer)
            .filter(id => id !== 'imported_map')""")
        assert greyed == [], (group, greyed)
        _nothing_clipped(page, "#generated-map-library")
    atlas_page.select_map_group("terrain")
    page.locator('#generated-map-library .layer-btn[data-layer="globes"]').click()
    _settled(page, "relief", "orthographic")
    page.locator("#btn-close-map-library").click()

    # The World map's key filters the continent: None leaves a view the
    # World map's painters draw, and one drawn by the continent's own
    # rules, with fewer colours; All brings them back. The choice is the
    # World map's own.
    page.locator("#continent-projection-select").select_option("laea")
    _settled(page, "relief")
    for view in ("drainage_basins", "stream_order", "biomes"):
        page.locator("#continent-view-select").select_option(view)
        _settled(page, view)
        legend = page.locator("#map-layer-legend")
        if view == "drainage_basins":
            # The key lists the continent's own basins, not the world's.
            page.wait_for_function("""() => {
              const view = AtlasContinentMaps.instance.legendView();
              const shown = document.querySelectorAll('#map-layer-legend [data-map-class]');
              return Boolean(view?.dynamic?.filterCategories)
                && shown.length === view.dynamic.categories.length;
            }""", timeout=120_000)
            _settled(page, view)
        legend.locator("[data-map-class]").first.wait_for(state="attached")
        before = _colours(page)
        legend.locator('[data-map-filter-action="none"]').evaluate("node => node.click()")
        page.wait_for_function("""() => document.getElementById('continent-stage')
          .getAttribute('aria-busy') === 'false'""", timeout=120_000)
        _settled(page, view)
        assert _colours(page) < before, view
        assert page.evaluate("""view => [...dynamicMapFilter(state.mapCatalog
          .find(row => row.id === view)).selected].length""", view) == 0
        legend.locator('[data-map-filter-action="all"]').evaluate("node => node.click()")
        _settled(page, view)

    # Every view has a key, the continent's own views too: a ramp and the
    # range its tiles are drawn over, or swatches.
    for view, selector in (("temperature", ".map-property-scale"), ("natural_colour", "span > i"),
                           ("style_tolkien", "span > i")):
        page.locator("#continent-view-select").select_option(view)
        _settled(page, view)
        page.locator(f"#map-layer-legend {selector}").first.wait_for(state="visible")
    page.locator("#continent-view-select").select_option("biomes")
    _settled(page, "biomes")

    # A click on a projection sheet reads the map's own cell there. A click
    # on a name opens that name's card instead, and from Delta V15 the
    # continent's own name is drawn across its middle, so the names are
    # switched off for the reading.
    page.locator("#continent-projection-select").select_option("albers")
    _settled(page, "biomes", "albers")
    page.locator("#continent-labels-toggle").uncheck()
    _settled(page, "biomes", "albers")
    box = page.locator("#continent-canvas").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.6)
    page.locator("#cell-inspector").get_by_text("fine cell").first.wait_for(state="visible")
    # The reading lies over the bar's second row since the bar keeps its
    # controls together under the pill; it is closed as an author would.
    page.locator("#btn-close-cell-inspector").click()
    page.locator("#continent-labels-toggle").check()
    page.locator("#continent-projection-select").select_option("laea")
    _settled(page, "biomes")

    # Export > Atlas plates: the whole continent, then its realms.
    page.locator("#continent-export-button").evaluate("node => node.click()")
    page.locator('[data-continent-export="plates"]').evaluate("node => node.click()")
    plates = page.locator("#continent-plates .continent-plate")
    plates.first.wait_for(state="visible")
    assert plates.count() >= 2
    page.wait_for_function("""() => {
      const image = document.querySelector('#continent-plates .continent-plate img');
      return image?.complete && image.naturalWidth > 0; }""", timeout=180_000)
    _nothing_clipped(page, "#continent-plates")
    page.locator("[data-continent-plates-close]").evaluate("node => node.click()")

    page.locator("#continent-canvas").focus()
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.getElementById('continent-stage').hidden")
