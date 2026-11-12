"""Players on the local network see exactly the player window and do only three things."""
import http.client
import io
import json
import time
import urllib.parse

import pytest

from world import map_documents as docs, scene_projects as scenes, tabletop as table, tabletop_invite as invite
from studio_routes import tabletop_lan as lan
from studio_routes.scenes import SCENE_ROUTES, dispatch_scene_route
from test_tabletop import act


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    monkeypatch.setenv(lan.HOST_ENV, '127.0.0.1')
    yield tmp_path
    lan.close()


def request(url, method='GET', body=None, headers=None, cookie=None):
    parts = urllib.parse.urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    sent = {'Host': parts.netloc, **(headers or {})}
    if cookie: sent['Cookie'] = cookie
    if body is not None:
        body = json.dumps(body).encode()
        sent.setdefault('Content-Type', 'application/json')
    connection.request(method, parts.path + (('?' + parts.query) if parts.query else ''), body=body, headers=sent)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), data


def joined(url, name='Ada', color='#3366cc'):
    status, headers, _ = request(url + 'join', 'POST', {'name': name, 'color': color})
    assert status == 200
    return headers['Set-Cookie'].split(';')[0]


def table_with_secrets():
    identifier = scenes.create('Arena')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'token', token=dict(name='Hero of the north', label='Hero', kind='party', visible=True, x=20, y=20, notes='secret past', hp=9))
    act(identifier, 'token', token=dict(name='Assassin', label='Stranger', visible=False, x=25, y=25, notes='the betrayer'))
    act(identifier, 'token', token=dict(name='Fogged guard', label='Guard', visible=True, x=80, y=80))
    act(identifier, 'fog', op='reveal', points=[[0, 0], [50, 0], [50, 50], [0, 50]])
    act(identifier, 'roll', expression='d20', public=False)
    act(identifier, 'options', notes='GM session notes: the dragon sleeps')
    return identifier


def test_the_link_needs_its_token_and_a_joined_player(library):
    identifier = table_with_secrets()
    status = lan.command(identifier, {'action': 'open'})
    url = status['url']
    assert url.startswith('http://127.0.0.1:') and '/t/' in url
    token = url.rstrip('/').rsplit('/', 1)[1]
    assert len(token) == 32  # 24 random bytes, URL-safe
    wrong = url.replace(token, 'A' * 32)
    assert request(wrong)[0] == 404
    assert request(wrong + 'state')[0] == 404
    page = request(url)
    assert page[0] == 200 and "default-src 'none'" in page[1]['Content-Security-Policy']
    assert page[1]['Referrer-Policy'] == 'no-referrer'
    assert request(url + 'state')[0] == 401
    assert request(url + 'map.png')[0] == 401
    cookie = joined(url)
    assert request(url + 'state', cookie=cookie)[0] == 200
    assert request(url + 'state', cookie='cvx_table=' + '0' * 32)[0] == 401


