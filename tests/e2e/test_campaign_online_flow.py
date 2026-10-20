"""Saved Campaign player handouts join over LAN or a local TLS proxy."""
import os
import shutil

import pytest
from playwright.sync_api import expect

from studio_routes import tabletop_lan
from world import campaign
from test_tabletop_online_flow import https_player_proxy  # noqa: F401

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('transport', ['lan', 'proxy'])
def test_live_campaign_join_reveal_update_privacy_and_revoke(atlas_page, browser_engine,
        https_player_proxy, monkeypatch, tmp_path, transport):
    monkeypatch.setenv(tabletop_lan.HOST_ENV, '127.0.0.1')
    folder = atlas_page.server.world_dir
    (folder / 'projection_sources').mkdir(exist_ok=True)
    shutil.copyfile(folder / '01_relief.png', folder / 'projection_sources/01_relief.png')
    current = campaign.load_campaigns(str(folder))
    identifier = current['active_id']
    campaign.update_campaigns(str(folder), {'action': 'update', 'campaign_id': identifier,
        'updates': {'name': 'Secret GM profile', 'player_title': 'The known coast',
            'player_summary': 'Public voyage', 'visible_lore_categories': ['capitals'],
            'fog': {'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'area',
                'points': [[-150, -30], [0, -30], [0, 30], [-150, 30]]}]}}})
    protected = {name: (folder / name).read_bytes() for name in
        ('world_data.npz', 'overrides.json', 'lore_overrides.json', 'campaigns.json')}
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    gm = atlas_page.page
    gm.locator('#campaign-invitation > summary').click()
    gm.get_by_label('Connection', exact=True).select_option(transport)
    if transport == 'proxy':
        gm.get_by_label('Public HTTPS origin', exact=True).fill(https_player_proxy.origin)
    gm.locator('#campaign-invite-start').click()
    gm.wait_for_function("document.getElementById('campaign-invite-link').value.includes('/t/')")
    url = gm.locator('#campaign-invite-link').input_value()
    if transport == 'proxy':
        https_player_proxy.upstream = gm.locator('#campaign-invite-upstream').input_value()
        options = {'headless': True, 'args': ['--no-proxy-server',
            '--host-resolver-rules=MAP play.example.test 127.0.0.1']}
        if os.environ.get('ATLAS_E2E_EXECUTABLE'):
            options['executable_path'] = os.environ['ATLAS_E2E_EXECUTABLE']
        browser = browser_engine.browser_type.launch(**options)
    else:
        browser = None
    context = (browser or browser_engine).new_context(ignore_https_errors=True,
        viewport={'width': 390, 'height': 844})
    try:
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url)
        page.get_by_label('Your name', exact=True).fill('Ada')
        page.get_by_role('button', name='Join table', exact=True).click()
        frame = page.frame_locator('#campaign-live')
        expect(frame.locator('#title')).to_have_text('The known coast', timeout=15000)
        expect(frame.locator('#subtitle')).to_contain_text('Physical relief')
        expect(frame.locator('#sheet')).to_be_visible()
        # Execute the handout's hashed scripts inside its opaque CSP frame:
        # static markup alone would not prove that map/list controls work.
        layer = frame.locator('#layer')
        before_zoom = layer.evaluate('(el) => el.style.transform')
        frame.get_by_role('button', name='Zoom in', exact=True).click()
        expect(layer).not_to_have_css('transform', 'none')
        assert layer.evaluate('(el) => el.style.transform') != before_zoom
        search = frame.get_by_role('searchbox', name='Search places', exact=True)
        known_place = frame.locator('#list').get_by_role('button', name='Westhaven Capitals', exact=True)
        expect(known_place).to_be_visible()
        search.fill('westHAVEN')
        expect(known_place).to_be_visible()
        expect(frame.locator('#layer .pin.match')).to_have_count(1)
        search.fill('no-such-public-place')
        expect(known_place).to_be_hidden()
        expect(frame.locator('#layer .pin:not(.hidden)')).to_have_count(0)
        search.fill('')
        expect(known_place).to_be_visible()
        known_place.click()
        expect(frame.locator('#detail h2')).to_have_text('Westhaven')
        assert 'Secret GM profile' not in frame.locator('body').inner_text()
        assert frame.locator('#list').inner_text().find('Eastgate') < 0
        assert page.locator('#campaign-live').get_attribute('sandbox') == 'allow-scripts'
        # An opaque sandbox cannot read its parent's joined cookie or DOM.
        assert frame.locator('body').evaluate("() => {try {return parent.document.title;} catch {return 'blocked';}}") == 'blocked'
        assert page.evaluate("async () => (await fetch('/api/worlds')).status") == 404
        expect(gm.locator('#campaign-invite-players')).to_contain_text('Ada', timeout=10000)
        expect(gm.locator('#campaign-invite-players')).to_be_visible()
        panel = gm.locator('.campaign-invite-options').bounding_box()
        assert panel and panel['x'] >= 0 and panel['x'] + panel['width'] <= gm.viewport_size['width']
        assert all((folder / name).read_bytes() == content for name, content in protected.items())
        campaign.update_campaigns(str(folder), {'action': 'update', 'campaign_id': identifier,
            'updates': {'player_summary': 'The tide has turned'}})
        expect(frame.locator('#detail')).to_contain_text('The tide has turned', timeout=15000)
        if transport == 'proxy':
            assert page.evaluate('window.isSecureContext')
            [cookie] = context.cookies(url)
            assert cookie['secure'] and cookie['httpOnly'] and cookie['sameSite'] == 'Strict'
        gm.screenshot(path=str(tmp_path / f'campaign-{transport}-gm.png'))
        page.screenshot(path=str(tmp_path / f'campaign-{transport}-player.png'))
        gm.locator('#campaign-invite-revoke').click()
        expect(page.get_by_role('heading', name='This table is closed')).to_be_visible(timeout=15000)
        assert page.locator('#campaign-live').get_attribute('src') == 'about:blank'
        assert errors == []
    finally:
        context.close()
        if browser:
            browser.close()
        tabletop_lan.close()
