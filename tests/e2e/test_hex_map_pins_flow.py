"""A child map's illustrated hex map carries its pins, and the Pins toggle
takes them off again (Delta V9 tester round: "toggle seeing pins on the hex
maps")."""
from tests.e2e.map_shell import open_world_export_formats
import io
import json

from PIL import Image
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_setup(page):
    open_world_export_formats(page)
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


def test_a_pin_marked_gm_only_stays_off_the_players_copy(atlas_page, tmp_path):
    """Delta V9: pins respect player visibility. A child map's pin can be
    kept GM only where pins are listed, and the hex map setup's Players'
    copy leaves it out; the author's own copy still shows it."""
    from world.regional_projects import load_regional_projects, save_regional_projects
    root = atlas_page.server.world_dir
    save_regional_projects(str(root), {'projects': [dict(
        id='west', title='Western reach', center={'lat': 0, 'lon': -40}, radius_km=1800,
        pins=[dict(id='narzenhaun', title='Narzenhaun', summary='A market town', lat=4, lon=-38),
              dict(id='den', title='Smugglers den', summary='The party must not know', lat=-6, lon=-44)])]})
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # In the child map, each pin is for players until its box is unticked.
    page.get_by_text('Tools', exact=True).click()
    page.locator('#map-tools-menu #btn-saved-child-maps').click()
    expect(page.locator('#region-project-heading')).to_have_text('Western reach')
    pins = page.locator('#region-project-pins')
    for key in ('narzenhaun', 'den'):
        expect(pins.locator(f'[data-regional-pin-visible="{key}"]')).to_be_checked()
    secret = pins.locator('[data-regional-pin-visible="den"]')
    label = secret.locator('xpath=..')
    assert label.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().width > 0')
    with page.expect_response(lambda response: '/regional-projects' in response.url
                              and response.request.method == 'PATCH'):
        secret.uncheck()
    expect(pins.locator('[data-regional-pin-visible="den"]')).not_to_be_checked()
    saved = {pin['id']: pin for pin in load_regional_projects(str(root), decorate=False)['projects'][0]['pins']}
    assert saved['den']['player_visible'] is False and saved['narzenhaun']['player_visible'] is True
    page.locator('#region-project-breadcrumbs').get_by_role('button', name='World', exact=True).click()
    expect(page.locator('#tab-studio')).to_be_visible()

    # The hex map setup: the author's own copy by default, saying so when
    # the players' copy is chosen.
    _open_setup(page)
    players = page.locator('#hexcrawl-players')
    expect(players).not_to_be_checked()
    assert players.locator('xpath=..').evaluate(
        'el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().width > 0')
    expect(page.locator('#hexcrawl-plan')).not_to_contain_text("Players' copy")
    with page.expect_request(lambda request: '/export/hexcrawl?' in request.url and 'preview=1' in request.url
                             and 'players=1' in request.url, timeout=30_000):
        players.check()
    expect(page.locator('#hexcrawl-plan')).to_contain_text("Players' copy: pins marked GM only")
    url, meta = _download(page, tmp_path, 'players.png')
    assert 'players=1' in url and meta['players_copy']
    assert 'Narzenhaun' in [pin['name'] for pin in meta['pins']]
    assert 'Smugglers den' not in json.dumps(meta)
    # The setup keeps the choice, as it keeps its other toggles, and says
    # so; unticked, the author's own copy still has every pin.
    _open_setup(page)
    expect(page.locator('#hexcrawl-players')).to_be_checked()
    expect(page.locator('#hexcrawl-plan')).to_contain_text("Players' copy")
    page.locator('#hexcrawl-players').uncheck()
    expect(page.locator('#hexcrawl-plan')).not_to_contain_text("Players' copy")
    url, meta = _download(page, tmp_path, 'gm.png')
    assert 'players=0' in url and 'players_copy' not in meta
    assert {'Narzenhaun', 'Smugglers den'} <= {pin['name'] for pin in meta['pins']}
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
