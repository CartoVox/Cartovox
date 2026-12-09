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

from tests.e2e.feature_baselines import compare_feature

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
    // The plates' own widths: at most web/map-sharpen.js MAX_PIXELS.
    widths: plates.filter(node => Number(node.dataset.scale) === scale)
      .map(node => node.viewBox.baseVal.width),
    // Plates asked for in parts (each drawn alone, those on screen).
    parts: plates.filter(node => Number(node.dataset.scale) === scale && node.dataset.part).length,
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
    # Specify the regional solver whose refinement plates this test measures.
    page.locator('#map-detail-select').select_option('original')
    page.locator('#map-view-menu > summary').click()
    atlas_page.wait_for_map_ready()
    sharpened = []
    parted = []
    for zoom in (3, 4, 6, 12, 24, 48):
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
            # A plate wider than the widest drawn whole (2,048 px: a 32x
            # tile on this small world's 7.5-degree cells) comes in parts,
            # so none has fewer.
            assert all(density > 0.6 for density in tiles["density"]), (zoom, tiles)
        if tiles["parts"]:
            parted.append(zoom)
        assert tiles["sampling"] == ["auto"], (zoom, tiles["sampling"])
    # Every step past the first sharpened one is sharpened, more finely as
    # the zoom goes on.
    assert len(sharpened) >= 3, sharpened
    assert [scale for _zoom, scale in sharpened] == sorted(scale for _zoom, scale in sharpened)
    # Deep in, the plates came in parts.
    assert parted, sharpened


# The viewport tiles over the view: whether they cover it, how many of
# their own pixels each has for every device pixel it is shown at, and the
# flow arrows' ink they carry (world/map_tile_views.py).
VIEW_TILES = """() => {
  const view = document.getElementById('map-viewport').getBoundingClientRect();
  const tiles = [...document.querySelectorAll('.map-sharp-layer .map-sharp-tile')];
  const boxes = tiles.map(tile => tile.getBoundingClientRect());
  let covered = true;
  for (let i = 0; i <= 12; i++) {
    for (let j = 0; j <= 8; j++) {
      const x = view.left + 2 + (view.width - 4) * i / 12, y = view.top + 2 + (view.height - 4) * j / 8;
      if (!boxes.some(box => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom)) covered = false;
    }
  }
  const catalogue = state.mapCatalog.find(row => row.id === state.activeLayer);
  return {
    covered, count: tiles.length,
    maxZoom: AtlasMapWorkspace.maxZoomFor(catalogue, state.mapStreetZoom),
    density: boxes.map(box => 512 / (box.width * devicePixelRatio)),
    arrows: document.querySelectorAll('.map-sharp-layer path[data-geography="winds"], '
      + '.map-sharp-layer path[data-geography="currents"]').length,
  };
}"""

TILES_SETTLED = """() => Boolean(!state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile'))"""


