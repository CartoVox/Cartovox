"""Lean hunger changes only a bounded war opening backed by annual receipts."""
import copy
import json

import numpy as np
import pytest

from tests.test_history_transport import islands
from world.history_engine import Engine, RunParams, LABOUR_YIELD, WAR_BASE
from world.history_ground import build_ground
from world.history_years import plain


def scenario(engine_type=Engine):
    state = islands((50, 100), category='roads')
    ground = build_ground(state, state['seed'])
    model = engine_type(ground, state['seed'], RunParams(span=100), roads=ground.recorded_routes)
    ground.capacity[:] = 1000
    model.pop[:] = 100
    model.peak[:] = 100
    model.food_store[:] = 0
    model.rain = np.ones(model.P)
    model.dcap[:] = 0
    for realm in model.realms:
        realm.update(stability=.6, treasury=2., weariness=0., last_war=-100)
    return model


def hungry(model, year, share, realm=1):
    model.year = year
    model.food_store[:] = 0
    model._food(year, np.where(model.owner == realm, (1 - 2 * share) / LABOUR_YIELD, 2 / LABOUR_YIELD))
    return [event for event in model.events if event['realms'] == [model.realms[realm]['id']]][-1]


def hazard(model, opening):
    sums = model._sums()
    attack = model.strength(0, sums)
    theirs = model._contacts()[(0, 1)]['land']
    defence = max(model.strength(1, sums), model.strength(1, sums, population=float(model.pop[theirs].sum())))
    defence *= (1 + .6 * float(model.g.rough[theirs].mean())) * (1.4 if model.parcels_of(1).size <= 3 else 1)
    ratio = min(max(attack / defence, .2), 3) ** 1.2
    ambition = min(1.2, .15 + .35 * model.realms[0]['treasury'])
    return min(.25, WAR_BASE * model.tempo * ambition * ratio * (1 + 1.5 * opening))


class Gate:
    def __init__(self, draw):
        self.draw = draw
        self.used = False

    def permutation(self, count):
        return np.arange(count)

    def random(self):
        if not self.used:
            self.used = True
            return self.draw
        return .99

    def integers(self, *_):
        return 1


def one_front(model):
    contacts = model._contacts()
    model._contacts = lambda: {(0, 1): contacts[(0, 1)]}


def test_dated_food_receipt_opens_war_at_a_draw_the_unpressured_control_rejects():
    model = scenario()
    event = hungry(model, 10, .004)
    before = model.realms[1]['stability']
    opening, toll, kind = model._hunger_opening(1)
    assert opening == pytest.approx(.4) and toll == [10, pytest.approx(.004), event['id']] and kind == 'lean_year'
    ledger = model.last_food
    need = ledger['need'][model.owner == 1].sum()
    deaths = .5 * ledger['unmet'][model.owner == 1].sum()
    assert event['annual_tolls'] == [{'year': 10, 'deaths': pytest.approx(deaths),
        'population': pytest.approx(need), 'realm_share': pytest.approx(deaths / need),
        'worst_local_share': pytest.approx(.004)}]
    assert model._hunger_opening(0) == (0., None, None)
    base, pressure = hazard(model, 0), hazard(model, opening)
    control = copy.deepcopy(model)
    control.events[0].pop('annual_tolls')  # Same physical state, unavailable receipt.
    one_front(model)
    one_front(control)
    draw = (base + pressure) / 2
    model._wars(10, Gate(draw), model._sums())
    control._wars(10, Gate(draw), control._sums())
    assert not [e for e in control.events if e['kind'] in ('war', 'conquest', 'annexation')]
    war = next(e for e in model.events if e['kind'] in ('war', 'conquest', 'annexation'))
    receipt = war['hunger_opening']
    assert receipt['event_id'] == event['id'] and receipt['year'] == 10 and receipt['realm'] == 'realm_2'
    cause = next(c for c in war['causes'] if c['label'] == 'Lean year')
    assert event['id'] in cause['source'] and 'annual_tolls year 10' in cause['source']
    assert 'not a calibrated forecast' in cause['value'] and 'not a necessary outcome' in cause['value']
    assert before == pytest.approx(.6 - 1.6 * .004)  # One original stability hit.


def test_continuing_lean_years_use_the_worst_recent_annual_receipt_not_sum_or_all_time_peak():
    model = scenario()
    event = hungry(model, 0, .009)
    for year in range(1, 7):
        assert hungry(model, year, .002)['id'] == event['id']
        ledger = model.last_food
        mask = model.owner == 1
        row = event['annual_tolls'][-1]
        assert row['year'] == year
        assert row['population'] == pytest.approx(ledger['need'][mask].sum())
        assert row['deaths'] == pytest.approx(.5 * ledger['unmet'][mask].sum())
        assert row['realm_share'] == pytest.approx(row['deaths'] / row['population'])
    assert len(event['annual_tolls']) == 7 and event['end_year'] == 7
    assert model._hunger_opening(1)[0] == pytest.approx(.2)
    receipt = model._lean_war_receipt(1)
    assert receipt['year'] == 6 and receipt['annual_share'] == pytest.approx(.002)
    model.year = 10
    assert model._hunger_opening(1)[0] == pytest.approx(.2)  # Inclusive four-year boundary.
    model.year = 11
    assert model._hunger_opening(1) == (0., None, None)
    model.year = -1
    assert model._hunger_opening(1) == (0., None, None)


