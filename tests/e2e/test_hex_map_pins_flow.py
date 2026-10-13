"""A child map's illustrated hex map carries its pins, and the Pins toggle
takes them off again (Delta V9 tester round: "toggle seeing pins on the hex
maps")."""
import io
import json

from PIL import Image
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_setup(page):
    page.locator('#btn-export-dropdown').click()
    page.locator('#btn-dl-hexcrawl').click()
    expect(page.locator('#hexcrawl-modal')).to_be_visible()
    page.locator('#hexcrawl-region').select_option('child:west')
    page.locator('#hexcrawl-size').fill('300')
    page.locator('#hexcrawl-format').select_option('png')
    expect(page.locator('#hexcrawl-illustrated')).to_be_visible()
    page.locator('#hexcrawl-pixels').select_option('2048')


def _download(page, tmp_path, name):
    with page.expect_request(lambda request: '/export/hexcrawl?' in request.url
                             and 'preview' not in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator('#btn-hexcrawl-export').click()
    expect(page.locator('#hexcrawl-modal')).to_be_hidden()
    target = tmp_path / name
    saved.value.save_as(str(target))
    with Image.open(io.BytesIO(target.read_bytes())) as image:
        return sent.value.url, json.loads(image.text['cartovox:hexmap'])


def test_a_child_maps_hex_map_shows_its_pins_and_the_toggle_hides_them(atlas_page, tmp_path):
    from world.regional_projects import save_regional_projects
    root = atlas_page.server.world_dir
    save_regional_projects(str(root), {'projects': [dict(
        id='west', title='Western reach', center={'lat': 0, 'lon': -40}, radius_km=1800,
        pins=[dict(id='narzenhaun', title='Narzenhaun', summary='A pin the author placed', lat=4, lon=-38)])]})
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _open_setup(page)
    pins, names = page.locator('#hexcrawl-pins'), page.locator('#hexcrawl-pin-names')
    expect(pins).to_be_checked()
    expect(names).to_be_checked()
    expect(names).to_be_enabled()
    # The toggles' labels are whole, not cut off by the dialog.
    for control in (pins, names):
        label = control.locator('xpath=..')
        assert label.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().width > 0')
    # Without pins there is nothing to name.
    pins.uncheck()
    expect(names).to_be_disabled()
    pins.check()
    expect(names).to_be_enabled()
    # The preview paints the same choices: the child map, with its pins.
    with page.expect_request(lambda request: '/export/hexcrawl?' in request.url and 'preview=1' in request.url
                             and 'pins=1' in request.url, timeout=30_000) as preview:
        page.locator('#hexcrawl-pin-names').uncheck()
    assert 'pin_names=0' in preview.value.url and 'project=west' in preview.value.url
    names.check()
    url, meta = _download(page, tmp_path, 'pinned.png')
    assert 'pins=1' in url and 'pin_names=1' in url and 'project=west' in url
    assert meta['child_map'] == 'Western reach'
    assert meta['rivers_from'] in ('refined child map', 'world river graph')
    assert 'Narzenhaun' in [pin['name'] for pin in meta['pins']]
    # Pins off: the picture carries none.
    _open_setup(page)
    page.locator('#hexcrawl-pins').uncheck()
    url, meta = _download(page, tmp_path, 'bare.png')
    assert 'pins=0' in url and 'pins' not in meta
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
