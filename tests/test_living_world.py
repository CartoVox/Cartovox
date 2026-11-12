"""The living world (world/living_world.py): news that travels, clocks the
world moves, prices that rise, rumours from the world's state and the digest
a session opens with."""
import json
import math
from pathlib import Path

import pytest

from tests.test_travel_flying_river import _world
from world import campaign as campaigns, campaign_board, living_world, travel_reach


def _lore(root, *, war=True):
    """Two realms either side of a strait and a third over the sea, each with
    a market at its capital; the first two at war."""
    summary = json.loads((Path(root) / 'world_summary.json').read_text())
    towns = summary['cradles']
    (Path(root) / 'world_lore.json').write_text(json.dumps({
        'realms': [{'id': f'realm_{n}', 'name': f'Realm {n}'} for n in (1, 2, 3)],
        'realm_settlements': {f'realm_{n}': [{'id': f'C{n}', 'name': f'Town {n}'}] for n in (1, 2, 3)},
        'diplomacy': {'pairs': [{'a': 'realm_1', 'b': 'realm_2', 'stance': 'war' if war else 'neutral'}]},
        'markets': [{'id': f'market_C{n}', 'name': f'Town {n}', 'settlement': f'C{n}', 'realm_id': f'realm_{n}',
                     'port': bool(towns[n - 1]['port']), 'lat': towns[n - 1]['lat'], 'lon': towns[n - 1]['lon'],
                     'towns': [], 'prices': {}} for n in (1, 2, 3)],
    }))


@pytest.fixture
def world(tmp_path, monkeypatch):
    # C1 and C2 are ports on the west shore of the strait, C3 across it.
    root = _world(tmp_path, [(10, 19), (16, 19), (10, 28)])
    _lore(root)
    # One heatwave at Town 3 on day 20 of every campaign year, and no storms.
    town3 = json.loads((Path(root) / 'world_summary.json').read_text())['cradles'][2]
    monkeypatch.setattr(living_world, 'year_weather', lambda _dir, year: {'seed': year, 'storms': [], 'extremes': [
        {'kind': 'heatwave', 'id': 'heatwave-1', 'start_day': 20.0, 'days': 5, 'lat': town3['lat'],
         'lon': town3['lon'], 'radius_km': 150.0, 'peak_c': 36.0, 'anomaly_c': 9.0}]})
    living_world._FACTS.clear()
    campaigns.update_campaigns(root, {'action': 'create', 'name': 'The Long Year'})
    return root


def act(root, **command):
    data = campaigns.update_campaigns(root, command)
    return data, next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def campaign(root):
    data = campaigns.load_campaigns(root)
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def test_a_town_hears_of_a_far_heatwave_only_when_the_courier_brings_it(world):
    _data, party = act(world, action='save_token', token={'name': 'The party', 'kind': 'party',
                                                          'lat': -33.75, 'lon': -33.75})
    found = [row for row in living_world.events(world, party, 0, 60) if row['kind'] == 'heatwave']
    assert [(row['day'], row['place']) for row in found] == [(20, 'C3')]
    days, by = travel_reach.news_days_to(world, 'C2', ['C3'])['C3']
    arrives = 20 + math.ceil(days)
    # On the day it happens the word is still on the road to the party's town.
    early = living_world.heard(world, party, None, 20)
    assert early['place']['id'] == 'C2'
    assert not [row for row in early['heard'] if row['kind'] == 'heatwave']
    assert [row['heard_day'] for row in early['on_the_road'] if row['kind'] == 'heatwave'] == [arrives]
    late = [row for row in living_world.heard(world, party, None, arrives)['heard'] if row['kind'] == 'heatwave']
    assert late[0]['heard_day'] == arrives and late[0]['by'] == by
    # Town 3 itself hears on the day.
    here = living_world.heard(world, party, 'C3', 20)['heard']
    assert [row['days_on_road'] for row in here if row['kind'] == 'heatwave'] == [0]


