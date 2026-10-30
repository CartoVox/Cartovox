"""Every map type on a continent (docs/continent-maps.md, C7).

On a Sketch world's smallest continent: every view and style in the bar's
View list draws (no blank picture, no console error), the views drawn at
world detail say so, each projection draws its sheet, the layer browser
offers every map type the world has, and nothing in the bar or the browser
is cut off.
"""
import pytest

from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world, _nothing_clipped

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

    page.locator("#continent-canvas").focus()
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.getElementById('continent-stage').hidden")
