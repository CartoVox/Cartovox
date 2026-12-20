"""The tilted city (Delta V15): the city builder's Tilted view shows the plan from an
oblique camera, turns and tilts it from the keyboard and by dragging, and saves a PNG of
it, with nothing in the dialog cut off."""
import io

import pytest

from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

BUILDER = 'window.CartoVoxCityBuilder'
SETTLED = (f'{BUILDER}.view.lastOblique && {BUILDER}.view.lastOblique.over===3'
           ' && document.querySelector(".city-oblique-stage").getAttribute("aria-busy")==="false"')


def test_the_city_tilts_turns_and_saves_a_picture(atlas_page):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('60000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    page.wait_for_function('document.getElementById("city-status").textContent.startsWith("Planned ")', timeout=120000)
    page.evaluate(f'(()=>{{const v={BUILDER}.view;v.fit();v.zoomBy(6);}})()')

    # The tilted view is in the map strip's More menu.
    page.locator('#city-view-more').click()
    page.locator('#city-oblique-open').click()
    page.locator('#city-oblique').wait_for()
    page.wait_for_function(SETTLED, timeout=60000)
    first = page.evaluate(f'{BUILDER}.view.lastOblique')
    assert first['pitch'] == 52 and first['turn'] == 0 and first['width'] > 100, first
    # The picture is painted: the canvas holds more than the empty stage.
    inked = page.evaluate("""() => {
      const c = document.getElementById('city-oblique-canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++;
      return n / (c.width * c.height);
    }""")
    assert inked > 0.2, inked
    assert scan(page) == [], format_rows(scan(page))

    # The arrow keys turn and tilt it; a drag turns it further.
    page.locator('#city-oblique-canvas').focus()
    page.keyboard.press('ArrowLeft')
    page.keyboard.press('ArrowDown')
    page.wait_for_function(f'{BUILDER}.view.lastOblique.turn===15 && {BUILDER}.view.lastOblique.pitch===57 && ({SETTLED})',
                           timeout=30000)
    box = page.locator('#city-oblique-canvas').bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] / 2 - 100, box['y'] + box['height'] / 2, steps=5)
    page.mouse.up()
    page.wait_for_function(f'{BUILDER}.view.lastOblique.turn===55 && ({SETTLED})', timeout=30000)

    # The whole city, then a picture of it.
    page.locator('#city-oblique-area').select_option('city')
    page.wait_for_function(f'{BUILDER}.view.lastOblique.sheet && ({SETTLED})', timeout=60000)
    with page.expect_download(timeout=120000) as event:
        page.locator('#city-oblique-save').click()
    data = event.value.path().read_bytes()
    page.wait_for_function('document.getElementById("city-oblique-note").textContent.startsWith("Saved ")', timeout=60000)
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        assert image.mode == 'RGBA' and max(image.size) > 1500, image.size
        saved = page.evaluate(f'{BUILDER}.view.lastOblique.saved')
        assert image.size == (saved['width'], saved['height'])

    page.locator('#city-oblique [data-panel-close]').click()
    page.locator('#city-oblique').wait_for(state='detached')
    assert page.evaluate('document.activeElement.id') == 'city-view-more'
