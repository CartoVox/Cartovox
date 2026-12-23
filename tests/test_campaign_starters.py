"""Starter campaigns (world/campaign_starters.py): a first campaign seeded
from the world's own towns, lore and calendar."""
import json
from pathlib import Path

import pytest

from tests.test_travel_flying_river import _world
from world import campaign as campaigns, campaign_starters as starters, living_world
from studio_routes.world_mutations import patch_campaigns


def _lore(root):
    """Two realms at war either side of a strait, a third over the sea, a
    place of power by Town 3 and a story hook about Town 1."""
    summary = json.loads((Path(root) / 'world_summary.json').read_text())
    towns = summary['cradles']
    (Path(root) / 'world_lore.json').write_text(json.dumps({
        'world_name': 'Testland',
        'realms': [{'id': f'realm_{n}', 'name': f'Realm {n}', 'capital': f'Town {n}'} for n in (1, 2, 3)],
        'realm_settlements': {'realm_1': [{'id': 'C1', 'name': 'Town 1'}, {'id': 'C4', 'name': 'Town 4'}],
                              'realm_2': [{'id': 'C2', 'name': 'Town 2'}],
                              'realm_3': [{'id': 'C3', 'name': 'Town 3'}]},
        'diplomacy': {'pairs': [{'a': 'realm_1', 'b': 'realm_2', 'stance': 'war'}]},
        'markets': [{'id': 'market_C1', 'name': 'Town 1', 'settlement': 'C1', 'realm_id': 'realm_1',
                     'port': True, 'lat': towns[0]['lat'], 'lon': towns[0]['lon'], 'towns': ['C4'], 'prices': {}}],
        'story_hooks': [{'title': 'The claim on Town 1', 'key_location': 'Town 1',
                         'synopsis': '[[Town 1]] is the capital of [[Realm 1]].'}],
        'places_of_power': [{'id': 'poi_1', 'name': 'The Weeping Stone', 'kind': 'standing stone',
                             'lat': towns[2]['lat'], 'lon': towns[2]['lon'] + 3,
                             'supernatural_phenomenon': 'it weeps at midwinter'}],
        'regiments': [{'id': 'regiment_1', 'realm_id': 'realm_1', 'kind': 'army', 'name': 'Town 1 Guard',
                       'station': 'C1', 'total': 1200}],
    }))


@pytest.fixture
def world(tmp_path):
    # C1 and C2 on the west shore of the strait, C3 across it, C4 inland of C1.
    root = _world(tmp_path, [(10, 19), (16, 19), (10, 28), (10, 10)])
    _lore(root)
    living_world._FACTS.clear()
    return root


def test_each_starter_starts_at_a_real_town_that_fits_it(world):
    rows = {row['id']: row for row in starters.previews(world)['starters']}
    assert set(rows) == set(starters.STARTER_IDS)
    # The intrigue and the quest open in the first capital; the quest is
    # bound for the far side of its realm.
    assert rows['intrigue']['start']['name'] == 'Town 1'
    assert rows['quest']['destination']['name'] == 'Town 4'
    # The hexcrawl starts where the war is fought, the voyage at a port bound
    # for another realm's port, the one-shot by the place of power.
    assert rows['hexcrawl']['start']['id'] in ('C1', 'C2')
    assert rows['voyage']['start']['port'] and rows['voyage']['destination']['name'] != rows['voyage']['start']['name']
    assert rows['oneshot']['start']['name'] == 'Town 3'
    assert 'The claim on Town 1' in rows['intrigue']['hooks']
    assert 'War with Realm 2' in rows['intrigue']['hooks']
    assert all(len(row['token']) == 32 for row in rows.values())


def test_a_starter_makes_an_ordinary_campaign_seeded_from_the_world(world):
    token = next(row['token'] for row in starters.previews(world)['starters'] if row['id'] == 'intrigue')
    data = campaigns.update_campaigns(world, {'action': 'create_from_starter', 'starter': 'intrigue',
                                              'token': token, 'name': 'The Long Autumn'})
    made = next(row for row in data['campaigns'] if row['id'] == data['active_id'])
    assert made['name'] == 'The Long Autumn'
    party, = made['tokens']
    assert party['kind'] == 'party' and 'placeholder' in party['notes']
    town1 = json.loads((Path(world) / 'world_summary.json').read_text())['cradles'][0]
    assert (party['lat'], party['lon']) == (town1['lat'], town1['lon'])
    session, = made['sessions']
    # The list says "Session 1: Town 1", not "Session 1: Session 1 at Town 1".
    assert session['title'] == 'Town 1'
    assert 'Town 1' in session['strong_start']
    assert 'Town 1 Guard holds Town 1: 1,200 soldiers.' in [row['text'] for row in session['secrets']]
    assert {quest['title'] for quest in made['quests']} >= {'The claim on Town 1', 'War with Realm 2'}
    assert all(quest['status'] == 'open' and not quest['player_visible'] for quest in made['quests'])
    # Quests name their places by the map's own ids; the board's session card
    # links the town and realm by the gazetteer's.
    assert ['C1'] in [quest['feature_ids'] for quest in made['quests']]
    card = next(row for row in made['board']['cards'] if row['kind'] == 'session')
    assert card['lane'] == 'lane_next'
    assert {(link['kind'], link['id']) for link in card['links']} >= {('place', 'cities:C1'), ('realm', 'C1')}
    threat = next(row for row in made['board']['cards'] if row['kind'] == 'threat')
    assert threat['clock']['driver'] == {'kind': 'war', 'realm': 'C1', 'label': 'Realm 1', 'every_days': 14}
    # Nothing marks it as a starter: it saves and reads like any campaign.
    saved = json.loads((Path(world) / 'campaigns.json').read_text())['campaigns'][0]
    assert 'starter' not in saved and saved['name'] == 'The Long Autumn'


