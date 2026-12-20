"""TT-5: Isometric town view and 4K export — shared 2:1 dimetric camera, purpose-driven
building heights, roofs in the city's active look, 3D cast shadows, corner rotation by
button and keyboard, and 4K PNG export for both 8k and 60k towns."""
import io

import pytest
from PIL import Image

from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

BUILDER = 'window.CartoVoxCityBuilder'
SETTLED = (f'{BUILDER}.view.lastOblique && {BUILDER}.view.lastOblique.over===3'
           ' && document.querySelector(".city-oblique-stage").getAttribute("aria-busy")==="false"')


def _mean_rgb(png_bytes):
    with Image.open(io.BytesIO(png_bytes)) as img:
        img.load()
        assert img.mode == 'RGBA'
        small = img.resize((min(256, img.width), min(256, img.height)))
        raw = small.tobytes()
        px = [(raw[i], raw[i + 1], raw[i + 2], raw[i + 3]) for i in range(0, len(raw), 4)]
        opaque = [p for p in px if p[3] > 200]
        assert len(opaque) > len(px) * 0.15, f'mostly empty image: {len(opaque)}/{len(px)}'
        r = sum(p[0] for p in opaque) / len(opaque)
        g = sum(p[1] for p in opaque) / len(opaque)
        b = sum(p[2] for p in opaque) / len(opaque)
        return img.size, (r, g, b)


def test_isometric_view_follows_look_turns_corners_and_exports_4k_8k_town(atlas_page):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('8000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    page.wait_for_function('document.getElementById("city-status").textContent.startsWith("Planned ")', timeout=120000)

    # Switch to the blueprint look and confirm the isometric view & 4K export follow it.
    page.evaluate(f'{BUILDER}.view.setStyle("blueprint")')
    page.locator('#city-view-more').click()
    page.locator('#city-iso-open').click()
    page.locator('#city-oblique').wait_for()
    page.wait_for_function(SETTLED, timeout=60000)

    first = page.evaluate(f'{BUILDER}.view.lastOblique')
    assert first['camera'] == 'isometric' and first['pitch'] == 60, first
    assert first['turn'] in (45, 135, 225, 315), first
    assert first['corner'] in ('south-east', 'north-east', 'north-west', 'south-west'), first
    assert first['style'] == 'blueprint' and first['shadows'] is True, first
    assert page.locator('#city-oblique-size').input_value() == '4096'
    assert scan(page) == [], format_rows(scan(page))

    # Turn left by button, then turn back right by keyboard arrow.
    page.locator('#city-oblique-turn-left').click()
    expected_turn = (first['turn'] + 90) % 360
    page.wait_for_function(f'{BUILDER}.view.lastOblique.turn==={expected_turn} && ({SETTLED})', timeout=30000)
    page.locator('#city-oblique-canvas').focus()
    page.keyboard.press('ArrowRight')
    page.wait_for_function(f'{BUILDER}.view.lastOblique.turn==={first["turn"]} && ({SETTLED})', timeout=30000)

    # 4K isometric export of the 8k town.
    with page.expect_download(timeout=180000) as event:
        page.locator('#city-oblique-save').click()
    download = event.value
    assert download.suggested_filename.endswith('(isometric view).png'), download.suggested_filename
    data = download.path().read_bytes()
    page.wait_for_function('document.getElementById("city-oblique-note").textContent.startsWith("Saved ")', timeout=60000)
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    size, (r, g, b) = _mean_rgb(data)
    assert max(size) >= 3500, size
    # Blueprint look is blue-dominant: proves the 4K isometric export follows the city's look.
    assert b > r + 20, (size, (r, g, b))

    page.locator('#city-oblique [data-panel-close]').click()
    page.locator('#city-oblique').wait_for(state='detached')
    assert page.evaluate('document.activeElement.id') == 'city-view-more'


def test_isometric_4k_export_works_on_60k_town(atlas_page):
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

    page.evaluate(f'{BUILDER}.view.setStyle("adventure")')
    page.locator('#city-export-open').click()
    page.locator('#city-export').wait_for()
    page.locator('#city-export-format').select_option('iso-png')
    assert scan(page) == [], format_rows(scan(page))

    with page.expect_download(timeout=240000) as event:
        page.locator('#city-export-go').click()
    download = event.value
    assert download.suggested_filename.endswith('(isometric view).png'), download.suggested_filename
    data = download.path().read_bytes()
    page.wait_for_function('document.getElementById("city-export-note").textContent.startsWith("Saved ")', timeout=60000)
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    size, (r, g, b) = _mean_rgb(data)
    assert max(size) >= 3500, size
    # Adventure look is warm parchment/terracotta/green, clearly warmer than blueprint.
    assert r > b, (size, (r, g, b))

    page.locator('#city-export [data-panel-close]').click()
    page.locator('#city-export').wait_for(state='detached')
