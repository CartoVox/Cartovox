"""An abandoned town's war context comes from parcel receipts, not realm notes."""
import copy

import numpy as np
import pytest

from tests import living_history_world as fixture
from world.history_engine import Engine, RunParams
from world.history_ground import build_ground, read_world
from world.history_years import plain
from world.history_pins import normalise_pin


def recorded_war(event_id, year, parcels, *, winner='realm_b', loser='realm_a', kind='conquest'):
    return {'id': event_id, 'year': year, 'kind': kind, 'realms': [loser, winner],
            'winner': winner, 'loser': loser, 'parcels': parcels}


def scenario(events):
    # Independent hand-built receipts: parcel 1 is the town's country;
    # parcel 8 is remote. The notes describe one realm defeat twice.
    model = Engine.__new__(Engine)
    model.realms = [
        {'id': 'realm_a', 'name': 'A', 'notes': [
            [5, 'war_lost', 'its defeat by B in 5'],
            [5, 'war_lost', 'its loss of remote ground to B in 5']]},
        {'id': 'realm_b', 'name': 'B', 'notes': []},
        {'id': 'realm_c', 'name': 'C', 'notes': []},
    ]
    model.events = events
    return model


def test_remote_realm_defeat_is_not_an_abandoned_towns_local_loss():
    model = scenario([recorded_war('remote', 5, [[8, 'realm_a', 'realm_b']])])
    notes = copy.deepcopy(model.realms[0]['notes'])
    assert model._town_shocks(0, 1, 10) == []
    assert model.realms[0]['notes'] == notes  # Realm-wide history is preserved.


def test_local_loss_follows_the_parcel_after_a_conqueror_changes_its_owner():
    model = scenario([recorded_war('local', 5, [[1, 'realm_a', 'realm_b']])])
    expected = [(5, 'the taking of this province by B in year 5', 'local')]
    # Neither the old realm's two loss notes nor the current owner's lack of
    # loss notes can change the independently recorded local event identity.
    assert plain(model._town_shock_records(0, 1, 10)) == expected
    assert plain(model._town_shock_records(1, 1, 10)) == expected


def test_distinct_actual_wars_in_the_same_year_are_not_text_deduplicated():
    model = scenario([
        recorded_war('out', 5, [[1, 'realm_a', 'realm_b']]),
        recorded_war('back', 5, [[1, 'realm_b', 'realm_a']], winner='realm_a', loser='realm_b'),
        recorded_war('out-again', 5, [[1, 'realm_a', 'realm_b']]),
    ])
    assert plain(model._town_shock_records(0, 1, 10)) == [
        (5, 'the taking of this province by B in year 5', 'out'),
        (5, 'the taking of this province by A in year 5', 'back'),
        (5, 'the taking of this province by B in year 5', 'out-again'),
    ]


def test_duplicate_records_of_one_actual_event_are_cited_once_by_identity():
    local = recorded_war('local', 5, [[1, 'realm_a', 'realm_b']])
    distinct = recorded_war('distinct', 5, [[1, 'realm_a', 'realm_b']])
    model = scenario([local, copy.deepcopy(local), distinct])
    assert plain(model._town_shock_records(0, 1, 10)) == [
        (5, 'the taking of this province by B in year 5', 'local'),
        (5, 'the taking of this province by B in year 5', 'distinct'),
    ]


@pytest.mark.parametrize('event', [
    recorded_war('mismatched-loser', 5, [[1, 'realm_c', 'realm_b']]),
    recorded_war('mismatched-winner', 5, [[1, 'realm_a', 'realm_c']]),
    recorded_war('no-local-transfer', 5, [], kind='war'),
    recorded_war('political-transfer', 5, [[1, 'realm_a', 'realm_b']], kind='secession'),
    {'id': 'authored-annexation', 'year': 5, 'kind': 'annexation', 'parcels': [[1, 'realm_a', 'realm_b']]},
    recorded_war('unknown-loser', 5, [[1, 'ghost', 'realm_b']], loser='ghost'),
    recorded_war('unknown-winner', 5, [[1, 'realm_a', 'ghost']], winner='ghost'),
    recorded_war('self-transfer', 5, [[1, 'realm_b', 'realm_b']], loser='realm_b'),
    recorded_war('', 5, [[1, 'realm_a', 'realm_b']]),
    {key: value for key, value in recorded_war('missing-id', 5, [[1, 'realm_a', 'realm_b']]).items()
     if key != 'id'},
])
def test_incomplete_or_non_war_transfer_is_not_invented_as_local_war_damage(event):
    assert scenario([event])._town_shocks(0, 1, 10) == []


