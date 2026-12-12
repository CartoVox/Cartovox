"""The source globe and flat strip in Ring Create's Terrain step."""
import json
import math

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step, show_flat_world_card
from conftest import _remove_fixture_tree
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
    width, height, labels = globe.evaluate('canvas => [canvas.width, canvas.height, canvas.labelBounds]')
    assert width == height
    assert set(labels) >= {'A', 'B'}
    assert labels['B']['left'] > width * 0.8
    for box in labels.values():
        assert 1 <= box['left'] < box['right'] <= width - 1
        assert 1 <= box['top'] < box['bottom'] <= width - 1
    assert globe.evaluate('canvas => getComputedStyle(canvas).borderRadius') == '0px'
    expect(dialog.get_by_role('button', name='Placer le point B')).to_be_visible()
    dialog.get_by_role('button', name='Placer la couture').click()
    expect(dialog.locator('.ring-picker-reading')).to_contain_text('Cliquez sur le globe pour placer la couture')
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


@pytest.mark.viewports('desktop')
def test_seam_click_reaches_the_strip_and_build(atlas_page, atlas_server):
    page = atlas_page.page
    dialog, globe = _open_picker(page, atlas_server)
    strip = dialog.locator('.ring-globe-strip img')
    phase = dialog.locator('[name=ring_globe_phase_deg]')
    inclination = dialog.locator('[name=ring_inclination_deg]')
    node = dialog.locator('[name=ring_node_deg]')
    inclination.fill('90')
    expect(strip).to_be_visible(timeout=60_000)
    place_seam = dialog.get_by_role('button', name='Place seam', exact=True)
    place_seam.click()
    expect(place_seam).to_have_attribute('aria-pressed', 'true')

    def click_globe(x, y):
        globe.scroll_into_view_if_needed()
        box = globe.bounding_box()
        globe.click(position={'x': box['width'] * x, 'y': box['height'] * y})

    click_globe(.02, .02)  # The clear corner is outside the globe.
    expect(phase).to_have_value('0')
    assert inclination.input_value() == '90' and node.input_value() == '0'

    def seam_preview(mode, angle):
        def matches(response):
            if not response.url.endswith('/api/ringworld/candidate'):
                return False
            settings = response.request.post_data_json['settings']
            return (settings['ring_globe_mode'] == mode
                    and abs(abs(settings['ring_globe_phase_deg']) - angle) < 1)

        return page.expect_response(matches, timeout=60_000)

    # A meridian through the poles: click off the midline at the same
    # along-belt coordinate as the camera centre, 15° north of the node.
    with seam_preview('great_circle', 165) as preview:
        click_globe(.65, .5)
    clicked_phase = float(phase.input_value())
    assert clicked_phase == pytest.approx(-165, abs=0.7)
    settings = preview.value.request.post_data_json['settings']
    assert (settings['ring_inclination_deg'], settings['ring_node_deg'], settings['ring_globe_phase_deg']) == (
        90, 0, clicked_phase)
    expect(strip).to_have_attribute('src', preview.value.json()['image'])

    page.evaluate('''() => {
      const real = window.fetch;
      window.fetch = (url, init) => {
        if (!String(url).endsWith('/api/flat-world/build')) return real(url, init);
        window.checkedBuild = JSON.parse(init.body);
        return Promise.resolve(Response.json({error: 'Held by the journey'}, {status: 400}));
      };
    }''')
    ring_step(dialog, 'build')
    dialog.get_by_role('button', name='Build ringworld').click()
    page.wait_for_function('window.checkedBuild')
    assert page.evaluate('checkedBuild.settings') == settings

    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_globe_mode]').select_option('full_wrap')
    expect(place_seam).to_be_hidden()
    with seam_preview('full_wrap', 180) as wrapped:
        click_globe(.5, .5)
    wrapped_phase = phase.input_value()
    assert abs(float(wrapped_phase)) == pytest.approx(180, abs=0.7)
    expect(strip).to_have_attribute('src', wrapped.value.json()['image'])

    globe.scroll_into_view_if_needed()
    box = globe.bounding_box()
    x, y = (box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y, steps=3)
    page.mouse.up()
    expect(phase).to_have_value(wrapped_phase)


