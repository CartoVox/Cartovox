"""Players act from their own devices only as the game master grants, never past the fog."""
import json

import pytest

from studio_routes import tabletop_lan as lan
from world import campaign, tabletop as table
from test_campaign_online import open_shared, shared  # noqa: F401  (fixture)
from test_tabletop_online import joined, library, request, table_with_secrets  # noqa: F401  (fixture)


def state(url, cookie, headers=None):
    return json.loads(request(url + 'state', headers=headers, cookie=cookie)[2])


def act(url, cookie, body, headers=None):
    code, _, data = request(url + 'act', 'POST', body, headers=headers, cookie=cookie)
    return code, json.loads(data or b'{}')


def seated(identifier):
    """A scene table with Ada joined and given the shared Hero, who may move any time."""
    url = lan.command(identifier, {'action': 'open'})['url']
    cookie = joined(url, 'Ada')
    hero = next(row for row in table.read(identifier)['state']['tokens'] if row['label'] == 'Hero')
    player = lan.status(identifier)['players'][0]['id']
    lan.command(identifier, {'action': 'assign', 'player': player, 'token': hero['id']})
    lan.command(identifier, {'action': 'moves', 'moves': 'any'})
    return url, cookie, hero, player


def test_scene_grants_for_everyone_and_for_one_player(library):
    identifier = table_with_secrets()
    url, cookie, hero, player = seated(identifier)
    assert state(url, cookie)['you']['grants'] == ['move', 'roll']
    assert act(url, cookie, {'action': 'note', 'x': 10, 'y': 10, 'title': 'Trap'})[0] == 403
    lan.command(identifier, {'action': 'grants', 'player': None, 'grants': ['roll', 'mark']})
    assert act(url, cookie, {'action': 'move', 'x': 30, 'y': 30})[0] == 403
    code, body = act(url, cookie, {'action': 'note', 'x': 10, 'y': 10, 'title': 'Trap', 'text': 'Pressure plate'})
    assert code == 200
    pins = table.read(identifier, player=True)['state']['pins']
    assert [(row['title'], row['by']) for row in pins] == [('Trap', 'Ada')]
    assert table.read(identifier)['state']['events'][-1]['kind'] == 'noted'
    # One player's own grants override everyone's; None puts them back.
    lan.command(identifier, {'action': 'grants', 'player': player, 'grants': ['move', 'sheet']})
    view = state(url, cookie)
    assert view['you']['grants'] == ['move', 'sheet'] and view['sheet']['hp'] == 9 and 'notes' not in view['sheet']
    assert act(url, cookie, {'action': 'roll', 'expression': 'd20'})[0] == 403
    assert act(url, cookie, {'action': 'note-remove', 'id': body['note']})[0] == 403
    lan.command(identifier, {'action': 'grants', 'player': player, 'grants': None})
    assert state(url, cookie)['you']['grants'] == ['mark', 'roll']
    assert act(url, cookie, {'action': 'note-remove', 'id': body['note']})[0] == 200
    with pytest.raises(ValueError):
        lan.command(identifier, {'action': 'grants', 'player': None, 'grants': ['fog']})


def test_scene_moves_and_notes_respect_the_fog_and_the_game_master(library):
    identifier = table_with_secrets()
    url, cookie, hero, _ = seated(identifier)
    lan.command(identifier, {'action': 'grants', 'player': None, 'grants': ['move', 'mark']})
    assert act(url, cookie, {'action': 'note', 'x': 90, 'y': 90, 'title': 'Peek'})[0] == 403
    # The game master moved the token since the player saw it: theirs stands.
    table.save(identifier, {**{k: table.read(identifier)[k] for k in ('revision', 'document', 'map_revision', 'floor')},
                            'action': 'move', 'id': hero['id'], 'x': 40, 'y': 40})
    code, body = act(url, cookie, {'action': 'move', 'x': 30, 'y': 30, 'from': [hero['x'], hero['y']]})
    assert code == 409
    moved = next(row for row in table.read(identifier)['state']['tokens'] if row['id'] == hero['id'])
    assert (moved['x'], moved['y']) == (40, 40)
    assert act(url, cookie, {'action': 'move', 'x': 30, 'y': 30, 'from': [40, 40]})[0] == 200
    events = table.read(identifier)['state']['events']
    assert (events[-1]['kind'], events[-1]['name'], events[-1]['value']) == ('moved', 'Ada', 'Hero')


def test_actions_run_in_order_and_private_rolls_stay_private(library):
    identifier = table_with_secrets()
    url, cookie, _, _ = seated(identifier)
    assert act(url, cookie, {'action': 'roll', 'expression': 'd6', 'seq': 2})[0] == 200
    assert act(url, cookie, {'action': 'roll', 'expression': 'd6', 'seq': 2})[0] == 409  # Twice.
    assert act(url, cookie, {'action': 'roll', 'expression': 'd6', 'seq': 1})[0] == 409  # Late.
    code, body = act(url, cookie, {'action': 'roll', 'expression': 'd20', 'public': False, 'seq': 3})
    assert code == 200 and body['roll']['public'] is False
    view = state(url, cookie)
    assert view['you']['seq'] == 3 and [row['id'] for row in view['you']['rolls']] == [body['roll']['id']]
    assert body['roll']['id'] not in json.dumps(table.read(identifier, player=True))
    assert table.read(identifier)['state']['log'][-1]['id'] == body['roll']['id']
    activity = lan.status(identifier)['activity']
    assert activity[-1]['name'] == 'Ada' and activity[-1]['kind'] == 'roll'


