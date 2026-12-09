"""The source globe and flat strip in Ring Create's Terrain step."""
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _open_picker(page, atlas_server):
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_globe]').select_option(atlas_server.world_dir.name)
    globe = dialog.locator('.ring-picker-canvas')
    expect(globe).to_be_visible()
    expect(globe).not_to_have_attribute('data-draws', '0')
    return dialog, globe


@pytest.mark.viewports('compact', reason='exercise labels at the limb on the narrow workshop')
def test_point_labels_fit_at_the_globe_limb(atlas_page, atlas_server):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'fr'}})")
    atlas_page.reload()
    expect(page.locator('html')).to_have_attribute('lang', 'fr')
    page.evaluate('''() => {
      const fillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (text, x, y) {
        if (this.canvas.matches('.ring-picker-canvas')) {
          const m = this.measureText(text);
          (this.canvas.labelBounds ??= {})[text] = {
            left: x - m.actualBoundingBoxLeft, right: x + m.actualBoundingBoxRight,
            top: y - m.actualBoundingBoxAscent, bottom: y + m.actualBoundingBoxDescent,
          };
        }
        return fillText.apply(this, arguments);
      };
    }''')
    dialog, globe = _open_picker(page, atlas_server)
    globe.scroll_into_view_if_needed()
    # B starts at the right limb. Keep its ink and halo inside the canvas
    # and leave the rectangular drawing surface free of a mask.
    width, labels = globe.evaluate('canvas => [canvas.width, canvas.labelBounds]')
    assert set(labels) >= {'A', 'B'}
    assert labels['B']['left'] > width * 0.8
    for box in labels.values():
        assert 1 <= box['left'] < box['right'] <= width - 1
        assert 1 <= box['top'] < box['bottom'] <= width - 1
    assert globe.evaluate('canvas => getComputedStyle(canvas).borderRadius') == '0px'
    expect(dialog.get_by_role('button', name='Placer le point B')).to_be_visible()
    rows = scan(page, also='.ring-picker-reading')
    assert not rows, format_rows(rows)


@pytest.mark.viewports('desktop')
def test_belt_width_updates_the_globe_and_the_live_strip(atlas_page, atlas_server):
    page = atlas_page.page
    dialog, globe = _open_picker(page, atlas_server)
    strip = dialog.locator('.ring-globe-strip img')
    expect(strip).to_be_visible(timeout=60_000)
    first = strip.get_attribute('src')

    def latitude_42():
        # The untouched camera looks from 15° N. At this pixel, 42° N is
        # inside the 4,000 km belt and outside the 2,000 km one.
        return globe.evaluate('''canvas => Array.from(canvas.getContext('2d').getImageData(
          Math.floor(canvas.width / 2), Math.floor(canvas.height * 0.28), 1, 1).data)''')

    narrow = latitude_42()
    ring_step(dialog, 'size')
    dialog.locator('[name=flat_height_km]').fill('4000')
    ring_step(dialog, 'terrain')
    expect(strip).to_be_visible(timeout=60_000)
    expect(strip).not_to_have_attribute('src', first)
    assert latitude_42() != narrow

    ring_step(dialog, 'size')
    dialog.locator('[name=flat_width_km]').fill('24000')
    with page.expect_response('**/api/ringworld/candidate', timeout=60_000) as preview:
        ring_step(dialog, 'terrain')
    settings = preview.value.request.post_data_json['settings']
    assert (settings['flat_width_km'], settings['flat_height_km']) == (24000, 4000)
    expect(strip).to_have_attribute('src', preview.value.json()['image'])
    assert latitude_42() == narrow
