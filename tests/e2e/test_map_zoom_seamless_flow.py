"""Zooming deep into the World map stays sharp at the screen's pixels.

The owner asked for seamless zoom with no loss of quality. Sharpen as I
zoom lays tiles of finer ground over the view (web/map-sharpen.js): this
journey zooms from the whole world to the deepest refinement in steps on a
Retina-sized page and, once the map rests at each step, checks that the
tiles cover the view and that each plate has nearly a pixel for every
device pixel it is shown at, sampled smoothly: so neither a saved cell nor
a fine one shows as a block.
"""
import pytest

pytestmark = pytest.mark.e2e

# Put the plate fraction (fx, fy) at the middle of the map at a zoom.
CENTRE = """([fx, fy, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const x = plate.left + fx * plate.width, y = plate.top + fy * plate.height;
  state.mapZoom = zoom;
  state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
  updateMapTransform();
}"""

SETTLED = """() => {
  const sharpen = window.AtlasMapSharpen?.instance;
  return Boolean(sharpen && sharpen.settled() && ['sharp', 'unavailable'].includes(sharpen.status().state)
    && !state.mapDetailPending && !state.mapDetailDebounceTimer
    && !document.querySelector('.map-sharpen-plate.is-entering'));
}"""

# Whether the tiles cover the view, how many of its pixels each plate has
# for every device pixel it is shown at, and how the browser samples them.
TILES = """() => {
  const scale = AtlasMapSharpen.instance.status().scale;
  const view = document.getElementById('map-viewport').getBoundingClientRect();
  const plates = [...document.querySelectorAll('.map-sharpen-layer .map-sharpen-plate')];
  const boxes = plates.map(plate => plate.getBoundingClientRect());
  let covered = true;
  for (let i = 0; i <= 12; i++) {
    for (let j = 0; j <= 8; j++) {
      const x = view.left + 1 + (view.width - 2) * i / 12, y = view.top + 1 + (view.height - 2) * j / 8;
      if (!boxes.some(box => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom)) covered = false;
    }
  }
  const pictures = [...document.querySelectorAll('.map-sharpen-layer image')];
  const image = document.getElementById('active-map-img');
  const catalogue = state.mapCatalog.find(row => row.id === state.activeLayer);
  const plate = AtlasMapGeometry.geoRectForImage(image, null);
  return {
    covered, scale,
    // A fine cell's width on screen, CSS pixels.
    fine: plate.width / catalogue.resolution.simulation_dimensions.width / scale,
    // The plate's own pixels across (its picture's viewBox) for each device
    // pixel the plate is shown across.
    density: plates.filter(node => Number(node.dataset.scale) === scale)
      .map(node => node.viewBox.baseVal.width / (node.getBoundingClientRect().width * devicePixelRatio)),
    sampling: [...new Set(pictures.map(picture => getComputedStyle(picture).imageRendering))],
  };
}"""


@pytest.mark.viewports('desktop', reason='one large screen is enough for the zoom')
@pytest.mark.parametrize("pixel_ratio", [2])
def test_zooming_deep_stays_sharp_at_the_screens_pixels(atlas_page, pixel_ratio):
    assert pixel_ratio == 2
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasMapSharpen?.instance", timeout=60_000)
    # On the Stretched map the sheet fills the view from 2x, so the tiles
    # must cover all of it (on Equal Earth the view also holds space).
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    atlas_page.wait_for_map_ready()
    sharpened = []
    for zoom in (3, 4, 6, 12, 24):
        # About the equator: a window keeps six of the world's cells from
        # each pole, and the fixture's cells are 7.5 degrees.
        page.evaluate(CENTRE, [0.42, 0.5, zoom])
        page.wait_for_function(SETTLED, timeout=180_000)
        state = page.evaluate("AtlasMapSharpen.instance.status()")
        if state["state"] != "sharp":
            # Only the whole world, or most of it, is not sharpened.
            assert state["reason"] == "coarse", (zoom, state)
            continue
        tiles = page.evaluate(TILES)
        sharpened.append((zoom, tiles["scale"]))
        assert tiles["covered"], (zoom, tiles)
        # Past the finest refinement (a fine cell wider than 2.5 to 5 px)
        # the plate is smooth ground magnified; until then it has nearly a
        # pixel for each of the screen's.
        assert tiles["density"], (zoom, tiles)
        if tiles["fine"] <= 6:
            assert min(tiles["density"]) > 0.6, (zoom, tiles["density"])
        assert tiles["sampling"] == ["auto"], (zoom, tiles["sampling"])
    # Every step past the first sharpened one is sharpened, more finely as
    # the zoom goes on.
    assert len(sharpened) >= 3, sharpened
    assert [scale for _zoom, scale in sharpened] == sorted(scale for _zoom, scale in sharpened)
