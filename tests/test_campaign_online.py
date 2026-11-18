"""Live Campaign handouts use the existing player-only transport, never Studio."""
import json
import shutil
from urllib.parse import urlsplit

import pytest

from professionalization_world import build_professionalization_world
from studio_routes import tabletop_lan as lan
from world import campaign, campaign_invite, tabletop_invite
from test_tabletop_online import request


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    monkeypatch.setenv(lan.HOST_ENV, '127.0.0.1')
    # These tests read an edit back at once; the recheck interval has its own test.
    monkeypatch.setattr(campaign_invite, 'RECHECK_SECONDS', 0)
    folder = build_professionalization_world(tmp_path / 'worlds')
    (folder / 'projection_sources').mkdir()
    shutil.copyfile(folder / '01_relief.png', folder / 'projection_sources/01_relief.png')
    payload = json.loads((folder / 'campaigns.json').read_text())
    row = payload['campaigns'][0]
    row.update(name='GM secret profile', player_title='The known coast', player_summary='Public voyage',
               visible_lore_categories=['capitals', 'settlements'],
               fog={'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'area',
                   'points': [[-150, -30], [0, -30], [0, 30], [-150, 30]]}]},
               tokens=[{'id': 'hidden', 'name': 'Secret ambush', 'player_visible': False, 'lat': 0, 'lon': 40}],
               board={'lanes': [{'id': 'lane', 'title': 'Play'}], 'cards': [
                   {'id': 'public', 'lane': 'lane', 'title': 'Find the ferry', 'body': 'Pay in salt',
                    'player_visible': True, 'links': [{'kind': 'pin', 'id': 'secret', 'label': 'Private door'}]},
                   {'id': 'private', 'lane': 'lane', 'title': 'GM hidden quest', 'body': 'The traitor', 'player_visible': False}]})
    (folder / 'campaigns.json').write_text(json.dumps(payload))
    yield folder, row['id']
    lan.close()


def open_shared(shared, *, proxy=False):
    folder, identifier = shared
    opened = lan.campaign_command(folder.name, str(folder), {'action': 'open', 'campaign': identifier,
        **({'transport': 'proxy', 'origin': 'https://play.example.com'} if proxy else {})})
    path = urlsplit(opened['url']).path
    url = (opened['backend'] + path) if proxy else opened['url']
    headers = {'Host': 'play.example.com', 'Origin': 'https://play.example.com'} if proxy else {}
    code, response, _ = request(url + 'join', 'POST', {'name': 'Ada', 'color': '#3366cc'}, headers=headers)
    assert code == 200
    return opened, url, headers, response['Set-Cookie'].split(';')[0]


@pytest.mark.parametrize('proxy', [False, True])
def test_live_campaign_transport_projects_only_player_handout_and_updates(shared, proxy):
    folder, identifier = shared
    protected = {name: (folder / name).read_bytes() for name in ('campaigns.json', 'world_data.npz', 'lore_overrides.json', 'overrides.json')}
    opened, url, headers, cookie = open_shared(shared, proxy=proxy)
    assert request(url + 'handout', headers=headers)[0] == 401
    code, response, body = request(url + 'handout', headers=headers, cookie=cookie)
    assert code == 200 and response['X-Frame-Options'] == 'SAMEORIGIN'
    assert 'sandbox allow-scripts' in response['Content-Security-Policy']
    assert "connect-src 'none'" in response['Content-Security-Policy']
    page = body.decode()
    assert 'The known coast' in page and 'Find the ferry' in page and 'Pay in salt' in page
    for private in ('GM secret profile', 'Secret ambush', 'Private door', 'GM hidden quest', 'The traitor', str(folder), '/api/'):
        assert private not in page, private
    for endpoint in ('map.png', 'campaigns.json', '../../api/worlds', '%2e%2e/api/worlds'):
        assert request(url + endpoint, headers=headers, cookie=cookie)[0] == 404
    assert request(url + 'act', 'POST', {'action': 'move', 'x': 50, 'y': 50}, headers=headers, cookie=cookie)[0] == 403
    assert request(url + 'handout', headers={**headers, 'Origin': 'https://evil.example'}, cookie=cookie)[0] == 403
    assert all((folder / name).read_bytes() == original for name, original in protected.items())
    first = json.loads(request(url + 'state', headers=headers, cookie=cookie)[2])
    campaign.update_campaigns(str(folder), {'action': 'update', 'campaign_id': identifier,
        'updates': {'player_summary': 'The tide has turned'}})
    second = json.loads(request(url + 'state', headers=headers, cookie=cookie)[2])
    assert first['version'] != second['version']
    # The player's state is their own grants and the table's shared rolls:
    # nothing of the campaign beyond the handout.
    assert set(second) == {'kind', 'version', 'you', 'players', 'rolls', 'proposals'}
    state = request(url + 'state', headers=headers, cookie=cookie)[2].decode()
    for private in ('GM secret profile', 'Secret ambush', 'hidden', 'The traitor', str(folder)):
        assert private not in state, private
    assert b'The tide has turned' in request(url + 'handout', headers=headers, cookie=cookie)[2]
    lan.campaign_command(folder.name, str(folder), {'action': 'close', 'campaign': identifier, 'url': opened['url']})
    assert not lan.campaign_status(folder.name, identifier)['open']


