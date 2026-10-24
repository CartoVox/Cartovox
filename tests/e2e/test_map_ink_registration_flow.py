"""The World map's coast ink sits on its land at every zoom.

A tester saw the vector coast and river ink drift off the land at 16x. The
tiles are laid out inside the map's zoomed stage, at a sixteenth of their
on-screen size at 16x, and the browser snapped each tile's <img> to whole
pixels there while the SVG ink beside it kept its fractions: measured on
this fixture, the ink sat 0.5 px off its land at 1x and 4x and 5.6 px at
16x. The picture is drawn in the ink's own SVG now (web/map-tiles.js).

Measured as painted: the view is photographed with its ink and without
it, the ink is the difference, and its distance from the nearest land/sea
edge of the picture underneath is the misregistration in screen pixels.
"""
import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.e2e

READY = """() => state.mapViewportDrawing?.view === state.activeLayer
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""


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


def _offsets(with_ink, without_ink):
    """Each painted ink pixel's distance to the picture's nearest land/sea
    edge, in screen pixels."""
    inked = np.asarray(Image.open(with_ink).convert('RGB'), dtype=int)
    plain = np.asarray(Image.open(without_ink).convert('RGB'), dtype=int)
    ink = np.abs(inked - plain).sum(axis=-1) > 30
    red, green, blue = plain[..., 0], plain[..., 1], plain[..., 2]
    # The relief's sea is blue over its red, to its palest shallows; land,
    # its lowlands' greens and its browns, is not.
    sea = (blue > red + 12) & (blue + 12 >= green)
    across = np.argwhere(sea[:, 1:] != sea[:, :-1])
    down = np.argwhere(sea[1:] != sea[:-1])
    edges = np.concatenate([np.column_stack([across[:, 1] + 1.0, across[:, 0] + 0.5]),
                            np.column_stack([down[:, 1] + 0.5, down[:, 0] + 1.0])])
    points = np.argwhere(ink)[:, ::-1] + 0.5
    points = points[::max(1, len(points) // 400)]
    return np.array([np.hypot(*(edges - point).T).min() for point in points])


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_coast_ink_sits_on_the_land_at_1x_4x_and_16x(atlas_page, tmp_path, projection):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    if page.evaluate('AtlasMapProjection.activeId()') != projection:
        _projection(page, projection)
        page.wait_for_function(READY, timeout=90_000)
    # Rivers off, so the ink photographed is the coast's, and the cards that
    # float over the map (the Planet card's globe turns between photographs).
    page.evaluate("""() => document.head.insertAdjacentHTML('beforeend',
      '<style id="ink-test">.map-sharp-layer [data-geography=rivers],'
      + '.map-sharp-layer [data-geography=lakes]{display:none}'
      + '#world-planet,.map-hd-card,.map-real-detail{visibility:hidden}</style>')""")
    # A stretch of coast near the middle of the view, kept there at every zoom.
    target = page.evaluate("""() => {
      const viewport = document.getElementById('map-viewport').getBoundingClientRect();
      const middle = {x: viewport.left + viewport.width / 2, y: viewport.top + viewport.height / 2};
      let best = null;
      for (const path of document.querySelectorAll('.map-sharp-layer path[data-geography="coastline"]')) {
        const length = path.getTotalLength();
        if (length < 40) continue;
        const point = path.getPointAtLength(length / 2).matrixTransform(path.getScreenCTM());
        const d = Math.hypot(point.x - middle.x, point.y - middle.y);
        if (!best || d < best.d) best = {d, x: point.x - middle.x, y: point.y - middle.y};
      }
      return best;
    }""")
    assert target, "no coastline drawn"
    medians = {}
    for zoom in (1, 4, 16):
        page.evaluate("""([zoom, dx, dy]) => {
          state.mapZoom = zoom; state.mapPan = {x: -dx * zoom, y: -dy * zoom};
          updateMapTransform();
        }""", [zoom, target['x'], target['y']])
        page.wait_for_function(READY, timeout=90_000)
        page.wait_for_function(
            "zoom => document.querySelector('.map-sharp-layer')?.dataset.inkZoom === String(zoom)",
            arg=zoom, timeout=90_000)
        inked, plain = tmp_path / f'{projection}-{zoom}x.png', tmp_path / f'{projection}-{zoom}x-plain.png'
        page.locator('#map-viewport').screenshot(path=str(inked))
        page.evaluate("document.querySelectorAll('.map-sharp-layer path').forEach(p => p.style.visibility = 'hidden')")
        page.locator('#map-viewport').screenshot(path=str(plain))
        page.evaluate("document.querySelectorAll('.map-sharp-layer path').forEach(p => p.style.visibility = '')")
        offsets = _offsets(inked, plain)
        assert len(offsets) >= 50, (zoom, len(offsets))
        medians[zoom] = round(float(np.median(offsets)), 2)
    print(projection, 'median ink offset, screen px', medians)
    # On the land's edge, within a pixel, at every zoom (5.6 px at 16x before).
    assert max(medians.values()) <= 1.0, (projection, medians)
