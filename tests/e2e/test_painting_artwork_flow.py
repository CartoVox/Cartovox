"""Painting leftovers: scatter the author's own artwork (from the map or the
shared artwork library), painted stamps in the map's look, and paint in the
exported objects SVG."""
import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw
from test_cartography_flow import _open_render
from test_render_painting_flow import _open_painting, _painting

pytestmark = pytest.mark.e2e

#: The editor canvas's colour, as a digest of its opaque pixels.
EDITOR_COLOURS = """() => {
  const el = document.querySelector('[data-paint-canvas="base"]');
  const data = el.getContext('2d').getImageData(0, 0, el.width, el.height).data;
  let sum = 0, count = 0;
  for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 200) { sum += data[i] * 3 + data[i + 1] * 5 + data[i + 2] * 7; count++; }
  return [count, sum];
}"""


def _art(tmp_path):
    image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(image).polygon([(32, 2), (62, 62), (2, 62)], fill=(214, 40, 160, 255))
    path = tmp_path / 'spire.png'
    image.save(path)
    return path


def _drag(page, start, end):
    page.locator('#render-object-canvas').evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    box = page.locator('#render-object-canvas').bounding_box()
    page.mouse.move(box['x'] + box['width'] * start[0], box['y'] + box['height'] * start[1])
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * end[0], box['y'] + box['height'] * end[1], steps=12)
    page.mouse.up()


def test_scatter_own_artwork_follow_the_look_and_export_paint_as_svg(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    _open_painting(page)
    status = page.locator('#render-paint-status')

    # Painted trees, then the same painting under another look.
    page.locator('#render-paint-tool').select_option('stamp')
    page.locator('#render-paint-stamp').select_option('forest')
    page.locator('#render-paint-stamp-size').fill('1.5')
    looks = []
    with page.expect_response(lambda response: 'painting_look=' in response.url):
        _drag(page, (.25, .6), (.6, .7))
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Scattered stamps')")
    page.wait_for_function("document.querySelector('[data-paint-canvas=\"base\"]')?.dataset.complete === 'true'")
    looks.append(page.evaluate(EDITOR_COLOURS))
    # The palette is in Render Studio's Look task (0.9.8), the painting in Artwork.
    page.get_by_role('tab', name='Look', exact=True).click()
    with page.expect_response(lambda response: 'painting_look=ember' in response.url):
        page.locator('#render-palette').select_option('ember')
    page.get_by_role('tab', name='Artwork', exact=True).click()
    page.wait_for_function("document.querySelector('[data-paint-canvas=\"base\"]')?.dataset.complete === 'true'")
    # A completed old canvas alone cannot establish that Ember's decoded stamp
    # sheet has repainted it. Wait for the actual opaque-pixel colour change.
    page.wait_for_function(f"""before => {{
      const [count, sum] = ({EDITOR_COLOURS})();
      return count > 50 && Math.abs(sum / count - before[1] / before[0])
        > Math.abs(before[1] / before[0]) * .02;
    }}""", arg=looks[0])
    looks.append(page.evaluate(EDITOR_COLOURS))
    assert looks[0][0] > 50 and looks[1][0] > 50
    assert looks[0][1] / looks[0][0] != pytest.approx(looks[1][1] / looks[1][0], rel=.02), looks

    # The author's own artwork, brought into the map, scattered along a stroke.
    page.locator('summary').filter(has_text='Custom art library').first.click()
    page.locator('#render-art-upload').set_input_files(_art(tmp_path))
    page.locator('#render-art-status').get_by_text('Artwork imported', exact=False).wait_for()
    page.locator('#render-paint-tool').select_option('stamp')
    page.locator('#render-paint-stamp').select_option('art')
    assert page.locator('#render-paint-art option').count() == 1
    assert page.locator('#render-paint-snow').is_disabled()
    page.locator('#render-paint-stamp-size').fill('3')
    _drag(page, (.2, .25), (.7, .3))
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Scattered stamps')")
    painted = _painting(page, tmp_path, 'painted.json')
    assert [stroke['stamp'] for stroke in painted] == ['forest', 'art']
    asset = painted[1]['asset']
    assert asset == page.locator('#render-paint-art').input_value()

    # The same artwork through the shared artwork library's Scatter button.
    page.locator('#render-paint-stamp').select_option('forest')
    library = page.locator('#artwork-library-panel')
    if not library.evaluate('el => el.open'):
        library.locator('summary').click()
    page.locator('#artwork-library-save').click()
    page.locator('#artwork-library-status').get_by_text('Saved', exact=False).wait_for()
    page.wait_for_function("document.querySelectorAll('#artwork-library-list option').length >= 1")
    page.locator('#artwork-library-scatter').click()
    page.locator('#artwork-library-status').get_by_text('Paint on the canvas to scatter it', exact=False).wait_for()
    assert page.locator('#render-paint-tool').input_value() == 'stamp'
    assert page.locator('#render-paint-stamp').input_value() == 'art'
    assert page.locator('#render-paint-art').input_value() == asset
    assert page.locator('#render-object-mode').input_value() == 'paint'

    # Artwork that only paint uses counts as used: nothing to clean up.
    assert page.locator('#btn-art-prune').is_disabled()
    assert '· used' in page.locator('#render-art-list option').first.inner_text()

    # The export's objects SVG carries each layer's paint as a picture.
    page.get_by_role('tab', name='Look', exact=True).click()
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=90000)
    manifest_path = max((atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json'), key=lambda p: p.stat().st_mtime)
    manifest = json.loads(manifest_path.read_text())
    assert manifest['object_svg'] == 'objects.svg'
    svg = (manifest_path.parent / 'objects.svg').read_text()
    assert 'data-painting="base"' in svg
    layer = next(item for item in manifest['layers'] if item['id'] == 'objects')
    pixels = np.asarray(Image.open(manifest_path.parent / layer['file']).convert('RGBA'))
    magenta = (pixels[..., 0] > 170) & (pixels[..., 1] < 90) & (pixels[..., 2] > 120) & (pixels[..., 3] > 200)
    assert magenta.sum() > 100  # the scattered artwork itself