def test_a_war_ticks_its_clock_and_its_bad_harvest_ticks_a_famine(world):
    board = campaign(world)['board']
    lane = board['lanes'][0]['id']
    board['cards'] = [
        {'lane': lane, 'title': 'The levies march', 'clock': {
            'segments': 8, 'driver': {'kind': 'war', 'realm': 'C1', 'label': 'Realm 1', 'every_days': 7}}},
        {'lane': lane, 'title': 'Hunger', 'clock': {'segments': 6, 'driver': {'kind': 'famine', 'realm': 'C1'}}},
        {'lane': lane, 'title': 'Peace holds', 'clock': {'segments': 4, 'driver': {'kind': 'war', 'realm': 'C3'}}}]
    act(world, action='save_board', board=board, revision=campaigns.load_campaigns(world)['campaigns'][0]['board_revision'])
    data, current = act(world, action='advance_clock', days=30)
    clocks = {card['title']: card['clock'] for card in current['board']['cards']}
    assert clocks['The levies march']['filled'] == 4 and clocks['Peace holds']['filled'] == 0
    assert data['clocks_ticked'] == ['The levies march']
    # The harvest at Town 1 comes in at the northern autumn equinox; the war
    # makes it a poor one.
    reap = living_world.facts(world).markets['market_C1']['harvest_day']
    data, current = act(world, action='advance_clock', days=int(reap))
    clocks = {card['title']: card['clock'] for card in current['board']['cards']}
    assert clocks['Hunger']['filled'] == 1 and clocks['The levies march']['filled'] == 8
    assert 'Hunger' in data['clocks_ticked']
    # Turning the clock back moves nothing.
    _data, current = act(world, action='advance_clock', days=-10)
    assert {card['title']: card['clock']['filled'] for card in current['board']['cards']}['Hunger'] == 1


def test_players_never_see_what_moves_a_clock(world):
    board = campaign(world)['board']
    board['cards'] = [{'lane': board['lanes'][0]['id'], 'title': 'The levies march', 'player_visible': True,
                       'clock': {'segments': 8, 'driver': {'kind': 'war', 'realm': 'C1', 'label': 'Realm 1'}}}]
    cards = campaign_board.player_cards(board)
    assert cards[0]['clock'] == {'segments': 8, 'filled': 0, 'session_end': False}
    # The game master's own page says it.
    assert 'moves every 7 days while Realm 1 is at war' in campaign_board.markdown({'board': board})


def test_grain_is_dear_after_a_poor_harvest_and_imports_dearer_under_blockade(world):
    current = campaign(world)
    world_facts = living_world.facts(world)
    town1 = world_facts.markets['market_C1']
    # A world that records no fleets: every seafaring enemy blockades.
    assert living_world.politics(world, current).blockaders(town1, 0) == ['realm_2']
    after = int(town1['harvest_day']) + 2
    moves = living_world._price_moves(world, current, 'market_C1', after)
    grain, why = moves['grain']
    assert moves['harvest']['verdict'] == 'poor'
    assert grain == pytest.approx((1 - living_world.SEASON_SWING * (1 - 2 * 1 / world_facts.year_days))
                                  * living_world.HARVEST_PRICE['poor'] * living_world.BLOCKADE_LOCAL, rel=0.02)
    assert 'the harvest was poor' in why
    imported, _why = moves['factor']('pepper', False)
    assert imported == pytest.approx(living_world.BLOCKADE_IMPORTS)
    # Town 3, at peace, pays the season alone.
    calm = living_world._price_moves(world, current, 'market_C3', after)
    assert calm['harvest']['verdict'] in ('good', 'poor') and calm['factor']('pepper', False)[0] == 1.0


def test_rumours_come_from_the_wars_and_the_news(world):
    _data, party = act(world, action='save_token', token={'name': 'The party', 'kind': 'party',
                                                          'lat': -33.75, 'lon': -33.75})
    texts = [str(row['text']) for row in living_world.rumours(world, party, None, 60)]
    assert 'Realm 2 is at war with Realm 1, and there is talk of levies.' in texts
    assert any('heatwave' in text for text in texts)
    # The same day gives the same rumours.
    assert texts == [str(row['text']) for row in living_world.rumours(world, party, None, 60)]


