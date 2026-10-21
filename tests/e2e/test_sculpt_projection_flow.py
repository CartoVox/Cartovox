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
    page.get_by_label('Sculpt tool', exact=True).select_option('select')
    page.locator('#btn-minimize-sculptor').click()
    assert page.locator('#editor-toolbar.is-minimized').count() == 1
    frame = page.evaluate("""() => {
      const img = document.getElementById('active-map-img');
      const view = window.AtlasEditorBridge.currentGeoFrame();
      return window.AtlasMapGeometry.geoRectForImage(img, view);
    }""")
    north = (frame['left'] + frame['width'] * .27,
             frame['top'] + frame['height'] * .52)
    south = (frame['left'] + frame['width'] * .73,
             frame['top'] + frame['height'] * .52)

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
    # A brush paints: one hand movement is one stroke record, drawn live
    # through the Gott projection by the browser's own engine.
    page.get_by_label('Sculpt tool', exact=True).select_option('mountains')
    page.locator('#btn-minimize-sculptor').click()
    page.wait_for_function("() => window.mapEditor.live?.ready === true")
    page.mouse.move(*south)
    page.mouse.down()
    # The same short arc near the pole on every sheet: at compact width the
    # Sculpt band draws the whole Gott sheet only ~100 px wide, where a fixed
    # 20 px drag would cross the southern hemisphere.
    page.mouse.move(south[0] + frame['width'] * .025, south[1] - frame['height'] * .04, steps=5)
    page.mouse.up()
    page.wait_for_function("() => window.mapEditor.previewStatus === 'ready'")
    assert page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
        .every(op => op.mode === 'stroke' && op.path.every(node => node.lat < -60))""")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 1
    assert page.locator('#sculpt-live-canvas').is_visible()

    stamps = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')
    assert page.evaluate("""() => window.mapEditor.history.at(-1).type
        === 'pending-add'""")
    page.locator('#btn-minimize-sculptor').focus()
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 0
    page.keyboard.press('Meta+Shift+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
    page.wait_for_function("() => window.mapEditor.previewStatus === 'ready'")
    assert page.evaluate('window.AtlasMapProjection.activeId()') == 'gott'

    # A click with a brush is one dab, and it lands in the north.
    page.mouse.click(*north)
    assert page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
        .at(-1).path[0].lat""") > 60
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps

    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId()
        === 'equirectangular' && window.mapEditor.previewStatus === 'ready'""")
    page.locator('#map-projection-select').select_option('gott')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'gott'
        && window.mapEditor.previewStatus === 'ready'""")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps
    if page.locator('#map-view-menu').evaluate('element => element.open'):
        page.locator('#map-view-menu > summary').click()
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#editor-radius-slider').focus()
    page.keyboard.press('Meta+z')
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == stamps


@pytest.mark.parametrize('projection', ['robinson', 'mollweide'])
def test_where_settlements_fit_lies_on_the_sheet_in_any_projection(atlas_page, projection):
    """A tester's settlements layer sat off the land unless the map was Stretched.

    The suitability raster comes in degrees. The browser now warps it to the
    sheet, and it must land where the server's own warp of the same picture
    lands -- the warp the base map is drawn with.
    """
    import base64
    import io

    import numpy as np
    from PIL import Image
    from world.presentation import project_png_bytes

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option(projection)
    page.wait_for_function(f"""() => window.AtlasMapProjection.activeId() === '{projection}'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection={projection}')
        && document.querySelector('#active-map-img').complete""")
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('settlement')
    assert page.locator('#editor-settlement-fit').is_checked()
    overlay = page.locator('#settlement-fit-overlay')
    page.wait_for_function("""() => {
      const image = document.getElementById('settlement-fit-overlay');
      return image && !image.classList.contains('hidden')
        && image.getAttribute('src')?.startsWith('blob:') && image.complete;
    }""")
    source, warped = page.evaluate("""async () => {
      const image = document.getElementById('settlement-fit-overlay');
      const canvas = document.createElement('canvas');
      canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
      canvas.getContext('2d').drawImage(image, 0, 0);
      return [window.mapEditor.settlementFit.overlay, canvas.toDataURL('image/png')];
    }""")
    shown = Image.open(io.BytesIO(base64.b64decode(warped.split(',', 1)[1]))).convert('RGBA')
    # The same picture through the server's projection of whole-world PNGs,
    # at the size the browser drew it.
    expected = Image.open(io.BytesIO(project_png_bytes(
        base64.b64decode(source.split(',', 1)[1]), projection,
        width=shown.width))).convert('RGBA').resize(shown.size, Image.NEAREST)
    # The layer paints at alpha 110-120; half of that separates painted
    # cells from the soft edges of the server's resampling.
    painted_expected = np.asarray(expected)[..., 3] > 60
    painted_shown = np.asarray(shown)[..., 3] > 60
    differs = painted_expected ^ painted_shown
    assert painted_expected.mean() > 0.05
    # Only the edges of painted areas may differ (the server resamples with
    # soft edges). A misregistered layer disagrees inside them as well.
    padded = np.pad(painted_shown, 1, mode='edge')
    edge = np.zeros_like(painted_shown)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            edge |= padded[1 + dy:padded.shape[0] - 1 + dy,
                           1 + dx:padded.shape[1] - 1 + dx] != painted_shown
    assert not (differs & ~edge).any(), int((differs & ~edge).sum())
    assert differs.mean() < 0.04, differs.mean()
    # And the overlay is laid over the same rectangle as the sheet itself.
    box = overlay.bounding_box()
    plate = page.evaluate("""() => window.AtlasMapGeometry.geoRectInLayout(
        document.getElementById('active-map-img'), window.AtlasEditorBridge.currentGeoFrame())""")
    assert abs(box['width'] - plate['width']) < 2 and abs(box['height'] - plate['height']) < 2
