"""Fill water in the city builder (1.0.1): an imported heightmap's sea filled to a height
in one step, its island left standing, and a city planned on the coast it made."""
import struct
import zlib

import pytest

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import open_builder

pytestmark = pytest.mark.e2e

INTENT = f'{BUILDER}.editor.intent'


def island_png(side=64):
    """A grey heightmap, black at its edges, rising to an island in the middle."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    middle = (side - 1) / 2
    rows = b''.join(b'\0' + bytes(max(0, 255 - int(((c - middle) ** 2 + (r - middle) ** 2) ** .5 * 255 / (side * .3)))
                                  for c in range(side)) for r in range(side))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


@pytest.mark.viewports('desktop', reason='drawing on the map; the phone layout is scanned inside the journey')
def test_a_heightmap_sea_filled_to_a_height_keeps_its_island_and_plans_a_coast(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    # The heightmap import is a specialist tool: show everything.
    page.evaluate("""() => {
      const key = 'cartovox.appPreferences.v1';
      const prefs = JSON.parse(localStorage.getItem(key) || '{}');
      prefs.workspace = {...(prefs.workspace || {}), surface: 'everything'};
      localStorage.setItem(key, JSON.stringify(prefs));
      dispatchEvent(new StorageEvent('storage', {key}));
    }""")
    page.locator('#city-name').fill('Holm')
    page.locator('#city-population').fill('3000')
    page.get_by_role('button', name='Draw the ground first', exact=True).click()
    status(page, 'Draw the ground first')
    page.wait_for_function(f"{BUILDER}.editor.tool==='terrain'")
    options = page.locator('#city-tool-options')

    options.get_by_role('button', name='Heightmap import', exact=True).click()
    picture = tmp_path / 'island.png'
    picture.write_bytes(island_png())
    options.locator('input[type=file]').set_input_files(str(picture))
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')

    # Fill water at a sea level: the outline it would fill shows before it is kept.
    options.get_by_role('button', name='Fill water', exact=True).click()
    assert options.get_by_role('button', name='Sea level', exact=True).get_attribute('aria-pressed') == 'true'
    page.wait_for_function("() => document.querySelectorAll('.city-ov-fill').length === 1")
    page.wait_for_function("() => /About \\d+% of the sheet fills/.test(document.querySelector('.city-fill-note')?.textContent || '')")
    # A higher sea: the outline follows it.
    before = page.locator('.city-ov-fill').get_attribute('d')
    height = options.get_by_role('spinbutton', name='Water height')
    height.fill('20')
    height.press('Enter')
    page.wait_for_function("(before) => document.querySelector('.city-ov-fill')?.getAttribute('d') !== before", arg=before)
    page.screenshot(path=str(tmp_path / 'fill-preview.png'))
    options.get_by_role('button', name='Fill', exact=True).click()
    page.wait_for_function(f'{INTENT}.terrainEdits.length===2')
    edit = page.evaluate(f'{INTENT}.terrainEdits[1]')
    assert edit['op'] == 'fill' and edit['mode'] == 'sea' and edit['kind'] == 'sea' and edit['level_m'] == 20

    # The sketch's ground: sea at the edges, the island dry in the middle.
    ground = page.evaluate(f"""() => {{
      const doc = {BUILDER}.state.doc, field = doc.terrain, [x, y, w, h] = field.extent;
      return {{bodies: field.water.filter(b => b.id === '{edit['id']}').map(b => b.kind),
               island: field.isWet([x + w / 2, y + h / 2]), corner: field.isWet([x + w * .03, y + h * .03])}};
    }}""")
    assert ground == {'bodies': ['sea'], 'island': False, 'corner': True}, ground
    tiles_settled(page)
    page.screenshot(path=str(tmp_path / 'fill-done.png'))
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 390, 'height': 844})
    # On a phone the Inspector, which holds the tool's options, opens on asking.
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-reopen').click()
    page.locator('#city-inspection-panel').wait_for()
    options.get_by_role('button', name='Fill', exact=True).scroll_into_view_if_needed()
    assert scan(page) == [], format_rows(scan(page))
    page.screenshot(path=str(tmp_path / 'fill-phone.png'))
    page.set_viewport_size({'width': 1440, 'height': 900})

    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ', timeout=180000)
    tiles_settled(page)
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert [e['op'] for e in header['intent']['terrainEdits']] == ['heightmap', 'fill']
    assert header['population']['placed'] > 1500
    assert page.evaluate(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.kind==='sea'&&b.source==='authored')")
    page.screenshot(path=str(tmp_path / 'fill-city.png'))