def test_a_session_opens_with_what_changed_and_players_see_only_what_they_are_told(world):
    act(world, action='save_token', token={'name': 'The party', 'kind': 'party', 'lat': -33.75, 'lon': -33.75})
    act(world, action='start_session', title='One')
    act(world, action='advance_clock', days=40)
    data, current = act(world, action='start_session', title='Two')
    since = data['since_last_session']
    assert since['days'] == 40 and since['session']['number'] == 2
    assert since['counts'].get('heatwave') == 1 and since['counts'].get('war', 0) >= 3
    news = living_world.heard(world, current)['heard'][0]
    act(world, action='reveal_news', news={'id': news['id'], 'text': str(news['text']), 'day': news['heard_day']})
    told = campaign(world)
    assert living_world.player_news(told) == [str(news['text'])]
    assert living_world.heard(world, told)['heard'][0]['revealed'] is True
    act(world, action='reveal_news', news={'id': news['id']}, revealed=False)
    assert living_world.player_news(campaign(world)) == []


def test_told_news_keeps_its_message_for_the_players_language(world):
    from world.ui_text import english, sidecars
    act(world, action='save_token', token={'name': 'The party', 'kind': 'party', 'lat': -33.75, 'lon': -33.75})
    act(world, action='advance_clock', days=30)
    # The news as the route sends it: English with its sidecar beside it.
    row = sidecars(living_world.heard(world, campaign(world)))['heard'][0]
    act(world, action='reveal_news', news={'id': row['id'], 'text': row['text'], 'message': row['i18n']['text'],
                                           'day': row['heard_day']})
    told = campaign(world)['living']['revealed'][0]
    assert told['message']['key'] == row['i18n']['text']['key'] and '{town}' in told['message']['key']
    assert english(told['message']) == told['text']
    # Anything that is not a message is dropped, the English kept.
    cleaned = living_world.clean_living({'revealed': [{'id': 'x', 'text': 'Word', 'message': {'nope': 1}}]})
    assert cleaned['revealed'] == [{'id': 'x', 'text': 'Word', 'day': 0}]


def test_an_applied_battle_is_news_told_by_its_players_summary(world):
    current = campaign(world)
    town3 = living_world.facts(world).by_id['C3']
    battle = {'id': 'battle_1', 'title': 'The ford', 'day': 5, 'applied': True,
              'place': {'lat': town3['lat'], 'lon': town3['lon']},
              'player_summary': 'The Gray Company held the ford against the raiders.'}
    found = living_world.events(world, {**current, 'battles': [battle]}, 0, 10)
    rows = [row for row in found if row['kind'] == 'battle']
    assert [(row['place'], row['day']) for row in rows] == [('C3', 5)]
    assert str(rows[0]['text']) == 'A battle near Town 3: The Gray Company held the ford against the raiders.'
    # A battle the game master has not applied is not news.
    unapplied = living_world.events(world, {**current, 'battles': [{**battle, 'applied': False}]}, 0, 10)
    assert not [row for row in unapplied if row['kind'] == 'battle']


def test_the_price_list_of_the_day_heads_the_markdown_with_what_moved(monkeypatch):
    from world import coinage
    monkeypatch.setattr(coinage, 'price_list_markdown', lambda sheet: '# Town 1 — prices\n\n## Goods\n')
    sheet = {'market': {'name': 'Town 1'}, 'date': 'Day 31',
             'movers': [{'text': 'Grain costs 40% more: the harvest was poor.'}]}
    text = living_world.market_markdown(sheet)
    assert text.startswith('# Town 1 — prices on Day 31\n\n- Grain costs 40% more')
    assert text.endswith('## Goods\n')


