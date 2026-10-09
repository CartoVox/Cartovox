"""Initial residents and colonists must have the same food/access as later years."""
import numpy as np
import pytest

from tests.test_history_capacity import agrarian_world
from world.decision_maps import SEASONS
from world.history_engine import Engine, RunParams
from world.history_food import balance, regions
from world.history_ground import build_ground
from world.population import LABOUR_YIELD


def model(*, crossing=None, one_owner=True, frozen='west', params=None):
    state = agrarian_world(crossing=crossing)
    fields = state['arrays']
    if one_owner:
        fields['realm'][fields['land']] = 0
        state['lore']['realms'] = state['lore']['realms'][:1]
    for season in SEASONS:
        if frozen == 'all': fields[f'season_{season}_temperature'][:] = -20.
        elif frozen == 'west': fields[f'season_{season}_temperature'][:, :75] = -20.
    ground = build_ground(state, state['seed'])
    return Engine(ground, state['seed'], params or RunParams(span=100))


@pytest.mark.parametrize('crossing', [None, 'sea_lanes'])
@pytest.mark.parametrize('one_owner', [False, True])
def test_initial_food_support_requires_reachable_same_owner_surplus(crossing, one_owner):
    engine = model(crossing=crossing, one_owner=one_owner)
    cold = engine.g.food_capacity == 0
    assert engine.pop[cold].sum() > 0 if crossing and one_owner else engine.pop[cold].sum() == 0
    groups = regions(engine.owner, sorted(set(engine.g.edge_cells) | set(engine.road_edges)))
    ledger = balance(engine.pop, np.minimum(LABOUR_YIELD*engine.pop, engine.g.food_capacity),
                     np.zeros(engine.P), groups, np.zeros(engine.P))
    assert ledger['unmet'].max() < 1e-7
    assert engine.population_evidence['residents_with_import_support'] == pytest.approx(engine.pop[cold].sum())


def test_fully_frozen_reference_is_explicitly_empty_and_finite():
    engine = model(frozen='all')
    assert engine.pop.sum() == engine.food_store.sum() == 0.
    assert engine.population_evidence['reference_residents'] == 0.
    engine.run()
    assert np.isfinite(engine.pop).all() and engine.pop.sum() == 0.


def test_population_reference_does_not_change_with_story_date_or_random_variant():
    first = model(crossing='sea_lanes')
    other = model(crossing='sea_lanes', params=RunParams(span=100, start_year=2000, variant=3))
    np.testing.assert_array_equal(first.pop, other.pop)
    assert first.population_evidence == other.population_evidence


def test_zero_reference_population_does_not_invent_a_settlement_decline():
    engine = model(frozen='all')
    town = engine.towns[-1]
    town['tier'] = 2
    class Certain:
        def random(self): return 0.
    engine._towns(0, Certain())
    assert town['alive'] and town['history'] == []
    assert not engine.events


def expansion_model():
    engine = model(crossing='sea_lanes', frozen=None)
    # Preserve the native labelled islands but isolate three parcels to make
    # the accounting exact: source->target, and a remote province with no route.
    source, target, remote = 0, 1, engine.P-1
    engine.owner[:] = -1
    engine.owner[[source, remote]] = 0
    engine.g.edge_cells = {(source, target): 1}
    engine.road_edges = {}
    engine.adj_a, engine.adj_b = np.array([source]), np.array([target])
    engine.sea_a = engine.sea_b = np.array([], np.int64)
    engine.g.capacity[:] = 1000.
    engine.g.food_capacity[:] = 1000.
    engine.pop[:] = 0.
    engine.pop[source] = 800.
    engine.pop[remote] = 8000.
    engine.peak = engine.pop.copy()
    engine.realms[0]['stability'] = .8
    engine.realms[0]['busy'] = -1
    return engine, source, target, remote


def test_expansion_cannot_teleport_people_or_overfill_its_destination():
    engine, source, target, remote = expansion_model()
    engine.pop[target] = 899.
    members, moved = engine._expansion_plan(0, target)
    assert members.tolist() == [source]
    assert moved == 1.
    before = engine.pop.copy()
    class Certain:
        def random(self): return 0.
    engine._expansion(0, Certain(), engine._sums())
    assert engine.owner[target] == 0
    assert engine.pop.sum() == pytest.approx(before.sum())
    assert engine.pop[remote] == before[remote]
    assert engine.pop[target] == engine.peak[target] == 900.
    assert 'connected territory' in str(engine.events[-1]['causes'])


def test_expansion_cannot_take_farmer_labour_needed_to_feed_the_region():
    engine, source, target, _ = expansion_model()
    engine.g.food_capacity[target] = 0.
    engine.pop[target] = 119.
    members, moved = engine._expansion_plan(0, target)
    # Farmer supply before moving is920, demand919; losing1.15 food per
    # transferred farmer permits fewer than one mover, not24.
    assert members.tolist() == [source]
    assert 0 < moved < 1.
    assert min(1.15*(800-moved), 1000) >= 919.
    engine.pop[target] = 130.
    assert engine._expansion_plan(0, target)[1] == 0.


def test_health_compares_the_actual_start_not_the_end_of_first_year():
    from world.history_health import history_health
    engine = model(frozen=None)
    engine.run()
    engine.stats['initial_population'] = 2*engine.stats['population'][0]
    health = history_health(engine.stats, engine.events, engine.realms, [], span=100, initial_realms=1)
    row = next(c for c in health['checks'] if c['id'] == 'history.population')
    assert row['evidence']['start'] == round(engine.stats['initial_population'])