@pytest.mark.parametrize('damage', ['legacy', 'realm', 'kind', 'no_id', 'empty_ground', 'future',
                                   'outside_event', 'under_floor', 'local_famine', 'nonfinite', 'identity', 'bad_row'])
def test_labels_missing_or_inconsistent_receipts_do_not_supply_pressure(damage):
    model = scenario()
    event = hungry(model, 10, .004)
    row = event['annual_tolls'][0]
    if damage == 'legacy': event.pop('annual_tolls')
    elif damage == 'realm': event['realms'] = ['realm_1']
    elif damage == 'kind': event['kind'] = 'annexation'
    elif damage == 'no_id': event['id'] = ''
    elif damage == 'empty_ground': event['affected_parcels'] = []
    elif damage == 'future': model.year = 9
    elif damage == 'outside_event': row['year'] = 9
    elif damage == 'under_floor': row.update(realm_share=.0009, deaths=.0009 * row['population'])
    elif damage == 'local_famine': row['worst_local_share'] = .015
    elif damage == 'nonfinite': row['realm_share'] = float('nan')
    elif damage == 'identity': row['deaths'] *= 2
    elif damage == 'bad_row': event['annual_tolls'] = [None, 'old label']
    assert model._hunger_opening(1) == (0., None, None)
    assert model._lean_war_receipt(1) is None


def test_famine_and_lean_years_use_one_strongest_opening_and_famine_ties_keep_old_cause():
    model = scenario()
    lean = hungry(model, 0, .008)
    famine = hungry(model, 1, .03)
    assert famine['kind'] == 'famine'
    assert model._hunger_opening(1) == (*model._famine_opening(1), 'famine')
    assert model._lean_war_receipt(1) is None
    # A lighter lean year cannot stack onto the full famine opening.
    hungry(model, 2, .011)
    assert model._hunger_opening(1)[0] == 1.
    assert model._hunger_opening(1)[2] == 'famine'
    # When that famine ages out, the genuine later lean receipt survives.
    model.year = 6
    assert model._hunger_opening(1)[2] == 'lean_year'
    assert model._hunger_opening(1)[1][2] != lean['id']


def test_disjoint_hungry_ground_stays_distinct_and_checkpoint_keeps_exact_receipts():
    from tests.test_history_food import engine
    model = engine()
    model.food_store[:] = 0
    model.year = 0
    model._food(0, np.where(model.g.lon < 0, .86, 2.))
    model.food_store[:] = 0
    model.year = 1
    model._food(1, np.where(model.g.lon < 0, 2., .86))
    lean = [e for e in model.events if e['kind'] == 'lean_year']
    assert len(lean) == 2 and not set(lean[0]['affected_parcels']) & set(lean[1]['affected_parcels'])
    saved = json.loads(json.dumps(model.snapshot()))
    restored = engine()
    restored.restore(saved)
    assert restored._hunger_opening(0) == model._hunger_opening(0)
    assert restored.events == model.events


def test_deduplicated_receipts_never_add_an_extra_shock_or_extra_hazard():
    model = scenario()
    event = hungry(model, 10, .004)
    opening = model._hunger_opening(1)
    stability = model.realms[1]['stability']
    event['annual_tolls'] *= 3
    model.events.append(copy.deepcopy(event))
    assert model._hunger_opening(1) == opening
    assert model.realms[1]['stability'] == stability
    shocks = [c for c in model._unrest_causes(1, model._sums()) if c['label'] == 'Shocks']
    assert len(shocks) == 1 and plain(shocks[0]['value']).count('the lean year of 10') == 1


def test_saturated_opening_still_cites_the_strongest_annual_share():
    model = scenario()
    event = hungry(model, 0, .014)
    hungry(model, 1, .011)
    assert model._hunger_opening(1)[0] == 1.
    assert model._hunger_opening(1)[1] == [0, pytest.approx(.014), event['id']]


@pytest.mark.parametrize('draw, opens', [(.249, True), (.251, False)])
def test_lean_pressure_keeps_the_existing_quarter_chance_hazard_cap(monkeypatch, draw, opens):
    model = scenario()
    hungry(model, 10, .014)
    one_front(model)
    monkeypatch.setattr('world.history_engine.WAR_BASE', 100.)
    fights = []
    monkeypatch.setattr(model, '_fight', lambda *args, **kwargs: fights.append(args))
    model._wars(10, Gate(draw), model._sums())
    assert bool(fights) == opens


def test_indexed_lean_events_follow_new_events_and_a_restored_history():
    """The hunger opening reads an index of lean years; one appended after
    the index was built, or a restored event list, is still seen."""
    model = scenario()
    assert model._hunger_opening(1) == (0.0, None, None)
    first = hungry(model, 10, .004)
    assert model._hunger_opening(1)[1][2] == first['id']
    later = hungry(model, 12, .006)
    assert model._hunger_opening(1)[1] == [12, pytest.approx(.006), later['id']]
    restored = scenario()
    restored.restore(json.loads(json.dumps(model.snapshot())))
    assert restored._hunger_opening(1) == model._hunger_opening(1)
    assert restored._lean_events(model.realms[1]['id']) == [first, later]