def test_the_hexcrawl_players_map_ends_at_the_town(world):
    from world import campaign_fog, player_handout
    token = next(row['token'] for row in starters.previews(world)['starters'] if row['id'] == 'hexcrawl')
    data = campaigns.update_campaigns(world, {'action': 'create_from_starter', 'starter': 'hexcrawl', 'token': token})
    made = next(row for row in data['campaigns'] if row['id'] == data['active_id'])
    party, = made['tokens']
    # The players see the country round the town from the first evening ...
    assert made['fog']['enabled'] and made['fog']['steps'][0]['radius_km'] == 60
    towns = json.loads((Path(world) / 'world_summary.json').read_text())['cradles']
    seen = [campaign_fog.visible(made['fog'], town['lon'], town['lat']) for town in towns]
    here = next(i for i, town in enumerate(towns) if (town['lat'], town['lon']) == (party['lat'], party['lon']))
    assert seen[here] and sum(seen) == 1
    # ... and its towns are a kind of place they are shown, so the town is
    # named for them while the fog keeps every name past it.
    town = {'id': 'C1', 'category': 'settlements', 'name': 'Town', 'lat': towns[here]['lat'], 'lon': towns[here]['lon']}
    assert player_handout.visible(town, made)


def test_the_clock_starts_in_the_season_where_the_party_stands(world, monkeypatch):
    calendar = {'year': {'days': 400.0}, 'marks': [
        {'id': 'spring_equinox', 'day_of_year': 0.0}, {'id': 'summer_solstice', 'day_of_year': 100.0},
        {'id': 'autumn_equinox', 'day_of_year': 200.0}, {'id': 'winter_solstice', 'day_of_year': 300.0}]}
    facts = living_world.facts(world)
    monkeypatch.setattr(facts, 'calendar', calendar)
    rows = {row['id']: starters.plan(world, row['id'])['campaign'] for row in starters.STARTERS}
    north = json.loads((Path(world) / 'world_summary.json').read_text())['cradles'][0]['lat'] > 0
    assert rows['intrigue']['clock']['start_day_of_year'] == (200.0 if north else 0.0)
    assert rows['quest']['clock']['start_day_of_year'] == (0.0 if north else 200.0)


def test_a_world_whose_sun_stands_still_starts_in_no_season(world, monkeypatch):
    facts = living_world.facts(world)
    monkeypatch.setattr(facts, 'calendar', {'year': {'days': 12.0}, 'marks': [], 'seasonless': True})
    for row in starters.STARTERS:
        made = starters.plan(world, row['id'])
        assert made['preview']['season'] == ''
        assert 'season' not in made['campaign']['sessions'][0]['strong_start']


def test_a_starter_shown_before_the_world_changed_is_refused_with_409(world):
    stale = next(row['token'] for row in starters.previews(world)['starters'] if row['id'] == 'quest')
    lore = json.loads((Path(world) / 'world_lore.json').read_text())
    lore['story_hooks'][0]['title'] = 'A new hook'
    (Path(world) / 'world_lore.json').write_text(json.dumps(lore))
    living_world._FACTS.clear()
    with pytest.raises(starters.StarterConflict):
        campaigns.update_campaigns(world, {'action': 'create_from_starter', 'starter': 'quest', 'token': stale})
    answer = patch_campaigns('w', world, {'action': 'create_from_starter', 'starter': 'quest', 'token': stale}, {})
    assert answer.status == 409 and 'changed' in answer.body['error']
    assert not (Path(world) / 'campaigns.json').exists()
    unknown = patch_campaigns('w', world, {'action': 'create_from_starter', 'starter': 'heist'}, {})
    assert unknown.status == 404


def test_a_world_with_nothing_saved_to_read_offers_no_starters(tmp_path):
    # A region sheet or a build under way has no saved summary yet; the read
    # answered 400 and the Campaign tab asked again on every redraw of its
    # empty state, a request storm the region sweep caught.
    assert starters.previews(str(tmp_path)) == {"starters": []}


