"""A player joins the table from another browser, sees only what is shared, rolls, and is cut off."""
import pytest
from playwright.sync_api import expect
from world import scene_projects as scenes
from studio_routes import tabletop_lan
from test_tabletop import act
from test_tabletop_flow import open_table

pytestmark = pytest.mark.e2e


def test_players_join_by_link_see_the_shared_table_roll_and_are_revoked(atlas_page, browser_engine, monkeypatch, tmp_path):
    # The suite has no second machine; loopback stands in for the network.
    monkeypatch.setenv(tabletop_lan.HOST_ENV, '127.0.0.1')
    identifier = scenes.create('Online arena')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'token', token=dict(name='Mira the secret queen', label='Mira', kind='party', visible=True, x=30, y=30))
    act(identifier, 'token', token=dict(name='Lurker in the rafters', label='Lurker', visible=False, x=40, y=40))
    act(identifier, 'fog', op='all')
    gm = open_table(atlas_page, identifier)
    gm.get_by_role('button', name='Invite players', exact=True).click()
    panel = gm.locator('#tabletop-invite')
    expect(panel).to_be_visible()
    panel.get_by_role('button', name='Start inviting', exact=True).click()
    gm.wait_for_function("document.getElementById('tabletop-invite-url').value.includes('/t/')", timeout=15000)
    url = gm.locator('#tabletop-invite-url').input_value()
    assert url.startswith('http://127.0.0.1:') and gm.locator('#tabletop-invite-qr svg path').count() == 1
    expect(gm.locator('#tabletop-invite-players')).to_have_text('No one has joined yet.')

    context = browser_engine.new_context(viewport={'width': 390, 'height': 844}, locale='en-GB')
    try:
        player = context.new_page()
        errors = []
        player.on('pageerror', lambda error: errors.append(str(error)))
        player.goto(url)
        player.get_by_label('Your name').fill('Ada')
        player.get_by_role('button', name='Join table', exact=True).click()
        expect(player.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
        player.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")
        expect(player.locator('[data-token]')).to_have_count(1)
        expect(player.locator('[data-token]')).to_have_attribute('aria-label', 'Mira')
        text = player.locator('body').inner_text()
        assert 'Lurker' not in text and 'secret queen' not in text
        expect(gm.locator('#tabletop-invite-players')).to_contain_text('Ada', timeout=10000)
        gm.screenshot(path=str(tmp_path / 'online-desk.png'))

        player.get_by_role('button', name='d20', exact=True).click()
        expect(player.locator('#table-rolls li')).to_have_count(1, timeout=10000)
        expect(player.locator('#table-rolls li').first).to_contain_text('Ada · d20:')
        gm.get_by_role('button', name='Close invite players', exact=True).click()
        expect(panel).to_be_hidden()
        gm.get_by_role('button', name='Turns & dice', exact=True).click()
        expect(gm.locator('#tabletop-rolls li').first).to_contain_text('Ada · d20:', timeout=10000)
        player.screenshot(path=str(tmp_path / 'online-player.png'))

        gm.get_by_role('button', name='Players invited', exact=True).click()
        gm.get_by_role('button', name='Revoke invitation', exact=True).click()
        expect(player.get_by_role('heading', name='This table is closed')).to_be_visible(timeout=10000)
        expect(gm.locator('#tabletop-invite-start')).to_be_visible()
        refused = player.evaluate("""async () => {
            try {return (await fetch('state')).status;} catch (error) {return 'unreachable';}
        }""")
        assert refused in (404, 410, 'unreachable')
        assert errors == []
    finally:
        context.close()
        tabletop_lan.close()


@pytest.fixture
def https_player_proxy(tmp_path):
    """A disposable TLS proxy, bound to loopback; no external service or DNS."""
    import http.client
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import shutil
    import ssl
    import subprocess
    import threading
    from urllib.parse import urlsplit

    openssl = shutil.which('openssl')
    if not openssl:
        pytest.skip('local TLS browser proof requires openssl')
    cert, key = tmp_path / 'proxy-cert.pem', tmp_path / 'proxy-key.pem'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
        '-keyout', str(key), '-out', str(cert), '-subj', '/CN=play.example.test',
        '-addext', 'subjectAltName=DNS:play.example.test'], check=True, capture_output=True)

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            target = urlsplit(self.server.upstream)
            upstream = http.client.HTTPConnection(target.hostname, target.port, timeout=20)
            try:
                body = self.rfile.read(int(self.headers.get('Content-Length', 0))) or None
                headers = {name: value for name, value in self.headers.items()
                           if name.lower() not in ('connection', 'accept-encoding')}
                upstream.request(self.command, self.path, body=body, headers=headers)
                response = upstream.getresponse()
                self.send_response(response.status)
                for name, value in response.getheaders():
                    if name.lower() not in ('server', 'date', 'connection'):
                        self.send_header(name, value)
                self.end_headers()
                if response.getheader('Content-Type', '').startswith('text/event-stream'):
                    for line in response:
                        self.wfile.write(line)
                        self.wfile.flush()
                else:
                    self.wfile.write(response.read())
            except OSError:
                pass
            finally:
                upstream.close()

        do_GET = do_POST = forward

    proxy = ThreadingHTTPServer(('127.0.0.1', 0), Proxy)
    proxy.daemon_threads = True
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)
    proxy.origin = f'https://play.example.test:{proxy.server_port}'
    worker = threading.Thread(target=proxy.serve_forever, daemon=True)
    worker.start()
    try:
        yield proxy
    finally:
        proxy.shutdown()
        proxy.server_close()
        worker.join(timeout=5)


