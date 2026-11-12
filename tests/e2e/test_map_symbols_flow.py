"""Map symbols: turned on, they hold their places and stay sharp through three zooms."""
import io

import pytest

pytestmark = pytest.mark.e2e

DRAWN = """zoom => {
  const layer = document.getElementById('map-symbol-layer');
  return Boolean(layer && !layer.classList.contains('hidden') && !layer.dataset.pending
    && Number(layer.dataset.zoom) === zoom && !state.mapDetailPending
    && layer.querySelectorAll('use').length > 0);
}"""

# Every symbol drawn, where it is on screen and what it is.
SEEN = """() => {
  const image = document.getElementById('active-map-img');
  const view = state.mapCatalog.find(v => v.id === state.activeLayer);
  const plate = AtlasMapGeometry.geoRectForImage(image, view.geo_frame);
  const box = document.getElementById('map-viewport').getBoundingClientRect();
  return Array.from(document.querySelectorAll('#map-symbol-layer use')).map(use => {
    const point = AtlasMapGeometry.latLonToPoint(plate, Number(use.dataset.lat), Number(use.dataset.lon));
    return {id: use.dataset.symbol, level: Number(use.dataset.level), lat: use.dataset.lat,
            lon: use.dataset.lon, inside: point.x > box.left + 40 && point.x < box.right - 40
              && point.y > box.top + 40 && point.y < box.bottom - 40};
  });
}"""

# Whether a symbol seen before still lies well inside the viewport now.
STILL_INSIDE = """rows => {
  const image = document.getElementById('active-map-img');
  const view = state.mapCatalog.find(v => v.id === state.activeLayer);
  const plate = AtlasMapGeometry.geoRectForImage(image, view.geo_frame);
  const box = document.getElementById('map-viewport').getBoundingClientRect();
  return rows.map(row => {
    const point = AtlasMapGeometry.latLonToPoint(plate, Number(row.lat), Number(row.lon));
    return point.x > box.left + 40 && point.x < box.right - 40
      && point.y > box.top + 40 && point.y < box.bottom - 40;
  });
}"""

# The layer is laid out at the size it is seen: one of its pixels is one
# CSS pixel on screen, so the browser draws its paths at screen resolution.
LAYOUT = """() => {
  const layer = document.getElementById('map-symbol-layer');
  const svg = layer.querySelector('svg');
  const shown = svg.getBoundingClientRect();
  return {laid: parseFloat(svg.style.width), shown: shown.width,
          scale: Number(layer.dataset.scale), level: Number(layer.dataset.level),
          pictures: layer.querySelectorAll('image, img, canvas').length};
}"""


def _edge_contrast(png: bytes, box) -> int:
    """The largest step in brightness between neighbouring pixels in a box
    of a screenshot: crisp ink against its fill, or a soft upscaled blur."""
    from PIL import Image
    import numpy as np
    image = np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=int)
    x0, y0, x1, y1 = (int(v) for v in box)
    crop = image[max(0, y0):y1, max(0, x0):x1]
    if crop.shape[0] < 3 or crop.shape[1] < 3:
        return 0
    return int(max(np.abs(np.diff(crop, axis=0)).max(), np.abs(np.diff(crop, axis=1)).max()))


def test_symbols_hold_their_places_and_stay_sharp_through_three_zooms(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.locator('#map-view-menu > summary').click()
    toggle = page.locator('#map-symbols-toggle')
    page.wait_for_function("() => !document.getElementById('map-symbols-toggle').disabled")
    # The fixture's natural look draws without symbols until they are asked for.
    assert not toggle.is_checked()
    toggle.check()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function(DRAWN, arg=1, timeout=60_000)
    before = page.evaluate(SEEN)
    assert before and page.evaluate(LAYOUT)['pictures'] == 0
    levels = [page.evaluate(LAYOUT)['level']]
    for zoom in (3, 8, 20):
        page.evaluate(f'state.mapZoom = {zoom}; state.mapPan = {{x: 0, y: 0}}; updateMapTransform()')
        page.wait_for_function(DRAWN, arg=zoom, timeout=60_000)
        now = page.evaluate(SEEN)
        drawn = {(row['id'], row['lat'], row['lon']) for row in now}
        held = [row for row in before if row['inside']]
        inside = page.evaluate(STILL_INSIDE, held)
        kept = [row for row, still in zip(held, inside) if still]
        assert kept, f'no symbol of the last zoom is still in view at {zoom}x'
        # Every symbol still in view is drawn again, the same one in the same place.
        missing = [row for row in kept if (row['id'], row['lat'], row['lon']) not in drawn]
        assert not missing, missing[:5]
        layout = page.evaluate(LAYOUT)
        assert layout['pictures'] == 0
        assert layout['scale'] == pytest.approx(min(zoom, layout['scale']), rel=1e-6)
        assert layout['laid'] * zoom / layout['scale'] == pytest.approx(layout['shown'], rel=0.01)
        assert layout['scale'] == zoom
        levels.append(layout['level'])
        before = now
    # Deeper zooms draw finer levels, which add smaller symbols between.
    assert levels == sorted(levels) and levels[-1] > levels[0]
    assert any(row['level'] > levels[0] for row in before)
    # The largest symbol on screen at 20x is drawn crisp, not scaled up.
    box = page.evaluate("""() => {
      const uses = Array.from(document.querySelectorAll('#map-symbol-layer use'));
      const rects = uses.map(u => u.getBoundingClientRect()).filter(r => r.width > 0);
      const view = document.getElementById('map-viewport').getBoundingClientRect();
      // In view and not under a panel lying over the map (the Planet card
      // stands open on the World map's right): the map itself is on top.
      const inside = rects.filter(r => r.left > view.left && r.right < view.right
        && r.top > view.top && r.bottom < view.bottom
        && document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2)
          ?.closest('#map-container'));
      inside.sort((a, b) => b.width - a.width);
      const r = inside[0];
      return r ? [r.left, r.top, r.right, r.bottom] : null;
    }""")
    assert box
    png = page.screenshot(path=str(tmp_path / 'symbols-20x.png'))
    scale = page.evaluate('devicePixelRatio')
    assert _edge_contrast(png, [v * scale for v in box]) >= 60
