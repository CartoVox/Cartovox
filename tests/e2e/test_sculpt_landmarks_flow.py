"""Settlements and landmarks stay on the map, as targets, while sculpting.

A Delta V2 tester: "I think it would be great to have an overlay for editing
Settlements/Landmarks/etc. As of now, the settlement map doesn't line up with
the exact location, and the 'Landmarks' overlay disappears as soon as I hit
sculpt. So if I want to edit a city, I still have to make sure I'm blindly
clicking near the simulated space."

The Landmarks overlay now stays up in Sculpt (web/sculpt-landmarks.js): drawn
where the server's own projection puts each place, at any zoom; in Select a
marker names itself under the pointer, and a settlement's marker drags to
stage a move that shows at once and goes through the usual Undo and review.
Brushes keep the map. Nothing in the world changes until the author applies.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e

AUTHORED = ('world_data.npz', 'world_summary.json', 'overrides.json',
            'world.json', 'world_lore.json', 'world_features.geojson')


def authored_hashes(world: Path) -> dict:
    return {name: hashlib.sha256((world / name).read_bytes()).hexdigest()
            if (world / name).exists() else None for name in AUTHORED}


def choose_projection(page, projection):
    # Always chosen: a new world opens on Equal Earth, not the plain grid.
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option(projection)
    page.wait_for_function(f"""() => window.AtlasMapProjection.activeId() === '{projection}'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection={projection}')
        && document.querySelector('#active-map-img').complete""")
    if page.locator('#map-view-menu').evaluate('element => element.open'):
        page.locator('#map-view-menu > summary').click()


def open_select(atlas_page, projection='equirectangular'):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    choose_projection(page, projection)
    raise_sculptor(page)
    toggle = page.locator('#editor-show-landmarks')
    assert not toggle.is_checked()
    toggle.check()
    page.get_by_label('Sculpt tool', exact=True).select_option('select')
    # Clear the map of the panel, keeping the tool: on a phone the panel
    # covers the whole sheet.
    page.locator('#btn-minimize-sculptor').click()
    page.wait_for_function("""() => {
      const svg = document.getElementById('lore-map-overlay');
      return svg && !svg.classList.contains('hidden') && svg.classList.contains('is-sculpting')
        && svg.querySelector('.lore-marker[data-lore-feature="s1"]');
    }""")
    return page


def marker_centre(page, feature_id):
    return page.evaluate("""id => {
      const ring = document.querySelector(
        `#lore-map-overlay .lore-marker[data-lore-feature="${id}"] .lore-marker-ring`);
      const box = ring.getBoundingClientRect();
      return [box.x + box.width / 2, box.y + box.height / 2];
    }""", feature_id)


def assert_uncovered(page, point):
    hit = page.evaluate("""([x, y]) => {
      const element = document.elementFromPoint(x, y);
      return element?.closest('#map-container') ? null
        : (element?.id || element?.className || element?.tagName || 'nothing');
    }""", list(point))
    assert hit is None, f'{point} on the map is covered by {hit!r}'


def assert_markers_on_the_server_projection(page, projection):
    """Every marker sits where the server's projection of the base map puts
    its place, within a pixel and a half, at whatever zoom is showing."""
    from world.presentation import forward_fraction

    drawn = page.evaluate("""() => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      const markers = [...document.querySelectorAll(
        '#lore-map-overlay .lore-marker[data-lore-feature] .lore-marker-ring')].map(ring => {
          const marker = ring.closest('.lore-marker');
          const box = ring.getBoundingClientRect();
          return {id: marker.dataset.loreFeature, lat: +marker.dataset.lat,
            lon: +marker.dataset.lon, x: box.x + box.width / 2, y: box.y + box.height / 2};
        });
      return {rect: {left: rect.left, top: rect.top, width: rect.width, height: rect.height}, markers};
    }""")
    rect = drawn['rect']
    assert drawn['markers']
    for marker in drawn['markers']:
        fx, fy = forward_fraction(projection, marker['lon'], marker['lat'])
        expected = (rect['left'] + float(fx) * rect['width'],
                    rect['top'] + float(fy) * rect['height'])
        assert abs(marker['x'] - expected[0]) < 1.5, (marker, expected)
        assert abs(marker['y'] - expected[1]) < 1.5, (marker, expected)


def fitting_destination(world: Path, source: dict):
    """The nearest land Eastmere may move to by the server's own rule, a
    couple of cells away so the drag is a real one."""
    from world.feature_civilization import settlement_fit_grid
    from world.feature_edits import MIN_AUTHOR_SUITABILITY

    summary = json.loads((world / 'world_summary.json').read_text(encoding='utf-8'))
    with np.load(world / 'world_data.npz') as data:
        land = np.asarray(data['land'], dtype=bool)
        fit = settlement_fit_grid(data['suitability'], land)
    occupied = {(int(row['row']), int(row['col']))
                for group in ('cradles', 'secondary_centres', 'towns')
                for row in summary.get(group) or []}
    height, width = land.shape
    best = None
    for row in range(height):
        for col in range(width):
            if not land[row, col] or (row, col) in occupied:
                continue
            if not fit[row, col] >= MIN_AUTHOR_SUITABILITY:
                continue
            gap = max(abs(row - source['row']), abs(col - source['col']))
            if gap < 2:
                continue
            key = (gap, abs(row - source['row']) + abs(col - source['col']), row, col)
            if best is None or key < best[0]:
                best = (key, row, col)
    assert best, 'the fixture has no land a settlement may move to'
    _key, row, col = best
    return row, col, (90 - (row + 0.5) * 180 / height, -180 + (col + 0.5) * 360 / width)


def screen_point(page, lat, lon):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point['x'], point['y']


@pytest.mark.parametrize('projection', ['equirectangular', 'robinson'])
def test_drag_a_town_on_the_sculpt_overlay_and_review_the_staged_move(atlas_page, projection):
    world = Path(atlas_page.server.world_dir)
    page = open_select(atlas_page, projection)
    # Read once the world is open: its first open completes the saved lore's
    # political documents (world_read_common), before the Sculptor does anything.
    before = authored_hashes(world)
    assert page.locator('#editor-show-landmarks').is_checked()
    # The overlay is the author's own Landmarks choice, laid above the
    # editing layers and below the brush ring.
    assert page.evaluate("getComputedStyle(document.getElementById('lore-map-overlay')).zIndex") == '4'
    assert_markers_on_the_server_projection(page, projection)

    # Hover names the town and says what it can do.
    x, y = marker_centre(page, 's1')
    assert_uncovered(page, (x, y))
    page.mouse.move(x + 2, y + 1)
    hover = page.locator('#sculpt-landmark-overlay .sculpt-landmark-hover')
    hover.wait_for(state='attached')
    assert 'Eastmere' in hover.text_content()
    assert 'drag to move' in hover.text_content()
    assert page.locator('#lore-map-overlay .lore-marker[data-lore-feature="s1"].is-sculpt-hover').count() == 1

    # Drag it to land that takes a settlement.
    summary = json.loads((world / 'world_summary.json').read_text(encoding='utf-8'))
    source = summary['secondary_centres'][0]
    row, col, (lat, lon) = fitting_destination(world, source)
    tx, ty = screen_point(page, lat, lon)
    assert_uncovered(page, (tx, ty))
    page.mouse.down()
    page.mouse.move((x + tx) / 2, (y + ty) / 2, steps=6)
    page.mouse.move(tx, ty, steps=6)
    drag = page.locator('#sculpt-landmark-overlay .sculpt-landmark-drag')
    drag.wait_for(state='attached')
    page.wait_for_function("""() => document.querySelector('#sculpt-landmark-overlay .sculpt-landmark-drag')
        ?.dataset.dragFit === 'fits'""")
    assert 'Move Eastmere' in drag.text_content()
    # While it is carried, the land it may stand on is shown under it.
    # (Warped to the sheet's projection first, which takes a frame or two.)
    page.locator('#settlement-fit-overlay:not(.hidden)').wait_for(state='attached')
    page.mouse.up()

    page.wait_for_function("""() => (window.mapEditor.pendingEdits.feature_removals || [])
        .some(op => op.action === 'move' && op.feature_role === 's1')""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
        .find(op => op.action === 'move')""")
    assert (staged['target_row'], staged['target_col']) == (row, col)
    assert staged['feature_id'] == 'civilization:settlement:s1'
    # Shown at once: a ghost where it stands, the town where it is going.
    page.locator('#sculpt-landmark-overlay [data-pending-kind="move"][data-pending-name="Eastmere"]').wait_for(
        state='attached')
    assert page.locator('#lore-map-overlay .lore-marker[data-lore-feature="s1"].is-staged-away').count() == 1
    assert page.locator('#settlement-fit-overlay:not(.hidden)').count() == 0
    new = page.evaluate("""() => {
      const ring = document.querySelector('#sculpt-landmark-overlay [data-pending-kind="move"] .sculpt-landmark-new');
      const box = ring.getBoundingClientRect();
      return [box.x + box.width / 2, box.y + box.height / 2];
    }""")
    expected = screen_point(page, staged['target_lat'], staged['target_lon'])
    assert abs(new[0] - expected[0]) < 1.5 and abs(new[1] - expected[1]) < 1.5

    # It is an ordinary staged edit: listed, reviewed, undone.
    page.locator('#btn-minimize-sculptor').click()
    assert 'Move Eastmere' in page.locator('#sculpt-pending-list').inner_text()
    launches = []
    page.on('request', lambda request: launches.append(request.url)
            if request.url.endswith('/resimulate') else None)
    page.locator('#btn-apply-resimulate').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for(state='visible')
    assert page.locator('#text-input-eyebrow').inner_text() == 'Rebuild review'
    assert '1 added' in page.locator('#text-input-modal .rebuild-review-facts').inner_text()
    page.locator('#text-input-modal .modal-foot').get_by_role(
        'button', name='Cancel', exact=True).click()
    assert launches == []
    assert authored_hashes(world) == before

    page.locator('#btn-undo-edit').click()
    assert page.evaluate('window.mapEditor.pendingEdits.feature_removals.length') == 0
    page.wait_for_function("""() => !document.querySelector('#sculpt-landmark-overlay [data-pending-kind]')
        && !document.querySelector('#lore-map-overlay .is-staged-away')""")
    assert authored_hashes(world) == before


def test_markers_stay_registered_and_reachable_when_zoomed(atlas_page):
    page = open_select(atlas_page, 'mollweide')
    from world.presentation import forward_fraction
    original_width = page.locator('#active-map-img').bounding_box()['width']
    sites = page.locator('#lore-map-overlay .lore-marker[data-lore-feature]').evaluate_all(
        "nodes => nodes.map(node => ({id: node.dataset.loreFeature, lat: +node.dataset.lat, lon: +node.dataset.lon}))")
    expected = [{'id': site['id'], 'fx': float(forward_fraction('mollweide', site['lon'], site['lat'])[0]),
                 'fy': float(forward_fraction('mollweide', site['lon'], site['lat'])[1])}
                for site in sites]
    assert expected
    for _ in range(3):
        page.locator('#btn-zoom-in').click()
    page.wait_for_function("""({sites, width}) => {
      const image = document.getElementById('active-map-img');
      if (!image?.complete || !image.naturalWidth || image.getBoundingClientRect().width <= width * 1.5) return false;
      const rect = AtlasMapGeometry.geoRectForImage(image, AtlasEditorBridge.currentGeoFrame());
      return sites.every(site => {
        const marker = [...document.querySelectorAll('#lore-map-overlay .lore-marker')]
          .find(node => node.dataset.loreFeature === site.id);
        const box = marker?.querySelector('.lore-marker-ring')?.getBoundingClientRect();
        return box && Math.abs(box.x + box.width / 2 - (rect.left + site.fx * rect.width)) < 1.5
          && Math.abs(box.y + box.height / 2 - (rect.top + site.fy * rect.height)) < 1.5;
      });
    }""", arg={'sites': expected, 'width': original_width})
    assert page.evaluate('window.AtlasEditorBridge.state.mapZoom') > 1.5
    assert_markers_on_the_server_projection(page, 'mollweide')
    x, y = marker_centre(page, 's1')
    assert_uncovered(page, (x, y))
    # The reach grows with the drawn marker: its rim still names it.
    radius = page.evaluate("""() => document.querySelector(
        '#lore-map-overlay .lore-marker[data-lore-feature="s1"] .lore-marker-ring').getBoundingClientRect().width / 2""")
    page.mouse.move(x + radius + 2, y)
    page.locator('#sculpt-landmark-overlay .sculpt-landmark-hover[data-hover-name="Eastmere"]').wait_for(
        state='attached')
    # A click selects the town the marker names, not whatever else is here.
    page.mouse.click(x + 1, y)
    page.wait_for_function("() => window.mapEditor.selectedFeature?.id === 'civilization:settlement:s1'")
    assert page.locator('#lore-feature-card').is_hidden()
    # From the keyboard too: Enter on a marker selects it for editing and
    # does not open its lore card over the Sculptor.
    page.evaluate("""() => document.querySelector(
        '#lore-map-overlay .lore-marker[data-lore-feature="C1"]').focus({preventScroll: true})""")
    page.keyboard.press('Enter')
    page.wait_for_function("() => window.mapEditor.selectedFeature?.id === 'civilization:settlement:C1'")
    assert page.locator('#lore-feature-card').is_hidden()
    assert page.locator('#editor-toolbar[open]').count() == 1


def test_brushes_paint_over_the_landmarks_and_the_switch_hides_them(atlas_page):
    world = Path(atlas_page.server.world_dir)
    page = open_select(atlas_page)
    # After the first open's own lore completion, as in the drag journey.
    before = authored_hashes(world)
    x, y = marker_centre(page, 's1')
    # A brush owns the map: a stroke across a town paints, it does not pick
    # the town up.
    page.locator('#btn-minimize-sculptor').click()
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    page.locator('#btn-minimize-sculptor').click()
    page.wait_for_function('() => window.mapEditor.live?.ready === true')
    assert page.locator('#lore-map-overlay:not(.hidden)').count() == 1
    page.mouse.move(x - 20, y)
    page.mouse.down()
    page.mouse.move(x + 20, y, steps=8)
    page.mouse.up()
    page.wait_for_function('() => window.mapEditor.pendingEdits.elevation_nudges.length === 1')
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0].mode") == 'stroke'
    assert page.evaluate('window.mapEditor.pendingEdits.feature_removals.length') == 0
    assert page.evaluate('window.mapEditor.selectedFeature') is None
    assert page.locator('#sculpt-landmark-overlay .sculpt-landmark-hover').count() == 0

    # The switch is the Sculptor's own and is remembered with the world.
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-show-landmarks').uncheck()
    page.wait_for_function("() => document.getElementById('lore-map-overlay').classList.contains('hidden')")
    stored = page.evaluate("""() => JSON.parse(localStorage.getItem(
        'cartovox.loreOverlay.' + window.AtlasEditorBridge.state.activeWorldId))""")
    assert stored['sculpt'] is False
    page.locator('#editor-show-landmarks').check()
    page.wait_for_function("() => !document.getElementById('lore-map-overlay').classList.contains('hidden')")
    # Closing the Sculptor puts its layer away with it.
    page.locator('#btn-close-sculptor').click()
    page.wait_for_function("""() => !document.getElementById('lore-map-overlay').classList.contains('is-sculpting')""")
    assert authored_hashes(world) == before
