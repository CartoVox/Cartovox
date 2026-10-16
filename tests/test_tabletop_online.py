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
