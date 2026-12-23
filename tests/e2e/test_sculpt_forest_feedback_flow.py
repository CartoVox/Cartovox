"""Forests you can see, and a reading you can read.

Delta V3 tester: "Is there supposed to be some indication when you brush
forests on? Maybe it's cut off no matter how large I make the window?" Two
things were wrong. A Forest or Clearing stroke moves no ground, so the live
terrain showed nothing while it was painted and a thin centre line after;
the only words were a message that left in two seconds and "0 km² changed
so far". And the text they took for a cut-off answer was the map's hover
reading ("212 m · Subtropical desert"), clipped to "Sub…" at every window
size because its line was a fixed 430px with the distance scale at its end.
"""
import pytest

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e


FIND_GROUND = """(kind) => {
  // A parallel run of land (or of open sea) wide enough for a stroke, found
  // on the saved ground itself and uncovered on screen.
  const live = window.mapEditor.live;
  const img = document.getElementById('active-map-img');
  const rect = window.AtlasMapGeometry.geoRectForImage(
    img, window.AtlasEditorBridge.currentGeoFrame());
  const wanted = height => kind === 'land' ? height > 50 : height < -400;
  const uncovered = (lat, lon) => {
    const point = window.AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    const hit = document.elementFromPoint(point.x, point.y);
    // The map's own bars (the pending-edit bar, the feedback note) sit
    // inside #map-container too; a stroke must start on the map itself.
    return hit && hit.closest('#map-container')
      && !hit.closest('#sculpt-change-bar, .sculpt-change-bar, #map-editor-feedback') ? point : null;
  };
  for (let lat = -40; lat <= 40; lat += 4) {
    for (let lon = -170; lon <= 150; lon += 4) {
      let fits = true;
      for (let dlat = -6; dlat <= 6 && fits; dlat += 2) {
        for (let dlon = -6; dlon <= 22 && fits; dlon += 2) {
          fits = wanted(live.heightAt(lat + dlat, lon + dlon));
        }
      }
      if (!fits) continue;
      const start = uncovered(lat, lon);
      const end = uncovered(lat, lon + 16);
      if (start && end) return { lat, lon, start, end };
    }
  }
  return null;
}"""