def test_a_removed_player_cannot_come_back_on_that_device(library):
    identifier = table_with_secrets()
    url, cookie, _, player = seated(identifier)
    other = joined(url, 'Bea')
    lan.command(identifier, {'action': 'kick', 'player': player})
    assert request(url + 'state', cookie=cookie)[0] == 403
    assert act(url, cookie, {'action': 'roll', 'expression': 'd6'})[0] == 403
    # Joining again from the same device (its key, or its address on the
    # local network) is refused; everyone else plays on.
    assert request(url + 'join', 'POST', {'name': 'Ada again', 'color': '#123456'}, cookie=cookie)[0] == 403
    assert request(url + 'join', 'POST', {'name': 'Ada again', 'color': '#123456'})[0] == 403
    assert [row['name'] for row in lan.status(identifier)['players']] == ['Bea']
    assert request(url + 'state', cookie=other)[0] == 200


def test_campaign_players_act_under_grants_and_fog_and_the_log_keeps_it(shared):
    folder, identifier = shared
    payload = json.loads((folder / 'campaigns.json').read_text())
    row = payload['campaigns'][0]
    row['tokens'].append({'id': 'party', 'name': 'The company', 'kind': 'party', 'player_visible': True,
                          'lat': 0, 'lon': -100, 'supplies_days': 12, 'notes': 'GM only: cursed'})
    (folder / 'campaigns.json').write_text(json.dumps(payload))
    opened, url, headers, cookie = open_shared(shared)
    player = lan.campaign_status(folder.name, identifier)['players'][0]['id']
    command = lambda body: lan.campaign_command(folder.name, str(folder), {'campaign': identifier, **body})
    with pytest.raises(ValueError):
        command({'action': 'assign', 'player': player, 'token': 'hidden'})  # Kept from players.
    command({'action': 'assign', 'player': player, 'token': 'party'})
    assert act(url, cookie, {'action': 'move', 'lat': 5, 'lon': -90}, headers)[0] == 403  # Not granted.
    command({'action': 'grants', 'player': player, 'grants': ['move', 'mark', 'roll', 'journey', 'sheet']})
    view = state(url, cookie, headers)
    assert view['token']['id'] == 'party' and view['sheet']['supplies_days'] == 12
    assert 'cursed' not in json.dumps(view) and all(place['lon'] < 0 for place in view['places'])
    # The fog covers east of the meridian: no moving, pinning or travelling there.
    assert act(url, cookie, {'action': 'move', 'lat': 5, 'lon': 60}, headers)[0] == 403
    assert act(url, cookie, {'action': 'note', 'lat': 5, 'lon': 60, 'title': 'Peek'}, headers)[0] == 403
    assert act(url, cookie, {'action': 'move', 'lat': 5, 'lon': -90, 'from': [0, -100]}, headers)[0] == 200
    assert act(url, cookie, {'action': 'note', 'lat': 6, 'lon': -95, 'title': 'Ford'}, headers)[0] == 200
    saved = campaign.find_campaign(str(folder), identifier)
    party = next(t for t in saved['tokens'] if t['id'] == 'party')
    assert (party['lat'], party['lon']) == (5, -90)
    assert [n['title'] for n in saved['player_notes']] == ['Ford']
    assert [(r['by'], r['kind']) for r in saved['player_log']] == [('Ada', 'move'), ('Ada', 'note')]
    assert b'Ford' in request(url + 'handout', headers=headers, cookie=cookie)[2]
    # A journey goes to a known place and waits for the game master.
    place = view['places'][0]
    assert act(url, cookie, {'action': 'journey', 'to': 'nowhere'}, headers)[0] == 403
    code, body = act(url, cookie, {'action': 'journey', 'to': place['id'], 'note': 'By the ford'}, headers)
    assert code == 200
    assert act(url, cookie, {'action': 'journey', 'to': place['id']}, headers)[0] == 409  # One at a time.
    desk = command({'action': 'journey', 'proposal': body['proposal'], 'accept': True})
    assert desk['proposals'][-1]['status'] == 'accepted' and desk['proposals'][-1]['to']['id'] == place['id']
    assert state(url, cookie, headers)['proposals'][-1]['status'] == 'accepted'
    kinds = [r['kind'] for r in campaign.find_campaign(str(folder), identifier)['player_log']]
    assert kinds[-2:] == ['journey', 'accepted']
    code, rolled = act(url, cookie, {'action': 'roll', 'expression': 'd8', 'public': False}, headers)
    assert code == 200 and rolled['roll']['id'] not in json.dumps(state(url, cookie, headers)['rolls'])
    command({'action': 'kick', 'player': player})
    assert request(url + 'state', headers=headers, cookie=cookie)[0] == 403


def test_a_vpn_invitation_listens_only_on_this_computers_vpn_address(library, monkeypatch):
    identifier = table_with_secrets()
    assert lan.vpn_address('100.101.102.103') == '100.101.102.103'
    for public in ('8.8.8.8', '127.0.0.1', '0.0.0.0', 'tailnet.example'):
        with pytest.raises(ValueError):
            lan.vpn_address(public)
    with pytest.raises(ValueError, match='not an address of this computer'):
        lan.command(identifier, {'action': 'open', 'transport': 'vpn', 'address': '100.127.255.254'})
    # Found on its own (Tailscale), the address is the one to share.
    monkeypatch.setattr(lan, 'vpn_address', lambda value=None: '127.0.0.1')
    opened = lan.command(identifier, {'action': 'open', 'transport': 'vpn'})
    assert opened['transport'] == 'vpn' and opened['url'].startswith('http://127.0.0.1:')
    assert request(opened['url'] + 'state')[0] == 401