@pytest.mark.viewports('desktop', reason='resize the open Terrain step to a docked window')
def test_docked_globe_source_and_belt_mode_can_be_read(atlas_page, atlas_server):
    page = atlas_page.page
    dialog, _ = _open_picker(page, atlas_server)
    page.set_viewport_size({'width': 900, 'height': 720})
    dialog.locator('[name=controls]').select_option('advanced')
    for name in ('ring_globe', 'ring_globe_mode'):
        menu = dialog.locator(f'[name={name}]')
        menu.scroll_into_view_if_needed()
        text = menu.locator('option:checked').inner_text()
        clipped = [row for row in scan(page) if row['text'] == text]
        assert not clipped, format_rows(clipped)


@pytest.mark.viewports('minimum', reason='the globe, points and strip fit the smallest desktop')
def test_bent_belt_build_and_reopen(atlas_page, atlas_server, tmp_path):
    page = atlas_page.page
    dialog, globe = _open_picker(page, atlas_server)
    ring_step(dialog, 'size')
    dialog.locator('[name=flat_height_km]').fill('600')
    ring_step(dialog, 'terrain')
    dialog.locator('[data-point=bend]').click()
    editor = dialog.locator('.ring-bends')
    editor.get_by_role('button', name='Add point').click()
    expect(editor.locator('option')).to_have_count(7)
    editor.get_by_role('button', name='Remove point').click()
    expect(editor.locator('option')).to_have_count(6)
    slider = editor.get_by_role('slider')
    slider.press('End')
    expect(dialog.locator('.ring-fold')).to_contain_text('narrower')
    assert not dialog.locator('[name=ring_globe]').evaluate('el => el.validity.valid')
    editor.get_by_role('button', name='Reset to circle').click()
    expect(slider).to_have_value('0')
    for count in (5, 4):
        editor.get_by_role('button', name='Remove point').click()
        expect(editor.locator('option')).to_have_count(count)
    strip = dialog.locator('.ring-globe-strip img')
    expect(strip).to_be_visible(timeout=60_000)
    straight = strip.get_attribute('src')
    globe.evaluate("el => el.scrollIntoView({block: 'center'})")
    globe.screenshot(path=tmp_path / 'straight.png')
    box = globe.bounding_box()
    x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    radius = box['width']/2 - 8
    # Resizing centres the globe on point 1. Pull the strip up to the
    # fixture continent’s north coast at 52.5° N, outside the original ±9°.
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y - radius*math.sin(math.radians(50)), steps=8)
    page.mouse.up()
    expect(dialog.locator('.ring-distortion')).to_contain_text('squeezed')
    bends = [float(v) for v in dialog.locator('[name=ring_path_offsets]').input_value().split(',')]
    assert bends == [pytest.approx(50, abs=1), 0, 0, 0]
    expect(strip).not_to_have_attribute('src', straight, timeout=60_000)
    expect(strip).to_be_visible(timeout=60_000)
    globe.screenshot(path=tmp_path / 'bent.png')
    assert dialog.evaluate('el => el.scrollWidth <= el.clientWidth')
    assert dialog.locator('.ring-picker').evaluate('el => el.scrollWidth <= el.clientWidth')
    ring_step(dialog, 'build')
    dialog.locator('[name=generated_lore]').select_option('none')
    with page.expect_response('**/api/flat-world/build') as started:
        dialog.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert cfg['ring_path_offsets'] == bends
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        show_flat_world_card(page)
        page.locator('#map-view-menu > summary').click()
        page.locator('#ringworld-new-from-settings').click()
        variant = page.locator('#ringworld-variant-dialog')
        ring_step(variant, 'terrain')
        variant.locator('[data-point=bend]').click()
        expect(variant.locator('.ring-bends input')).to_have_value(str(bends[0]).removesuffix('.0'))
    finally:
        _remove_fixture_tree(world_dir)