def test_the_routes_answer_the_day_a_town_and_a_digest(world):
    from studio_routes.living_world import get_campaign_heard, get_campaign_living, get_campaign_since
    act(world, action='save_token', token={'name': 'The party', 'kind': 'party', 'lat': -33.75, 'lon': -33.75})
    act(world, action='advance_clock', days=30)
    living = get_campaign_living('w', world, {}, {})
    assert living.status == 200 and living.body['place']['id'] == 'C2'
    assert living.body['heard'] and 'i18n' in living.body['heard'][0]
    assert get_campaign_heard('w', world, {'place': ['C3']}, {}).status == 200
    assert get_campaign_heard('w', world, {'place': ['nowhere']}, {}).status == 404
    assert get_campaign_since('w', world, {}, {}).status == 200


def _around(place, half=5.0):
    """A territory outline: a square of ``half`` degrees about a town."""
    lat, lon = place['lat'], place['lon']
    return [[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half]]


def test_a_conquest_starts_a_war_and_hands_the_town_to_its_taker(world, tmp_path):
    # Realm 3 holds a second town, C4, further along the far shore.
    world = _world(tmp_path / 'four', [(10, 19), (16, 19), (10, 28), (16, 30)])
    _lore(world)
    lore = json.loads((Path(world) / 'world_lore.json').read_text())
    lore['realm_settlements']['realm_3'].append({'id': 'C4', 'name': 'Town 4'})
    (Path(world) / 'world_lore.json').write_text(json.dumps(lore))
    campaigns.update_campaigns(world, {'action': 'create', 'name': 'The Long Year'})
    current = campaign(world)
    places = living_world.facts(world).by_id
    taken = {**current, 'territory': [{'id': 'fall_of_3', 'realm': 'C1', 'points': _around(places['C3']),
                                       'from_day': 10, 'until_day': None}]}
    held = living_world.politics(world, taken)
    assert held.holder('C3', 9) == 'realm_3' and held.holder('C3', 10) == 'realm_1'
    assert ('realm_1', 'realm_3') not in held.wars(9) and ('realm_1', 'realm_3') in held.wars(10)
    # The war it started is over half a year after the conquest.
    over = 10 + living_world.CONQUEST_WAR_DAYS
    assert ('realm_1', 'realm_3') not in held.wars(over)
    found = living_world.events(world, taken, 0, over)
    assert [str(row['text']) for row in found if row['kind'] == 'conquest'] == ['Realm 1 takes Town 3.']
    assert [row['day'] for row in found if row['kind'] == 'peace'] == [over]
    assert any(row['kind'] == 'war' and row['realms'] == ['C1', 'C3'] for row in found)
    # Town 3's market now belongs to a realm at war: an army's goods cost more.
    assert living_world._price_moves(world, taken, 'market_C3', 20)['factor']('iron', True)[0] > 1.0
    assert living_world._price_moves(world, current, 'market_C3', 20)['factor']('iron', True)[0] == 1.0


def test_taking_a_realms_last_town_ends_its_war_and_handing_it_back_restores_it(world):
    current = campaign(world)
    places = living_world.facts(world).by_id
    taken = {**current, 'territory': [{'id': 'fall_of_2', 'realm': 'C1', 'points': _around(places['C2']),
                                       'from_day': 5, 'until_day': 40}]}
    held = living_world.politics(world, taken)
    assert held.wars(4) == [('realm_1', 'realm_2')] and held.wars(5) == []
    assert held.wars(40) == [('realm_1', 'realm_2')]
    found = living_world.events(world, taken, 0, 60)
    assert [row['day'] for row in found if row['kind'] == 'peace'] == [5]
    assert [str(row['text']) for row in found if row['kind'] == 'conquest'] == [
        'Realm 1 takes Town 2.', 'Town 2 is handed back to Realm 2.']
    assert not [row for row in found if row['kind'] == 'war' and 5 <= row['day'] < 40]


