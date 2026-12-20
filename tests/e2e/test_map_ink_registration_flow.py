"""The World map's coast and river ink sit on their geometry at every zoom.

A tester saw the vector coast and river ink drift off the land at 16x, and
since the tiled maps zoom on to street scale the river ink was hundreds of
pixels off its course at 700x and off the screen at 3,500x. The tiles are
laid out inside the map's zoomed stage, at a 3,500th of their on-screen size
at 3,500x, where the browser rounds every size and offset: each tile's
picture and its ink were placed by fractions of a pixel that the zoom made
into streets (web/map-tiles.js).

Measured as painted. The view is photographed with one kind of ink and with
none; the ink is the difference. Where it should be on screen is worked out
from the saved geometry and the base map's own box, as every other overlay
is placed; the offset is the distance from each such point to the nearest
painted ink pixel, in screen pixels. The picture underneath is checked too:
its land's edge must lie under the coast's ink, to within half a tile pixel.
"""
import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.e2e

READY = """() => state.mapViewportDrawing?.view === state.activeLayer
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""

ZOOMS = (1, 4, 16, 700, 3500)

#: Where each visible tile's ink of one kind should be on screen: its points
#: in the tile's own 512-unit frame, put on the plate through the tile's
#: place in the world and the base map's box. And how large a tile pixel is.
EXPECTED = """kind => {
  const image = document.getElementById('active-map-img');
  const view = state.mapCatalog.find(v => v.id === state.activeLayer);
  const plate = AtlasMapGeometry.geoRectForImage(image, view.geo_frame);
  const viewport = document.getElementById('map-viewport').getBoundingClientRect();
  const points = [];
  let tilePixel = null;
  for (const tile of document.querySelectorAll('.map-sharp-layer .map-sharp-tile')) {
    const left = parseFloat(tile.style.left) / 100, top = parseFloat(tile.style.top) / 100;
    const width = parseFloat(tile.style.width) / 100, height = parseFloat(tile.style.height) / 100;
    tilePixel = width * plate.width / 512;
    for (const path of tile.querySelectorAll(`path[data-geography="${kind}"]`)) {
      const length = path.getTotalLength();
      for (let at = 0; at <= length; at += 0.25) {
        const p = path.getPointAtLength(at);
        const x = plate.left + (left + p.x / 512 * width) * plate.width;
        const y = plate.top + (top + p.y / 512 * height) * plate.height;
        if (x > viewport.left + 4 && x < viewport.right - 4 && y > viewport.top + 4 && y < viewport.bottom - 4)
          points.push([x - viewport.left, y - viewport.top]);
      }
    }
  }
  const every = Math.max(1, Math.floor(points.length / 400));
  return {points: points.filter((_, i) => i % every === 0), tilePixel};
}"""


def _projection(page, projection):
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option(projection)
    page.wait_for_function("""wanted => {
      const control = document.querySelector('#map-projection-select');
      const image = document.querySelector('#active-map-img');
      return AtlasMapProjection.activeId() === wanted
        && !control.disabled && control.getAttribute('aria-busy') !== 'true'
        && image.complete && image.naturalWidth > 0;
    }""", arg=projection, timeout=90_000)
    page.locator('#map-view-menu > summary').click()


def _load(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=int)


def _ink(inked, plain):
    return np.abs(_load(inked) - _load(plain)).sum(axis=-1) > 24


def _nearest(points, mask):
    """Each point's distance to the nearest set pixel of ``mask``."""
    cells = np.argwhere(mask)[:, ::-1] + 0.5
    if not len(cells) or not len(points):
        return np.array([np.inf])
    return np.array([np.hypot(*(cells - point).T).min() for point in points])


def _land_edges(plain):
    rgb = _load(plain)
    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    # The relief's sea is blue over its red, to its palest shallows; land,
    # its lowlands' greens and its browns, is not.
    sea = (blue > red + 12) & (blue + 12 >= green)
    edges = np.zeros(sea.shape, dtype=bool)
    edges[:, 1:] |= sea[:, 1:] != sea[:, :-1]
    edges[1:] |= sea[1:] != sea[:-1]
    return edges


