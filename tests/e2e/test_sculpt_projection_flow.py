"""Sculpt stays registered to polar sheets and owns its edit shortcuts."""

import pytest

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e


def test_select_paint_and_undo_on_two_hemispheres(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('gott')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'gott'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=gott')
        && document.querySelector('#active-map-img').complete""")
    raise_sculptor(page)
    frame = page.evaluate("""() => {
      const img = document.getElementById('active-map-img');
      const view = window.AtlasEditorBridge.currentGeoFrame();
      return window.AtlasMapGeometry.geoRectForImage(img, view);
    }""")
    north = (frame['left'] + frame['width'] * .27,
             frame['top'] + frame['height'] * .52)
    south = (frame['left'] + frame['width'] * .73,
             frame['top'] + frame['height'] * .52)

    page.locator('[data-tool="select"]').click()
    page.locator('#btn-minimize-sculptor').click()
    assert page.locator('#editor-toolbar.is-minimized').count() == 1
    before = page.evaluate('({...window.AtlasEditorBridge.state.mapPan})')
    hit = page.evaluate("""([x,y]) => {
      const element = document.elementFromPoint(x,y);
      return {id:element?.id, className:element?.className,
        map:!!element?.closest('#map-container'),
        toolbar:document.getElementById('editor-toolbar').getBoundingClientRect().toJSON(),
        parent:document.getElementById('editor-toolbar').parentElement?.className,
        style:{bottom:getComputedStyle(document.getElementById('editor-toolbar')).bottom,
          height:getComputedStyle(document.getElementById('editor-toolbar')).height,
          position:getComputedStyle(document.getElementById('editor-toolbar')).position},
        coordinate:window.AtlasMapGeometry.pointToLatLon(
          window.AtlasMapGeometry.geoRectForImage(
            document.getElementById('active-map-img'),
            window.AtlasEditorBridge.currentGeoFrame()),x,y)};
    }""", list(north))
    assert hit['map'] and hit['coordinate'], (
        f"hit={hit['id']} panel={hit['toolbar']['x']},{hit['toolbar']['y']} "
        f"{hit['toolbar']['width']}x{hit['toolbar']['height']} "
        f"style={hit['style']} parent={hit['parent']}")
    page.mouse.click(*north)
    page.wait_for_function("""() => document.querySelector('#feature-selection-panel')
        ?.hidden === false""")
    page.mouse.move(*north)
    page.mouse.down()
    page.mouse.move(north[0] + 20, north[1] + 8, steps=3)
    page.mouse.up()
    assert page.evaluate('window.AtlasEditorBridge.state.mapPan') == before

    page.locator('#btn-minimize-sculptor').click()
    assert page.locator('#feature-selection-panel').is_visible()
    page.locator('[data-tool="mountain"]').click()
    page.locator('#editor-paint-toggle').check()
    page.locator('#btn-minimize-sculptor').click()
    page.mouse.move(*south)
    page.mouse.down()
    page.mouse.move(south[0] + 16, south[1] - 12, steps=5)
    page.mouse.up()
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'ready'
        && !window.mapEditor._previewAbort""")
    assert page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
        .every(op => op.lat < -60 && op.painted)""")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') >= 1
    assert page.evaluate('window.mapEditor.cumulativePreview.projection') == 'gott'
    assert page.locator('#sculpt-result-overlay').is_visible()
    assert page.evaluate("""() => document.querySelector('#sculpt-result-overlay')
        .naturalWidth === window.mapEditor.cumulativePreview.overlay_width""")

    stamps = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    assert page.evaluate("""() => window.mapEditor.history.at(-1).type
        === 'paint-stroke' && window.mapEditor.history.at(-1).values.length
        === window.mapEditor.pendingEdits.elevation_nudges.length""")
    page.locator('#btn-minimize-sculptor').focus()
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 0
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'idle'
        && !window.mapEditor._previewAbort""")
    page.keyboard.press('Meta+Shift+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'ready'
        && !window.mapEditor._previewAbort""")
    assert page.evaluate('window.AtlasMapProjection.activeId()') == 'gott'

    page.mouse.click(*north)
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.at(-1).lat') > 60
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'ready'
        && !window.mapEditor._previewAbort""")
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'ready'
        && !window.mapEditor._previewAbort""")

    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => window.mapEditor.cumulativePreview
        ?.projection === 'equirectangular'
        && window.AtlasMapProjection.activeId() === 'equirectangular'
        && !window.mapEditor._previewAbort""")
    page.locator('#map-projection-select').select_option('gott')
    page.wait_for_function("""() => window.mapEditor.cumulativePreview
        ?.projection === 'gott' && window.AtlasMapProjection.activeId() === 'gott'
        && !window.mapEditor._previewAbort""")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
    if page.locator('#map-view-menu').evaluate('element => element.open'):
        page.locator('#map-view-menu > summary').click()
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-radius-slider').focus()
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