@pytest.mark.viewports('desktop', reason='one large screen is enough for the zoom')
def test_a_political_map_and_the_planets_flow_stay_sharp_zoomed_deep(atlas_page):
    import shutil

    import numpy as np

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    # The fixture saves no seasonal winds: this journey's copy gets a
    # midwinter (the library is laid out afresh for every journey).
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    with np.load(world / "world_data.npz", allow_pickle=False) as data:
        fields = {name: data[name] for name in data.files}
    rows, columns = (size // 2 for size in fields["elevation"].shape)
    yy, xx = np.mgrid[:rows, :columns]
    fields["season_midwinter_pressure"] = (10 * np.sin(yy / 3.0)).astype(np.float16)
    fields["season_midwinter_wind_u"] = (6 * np.cos(yy / 3.0)).astype(np.float16)
    fields["season_midwinter_wind_v"] = (2 * np.sin(xx / 4.0)).astype(np.float16)
    # Annual currents and SST are on the saved world grid, unlike the
    # intentionally coarser seasonal wind fields above.
    yy, xx = np.mgrid[:fields["land"].shape[0], :fields["land"].shape[1]]
    fields["sst_anomaly"] = (2 * np.sin(yy / 6.0)).astype(np.float16)
    fields["current_u"] = (0.45 * np.cos(yy / 10.0)).astype(np.float16)
    fields["current_v"] = (0.30 * np.cos(xx / 8.0)).astype(np.float16)
    np.savez_compressed(world / "world_data.npz", **fields)
    shutil.copyfile(world / "01_relief.png", world / "15_winds_1_midwinter.png")
    shutil.copyfile(world / "01_relief.png", world / "11_ocean_currents.png")
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    tiled = page.evaluate("""() => state.mapCatalog
      .filter(row => row.available && row.resolution?.tiles).map(row => row.id)""")
    assert {"realms", "wind_midwinter", "currents"} <= set(tiled), tiled
    for view in ("realms", "wind_midwinter", "currents"):
        page.evaluate("id => selectMapView(id)", view)
        page.wait_for_function("id => state.activeLayer === id", arg=view)
        atlas_page.wait_for_map_ready()
        zooms = (8,) if view == "currents" else (3, 8, 32)
        for zoom in zooms:
            page.evaluate(CENTRE, [0.82 if view == "currents" else 0.42, 0.5, zoom])
            page.wait_for_function(TILES_SETTLED, timeout=120_000)
            tiles = page.evaluate(VIEW_TILES)
            # Drawn as tiles to the World map's deepest zoom, not a picture
            # magnified past 6x.
            assert tiles["maxZoom"] >= 64, (view, tiles)
            assert tiles["covered"], (view, zoom, tiles)
            # Each tile has about a pixel, or more, for every device pixel.
            assert min(tiles["density"]) > 0.6, (view, zoom, tiles["density"])
            if view != "realms":
                assert tiles["arrows"] > 0, (view, zoom, tiles)
                if zoom == 8:
                    name = "world-tiled-currents" if view == "currents" else "world-tiled-winds"
                    compare_feature(atlas_page, name, locator=page.locator("#map-viewport"))


@pytest.mark.viewports('desktop', reason='one large screen is enough for the zoom')
def test_a_style_sheet_is_drawn_again_at_the_screens_pixels_zoomed_in(atlas_page):
    """A sheet drawn in a cartographer's style is drawn at its own density;
    zoomed in, the window on screen is drawn again in the style at the
    screen's pixels, and the World map's names letter it."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasMapSharpen?.instance", timeout=60_000)
    styled = page.evaluate("""() => state.mapCatalog
      .filter(row => row.available && String(row.id).startsWith('style_')).map(row => row.id)""")
    assert styled, "the fixture draws at least one style"
    # On the Stretched map, as the first journey: the plates lie flat.
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    view = "style_ink" if "style_ink" in styled else styled[0]
    page.evaluate("id => selectMapView(id)", view)
    page.wait_for_function("id => state.activeLayer === id", arg=view, timeout=30_000)
    atlas_page.wait_for_map_ready()
    page.evaluate(CENTRE, [0.42, 0.5, 4])
    page.wait_for_function(SETTLED, timeout=180_000)
    state = page.evaluate("AtlasMapSharpen.instance.status()")
    assert state["state"] == "sharp" and state["source"] == "style", state
    tiles = page.evaluate(TILES)
    assert tiles["covered"], tiles
    assert min(tiles["density"]) > 0.6, tiles["density"]
    page.wait_for_function("""() => document.getElementById('map-resolution-summary')
      .textContent.startsWith('Redrawn for your screen')""", timeout=30_000)


# A sampler over a scripted zoom: every 100 ms, the zoom, the finest ground
# under the view's middle (its own pixels for each device pixel it is shown
# at), how many plates and parts are on screen and whether any ground
# covers the middle at all.
SAMPLER = """() => {
  window.__seamless = [];
  const centre = (fx, fy, zoom) => {
    const image = document.getElementById('active-map-img');
    const stage = document.getElementById('map-container');
    const plate = AtlasMapGeometry.geoRectInLayout(image, null);
    const x = plate.left + fx * plate.width, y = plate.top + fy * plate.height;
    state.mapZoom = zoom;
    state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
    updateMapTransform();
  };
  const sample = () => {
    const view = document.getElementById('map-viewport').getBoundingClientRect();
    const cx = view.left + view.width * 0.5, cy = view.top + view.height * 0.5;
    let density = null;
    for (const node of document.querySelectorAll('.map-sharpen-layer .map-sharpen-plate, .map-sharp-layer .map-sharp-tile')) {
      const r = node.getBoundingClientRect();
      if (cx < r.left || cx > r.right || cy < r.top || cy > r.bottom) continue;
      const across = node.viewBox?.baseVal?.width || 512;
      const d = across / (r.width * devicePixelRatio);
      if (density === null || d > density) density = d;
    }
    const image = document.getElementById('active-map-img');
    const sheet = image.getBoundingClientRect();
    const sheetDensity = image.naturalWidth / (sheet.width * devicePixelRatio);
    const status = window.AtlasMapSharpen?.instance?.status();
    window.__seamless.push({ zoom: state.mapZoom, density, sheet: sheetDensity,
      plates: document.querySelectorAll('.map-sharpen-layer .map-sharpen-plate').length,
      parts: document.querySelectorAll('.map-sharpen-layer .map-sharpen-plate[data-part]').length,
      state: status?.state, reason: status?.reason,
      native: state.mapViewportDrawing?.view === state.activeLayer
        && state.mapViewportDrawing?.shownZoom === state.mapZoom });
  };
  window.__seamlessSample = sample;
  window.__seamlessTimer = setInterval(sample, 100);
  window.__seamlessZoom = (fx, fy, z0, z1, ms) => new Promise(resolve => {
    const t0 = performance.now();
    const step = now => {
      const t = Math.min(1, (now - t0) / ms);
      const e = t * t * (3 - 2 * t);
      centre(fx, fy, z0 * Math.pow(z1 / z0, e));
      if (t < 1) requestAnimationFrame(step); else resolve();
    };
    requestAnimationFrame(step);
  });
  const view = state.mapCatalog.find(row => row.id === state.activeLayer);
  return Math.min(48, AtlasMapWorkspace.maxZoomFor(view, state.mapStreetZoom,
    AtlasMapSharpen.instance.deepens(view)));
}"""


def _pops(samples):
    """Find visible losses of sampling density while the zoom barely moves.

    Fit tiles can replace an oversampled retained zoom tile. Compare the
    pixels the display can use and count missing tiles at the sheet's
    density so a real fall back to coarse ground still fails.
    """
    pops = []
    for before, after in zip(samples, samples[1:]):
        if abs(after["zoom"] / before["zoom"] - 1) > 0.02:
            continue
        had = min(before["density"] or 0, 1.0)
        has = min(after["density"] if after["density"] is not None else after["sheet"], 1.0)
        if had >= 0.5 and has < 0.5 * had:
            pops.append((before, after))
    return pops


@pytest.mark.viewports('desktop', reason='one large screen is enough for the zoom')
@pytest.mark.parametrize("pixel_ratio", [1, 2])
def test_one_zoom_in_and_out_never_drops_to_coarser_ground(atlas_page, pixel_ratio):
    """One scripted zoom from the whole world to the deepest and back, on
    the relief, a land view and a style, sampled every 100 ms: the ground
    under the view's middle never falls back to coarser ground while the
    zoom rests (a pop: parts dropped when their split changed, a tile
    retired before the one after it came), and at the deepest rest it has
    nearly a pixel for each of the screen's."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasMapSharpen?.instance", timeout=60_000)
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    atlas_page.wait_for_map_ready()
    available = page.evaluate("() => state.mapCatalog.filter(row => row.available).map(row => row.id)")
    land = next(view for view in ("natural_colour", "koppen", "vegetation_types", "soils", "aridity")
                if view in available)
    styled = next(view for view in ("style_ink", "style_tolkien") if view in available)
    for view in ("relief", land, styled):
        page.evaluate("id => selectMapView(id)", view)
        page.wait_for_function("id => state.activeLayer === id", arg=view, timeout=30_000)
        atlas_page.wait_for_map_ready()
        page.evaluate(CENTRE, [0.42, 0.5, 1])
        deepest = page.evaluate(SAMPLER)
        # A land view Sharpen as I zoom redraws goes as deep as the relief.
        assert view == styled or deepest == 48, (view, deepest)
        page.evaluate("z => window.__seamlessZoom(0.42, 0.5, 1, z, 6000)", deepest)
        page.wait_for_function(SETTLED, timeout=180_000)
        rest = page.evaluate("() => { window.__seamlessSample(); return window.__seamless.at(-1); }")
        fine = page.evaluate(TILES)["fine"]
        page.evaluate("z => window.__seamlessZoom(0.42, 0.5, z, 1, 6000)", deepest)
        page.wait_for_function("() => state.mapZoom === 1", timeout=60_000)
        samples = page.evaluate("() => { clearInterval(window.__seamlessTimer); return window.__seamless; }")
        assert len(samples) > 60, (view, len(samples))
        assert not _pops(samples), (view, _pops(samples)[:3])
        # Rested at the deepest zoom, the middle is sharpened ground with
        # nearly a pixel for each of the screen's, until a fine cell of the
        # finest refinement is wider than 6 px (the fixture's 7.5-degree
        # cells get there by 48x), where it is smooth ground magnified.
        if view == "relief":
            assert rest["reason"] == "native", rest
        if rest["reason"] == "native":
            assert rest["native"] and rest["density"] >= 1, (view, rest)
        else:
            assert rest["state"] == "sharp" and rest["density"], (view, rest)
            if fine <= 6:
                assert rest["density"] > 0.6, (view, rest, fine)


@pytest.mark.viewports('desktop', reason='measure sheet zoom on a fixed viewport')
@pytest.mark.parametrize('shape', ['ring', 'flat'])
def test_sheet_relief_and_rivers_at_screen_resolution(atlas_page, atlas_server, shape):
    import hashlib
    import json
    import numpy as np
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision
    from world.ringworld import settings

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world_id = 'world_zoom_' + shape
    folder = atlas_server.world_dir.parent / world_id
    config = {'flat_width_km': 12000, 'flat_height_km': 3000, 'civilisation': 'none'}
    if shape == 'ring':
        config = settings({**config, 'ring_rim_height_m': 0})
    else:
        config.update(world_shape='flat', flat_edge='sea', flat_outline='ellipse')
    build(PlanetConfig(**{**config, 'width': 120, 'height': 60, 'seed': 761, 'out_dir': str(folder)}))
    ensure_manifest(str(folder), world_id=world_id, name=f'Zoom {shape}', seed=761, project_status='completed')
    record_revision(str(folder), kind='generate', label=shape,
                    resolved_config=json.loads((folder / 'world_config.json').read_text()))
    rebuild_index()
    saved = ['world_data.npz', 'flat_world.npz', 'atlas_source.json', 'maps/relief.png']

    def hashes():
        return [hashlib.sha256((folder / name).read_bytes()).digest() for name in saved]

    before = hashes()
    with np.load(folder / 'world_data.npz') as archive:
        rows, cols = archive['land'].shape
        rr, cc = np.nonzero(archive['is_river'])
        index = np.argmin((cc / cols - .5)**2 + (rr / rows - .5)**2)
        fx, fy = (cc[index] + .5) / cols, (rr[index] + .5) / rows
    atlas_page.reload()
    atlas_page.failures.ignore_navigation_aborts = True
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
    page.wait_for_function("() => state.activeLayer === 'flat_relief' && window.AtlasMapSharpen?.instance")
    atlas_page.wait_for_map_ready()
    page.evaluate(CENTRE, [fx, fy, 8])
    page.wait_for_function(SETTLED, timeout=180_000)
    drawing = page.evaluate("""() => {
      const tiles = [...document.querySelectorAll('.map-sharp-tile')];
      return {view: state.mapViewportDrawing?.view, density: tiles.map(tile => {
        const box = tile.getBoundingClientRect();
        return 512 / Math.max(box.width, box.height) / devicePixelRatio;
      }), curves: tiles.some(tile => tile.querySelector('path[data-geography="rivers"][d*="Q"]')),
      refined: document.querySelectorAll('.map-sharpen-plate').length};
    }""")
    assert drawing['view'] == 'flat_relief' and drawing['density'], drawing
    assert min(drawing['density']) >= .99 and drawing['curves'], drawing
    assert drawing['refined'] == 0
    measure = """async ([fx,fy]) => {
      const aim = """ + CENTRE + """;
      const samples = [];
      for (const pan of [false, true]) {
        const frames = [], work = [];
        let prev = await new Promise(requestAnimationFrame);
        for (let i = 0; i < 90; i++) {
          const t = await new Promise(requestAnimationFrame);
          const start = performance.now(), f = Math.sin(i * Math.PI / 45);
          aim([fx + (pan ? f * .012 : 0), fy, pan ? 8 : 8 + f]);
          work.push(performance.now() - start);
          frames.push(t - prev);
          prev = t;
        }
        frames.sort((a, b) => a - b);
        work.sort((a, b) => a - b);
        samples.push([frames[45], frames[85], work[45], work[85]]);
      }
      return samples;
    }"""
    frames = page.evaluate(measure, [fx, fy])
    print(f"{shape} zoom / pan, frame and handler p50/p95 (ms): {frames}")
    page.wait_for_function(SETTLED, timeout=60_000)
    if shape == 'ring':
        # A looped sheet moves under the cursor while its new tiles arrive.
        surface = page.locator('#map-viewport')
        surface.focus()
        surface.press('Shift+ArrowRight')
        page.wait_for_function("() => AtlasMapProjection.centreLongitude() === 45")
        page.wait_for_function(TILES_SETTLED)
        assert page.evaluate("state.mapViewportDrawing.view") == 'flat_relief'
    assert hashes() == before