def test_https_proxy_invite_joins_and_streams_without_exposing_gm_data(atlas_page, browser_engine,
        https_player_proxy, tmp_path):
    import os
    from world import tabletop as table
    identifier = scenes.create('Remote arena')['id']
    act(identifier, 'options', snap=False, notes='Private GM story')
    act(identifier, 'token', token=dict(name='Secret real name', label='Mira', visible=True, x=30, y=30))
    act(identifier, 'token', token=dict(name='Hidden foe', label='Hidden foe', visible=False, x=40, y=40))
    act(identifier, 'fog', op='all')
    gm = open_table(atlas_page, identifier)
    gm.get_by_role('button', name='Invite players', exact=True).click()
    gm.get_by_label('Connection', exact=True).select_option('proxy')
    expect(gm.locator('#tabletop-invite-lan')).to_be_hidden()
    # The setup guidance is in the panel itself, never a pointer at a file.
    proxy = gm.locator('#tabletop-invite-proxy')
    expect(proxy).to_contain_text('port forwarding on your router')
    proxy.get_by_text('How to set up your web server', exact=True).click()
    expect(proxy.locator('ol li')).to_have_count(4)
    assert 'docs/' not in gm.locator('#tabletop-invite').inner_text()
    gm.get_by_label('Public HTTPS origin', exact=True).fill(https_player_proxy.origin)
    gm.get_by_role('button', name='Start inviting', exact=True).click()
    gm.wait_for_function("document.getElementById('tabletop-invite-url').value.startsWith('https://')")
    url = gm.locator('#tabletop-invite-url').input_value()
    https_player_proxy.upstream = gm.get_by_label('Player proxy upstream', exact=True).input_value()
    assert https_player_proxy.upstream.startswith('http://127.0.0.1:')
    options = dict(headless=True, args=['--no-proxy-server',
        '--host-resolver-rules=MAP play.example.test 127.0.0.1'])
    if os.environ.get('ATLAS_E2E_EXECUTABLE'):
        options['executable_path'] = os.environ['ATLAS_E2E_EXECUTABLE']
    browser = browser_engine.browser_type.launch(**options)
    context = browser.new_context(ignore_https_errors=True, viewport={'width': 390, 'height': 844})
    try:
        player = context.new_page()
        errors = []
        player.on('pageerror', lambda error: errors.append(str(error)))
        player.goto(url)
        assert player.evaluate('window.isSecureContext')
        player.get_by_label('Your name').fill('Remote Ada')
        player.get_by_role('button', name='Join table', exact=True).click()
        expect(player.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
        player.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")
        expect(player.locator('[data-token]')).to_have_count(1)
        cookies = context.cookies(url)
        assert len(cookies) == 1 and cookies[0]['secure'] and cookies[0]['httpOnly']
        assert cookies[0]['sameSite'] == 'Strict'
        text = player.locator('body').inner_text()
        assert all(secret not in text for secret in ('Private GM story', 'Secret real name', 'Hidden foe'))
        assert player.evaluate("async () => (await fetch('/api/scenes')).status") == 404
        player.get_by_role('button', name='d20', exact=True).click()
        expect(player.locator('#table-rolls li').first).to_contain_text('Remote Ada · d20:')
        expect(gm.locator('#tabletop-invite-players')).to_contain_text('Remote Ada', timeout=10000)
        assert table.read(identifier)['state']['log'][-1]['by'] == 'Remote Ada'
        # The host changes the shared projection after join: the SSE stream
        # must cross the proxy, rather than only the initial state request.
        hero = table.read(identifier)['state']['tokens'][0]
        act(identifier, 'token', token={**hero, 'label': 'Mira revealed'})
        expect(player.locator('[data-token]')).to_have_attribute('aria-label', 'Mira revealed', timeout=10000)
        gm.screenshot(path=str(tmp_path / 'https-player-desk.png'))
        player.screenshot(path=str(tmp_path / 'https-player.png'))
        gm.get_by_role('button', name='Revoke invitation', exact=True).click()
        expect(player.get_by_role('heading', name='This table is closed')).to_be_visible(timeout=10000)
        assert errors == []
    finally:
        context.close()
        browser.close()
        tabletop_lan.close()


def test_essentials_offers_players_the_local_network_only(atlas_page):
    identifier = scenes.create('Quiet arena')['id']
    act(identifier, 'options', snap=False)
    atlas_page.page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    gm = open_table(atlas_page, identifier)
    gm.get_by_role('button', name='Invite players', exact=True).click()
    expect(gm.locator('#tabletop-invite-lan')).to_be_visible()
    expect(gm.locator('#tabletop-invite-transport-row')).to_be_hidden()
    expect(gm.locator('#tabletop-invite-proxy')).to_be_hidden()
