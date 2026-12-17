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
    page.get_by_label('Sculpt tool', exact=True).select_option(tool)
    page.locator('#editor-stroke-shape').select_option(shape)
    page.locator('#btn-minimize-sculptor').click()


def _last(page):
    return page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.at(-1)')


def _draw_loop(page, corners):
    page.mouse.move(*corners[0])
    page.mouse.down()
    for corner in [*corners[1:], corners[0]]:
        page.mouse.move(*corner, steps=5)
    page.mouse.up()


def test_straight_lines_and_filled_polygons(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    control = page.locator('[data-sculpt-control="stroke-shape"]')
    assert control.is_visible()
    assert page.locator('#editor-stroke-shape').input_value() == 'freehand'

    page.wait_for_function('window.mapEditor.live?.ready === true')
    frame = _frame(page)

    # A straight line: however the hand wanders, the points lie on the line.
    _choose(page, 'raise', 'line')
    frame = _frame(page)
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

    # Shift snaps the ground bearing while preserving a sheet-straight path.
    start, end = _at(frame, .30, .70), _at(frame, .60, .72)
    page.mouse.move(*start)
    page.mouse.down()
    page.keyboard.down('Shift')
    page.mouse.move(*end, steps=6)
    page.mouse.up()
    page.keyboard.up('Shift')
    # Shift holds a compass (rhumb) bearing since 78d7d529, not a great circle's.
    bearing = page.evaluate("""path => window.AtlasMapGeometry.rhumbLine(
        path[0], path.at(-1)).bearing""", _last(page)['path'])
    assert abs(bearing / 15 - round(bearing / 15)) < .01

    # A polygon: click the corners, click the first again, and the brush
    # fills the shape.
    _choose(page, 'flatten', 'polygon')
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-target-input').fill('1200')
    page.locator('#editor-target-input').dispatch_event('change')
    page.locator('#btn-minimize-sculptor').click()
    # A click within 12 px of the first corner closes the shape. At compact
    # width Sculpt's map band is only ~50 px tall, so keep every other corner
    # clear of that radius there too.
    corners = [_at(frame, .40, .45), _at(frame, .56, .45), _at(frame, .56, .60),
               _at(frame, .50, .68), _at(frame, .28, .64)]
    first = corners[0]
    assert all(((x - first[0]) ** 2 + (y - first[1]) ** 2) ** .5 > 13 for x, y in corners[1:])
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
    page.get_by_label('Sculpt tool', exact=True).select_option('cliff')
    assert page.evaluate(
        "document.querySelector('#editor-stroke-shape option[value=polygon]').disabled")
    assert page.locator('#editor-stroke-shape').input_value() == 'freehand'

    # Coast lasso stages the freehand loop as one terrain edit. Its physical
    # lengths follow the preference, while the record stays in km and metres.
    page.get_by_label('Sculpt tool', exact=True).select_option('coast-lasso')
    # Shape's island-chain panel has its own (hidden) "Shelf depth" number
    # since 112fd057f; the sculptor's is the slider.
    shelf = page.get_by_role('slider', name='Shelf depth', exact=True)
    shelf.fill('245')
    assert '245 m' in page.locator('output[for=editor-coast-shelf]').inner_text()
    page.evaluate("""() => {
      document.documentElement.setAttribute('data-unit-system', 'imperial');
      dispatchEvent(new CustomEvent('atlas:preferences-changed',
        { detail: { preferences: { appearance: { units: 'imperial' } } } }));
    }""")
    assert '804 ft' in page.locator('output[for=editor-coast-shelf]').inner_text()
    assert 'mi' in page.locator('output[for=editor-coast-bays]').inner_text()
    page.locator('#btn-minimize-sculptor').click()
    frame = _frame(page)
    corners = [_at(frame, x, y) for x, y in ((.36, .36), (.57, .36), (.57, .65), (.36, .65))]
    before = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    _draw_loop(page, corners)
    page.wait_for_function(f'window.mapEditor.pendingEdits.elevation_nudges.length === {before + 1}')
    lasso = _last(page)
    assert lasso['mode'] == 'stroke' and lasso['tool'] == 'coast_lasso'
    assert lasso['fill'] == 'polygon' and len(lasso['path']) >= 4
    assert lasso['shelf_depth_m'] == 245
    assert 'Coast lasso' in page.locator(f'#sculpt-pending-list [data-sculpt-operation="{before}"]').inner_text()
    page.keyboard.press('ControlOrMeta+z')
    page.wait_for_function(f'window.mapEditor.pendingEdits.elevation_nudges.length === {before}')
    page.keyboard.press('ControlOrMeta+Shift+z')
    assert _last(page) == lasso


def _set_polygon(page, sides, equilateral):
    if page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-polygon-sides').fill(str(sides))
    page.locator('#editor-polygon-sides').dispatch_event('change')
    page.locator('#editor-polygon-equilateral').set_checked(equilateral)
    page.locator('#btn-minimize-sculptor').click()


def test_a_polygon_with_chosen_sides_is_dragged_out_from_its_centre(atlas_page, tmp_path):
    """Tester follow-up: "tell it how many sides the polygon should have, then
    maybe a toggle for equilateral, then drag it out from the center like you
    do on the describe a region circle". Clicking corners stays as Freeform."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    page.wait_for_function('window.mapEditor.live?.ready === true')
    frame = _frame(page)

    # Polygon shows Sides and Equilateral; the other stroke shapes do not.
    sides_control = page.locator('[data-sculpt-control="polygon-sides"]')
    assert not sides_control.is_visible()
    page.locator('#editor-stroke-shape').select_option('sided')
    assert sides_control.is_visible()
    assert page.locator('#editor-polygon-equilateral').is_checked()
    page.locator('#editor-toolbar').screenshot(path=str(tmp_path / 'polygon-controls.png'))
    # Out-of-range sides are clamped to 3..64.
    page.locator('#editor-polygon-sides').fill('200')
    page.locator('#editor-polygon-sides').dispatch_event('change')
    assert page.locator('#editor-polygon-sides').input_value() == '64'
    page.locator('#btn-minimize-sculptor').click()

    # Equilateral: a regular pentagon, a corner following the pointer.
    _set_polygon(page, 5, True)
    frame = _frame(page)
    centre, reach = _at(frame, .45, .45), _at(frame, .52, .40)
    before = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    page.mouse.move(*centre)
    page.mouse.down()
    page.mouse.move(*reach, steps=6)
    assert '5-sided equilateral polygon' in page.locator(
        '#sculpt-map-overlay .sculpt-gesture-readout').text_content()
    assert page.locator('#sculpt-map-overlay .sculpt-region.is-prospective').count() == 1
    page.locator('.map-viewport, #map-container').first.screenshot(path=str(tmp_path / 'pentagon-dragging.png'))
    page.mouse.up()
    page.wait_for_function(f'window.mapEditor.pendingEdits.elevation_nudges.length === {before + 1}')
    shape = _last(page)
    assert shape['fill'] == 'polygon' and shape['tool'] == 'raise' and len(shape['path']) == 5
    corners = _on_screen(page, frame, shape['path'])
    radius = ((reach[0] - centre[0]) ** 2 + (reach[1] - centre[1]) ** 2) ** .5
    for corner in corners:
        assert abs(((corner['x'] - centre[0]) ** 2 + (corner['y'] - centre[1]) ** 2) ** .5 - radius) < 1.5
    assert abs(corners[0]['x'] - reach[0]) < 1.5 and abs(corners[0]['y'] - reach[1]) < 1.5
    sides = [((a['x'] - b['x']) ** 2 + (a['y'] - b['y']) ** 2) ** .5
             for a, b in zip(corners, corners[1:] + corners[:1])]
    assert max(sides) - min(sides) < 2.0, sides
    page.wait_for_function('window.mapEditor.live.summary()?.affected_cells > 0')
    page.locator('.map-viewport, #map-container').first.screenshot(path=str(tmp_path / 'pentagon.png'))

    # Not equilateral: four sides stretch to fill the box the drag reaches.
    _set_polygon(page, 4, False)
    centre, reach = _at(frame, .30, .70), _at(frame, .40, .75)
    page.mouse.move(*centre)
    page.mouse.down()
    page.mouse.move(*reach, steps=6)
    page.mouse.up()
    corners = _on_screen(page, frame, _last(page)['path'])
    assert len(corners) == 4
    xs, ys = [c['x'] for c in corners], [c['y'] for c in corners]
    half_w, half_h = reach[0] - centre[0], reach[1] - centre[1]
    assert abs(min(xs) - (centre[0] - half_w)) < 1.5 and abs(max(xs) - (centre[0] + half_w)) < 1.5
    assert abs(min(ys) - (centre[1] - half_h)) < 1.5 and abs(max(ys) - (centre[1] + half_h)) < 1.5

    # Escape abandons a drag in progress.
    count = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    page.mouse.move(*_at(frame, .60, .30))
    page.mouse.down()
    page.mouse.move(*_at(frame, .66, .34), steps=4)
    page.keyboard.press('Escape')
    page.mouse.up()
    assert page.evaluate('window.mapEditor.gesture') is None
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == count

    # A cliff has neither kind of polygon.
    page.locator('#btn-minimize-sculptor').click()
    page.get_by_label('Sculpt tool', exact=True).select_option('cliff')
    assert page.evaluate(
        "document.querySelector('#editor-stroke-shape option[value=sided]').disabled")
    assert not sides_control.is_visible()