def test_campaign_snapshot_cache_and_expired_join_do_not_rebuild_or_leak(shared, monkeypatch):
    folder, identifier = shared
    _, url, headers, cookie = open_shared(shared)
    from world import player_handout
    monkeypatch.setattr(player_handout, 'build', lambda *a, **kw: pytest.fail('unchanged source rebuilt'))
    assert request(url + 'state', cookie=cookie)[0] == 200
    assert request(url + 'handout', cookie=cookie)[0] == 200
    lan.current().desk_seen -= tabletop_invite.DESK_TIMEOUT + 1
    assert request(url + 'state', cookie=cookie)[0] == 410
    assert request(url + 'join', 'POST', {'name': 'Late', 'color': '#3366cc'})[0] == 410


def test_same_size_and_mtime_campaign_edits_invalidate_public_snapshot(shared):
    import os
    folder, _ = shared
    _, url, headers, cookie = open_shared(shared)
    before = json.loads(request(url + 'state', cookie=cookie)[2])['version']
    path = folder / 'campaigns.json'
    stat = path.stat()
    original = path.read_bytes()
    updated = original.replace(b'Public voyage', b'Public island')
    assert len(updated) == len(original) and updated != original
    path.write_bytes(updated)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    after = json.loads(request(url + 'state', cookie=cookie)[2])['version']
    assert before != after
    assert b'Public island' in request(url + 'handout', cookie=cookie)[2]


def test_player_polls_share_one_recent_check_of_the_world_folder(shared, monkeypatch):
    folder, identifier = shared
    _, url, _, cookie = open_shared(shared)
    checks = []
    stamp = campaign_invite.Invitation._stamp
    monkeypatch.setattr(campaign_invite.Invitation, '_stamp',
                        staticmethod(lambda path: checks.append(path) or stamp(path)))
    monkeypatch.setattr(campaign_invite, 'RECHECK_SECONDS', 60)
    before = json.loads(request(url + 'state', cookie=cookie)[2])['version']
    campaign.update_campaigns(str(folder), {'action': 'update', 'campaign_id': identifier,
        'updates': {'player_summary': 'The tide has turned'}})
    assert all(json.loads(request(url + 'state', cookie=cookie)[2])['version'] == before for _ in range(10))
    assert checks == []
    lan.current()._checked -= 61  # A minute later.
    assert json.loads(request(url + 'state', cookie=cookie)[2])['version'] != before
    assert len(checks) >= 1


def test_pathological_fog_is_refused_before_replacing_current_link(shared):
    folder, identifier = shared
    first, _, _, _ = open_shared(shared)
    campaign.update_campaigns(str(folder), {'action': 'update', 'campaign_id': identifier, 'updates': {
        'fog': {'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'area',
          'points': [[-150, -30], [0, -30], [0, 30], [-150, 30]]}] * 1000}}})
    with pytest.raises(tabletop_invite.Refused, match='too complex'):
        lan.campaign_command(folder.name, str(folder), {'action': 'open', 'campaign': identifier})
    assert lan.campaign_status(folder.name, identifier)['url'] == first['url']


@pytest.mark.parametrize('name', ['cartovox-table', 'cartovox-table-watch'])
def test_failed_listener_thread_start_rolls_back_socket_and_invitation(shared, monkeypatch, name):
    folder, identifier = shared
    servers = []
    real_server, real_start = lan.TableServer, lan.threading.Thread.start
    def record(*args, **kwargs):
        value = real_server(*args, **kwargs); servers.append(value); return value
    def fail(thread):
        if thread.name == name:
            raise RuntimeError('injected thread startup failure')
        return real_start(thread)
    monkeypatch.setattr(lan, 'TableServer', record)
    monkeypatch.setattr(lan.threading.Thread, 'start', fail)
    with pytest.raises(RuntimeError, match='startup failure'):
        lan.campaign_command(folder.name, str(folder), {'action': 'open', 'campaign': identifier})
    assert lan.current() is None
    assert len(servers) == 1 and servers[0].socket.fileno() == -1
