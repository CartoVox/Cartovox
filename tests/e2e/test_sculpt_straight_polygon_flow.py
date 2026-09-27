"""Straight lines and filled polygons with the Sculptor's brushes.

A tester building a floating city asked for "perfectly straight lines and
polygons" in the Sculptor: walls a hand on a trackpad cannot draw straight,
and platforms with corners. Stroke: Straight line drags a line from end to
end (Shift snaps its angle); Stroke: Polygon clicks corners and the brush
fills the shape with a hard edge.
"""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def _frame(page):
    return page.evaluate("""() => window.AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'),
        window.AtlasEditorBridge.currentGeoFrame())""")


def _at(frame, fx, fy):
    return (frame['left'] + frame['width'] * fx, frame['top'] + frame['height'] * fy)


def _click(page, point):
    """Click the map itself, never a panel floating over it."""
    hit = page.evaluate("""([x, y]) => {
      const el = document.elementFromPoint(x, y);
      return el?.closest('#map-container') ? '' : `${el?.tagName}#${el?.id}.${el?.className}`;
    }""", list(point))
    assert not hit, f'{hit} covers the map at {point}'
    page.mouse.click(*point)


def _on_screen(page, frame, path):
    return page.evaluate("""([rect, path]) => path.map(node =>
      window.AtlasMapGeometry.latLonToPoint(rect, node.lat, node.lon))""", [frame, path])


def _choose(page, tool, shape):
    if page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()
    page.locator(f'[data-tool="{tool}"]').click()
    page.locator('#editor-stroke-shape').select_option(shape)
    page.locator('#btn-minimize-sculptor').click()


def _last(page):
    return page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.at(-1)')


def test_straight_lines_and_filled_polygons(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator('[data-tool="raise"]').click()
    control = page.locator('[data-sculpt-control="stroke-shape"]')
    assert control.is_visible()
    assert page.locator('#editor-stroke-shape').input_value() == 'freehand'
    page.wait_for_function('window.mapEditor.live?.ready === true')
    frame = _frame(page)

    # A straight line: however the hand wanders, the points lie on the line.
    _choose(page, 'raise', 'line')
    start, end = _at(frame, .30, .40), _at(frame, .55, .30)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + 40, start[1] + 30, steps=4)
    page.mouse.move(*end, steps=6)
    assert 'Raise · straight line' in page.locator(
        '#sculpt-map-overlay .sculpt-gesture-readout').text_content()
    assert page.locator('#sculpt-map-overlay .is-stroke.is-prospective').count() == 1
    page.mouse.up()
    line = _last(page)
    assert line['mode'] == 'stroke' and line['tool'] == 'raise' and 'fill' not in line
    path = line['path']
    assert len(path) > 5
    # Straight on the sheet as drawn, whatever the sheet's projection.
    points = _on_screen(page, frame, path)
    a, b = points[0], points[-1]
    span = ((b['x'] - a['x']) ** 2 + (b['y'] - a['y']) ** 2) ** .5
    assert abs(a['x'] - start[0]) < 2 and abs(b['x'] - end[0]) < 2
    for point in points:
        cross = (b['x'] - a['x']) * (point['y'] - a['y']) - (b['y'] - a['y']) * (point['x'] - a['x'])
        assert abs(cross) / span < 1.0, point
    page.wait_for_function('window.mapEditor.live.summary()?.affected_cells > 0')

    # Shift snaps it: a nearly level drag becomes an exactly level line.
    start, end = _at(frame, .30, .70), _at(frame, .60, .72)
    page.mouse.move(*start)
    page.mouse.down()
    page.keyboard.down('Shift')
    page.mouse.move(*end, steps=6)
    page.mouse.up()
    page.keyboard.up('Shift')
    snapped = _on_screen(page, frame, _last(page)['path'])
    assert max(p['y'] for p in snapped) - min(p['y'] for p in snapped) < 1.0, snapped[:3]

    # A polygon: click the corners, click the first again, and the brush
    # fills the shape.
    _choose(page, 'flatten', 'polygon')
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-target-input').fill('1200')
    page.locator('#editor-target-input').dispatch_event('change')
    page.locator('#btn-minimize-sculptor').click()
    corners = [_at(frame, .40, .45), _at(frame, .56, .45), _at(frame, .56, .60),
               _at(frame, .48, .66), _at(frame, .40, .60)]
    before = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    for corner in corners:
        _click(page, corner)
    assert 'polygon · 5 corners' in page.locator('#sculpt-gesture-hint').inner_text()
    page.locator('.map-viewport, #map-container').first.screenshot(path=str(tmp_path / 'drawing-polygon.png'))
    _click(page, corners[0])
    page.wait_for_function(f'window.mapEditor.pendingEdits.elevation_nudges.length === {before + 1}')
    shape = _last(page)
    assert shape['fill'] == 'polygon' and shape['tool'] == 'flatten'
    assert shape['target_m'] == 1200 and len(shape['path']) == 5
    page.wait_for_function("""() => {
      const live = window.mapEditor.live, p = window.mapEditor.pendingEdits.elevation_nudges.at(-1).path;
      const lat = p.reduce((s, c) => s + c.lat, 0) / p.length, lon = p.reduce((s, c) => s + c.lon, 0) / p.length;
      return Math.abs(live.heightAt(lat, lon) - 1200) < 1;
    }""")
    row = page.locator(f'#sculpt-pending-list [data-sculpt-operation="{before}"]')
    assert 'filled polygon, 5 corners' in row.inner_text()
    page.locator('.map-viewport, #map-container').first.screenshot(path=str(tmp_path / 'filled-polygon.png'))

    # Escape abandons a half-drawn polygon; Enter closes one.
    _click(page, _at(frame, .40, .22))
    _click(page, _at(frame, .45, .22))
    page.keyboard.press('Escape')
    assert page.evaluate('window.mapEditor.gesture') is None
    for corner in (_at(frame, .40, .20), _at(frame, .47, .20), _at(frame, .47, .27)):
        _click(page, corner)
    page.keyboard.press('Enter')
    assert _last(page)['fill'] == 'polygon' and len(_last(page)['path']) == 3

    # A cliff rises beside a line, so it has no polygon.
    page.locator('#btn-minimize-sculptor').click()
    page.locator('[data-tool="cliff"]').click()
    assert page.evaluate(
        "document.querySelector('#editor-stroke-shape option[value=polygon]').disabled")
    assert page.locator('#editor-stroke-shape').input_value() == 'freehand'