def test_the_online_table_is_the_player_window_exactly(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    status, _, body = request(url + 'state', cookie=cookie)
    view = json.loads(body)
    assert view['table'] == table.read(identifier, player=True)
    assert [row['label'] for row in view['table']['state']['tokens']] == ['Hero']
    text = body.decode()
    for secret in ('Hero of the north', 'Assassin', 'Stranger', 'Fogged guard', 'secret past', 'betrayer',
                   'dragon sleeps', '"hp"', '"notes"', '"doors"', '"initiative"', identifier):
        assert secret not in text, secret


def test_players_reach_no_authoring_route_and_no_world_file(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    before = (scenes.resolve(identifier) / 'tabletop.json').read_bytes()
    root = url.split('/t/')[0]
    authoring = {'X-Atlas-Session': 'x', 'X-CartoVox-Window': 'x'}
    for path in ('/api/scenes', f'/api/scenes/{identifier}/tabletop', '/tabletop.html', '/index.html', '/',
                 url[len(root):] + '../../api/scenes', url[len(root):] + '%2e%2e/%2e%2e/api/scenes',
                 url[len(root):] + 'tabletop.json', url[len(root):] + 'world.json', url[len(root):] + 'tabletop.js',
                 url[len(root):] + 'vendor/fonts/../../studio.py', url[len(root):] + 'locales/en.json'):
        assert request(root + path, headers=authoring, cookie=cookie)[0] == 404, path
    for action in ('token', 'fog', 'door', 'options', 'restore', 'initiative', 'turn', 'remove', 'end-combat'):
        status, _, body = request(url + 'act', 'POST', {'action': action, 'token': {'name': 'x'}, 'op': 'all', 'notes': 'x'}, cookie=cookie)
        assert status == 400, action
    assert request(root + f'/api/scenes/{identifier}/tabletop', 'POST', {'action': 'fog', 'op': 'all'}, headers=authoring)[0] == 404
    assert (scenes.resolve(identifier) / 'tabletop.json').read_bytes() == before
    assert request(url, 'OPTIONS')[0] == 403


def test_only_the_player_page_may_write(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    roll = {'action': 'roll', 'expression': 'd6'}
    assert request(url + 'act', 'POST', roll, headers={'Origin': 'http://evil.example'}, cookie=cookie)[0] == 403
    assert request(url + 'act', 'POST', roll, headers={'Host': 'rebound.example:80'}, cookie=cookie)[0] == 403
    assert request(url + 'act', 'POST', roll, headers={'Content-Type': 'text/plain'}, cookie=cookie)[0] == 403
    assert request(url + 'state', headers={'Sec-Fetch-Site': 'cross-site'}, cookie=cookie)[0] == 403
    assert request(url + 'act', 'POST', roll, cookie=cookie)[0] == 200


def test_rolls_show_at_the_desk_under_the_players_name_and_are_rate_limited(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url, 'Ada')
    statuses = [request(url + 'act', 'POST', {'action': 'roll', 'expression': '2d6+1'}, cookie=cookie)[0] for _ in range(21)]
    assert statuses[:20] == [200] * 20 and statuses[20] == 429
    log = table.read(identifier)['state']['log']
    assert [row['by'] for row in log if row.get('by')] == ['Ada'] * 20
    assert all(row['public'] for row in log if row.get('by'))
    assert request(url + 'act', 'POST', {'action': 'roll', 'expression': 'rm -rf'}, cookie=cookie)[0] in (400, 429)


def test_moves_follow_the_game_masters_rule_and_the_revealed_map(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    hero = next(row['id'] for row in table.read(identifier)['state']['tokens'] if row['label'] == 'Hero')
    hidden = next(row['id'] for row in table.read(identifier)['state']['tokens'] if row['name'] == 'Assassin')
    player = lan.status(identifier)['players'][0]['id']
    with pytest.raises(ValueError):
        lan.command(identifier, {'action': 'assign', 'player': player, 'token': hidden})
    lan.command(identifier, {'action': 'assign', 'player': player, 'token': hero})
    move = {'action': 'move', 'x': 30, 'y': 30}
    assert request(url + 'act', 'POST', move, cookie=cookie)[0] == 403  # Not their turn.
    lan.command(identifier, {'action': 'moves', 'moves': 'any'})
    assert request(url + 'act', 'POST', {**move, 'x': 90, 'y': 90}, cookie=cookie)[0] == 403  # Into the fog.
    assert request(url + 'act', 'POST', move, cookie=cookie)[0] == 200
    moved = next(row for row in table.read(identifier)['state']['tokens'] if row['id'] == hero)
    assert (moved['x'], moved['y']) == (30, 30)
    lan.command(identifier, {'action': 'moves', 'moves': 'never'})
    assert request(url + 'act', 'POST', move, cookie=cookie)[0] == 403
    view = json.loads(request(url + 'state', cookie=cookie)[2])
    assert view['you']['token'] == hero and view['you']['can_move'] is False


def test_revoking_cuts_every_player_off(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    invitation = lan.current(identifier)
    assert lan.command(identifier, {'action': 'close'}) == {'open': False}
    with pytest.raises(invite.Refused) as refused:
        invitation.view(cookie.split('=')[1])
    assert refused.value.status == 410
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            status = request(url + 'state', cookie=cookie)[0]
        except OSError:
            break  # The listener is gone.
        assert status in (404, 410)
        time.sleep(.1)
    else:
        pytest.fail('the listener stayed open after revoking')
    assert lan.status(identifier) == {'open': False}
    # A new invitation is a new link; the old one never comes back.
    assert lan.command(identifier, {'action': 'open'})['url'] != url


def test_a_silent_desk_lets_the_invitation_lapse(library, monkeypatch):
    identifier = table_with_secrets()
    lan.command(identifier, {'action': 'open'})
    invitation = lan.current(identifier)
    invitation.desk_seen -= invite.DESK_TIMEOUT + 1
    assert lan.current(identifier) is None and invitation.closed


def test_the_picture_carries_the_fog_and_the_code_reads_back(library):
    from PIL import Image
    import cv2
    import numpy as np
    identifier = table_with_secrets()
    status = lan.command(identifier, {'action': 'open'})
    cookie = joined(status['url'])
    code, headers, body = request(status['url'] + 'map.png', cookie=cookie)
    assert code == 200 and headers['Content-Type'] == 'image/png'
    picture = Image.open(io.BytesIO(body)).convert('RGB')
    w, h = picture.size
    assert picture.getpixel((int(w * .9), int(h * .9))) == invite.FOG
    assert picture.getpixel((int(w * .7), int(h * .3))) == invite.FOG
    revealed = np.asarray(picture.crop((0, 0, w // 2 - 2, h // 2 - 2)))
    assert (revealed != invite.FOG).any(axis=2).mean() > 0.9
    rows = status['qr']
    modules = np.array([[0 if bit == '1' else 255 for bit in row] for row in rows], dtype=np.uint8)
    image = np.pad(np.kron(modules, np.ones((8, 8), dtype=np.uint8)), 32, constant_values=255)
    # OpenCV's classic detector misses about one valid code in eight (the
    # random invitation token decides which); its ArUco-based detector reads
    # those, and 1,000 random invitations were each read by one or the other.
    read = {cv2.QRCodeDetector().detectAndDecode(image)[0],
            cv2.QRCodeDetectorAruco().detectAndDecode(image)[0]}
    assert status['url'] in read


def test_online_players_see_drawings_under_their_fog_and_the_rest_of_the_table(library):
    from PIL import Image
    identifier = table_with_secrets()
    # A stroke across the revealed corner and on into the fog.
    act(identifier, 'draw', drawing=dict(points=[[5, 10], [95, 10]], color='#ff0000', width=12))
    act(identifier, 'pin', pin=dict(title='Warning', text='Turn back', x=30, y=30, shown=True))
    act(identifier, 'pin', pin=dict(title='Trap', text='GM only', x=35, y=35))
    act(identifier, 'token', token=table.read(identifier)['state']['tokens'][0] | dict(max_hp=18, show_health=True))
    status = lan.command(identifier, {'action': 'open'})
    cookie = joined(status['url'])
    code, _, body = request(status['url'] + 'map.png', cookie=cookie)
    picture = Image.open(io.BytesIO(body)).convert('RGB')
    w, h = picture.size
    red, green, blue = picture.getpixel((int(w * .2), int(h * .1)))
    assert red > 200 and green < 60 and blue < 60
    assert picture.getpixel((int(w * .8), int(h * .1))) == invite.FOG
    code, _, body = request(status['url'] + 'state', cookie=cookie)
    view = json.loads(body)
    assert [row['title'] for row in view['table']['state']['pins']] == ['Warning']
    assert view['table']['state']['tokens'][0]['health'] == 50 and 'hp' not in view['table']['state']['tokens'][0]
    before = view['picture']
    act(identifier, 'draw-clear')
    code, _, body = request(status['url'] + 'state', cookie=cookie)
    assert json.loads(body)['picture'] != before
    table.point(identifier, 'composition', None, 40, 40)
    code, _, body = request(status['url'] + 'state', cookie=cookie)
    assert [(row['x'], row['y']) for row in json.loads(body)['table']['pointer']] == [(40, 40)]


def test_a_held_screen_hides_the_table_from_online_players(library):
    identifier = table_with_secrets()
    status = lan.command(identifier, {'action': 'open'})
    cookie = joined(status['url'])
    act(identifier, 'hold', caption='Setting up the dungeon')
    code, _, body = request(status['url'] + 'state', cookie=cookie)
    view = json.loads(body)
    assert view['hold']['caption'] == 'Setting up the dungeon' and 'table' not in view
    assert request(status['url'] + 'map.png', cookie=cookie)[0] == 409
    assert request(status['url'] + 'hold.png', cookie=cookie)[0] == 404
    act(identifier, 'release')
    code, _, body = request(status['url'] + 'state', cookie=cookie)
    assert json.loads(body)['table']['state']['tokens']


def test_the_desk_reaches_the_invitation_only_through_its_authoring_route(library):
    identifier = table_with_secrets()
    assert ('GET', '/api/scenes/{scene_id}/tabletop/invite') in SCENE_ROUTES
    assert ('POST', '/api/scenes/{scene_id}/tabletop/invite') in SCENE_ROUTES
    assert dispatch_scene_route('GET', f'/api/scenes/{identifier}/tabletop/invite').body == {'open': False}
    opened = dispatch_scene_route('POST', f'/api/scenes/{identifier}/tabletop/invite', body={'action': 'open'}).body
    assert opened['open'] and opened['players'] == []
    assert dispatch_scene_route('POST', f'/api/scenes/{identifier}/tabletop/invite', body={'action': 'ping'}).status == 400


def test_a_public_address_is_never_offered(monkeypatch):
    for address, expected in [('8.8.8.8', None), ('0.0.0.0', None), ('::', None),
                              ('192.168.1.20', '192.168.1.20'), ('127.0.0.1', '127.0.0.1')]:
        monkeypatch.setenv(lan.HOST_ENV, address)
        assert lan.lan_address() == expected, address


@pytest.mark.parametrize('origin', [None, '', 'http://play.example.com', 'https://localhost',
    'https://play.localhost', 'https://play.local', 'https://127.0.0.1', 'https://[::1]',
    'https://user:pass@play.example.com', 'https://play.example.com/t/',
    'https://play.example.com?x=1', 'https://play.example.com#x',
    'https://play.example.com:0', 'https://play.example.com:', 'https://play.example.com:65536',
    'https://play.example.com\r\nHost: evil.example', 'https://-bad.example', 'https://a..example'])
def test_proxy_configuration_is_explicit_https_root_only_and_does_not_revoke_a_live_table(library, origin):
    identifier = table_with_secrets()
    original = lan.command(identifier, {'action': 'open'})['url']
    with pytest.raises(ValueError):
        lan.command(identifier, {'action': 'open', 'transport': 'proxy', 'origin': origin})
    assert lan.status(identifier)['url'] == original


def test_proxy_transport_binds_only_loopback_and_keeps_host_origin_and_cookie_protections(library, monkeypatch):
    identifier = table_with_secrets()
    before = (scenes.resolve(identifier) / 'tabletop.json').read_bytes()
    monkeypatch.setenv(lan.HOST_ENV, '8.8.8.8')  # Cannot change the proxy's bind target.
    opened = lan.command(identifier, {'action': 'open', 'transport': 'proxy',
                                      'origin': 'https://Play.Example.com:443/'})
    assert opened['transport'] == 'proxy'
    assert opened['url'].startswith('https://play.example.com/t/')
    assert opened['backend'].startswith('http://127.0.0.1:')
    path = urllib.parse.urlsplit(opened['url']).path
    backend = opened['backend'] + path
    headers = {'Host': 'play.example.com', 'Origin': 'https://play.example.com',
               'Sec-Fetch-Site': 'same-origin'}
    assert request(backend)[0] == 403  # Direct backend URL is not an alternate invitation.
    assert request(backend, headers=headers)[0] == 200
    token = path.rstrip('/').rsplit('/', 1)[1]
    assert request(backend.replace(token, 'A' * 32), headers=headers)[0] == 404
    assert request(backend + 'state', headers=headers)[0] == 401
    local = urllib.parse.urlsplit(opened['backend'])
    duplicate = http.client.HTTPConnection(local.hostname, local.port, timeout=10)
    duplicate.putrequest('GET', path, skip_host=True)
    duplicate.putheader('Host', 'play.example.com')
    duplicate.putheader('Host', 'evil.example')
    duplicate.endheaders()
    assert duplicate.getresponse().status == 403
    duplicate.close()
    duplicate = http.client.HTTPConnection(local.hostname, local.port, timeout=10)
    duplicate.putrequest('POST', path + 'join', skip_host=True)
    for name, value in [('Host', 'play.example.com'), ('Origin', 'https://play.example.com'),
                        ('Origin', 'https://evil.example'), ('Content-Type', 'application/json'),
                        ('Content-Length', '2')]:
        duplicate.putheader(name, value)
    duplicate.endheaders(b'{}')
    assert duplicate.getresponse().status == 403
    duplicate.close()
    for wrong in ({'Host': 'evil.example'}, {'Origin': 'http://play.example.com'},
                  {'Origin': 'https://evil.example'}, {'Sec-Fetch-Site': 'cross-site'}):
        assert request(backend + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'},
                       headers={**headers, **wrong})[0] == 403
    assert request(backend + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'},
                   headers={'Host': 'play.example.com'})[0] == 403
    # Proxy headers cannot replace or override the configured public authority.
    assert request(backend, headers={'Forwarded': 'host=play.example.com;proto=https',
                                    'X-Forwarded-Host': 'play.example.com'})[0] == 403
    code, response_headers, _ = request(backend + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'},
        headers={**headers, 'Forwarded': 'host=evil.example;proto=http'})
    assert code == 200
    cookie = response_headers['Set-Cookie']
    assert all(value in cookie for value in ('Secure', 'HttpOnly', 'SameSite=Strict', 'Path=' + path))
    cookie = cookie.split(';')[0]
    code, _, body = request(backend + 'state', headers=headers, cookie=cookie)
    assert code == 200
    assert json.loads(body)['table'] == table.read(identifier, player=True)
    assert all(secret not in body.decode() for secret in ('secret past', 'dragon sleeps', 'betrayer', identifier))
    for suffix in ('../../api/scenes', 'world.json', 'tabletop.json', '%2e%2e/api/scenes'):
        assert request(backend + suffix, headers=headers, cookie=cookie)[0] == 404
    assert request(opened['backend'] + '/api/scenes', headers=headers, cookie=cookie)[0] == 404
    assert (scenes.resolve(identifier) / 'tabletop.json').read_bytes() == before
    lan.current(identifier).desk_seen -= invite.DESK_TIMEOUT + 1
    assert request(backend + 'state', headers=headers, cookie=cookie)[0] == 410
    assert request(backend + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'}, headers=headers)[0] == 410


def test_proxy_fixed_port_reinvite_reuses_upstream_but_never_old_link_or_player(library, monkeypatch):
    identifier = table_with_secrets()
    first = lan.command(identifier, {'action': 'open', 'transport': 'proxy', 'origin': 'https://play.example.com'})
    port = urllib.parse.urlsplit(first['backend']).port
    monkeypatch.setenv(lan.PORT_ENV, str(port))
    old_path = urllib.parse.urlsplit(first['url']).path
    headers = {'Host': 'play.example.com', 'Origin': 'https://play.example.com'}
    code, sent, _ = request(first['backend'] + old_path + 'join', 'POST',
        {'name': 'Ada', 'color': '#3366cc'}, headers=headers)
    assert code == 200
    cookie = sent['Set-Cookie'].split(';')[0]
    lan.command(identifier, {'action': 'close'})
    second = lan.command(identifier, {'action': 'open', 'transport': 'proxy', 'origin': 'https://play.example.com'})
    assert second['backend'] == first['backend'] and second['url'] != first['url']
    assert request(second['backend'] + old_path, headers=headers, cookie=cookie)[0] == 404
    new_path = urllib.parse.urlsplit(second['url']).path
    assert request(second['backend'] + new_path + 'state', headers=headers, cookie=cookie)[0] == 401


def test_concurrent_proxy_invites_leave_only_one_listener_and_old_watchdog_cannot_close_it(library, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    identifier = table_with_secrets()
    servers = []
    original = lan.TableServer

    def record_server(*args, **kwargs):
        server = original(*args, **kwargs)
        servers.append(server)
        return server

    monkeypatch.setattr(lan, 'TableServer', record_server)
    body = {'action': 'open', 'transport': 'proxy', 'origin': 'https://play.example.com'}
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(lan.command, identifier, body) for _ in range(2)]
        for future in futures:
            future.result(timeout=10)
    assert len(servers) == 2
    live = lan.current(identifier)
    assert sum(not server.invitation.closed for server in servers) == 1
    previous = next(server for server in servers if server.invitation is not live)
    assert previous.socket.fileno() == -1
    lan.close(expected=previous.invitation)  # A delayed old expiry callback.
    assert lan.current(identifier) is live and not live.closed


def test_failed_proxy_bind_leaves_no_current_listener(library, monkeypatch):
    import socket
    identifier = table_with_secrets()
    before = (scenes.resolve(identifier) / 'tabletop.json').read_bytes()
    with socket.socket() as occupied:
        occupied.bind(('127.0.0.1', 0))
        occupied.listen()
        monkeypatch.setenv(lan.PORT_ENV, str(occupied.getsockname()[1]))
        with pytest.raises(OSError):
            lan.command(identifier, {'action': 'open', 'transport': 'proxy', 'origin': 'https://play.example.com'})
        assert lan.status(identifier) == {'open': False}
        assert occupied.fileno() >= 0
    assert (scenes.resolve(identifier) / 'tabletop.json').read_bytes() == before


PROXY = {'action': 'open', 'transport': 'proxy', 'origin': 'https://play.example.com'}
PROXY_HEADERS = {'Host': 'play.example.com', 'Origin': 'https://play.example.com'}


def test_wrong_tokens_behind_the_proxy_never_use_up_a_players_allowance(library):
    # Every proxied request arrives from 127.0.0.1. Guessing at the link was
    # charged to that one address before the token was checked, so 620
    # guesses a minute shut every invited player out.
    identifier = table_with_secrets()
    opened = lan.command(identifier, PROXY)
    backend = opened['backend'] + urllib.parse.urlsplit(opened['url']).path
    code, sent, _ = request(backend + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'}, headers=PROXY_HEADERS)
    assert code == 200
    cookie = sent['Set-Cookie'].split(';')[0]
    token = backend.rstrip('/').rsplit('/', 1)[1]
    wrong = backend.replace(token, 'A' * 32)
    statuses = [request(wrong + 'state', headers=PROXY_HEADERS)[0] for _ in range(620)]
    assert statuses.count(404) == 30 and statuses.count(429) == 590
    assert [request(backend + 'state', headers=PROXY_HEADERS, cookie=cookie)[0] for _ in range(5)] == [200] * 5
    # Holders of the link who have not joined share one allowance; using it
    # up still leaves a joined player's own.
    limiter = lan.current(identifier).limiter
    while limiter.allow(('guest',), 600, 60):
        pass
    assert request(backend, headers=PROXY_HEADERS)[0] == 429
    assert request(backend + 'state', headers=PROXY_HEADERS, cookie=cookie)[0] == 200


def test_a_full_table_can_join_behind_the_proxy(library):
    identifier = table_with_secrets()
    opened = lan.command(identifier, PROXY)
    backend = opened['backend'] + urllib.parse.urlsplit(opened['url']).path
    joins = [request(backend + 'join', 'POST', {'name': f'Player {n}', 'color': '#3366cc'},
                     headers=PROXY_HEADERS) for n in range(invite.MAX_PLAYERS + 1)]
    assert [code for code, _, _ in joins] == [200] * invite.MAX_PLAYERS + [403]
    assert json.loads(joins[-1][2])['error'] == 'This table is full'


def test_on_the_local_network_joins_stay_limited_per_address(library):
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    codes = [request(url + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'})[0] for _ in range(11)]
    assert codes == [200] * 10 + [429]


def _other_address():
    """A second address of this computer that can reach 127.0.0.1, or None."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.0.2.1', 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith('127.') or address == '0.0.0.0' else address


def test_idle_sockets_from_one_address_leave_room_for_everyone_else(library, monkeypatch):
    # 48 sockets that never send a request used to hold every connection
    # for 30 seconds. One address may now hold only PER_ADDRESS, and a
    # socket that sends nothing is let go after the short header wait.
    import socket
    monkeypatch.setattr(lan.TableHandler, 'timeout', 1.5)
    identifier = table_with_secrets()
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url)
    server = lan._current[1]
    parts = urllib.parse.urlsplit(url)
    idle = []
    try:
        for _ in range(lan.MAX_CONNECTIONS):
            sock = socket.socket()
            sock.settimeout(2)
            try:
                sock.connect((parts.hostname, parts.port))
            except OSError:
                pass
            idle.append(sock)
        deadline = time.monotonic() + 1
        while server._held.get('127.0.0.1') != lan.PER_ADDRESS and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server._held.get('127.0.0.1') == lan.PER_ADDRESS
        other = _other_address()
        if other is not None:
            # A second address of this computer stands in for another device.
            connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5, source_address=(other, 0))
            connection.request('GET', parts.path + 'state', headers={'Host': parts.netloc, 'Cookie': cookie})
            assert connection.getresponse().status == 200
            connection.close()
        deadline = time.monotonic() + 5
        while server._held.get('127.0.0.1') and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not server._held.get('127.0.0.1')
        assert request(url + 'state', cookie=cookie)[0] == 200
    finally:
        for sock in idle:
            sock.close()


def test_behind_the_proxy_only_the_total_connection_cap_applies(library):
    identifier = table_with_secrets()
    lan.command(identifier, PROXY)
    server = lan._current[1]
    assert server.secure
    with server._held_lock:
        server._held['127.0.0.1'] += lan.PER_ADDRESS  # As if twelve players streamed.
    opened = lan.status(identifier)
    backend = opened['backend'] + urllib.parse.urlsplit(opened['url']).path
    assert request(backend, headers=PROXY_HEADERS)[0] == 200