def test_a_preview_says_where_its_places_stand_for_the_cards_picture(world):
    """The card draws the world's own map round the start (and where it is
    bound), so the preview carries each place's latitude and longitude."""
    by_id = living_world.facts(world).by_id
    rows = {row['id']: row for row in starters.previews(world)['starters']}
    for row in rows.values():
        town = by_id[row['start']['id']]
        assert row['start']['lat'] == pytest.approx(town['lat'], abs=1e-3)
        assert row['start']['lon'] == pytest.approx(town['lon'], abs=1e-3)
    quest = rows['quest']['destination']
    assert quest['lat'] == pytest.approx(by_id[quest['id']]['lat'], abs=1e-3)
    assert quest['lon'] == pytest.approx(by_id[quest['id']]['lon'], abs=1e-3)


@pytest.mark.parametrize("starter_id", starters.STARTER_IDS)
def test_every_builtin_starter_shares_its_town_without_sharing_secrets(world, starter_id):
    from world import campaign_fog, player_handout

    plan = starters.plan(world, starter_id)["preview"]
    saved = campaigns.update_campaigns(world, {
        "action": "create_from_starter", "starter": starter_id, "token": plan["token"],
    })
    campaign = next(row for row in saved["campaigns"] if row["id"] == saved["active_id"])
    start = campaign["starting_place"]
    assert start["id"] == plan["start"]["id"]
    assert start["name"] == plan["start"]["name"]
    party, = campaign["tokens"]
    assert (start["lon"], start["lat"]) == (party["lon"], party["lat"])

    # A small town may be missing from the ordinary map's capped list.
    farther = {"id": "another-town", "name": "Far town", "category": "settlements",
               "lon": (start["lon"] + 220) % 360 - 180, "lat": start["lat"]}
    assert player_handout.campaign_features({"features": [farther]}, campaign) == [farther, start]
    secret_start = {**start, "secret": True}
    assert player_handout.campaign_features({"features": [secret_start]}, campaign) == [secret_start]
    assert not player_handout.visible(secret_start, campaign)
    assert player_handout.visible(start, campaign)

    fog = campaign["fog"]
    assert campaign_fog.visible(fog, start["lon"], start["lat"])
    if starter_id == "hexcrawl":
        assert fog["enabled"] and party["reveal_km"] == fog["steps"][0]["radius_km"] == 60
        assert not campaign_fog.visible(fog, farther["lon"], farther["lat"])
        covered = {**fog, "steps": [*fog["steps"], {**fog["steps"][0], "op": "cover"}]}
        assert not campaign_fog.visible(covered, start["lon"], start["lat"])
    else:
        assert not fog["enabled"]
        assert not player_handout.visible(farther, campaign)


def test_each_starter_opens_a_different_hook_from_saved_places(world):
    plans = {kind: starters.plan(world, kind) for kind in starters.STARTER_IDS}
    hooks = {kind: plan["preview"]["hooks"] for kind, plan in plans.items()}
    assert hooks["hexcrawl"][0].startswith("Survey from Town ")
    assert hooks["intrigue"][:2] == ["Who speaks for Town 1?", "The claim on Town 1"]
    assert hooks["quest"][0] == "The task leads to Town 4"
    departure = plans["voyage"]["preview"]["start"]["name"]
    assert hooks["voyage"][0] == f"Departure from {departure}"
    assert hooks["oneshot"][0] == "One night near The Weeping Stone"
    assert len({titles[0] for titles in hooks.values()}) == len(plans)
    assert all(not quest["player_visible"] for plan in plans.values()
               for quest in plan["campaign"]["quests"])


def test_a_local_hidden_pin_keeps_its_gm_link_and_stays_out_of_player_copy(world):
    root = Path(world)
    world_data = starters._World(world)
    start = world_data.frontier()
    pin = {"id": "kept-pin", "name": "The Hidden Stair", "lat": start["lat"],
           "lon": start["lon"] + .001, "show_players": False}
    (root / "overrides.json").write_text(json.dumps({"custom_pois": [pin]}), encoding="utf-8")
    lore_path = root / "world_lore.json"
    lore = json.loads(lore_path.read_text(encoding="utf-8"))
    lore["story_hooks"] = [
        {"title": "Find the sealed chamber", "synopsis": "A hidden archive lies below.",
         "key_location": pin["name"]},
        {"title": "An unplaced distant rumour", "synopsis": "Left as notes.",
         "key_location": "Unknown"},
    ]
    lore_path.write_text(json.dumps(lore), encoding="utf-8")
    plan = starters.plan(world, "hexcrawl")
    campaign = plan["campaign"]
    card = next(row for row in campaign["board"]["cards"] if row["title"] == "Find the sealed chamber")
    assert card["links"] == [{"kind": "pin", "id": pin["id"], "label": pin["name"]}]
    quest = next(row for row in campaign["quests"] if row["title"] == card["title"])
    assert quest["feature_ids"] == [pin["id"]]
    assert not quest["player_visible"]
    assert pin["name"] not in quest["player_text"] and "hidden archive" not in quest["player_text"]
    assert "An unplaced distant rumour" not in plan["preview"]["hooks"]