def test_a_blockade_needs_the_enemy_fleet_off_the_port(world):
    lore_path = Path(world) / 'world_lore.json'
    lore = json.loads(lore_path.read_text())
    lore['regiments'] = [{'id': 'fleet_2', 'kind': 'fleet', 'realm_id': 'realm_2', 'station': 'C2'}]
    lore_path.write_text(json.dumps(lore))
    current = campaign(world)
    town1 = living_world.facts(world).markets['market_C1']
    # Realm 2's fleet lies in its own harbour, far from Town 1.
    assert living_world.politics(world, current).blockaders(town1, 0) == []
    fleet = {'id': 'f', 'kind': 'fleet', 'lat': town1['lat'], 'lon': town1['lon'],
             'trail': [{'day': 12, 'lat': town1['lat'], 'lon': town1['lon']}],
             'military_source': {'snapshot': {'realm_id': 'realm_2'}}}
    sailed = {**current, 'tokens': [fleet]}
    # The campaign's fleet blockades from the day it reaches the port.
    held = living_world.politics(world, sailed)
    assert held.blockaders(town1, 11) == [] and held.blockaders(town1, 12) == ['realm_2']
    assert living_world._price_moves(world, sailed, 'market_C1', 20)['factor']('pepper', False)[0] == \
        living_world.BLOCKADE_IMPORTS
    # A fleet placed by hand, with no saved force, blockades once it sails
    # for a realm; sailing for no one, it blockades nobody.
    plain = {key: value for key, value in fleet.items() if key != 'military_source'}
    act(world, action='save_token', token={**plain, 'id': 'hand', 'realm': 'C2'})
    by_hand = campaign(world)
    assert next(row for row in by_hand['tokens'] if row['id'] == 'hand')['realm'] == 'C2'
    assert living_world.politics(world, {**by_hand, 'tokens': [{**plain, 'realm': 'C2'}]}).blockaders(town1, 12) == ['realm_2']
    assert living_world.politics(world, {**by_hand, 'tokens': [{**plain, 'realm': ''}]}).blockaders(town1, 12) == []


def test_play_is_written_into_the_chronicle_dated_in_the_worlds_calendar(world):
    from world import campaign_battles
    from world.historical_maps import load_historical_map
    places = living_world.facts(world).by_id
    act(world, action='save_token', token={'name': 'The party', 'kind': 'party', 'lat': -33.75, 'lon': -33.75})
    act(world, action='save_territory', territory={'title': 'The fall of the south', 'realm': 'C1',
                                                    'points': _around(places['C2'])})
    act(world, action='advance_clock', days=30)
    # A battle fought on day 30 and applied, and a piece of news told.
    data = campaigns.load_campaigns(world)
    current = data['campaigns'][0]
    current['battles'] = campaign_battles.clean([{
        'id': 'battle_ford', 'title': 'The ford', 'day': 30, 'applied': True, 'result': {},
        'place': {'lat': places['C3']['lat'], 'lon': places['C3']['lon']},
        'player_summary': 'The Gray Company held the ford.'}])
    campaigns.save_campaigns(world, data)
    news = next(row for row in living_world.heard(world, campaign(world))['heard'] if row['kind'] == 'heatwave')
    act(world, action='reveal_news', news={'id': news['id'], 'text': str(news['text']), 'day': news['heard_day'],
                                           'lat': news['lat'], 'lon': news['lon']})
    result, _current = act(world, action='write_chronicle')
    assert result['chronicle']['added'] == 3 and result['chronicle']['kept'] == 0
    era = next(row for row in load_historical_map(world)['eras'] if row['id'] == result['chronicle']['era_id'])
    events = {row['type']: row for row in era['events']}
    assert set(events) == {'war', 'border', 'disaster'}
    assert events['border']['title'] == 'The fall of the south'
    assert events['border']['participants'] == ['Realm 1', 'Realm 2']
    assert events['border']['geometry']['type'] == 'area' and events['border']['year'] == 1
    assert events['war']['day_of_year'] == 31 and events['war']['description'] == 'The Gray Company held the ford.'
    # The heatwave is dated the day it struck, at the town it struck.
    assert events['disaster']['day_of_year'] == 21 and events['disaster']['geometry']['coordinates']
    # Writing again adds nothing new and keeps the events as they stand.
    again, _current = act(world, action='write_chronicle')
    assert again['chronicle'] == {**result['chronicle'], 'added': 0, 'kept': 3}