def test_local_war_context_respects_the_thirty_year_window_and_event_order():
    model = scenario([recorded_war(str(year), year, [[1, 'realm_a', 'realm_b']])
                      for year in (41, 9, 25, 10)])
    assert [row[2] for row in model._town_shock_records(0, 1, 40)] == ['10', '25']


def test_authored_realm_end_transfers_ground_without_local_combat_damage():
    from tests.test_history_transport import islands
    state = islands((50, 100), category='sea_lanes')
    ground = build_ground(state, state['seed'])
    pin = normalise_pin({'id': 'end', 'kind': 'realm_ends', 'realm': 'realm_1', 'year': 5})
    model = Engine(ground, state['seed'], RunParams(span=100), pins=[pin])
    lost = model.parcels_of(0).tolist()
    before = model.pop.copy()
    model._pin_realm_ends(5, pin)
    event, = model.events
    assert event['kind'] == 'annexation' and event['winner'] == 'realm_2'
    assert event['loser'] == 'realm_1' and event['transfer_origin'] == 'authored_realm_end'
    assert event['parcels'] == [[p, 'realm_1', 'realm_2'] for p in lost]
    assert event['pins'] and all(model.owner[p] == 1 for p in lost)
    np.testing.assert_array_equal(model.pop, before)
    assert all(model._town_shocks(1, p, 10) == [] for p in lost)


def test_actual_fight_carrying_a_protective_pin_still_has_local_war_context(monkeypatch):
    from tests.test_history_transport import islands
    state = islands((50, 100), category='sea_lanes')
    ground = build_ground(state, state['seed'])
    pin = normalise_pin({'id': 'endure', 'kind': 'realm_endures', 'realm': 'realm_2'})
    model = Engine(ground, state['seed'], RunParams(span=100), pins=[pin])
    p = next(p for p in model.parcels_of(1).tolist() if p != model.realms[1]['capital'])
    before = model.pop[p]
    monkeypatch.setattr(model, '_frontier_take', lambda *_: [p])
    class Victory:
        def integers(self, *_):
            return 1
        def random(self):
            return 0.0
    model.year = 5
    model._fight(5, Victory(), 0, 1, 10., 1., [p], [model.realms[0]['capital']], model._sums(), True)
    event, = model.events
    assert event['kind'] == 'conquest' and event['pins']
    assert event['parcels'] == [[p, 'realm_2', 'realm_1']]
    assert event.get('transfer_origin') != 'authored_realm_end'
    assert model.pop[p] == pytest.approx(before * .96)
    assert plain(model._town_shock_records(0, p, 10)) == [
        (5, 'the taking of this province by Realm 1 in year 5', event['id']),
    ]


def test_saved_abandonment_records_only_the_exact_wars_its_prose_cites(tmp_path):
    folder = fixture.build(tmp_path / 'world')
    ground = build_ground(read_world(str(folder)), fixture.SEED)
    model = Engine(ground, fixture.SEED, RunParams(span=100))
    town = next(t for t in model.towns if t['tier'] == 2 and t['parcel'] >= 0
                and model.owner[t['parcel']] >= 0
                and t['parcel'] != model.realms[model.owner[t['parcel']]]['capital'])
    p = town['parcel']
    owner = int(model.owner[p])
    winner = model.realms[owner]['id']
    loser = next(r['id'] for r in model.realms if r['id'] != winner)
    model.peak[:] = model.pop
    model.pop[p] *= .1
    model.events = [recorded_war(f'local-{year}', year, [[p, loser, winner]],
                                winner=winner, loser=loser) for year in (1, 2, 3, 4)]
    model.events.append(recorded_war('remote', 5, [[(p + 1) % model.P, loser, winner]],
                                     winner=winner, loser=loser))
    model.note(owner, 5, 'war_lost', 'its defeat by a remote enemy in 5')
    before_notes = copy.deepcopy(model.realms[owner]['notes'])
    class Abandon:
        def random(self):
            return 0.0
    model._towns(10, Abandon())
    event = next(e for e in model.events if e['kind'] == 'town_abandoned'
                 and e['settlements'] == [town['id']])
    assert event['local_war_events'] == ['local-2', 'local-3', 'local-4']
    assert 'in year 1' not in event['causes'][0]['value']
    assert 'remote enemy' not in event['causes'][0]['value']
    assert all(f'in year {year}' in event['causes'][0]['value'] for year in (2, 3, 4))
    assert model.realms[owner]['notes'] == before_notes
    assert event['kind'] == 'town_abandoned' and event['settlements'] == [town['id']]