def open_forest_brush(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('forest')
    page.wait_for_function("() => window.mapEditor.live?.ready === true")
    # The brush-size slider is logarithmic; set kilometres directly.
    page.evaluate('window.mapEditor.setBrushRadiusKm(300)')
    if page.locator('#btn-minimize-sculptor').is_visible():
        page.locator('#btn-minimize-sculptor').click()
    return page


def canvas_pixels(page, points):
    """RGBA of the live canvas under each screen point."""
    return page.evaluate("""(points) => {
      const canvas = document.getElementById('sculpt-live-canvas');
      const box = canvas.getBoundingClientRect();
      const context = canvas.getContext('2d');
      return points.map(([x, y]) => Array.from(context.getImageData(
        Math.floor((x - box.left) / box.width * canvas.width),
        Math.floor((y - box.top) / box.height * canvas.height), 1, 1).data));
    }""", points)


def drag(page, start, end, *, finish=True, steps=10):
    page.mouse.move(start['x'], start['y'])
    page.mouse.down()
    page.mouse.move((start['x'] + end['x']) / 2, (start['y'] + end['y']) / 2, steps=steps)
    if finish:
        page.mouse.move(end['x'], end['y'], steps=steps)
        page.mouse.up()


def test_painting_forest_hatches_the_land_and_says_where_it_will_show(atlas_page):
    if atlas_page.viewport['width'] < 900:
        pytest.skip('compact World shares the stage with the Sculptor sheet')
    page = open_forest_brush(atlas_page)
    run = page.evaluate(FIND_GROUND, 'land')
    assert run, 'the fixture world has a stretch of land to paint'
    middle = ((run['start']['x'] + run['end']['x']) / 2,
              (run['start']['y'] + run['end']['y']) / 2)
    page.locator('#sculpt-live-canvas:not(.hidden)').wait_for(state='attached')
    # The live source is ready above; settle its scheduled drawing rather
    # than sampling a newly attached, still-zero-sized canvas.
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    page.wait_for_function("""() => {
      const canvas = document.querySelector('#sculpt-live-canvas');
      return canvas?.width > 0 && canvas.height > 0
        && window.mapEditor.live.ready && !window.mapEditor.live.frame;
    }""")
    # The stroke lies wherever the map is uncovered, on lowland or on a tan
    # range, so read a patch of it: the hatch is what must be green.
    patch = [(middle[0] + dx, middle[1] + dy)
             for dx in range(-24, 1, 3) for dy in range(-6, 7, 3)]
    before = canvas_pixels(page, [middle])[0]
    assert all(alpha == 0 for *_, alpha in canvas_pixels(page, patch)), 'nothing is painted yet'

    # While painting: the land under the brush is hatched at once, and the
    # status counts land, not the "0 km² changed" a moved-ground brush says.
    drag(page, run['start'], run['end'], finish=False)
    page.wait_for_function(
        "() => (window.mapEditor.live.summary()?.stroke_land_km2 || 0) > 0")
    page.wait_for_function(
        "() => /of land so far/.test(document.getElementById('sculpt-status').textContent)")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    during = canvas_pixels(page, [middle])[0]
    assert during != before, 'the stroke is drawn on the map while it is painted'
    painted = canvas_pixels(page, patch)
    assert any(green - red >= 20 and green > blue and alpha > 100
               for red, green, blue, alpha in painted), ('and it is drawn green', painted)
    page.mouse.move(run['end']['x'], run['end']['y'], steps=10)
    page.mouse.up()

    # After: no ground moved, the hatch stays, and the words say where the
    # forest will show.
    page.wait_for_function(
        "() => window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    summary = page.evaluate('window.mapEditor.live.summary()')
    assert summary['affected_cells'] == 0
    assert summary['forest_area_km2'] > 0 and summary['forest_cells'] > 0
    feedback = page.locator('#map-editor-feedback')
    feedback.wait_for(state='visible')
    assert 'Forest painted on' in feedback.inner_text()
    assert 'hatched green' in feedback.inner_text()
    assert 'Review & re-simulate' in feedback.inner_text()
    assert not page.locator('#map-editor-feedback.is-problem').count()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert canvas_pixels(page, [middle])[0] != before
    # The workbench, reopened, lists the stroke with its land and says what
    # the hatching is.
    if page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()
    page.locator('#sculpt-open-edits').click()
    entry = page.locator('#sculpt-pending-list li.is-woodland.is-forest')
    entry.wait_for(state='visible')
    assert 'km² of land' in entry.inner_text()
    assert int(entry.get_attribute('data-woodland-km2')) > 0
    status = page.locator('#sculpt-status').inner_text()
    assert 'hatching marks where you asked for forest' in status
    assert 'forest on' in page.locator('#sculpt-preview-summary').inner_text().lower()

    # Alt paints a clearing through it, in its own colour and its own row.
    page.locator('#btn-minimize-sculptor').click()
    # At 960x640 the pending-edit bar now covers the first stroke's row;
    # paint the clearing on land still in view.
    clear = page.evaluate(FIND_GROUND, 'land')
    assert clear, 'land is still uncovered for the clearing'
    page.keyboard.down('Alt')
    drag(page, clear['start'], clear['end'])
    page.keyboard.up('Alt')
    page.wait_for_function(
        "() => window.mapEditor.pendingEdits.elevation_nudges.length === 2")
    assert page.evaluate(
        "window.mapEditor.pendingEdits.elevation_nudges[1].tool") == 'clearing'
    assert page.evaluate('window.mapEditor.live.summary().clearing_area_km2') > 0 \
        or page.evaluate('window.mapEditor.live.summary().forest_area_km2') < summary['forest_area_km2']

    # Undo takes the hatch away with the strokes.
    page.locator('#btn-minimize-sculptor').focus()
    page.keyboard.press('Meta+z')
    page.keyboard.press('Meta+z')
    page.wait_for_function(
        "() => window.mapEditor.pendingEdits.elevation_nudges.length === 0")
    page.wait_for_function(
        "() => (window.mapEditor.live.summary()?.forest_cells || 0) === 0")