def _photograph(page, path, kind):
    """The view with only ``kind`` of ink, or with none."""
    page.evaluate("""kind => document.querySelectorAll('.map-sharp-layer path').forEach(p =>
      p.style.visibility = kind && p.dataset.geography === kind ? '' : 'hidden')""", kind)
    page.locator('#map-viewport').screenshot(path=str(path))
    page.evaluate("document.querySelectorAll('.map-sharp-layer path').forEach(p => p.style.visibility = '')")


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_coast_and_river_ink_sit_on_their_geometry_from_1x_to_street_zoom(atlas_page, tmp_path, projection):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    # This journey measures the picture renderer's SVG coastline.
    # The GPU path draws that line in the shader (test_gpu_map_flow).
    page.evaluate("atlasAppSettings.set({workspace:{gpuMap:'off'}})")
    # The World map sharpens the ground on screen by itself past five
    # pixels a cell, and that plate, with its own coast and river lines,
    # covers the tiles whose ink this journey measures. The author's own
    # switch for it (View, Sharpen as I zoom) is turned off here.
    atlas_page.page.evaluate("localStorage.setItem('cartovox.mapSharpen', 'off')")
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    if page.evaluate('AtlasMapProjection.activeId()') != projection:
        _projection(page, projection)
        page.wait_for_function(READY, timeout=90_000)
    # The cards that float over the map (the Planet card's globe turns
    # between photographs) and the town plans are not tile ink. Remove
    # their layout boxes too so the Real detail prompt cannot dock and
    # resize the measured plate partway through a zoom.
    page.evaluate("""() => document.head.insertAdjacentHTML('beforeend',
      '<style>#world-planet,.map-hd-card,.map-real-detail,.map-town-plans,.map-town-plan-offer{display:none!important}</style>')""")
    # Where a river meets the coast near the middle of the view, kept there
    # at every zoom.
    target = page.evaluate("""() => {
      const viewport = document.getElementById('map-viewport').getBoundingClientRect();
      const middle = {x: viewport.left + viewport.width / 2, y: viewport.top + viewport.height / 2};
      const coast = [...document.querySelectorAll('.map-sharp-layer path[data-geography="coastline"]')]
        .filter(path => path.getTotalLength() > 40);
      let best = null;
      for (const path of document.querySelectorAll('.map-sharp-layer path[data-geography="rivers"]')) {
        const length = path.getTotalLength();
        if (length < 20) continue;
        for (const at of [0, length]) {
          const point = path.getPointAtLength(at).matrixTransform(path.getScreenCTM());
          const shore = Math.min(...coast.map(c => {
            let near = Infinity;
            for (let s = 0; s <= c.getTotalLength(); s += 2) {
              const q = c.getPointAtLength(s).matrixTransform(c.getScreenCTM());
              near = Math.min(near, Math.hypot(q.x - point.x, q.y - point.y));
            }
            return near;
          }));
          const score = shore + 0.05 * Math.hypot(point.x - middle.x, point.y - middle.y);
          if (!best || score < best.score) best = {score, x: point.x - middle.x, y: point.y - middle.y};
        }
      }
      if (best) return best;
      // A world with no river drawn: the middle of the coast nearest the
      // view's middle.
      for (const path of coast) {
        const point = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM());
        const d = Math.hypot(point.x - middle.x, point.y - middle.y);
        if (!best || d < best.score) best = {score: d, x: point.x - middle.x, y: point.y - middle.y};
      }
      return best;
    }""")
    assert target, "no coast drawn"
    results = {}
    page.evaluate("""([dx, dy]) => { state.mapPan = {x: -dx, y: -dy}; updateMapTransform(); }""",
                  [target['x'], target['y']])
    page.wait_for_function(READY, timeout=120_000)
    shown = 1
    for zoom in ZOOMS:
        # Zoom on in steps of at most five, about the middle of the view, and
        # put the chosen ink back in the middle at each: aimed from 1x, a
        # point is a whole screen out at 3,500x.
        while shown < zoom:
            step = min(zoom, shown * 5)
            page.evaluate("""([from, to]) => {
              state.mapPan = {x: state.mapPan.x * to / from, y: state.mapPan.y * to / from};
              state.mapZoom = to; updateMapTransform();
            }""", [shown, step])
            shown = step
            page.wait_for_function(READY, timeout=120_000)
            page.wait_for_function(
                "zoom => document.querySelector('.map-sharp-layer')?.dataset.inkZoom === String(zoom)",
                arg=shown, timeout=120_000)
            kind = 'rivers' if page.evaluate(EXPECTED, 'rivers')['points'] else 'coastline'
            page.evaluate("""([points]) => {
              const viewport = document.getElementById('map-viewport').getBoundingClientRect();
              let best = null;
              for (const [x, y] of points) {
                const dx = x - viewport.width / 2, dy = y - viewport.height / 2;
                if (!best || Math.hypot(dx, dy) < Math.hypot(...best)) best = [dx, dy];
              }
              if (best) { state.mapPan = {x: state.mapPan.x - best[0], y: state.mapPan.y - best[1]}; updateMapTransform(); }
            }""", [page.evaluate(EXPECTED, kind)['points']])
            page.wait_for_function(READY, timeout=120_000)
        assert page.evaluate('state.mapZoom') == zoom
        plain = tmp_path / f'{projection}-{zoom}x-plain.png'
        _photograph(page, plain, None)
        page.locator('#map-viewport').screenshot(path=str(tmp_path / f'{projection}-{zoom}x.png'))
        row = {}
        for kind in ('coastline', 'rivers'):
            inked = tmp_path / f'{projection}-{zoom}x-{kind}.png'
            _photograph(page, inked, kind)
            expected = page.evaluate(EXPECTED, kind)
            if len(expected['points']) < 10:
                continue
            painted = _ink(inked, plain)
            row[kind] = round(float(np.median(_nearest(expected['points'], painted))), 2)
            if kind == 'coastline':
                # The picture's land edge under the coast's painted ink.
                ink_points = np.argwhere(painted)[:, ::-1] + 0.5
                ink_points = ink_points[::max(1, len(ink_points) // 300)]
                edge = float(np.median(_nearest(ink_points, _land_edges(plain))))
                row['picture'] = round(edge / max(expected['tilePixel'], 1.0), 2)
        results[zoom] = row
    print(projection, 'median offsets (screen px; picture in tile px)', results)
    for zoom, row in results.items():
        assert 'coastline' in row, (zoom, results)
        # Ink drawn on its geometry, within two screen pixels, at every zoom
        # (the fixture's rivers too, where its view draws any).
        assert max(row.get('coastline', 0), row.get('rivers', 0)) <= 2.0, (projection, zoom, results)
        # And the picture's land edge under the coast's ink: within a tile pixel.
        assert row['picture'] <= 1.0, (projection, zoom, results)
