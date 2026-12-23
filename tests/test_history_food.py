"""Food budgets, physical access and migration must agree with each other."""
import copy
import json

import numpy as np
import pytest

from tests.test_history_transport import islands, parcel_of
from world.history_food import balance, regions
from world.history_ground import build_ground
from world.history_years import plain
from world.history_engine import Engine, RunParams, LABOUR_YIELD


def assert_budget(ledger):
    # Independently check each parcel, then every region and the complete world.
    np.testing.assert_allclose(ledger['opening'] + ledger['production'] + ledger['net_transfer'],
                               ledger['consumed'] + ledger['closing'] + ledger['discarded'], atol=1e-7)
    np.testing.assert_allclose(ledger['need'], ledger['consumed'] + ledger['unmet'], atol=1e-7)
    for group in np.unique(ledger['groups']):
        mask = ledger['groups'] == group
        assert abs(ledger['net_transfer'][mask].sum()) < 1e-6
    for key in ('opening', 'production', 'need', 'consumed', 'closing', 'discarded', 'unmet'):
        assert np.isfinite(ledger[key]).all() and (ledger[key] >= 0).all()


@pytest.mark.parametrize('connected', [False, True])
def test_disconnected_surplus_cannot_cancel_a_food_shortfall(connected):
    groups = regions([0, 0], [(0, 1)] if connected else [])
    ledger = balance([100, 100], [0, 200], [0, 0], groups, [60, 60])
    assert_budget(ledger)
    np.testing.assert_allclose(ledger['consumed'], [100, 100] if connected else [0, 100])
    np.testing.assert_allclose(ledger['closing'], [0, 0] if connected else [0, 60])
    np.testing.assert_allclose(ledger['discarded'], [0, 0] if connected else [0, 40])


def test_foreign_corridors_and_unclaimed_ground_are_not_one_pool():
    groups = regions([0, 1, 0, -1, -1], [(0, 1), (1, 2), (3, 4)])
    assert len(set(groups)) == 5
    np.testing.assert_array_equal(regions([0, 0, 0], [(2, 0), (1, 2)]), [0, 0, 0])


def test_empty_populations_do_not_destroy_or_create_food_without_an_accounted_loss():
    ledger = balance([0, 10, 0], [0, 0, 0], [40, 0, 17], [0, 0, 1], [0, 6, 0])
    assert_budget(ledger)
    assert ledger['consumed'].sum() == 10
    assert ledger['closing'].sum() == 6
    assert ledger['discarded'].sum() == 41


def test_conservation_over_changing_ownership_population_weather_and_routes():
    rng = np.random.default_rng(73157)
    count = 63
    stock = rng.uniform(0, 10000, count)
    edges = [(p, (p+1) % count) for p in range(count)] + [(0, 30), (7, 60)]
    for _ in range(80):
        pop = rng.uniform(0, 10000, count)
        production = rng.uniform(0, 20000, count)
        owner = rng.integers(-1, 6, count)
        groups = regions(owner, edges)
        ledger = balance(pop, production, stock, groups, np.where(owner >= 0, .6*pop, 0))
        assert_budget(ledger)
        stock = ledger['closing'].copy()


@pytest.mark.parametrize('bad', ['nan', 'negative', 'shape', 'groups'])
def test_invalid_food_cannot_be_published_as_a_conserved_budget(bad):
    production, groups = [100., 100.], [0, 0]
    if bad == 'nan': production[0] = np.nan
    if bad == 'negative': production[0] = -1
    if bad == 'shape': production = [100.]
    if bad == 'groups': groups = [0., .5]
    with pytest.raises(ValueError):
        balance([100., 100.], production, [0, 0], groups, [60, 60])


def engine(*, crossing=None):
    state = islands((50, 100), category=crossing)
    state['arrays']['realm'][state['arrays']['land']] = 0
    state['lore']['realms'] = state['lore']['realms'][:1]
    ground = build_ground(state, state['seed'])
    out = Engine(ground, state['seed'], RunParams(span=100))
    ground.capacity[:] = 1000
    out.pop[:] = 100
    out.peak[:] = 100
    out.food_store[:] = 25
    out.rain = np.ones(out.P)
    return out


@pytest.mark.parametrize('multiplier', [.1, .5, 2, 3])
def test_population_changes_never_rescale_absolute_stocks(multiplier):
    model = engine()
    before = model.food_store.sum()
    model.pop *= multiplier
    model._food(0, np.full(model.P, 1/LABOUR_YIELD))
    assert model.food_store.sum() == pytest.approx(before)
    assert_budget(model.last_food)
    assert model.stats['food_budget'][-1]['opening'] == before


@pytest.mark.parametrize('crossing', [None, 'sea_lanes', 'roads', 'railways'])
def test_only_a_recorded_crossing_can_feed_the_other_island(crossing):
    model = engine(crossing=crossing)
    model.food_store[:] = 0
    failed = model.g.lon < 0
    model._food(0, np.where(failed, 0., 2/LABOUR_YIELD))
    assert_budget(model.last_food)
    assert model.last_food['unmet'].sum() == pytest.approx(100*failed.sum() if crossing is None else 0)
    assert bool([e for e in model.events if e['kind'] == 'famine']) == (crossing is None)
    if crossing is None:
        event = next(e for e in model.events if e['kind'] == 'famine')
        assert set(event['affected_parcels']) == set(np.flatnonzero(failed))
        assert event['food_balance']['closing'] > 0
        assert 'Other regions retain' in event['causes'][1]['value']


def test_founding_conquest_and_collapse_leave_food_on_its_original_parcel():
    model = engine()
    stock = model.food_store.copy()
    parcels = np.flatnonzero(model.g.lon < 0)
    new = model._new_realm(0, parcels, int(parcels[0]), parent=0, origin='test', name='New crown')
    assert new == 1
    np.testing.assert_array_equal(model.food_store, stock)
    model.transfer(parcels, -1, 1)
    np.testing.assert_array_equal(model.food_store, stock)
    model._food(1, np.full(model.P, 1/LABOUR_YIELD))
    np.testing.assert_allclose(model.food_store, stock)
    model.transfer(parcels, 0, 2)
    np.testing.assert_array_equal(model.food_store, stock)


def migration_engine(ends):
    state = islands((30, 60, 90, 120))
    # Two disconnected regions of each realm; owner-level totals hide local hunger.
    owner = state['arrays']['realm']
    owner[owner == 3] = 0
    owner[owner == 2] = 1
    state['lore']['realms'] = state['lore']['realms'][:2]
    places = state['summary']['cradles']
    state['routes'] = [{'id':'crossing', 'name':'Recorded crossing', 'category':'sea_lanes',
                       'endpoints':[f'C{i+1}' for i in ends],
                       'segments':[[[places[i]['lon'], places[i]['lat']] for i in ends]]}]
    ground = build_ground(state, state['seed'])
    model = Engine(ground, state['seed'], RunParams(span=100))
    ground.capacity[:] = 1_000_000
    model.pop[:] = 100_000
    model.peak[:] = model.pop
    model.food_store[:] = 0
    model.rain = np.ones(model.P)
    # Left two islands starve, right two have ample harvest.
    harvest = np.where(ground.lon < -30, 0., 2.)
    return model, harvest, parcel_of(ground)


@pytest.mark.parametrize('ends', [(0, 1), (3, 2)])
def test_migration_rejects_a_hungry_receiver_or_an_unreachable_source(ends):
    model, harvest, _ = migration_engine(ends)
    model._food(0, harvest)
    assert model.realms[1]['food'][-1][1] > 0  # It still has a realm-wide surplus.
    assert not [e for e in model.events if e['kind'] == 'migration']


def test_migration_moves_only_affected_people_to_the_linked_fed_region():
    model, harvest, places = migration_engine((0, 2))
    # Compare to the identical food/growth step with movement suppressed.
    baseline = copy.deepcopy(model)
    baseline._migration = lambda *args: None
    baseline._food(0, harvest)
    model._food(0, harvest)
    event = next(e for e in model.events if e['kind'] == 'migration')
    sources, destination = event['source_parcels'], event['destination_parcel']
    assert all(model.g.lon[p] < -80 for p in sources)
    assert destination == places['C3']
    assert model.pop.sum() == pytest.approx(baseline.pop.sum())
    assert (baseline.pop[sources]-model.pop[sources]).sum() == pytest.approx(event['moved_people'])
    assert model.pop[destination]-baseline.pop[destination] == pytest.approx(event['moved_people'])
    np.testing.assert_array_equal(model.food_store, baseline.food_store)
    unchanged = np.ones(model.P, bool)
    unchanged[sources+[destination]] = False
    np.testing.assert_array_equal(model.pop[unchanged], baseline.pop[unchanged])


def test_food_stocks_and_ledgers_survive_resume_including_a_finished_checkpoint():
    model = engine(crossing='sea_lanes')
    checkpoints = []
    model.run(checkpoint=lambda state: checkpoints.append(json.loads(json.dumps(state))))
    assert checkpoints
    resumed = engine(crossing='sea_lanes')
    resumed.restore(checkpoints[len(checkpoints)//2])
    resumed.run()
    np.testing.assert_array_equal(resumed.food_store, model.food_store)
    assert resumed.stats == model.stats and resumed.events == model.events
    finished = engine(crossing='sea_lanes')
    finished.restore(json.loads(json.dumps(model.snapshot())))
    finished.run()
    for key in ('need', 'opening', 'production', 'consumed', 'closing', 'discarded', 'groups'):
        np.testing.assert_array_equal(finished.last_food[key], model.last_food[key])


def test_continuing_famine_does_not_add_incompatible_annual_population_percentages():
    model = engine()
    model.food_store[:] = 0
    for year in range(3):
        model._food(year, np.where(model.g.lon < 0, 0., 2.))
    famine = next(e for e in model.events if e['kind'] == 'famine')
    assert famine['end_year'] == 3
    assert famine['deaths_share_basis'] == 'peak annual share'
    assert famine['deaths_share'] <= .5
    assert 'Peak annual mortality' in famine['causes'][1]['value']


def test_unrelated_island_shortfalls_do_not_become_one_continuing_famine():
    model = engine()
    model.food_store[:] = 0
    model._food(0, np.where(model.g.lon < 0, 0., 1.))
    model._food(1, np.where(model.g.lon < 0, 2., 0.))
    events = [event for event in model.events if event['kind'] == 'famine']
    assert len(events) == 2
    assert not set(events[0]['affected_parcels']) & set(events[1]['affected_parcels'])


def test_a_small_lingering_famine_does_not_absorb_a_greater_one_that_follows():
    """A small island hungry year after year swallowed a later mainland
    famine sharing one of its parcels: the great famine was dated, and
    pinned, to the island's first lean year."""
    model = engine()
    model.food_store[:] = 0
    west, east = model.g.lon < 0, model.g.lon >= 0
    model._food(0, np.where(west, 0., 2.))
    model.pop[east] *= 20
    model._food(1, np.zeros(model.P))
    first, second = [event for event in model.events if event['kind'] == 'famine']
    assert (first['year'], 'end_year' in first) == (0, False)
    assert second['year'] == 1 and set(np.flatnonzero(east)) <= set(second['affected_parcels'])
    assert second['geometry']['coordinates'][0] >= 0


def test_a_famine_that_runs_on_describes_all_of_its_ground():
    """Its deaths and years were the whole famine's; its ground was only the
    last year's."""
    model = engine()
    model.food_store[:] = 0
    west = model.g.lon < 0
    model._food(0, np.where(west, 0., .8))
    model.food_store[:] = 0
    model._food(1, np.where(west, 0., 2.))
    famine, = [event for event in model.events if event['kind'] == 'famine']
    assert famine['end_year'] == 2 and len(famine['affected_parcels']) == model.P
    assert sorted(famine['last_affected_parcels']) == np.flatnonzero(west).tolist()
    from world.history_events import km2
    assert famine['causes'][2]['value'].startswith(f"{km2(model.g.area.sum())} of affected farmland")


def test_an_abandoned_town_cites_only_the_famines_that_reached_it():
    model = engine()
    model.food_store[:] = 0
    west, east = np.flatnonzero(model.g.lon < 0), np.flatnonzero(model.g.lon >= 0)
    model._food(0, np.where(model.g.lon < 0, 0., 2.))
    model.food_store[:] = 0
    model._food(5, np.where(model.g.lon < 0, 2., 0.))
    assert plain(model._town_shocks(0, int(west[0]), 10)) == ['the famine of 0']
    assert plain(model._town_shocks(0, int(east[0]), 10)) == ['the famine of 5']


def test_an_abandoned_town_names_no_famine_that_only_grazed_its_province():
    """A famine reached a town's province when the province went hungry at
    all that year, however thinly: one province starving elsewhere in the
    realm made a famine, and a town whose own country lost a few in a
    thousand was abandoned "after" it. It is the town's now only where it
    was a famine in the town's own province."""
    from world.history_engine import FAMINE_LOCAL_SHARE
    model = engine()
    model.food_store[:] = 0
    west, east = np.flatnonzero(model.g.lon < 0), np.flatnonzero(model.g.lon >= 0)
    model._food(0, np.where(model.g.lon < 0, 0., 0.86))
    famine, = [event for event in model.events if event['kind'] == 'famine']
    local = 0.5 * model.last_food['unmet'] / model.last_food['need']
    assert set(east) <= set(famine['affected_parcels']) and 0 < local[east].max() < FAMINE_LOCAL_SHARE
    assert famine['famine_parcels'] == sorted(west.tolist())
    assert plain(model._town_shocks(0, int(west[0]), 10)) == ['the famine of 0']
    assert model._town_shocks(0, int(east[0]), 10) == []
    # Running on, the famine's provinces are every year's.
    model.food_store[:] = 0
    model._food(1, np.where(model.g.lon < 0, 0., 0.))
    assert famine['end_year'] == 2 and famine['famine_parcels'] == list(range(model.P))
    assert plain(model._town_shocks(0, int(east[0]), 10)) == ['the famine of 0']


def test_an_abandoned_town_names_only_the_plagues_that_struck_its_province():
    """A plague strikes every province its realm holds, but the realm's
    plagues were named for a town whose province it took only later."""
    model = engine()
    joined, held = 0, 1
    model.start_owner[joined] = -1
    model.changes.append([5, joined, 0])
    model.note(0, 3, 'plague', 'the Fever of Seat 1 (3), which killed 10% of its people')
    model.note(0, 7, 'plague', 'the Fever of Seat 2 (7), which killed 12% of its people')
    assert model._owner_before(joined, 5) == -1 and model._owner_before(joined, 6) == 0
    assert model._town_shocks(0, joined, 10) == ['the Fever of Seat 2 (7), which killed 12% of its people']
    assert model._town_shocks(0, held, 10) == ['the Fever of Seat 1 (3), which killed 10% of its people',
                                               'the Fever of Seat 2 (7), which killed 12% of its people']


@pytest.mark.parametrize('damage', ['stock', 'balance', 'groups', 'missing'])
def test_damaged_checkpoint_food_is_rejected(damage):
    model = engine()
    model.run()
    saved = json.loads(json.dumps(model.snapshot()))
    if damage == 'stock':
        saved['food_store'][0] *= 2
    elif damage == 'balance':
        saved['last_food']['production'][0] += 100
    elif damage == 'groups':
        saved['last_food']['groups'][0] = .5
    else:
        del saved['last_food']
    with pytest.raises((ValueError, KeyError)):
        engine().restore(saved)


@pytest.mark.parametrize('damage', ['none', 'stock', 'harvest', 'need', 'nan', 'missing_year'])
def test_health_recomputes_food_identity_instead_of_trusting_a_saved_zero_error(damage):
    from world.history_health import history_health
    model = engine()
    model.run()
    stats = copy.deepcopy(model.stats)
    rows = stats['food_budget']
    if damage == 'stock':
        rows[2]['opening'] += 1000
        rows[2]['discarded'] += 1000  # Balanced within year, invented between years.
    elif damage == 'harvest': rows[2]['production'] += 1000
    elif damage == 'need': rows[2]['unmet'] += 1000
    elif damage == 'nan': rows[2]['consumed'] = float('nan')
    elif damage == 'missing_year': rows.pop()
    report = history_health(stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.food_conservation')
    assert check['status'] == ('pass' if damage == 'none' else 'error')


def test_accepting_history_preserves_food_evidence_when_the_next_preview_replaces_the_run(tmp_path):
    from tests import living_history_world
    from world import living_history as lh
    from world.historical_state import STATE_DIR
    root = living_history_world.build(tmp_path/'world')
    # The proof needs a run with a famine in it; which variant of the
    # scenario has one is the engine's business, not this test's.
    for variant in range(8):
        lh.run_history(str(root), {'span':100, 'variant':variant}, write_chronicle=False)
        run = json.loads((root/lh.RUN_FILE).read_text())
        if any(event['kind'] == 'famine' for event in run['events']):
            break
    accepted = lh.apply_to_chronicle(str(root))
    saved = root/STATE_DIR/(accepted['state_key']+'.json')
    original = saved.read_bytes()
    snapshot = json.loads(original)
    from world.history_food import MODEL
    assert snapshot['model']['food'] == MODEL
    assert snapshot['food_evidence']['annual_ledgers'] == run['stats']['food_budget']
    famine = next(event for event in run['events'] if event['kind'] == 'famine')
    proof = next(event for event in snapshot['food_evidence']['events'] if event['id'] == famine['id'])
    assert proof['food_balance'] == famine['food_balance']
    lh.run_history(str(root), {'span':100, 'variant':variant + 1}, write_chronicle=False)
    assert saved.read_bytes() == original


def test_a_famine_says_what_made_it_one_and_a_war_says_which_famine_it_used():
    """Audit 3, finding 13: one province losing 1.5% made a famine whatever
    the realm lost, and any famine made war on the realm likelier for four
    years; the war never said so."""
    from world.history_engine import FAMINE_LOCAL_SHARE, OPENING_YEARS
    model = engine()
    model.food_store[:] = 0
    model._food(0, np.where(model.g.lon < 0, 0., 2.))
    famine, = [event for event in model.events if event['kind'] == 'famine']
    worst = float(np.max(0.5 * model.last_food['unmet'] / model.last_food['need']))
    assert worst >= FAMINE_LOCAL_SHARE
    assert ("A famine is recorded when hunger kills 1.5% of one province's people in a year; "
            f"in 0 the worst-hit province lost {worst:.1%}.") in famine['causes'][1]['value']
    model.year = OPENING_YEARS
    text = plain(model._recent_famine(0))
    assert text.startswith("Realm 1 had suffered the famine of 0, which killed ")
    assert f"at worst {famine['deaths_share']:.1%} of its people in a year" in text
    assert ("that killed at least 0.1% of a realm's people in a year opens it to its neighbours in proportion "
            "to its toll, fully at 1.0%: this one made the full opening.") in text
    model.year = OPENING_YEARS + 1
    assert model._recent_famine(0) is None


def test_a_famine_opens_a_realm_to_war_in_proportion_to_its_toll():
    """Audit 3, finding 13: a famine of one province at 1.5% deaths made war on
    the whole realm 2.5 times as likely for four years, whatever its size; then
    in proportion to its toll, and every war named it, however small. Under
    FAMINE_OPENING_FLOOR of the realm a famine opens nothing and no war names it."""
    from world.history_engine import FAMINE_OPENING_FLOOR, FAMINE_OPENING_SHARE, OPENING_YEARS
    model = engine()
    model.food_store[:] = 0
    west = model.g.lon < 0
    model.pop[west] = 0.1  # a thinly peopled island of a populous realm
    model._food(0, np.where(west, 0., 2.))
    small, = [event for event in model.events if event['kind'] == 'famine']
    assert 0 < small['deaths_share'] < FAMINE_OPENING_FLOOR
    model.year = 1
    assert model._famine_opening(0) == (0.0, None) and model._recent_famine(0) is None
    # A famine above the floor opens the realm in proportion to its toll, and
    # the small one before it in the window does not dilute it.
    model.pop[west] = 1.0
    model._food(2, np.where(west, 0., 2.))
    mid = model.events[-1]
    share = mid['deaths_share']
    assert mid['kind'] == 'famine' and mid['id'] != small['id']
    assert FAMINE_OPENING_FLOOR <= share < FAMINE_OPENING_SHARE
    model.year = 3
    opening, toll = model._famine_opening(0)
    assert opening == pytest.approx(share / FAMINE_OPENING_SHARE) and toll[2] == mid['id']
    assert model._recent_famine(0).endswith(f"this one made {opening:.0%} of a full opening.")
    # A worse famine sets the opening; the worst year in the window is the
    # one the war cites.
    model.pop[west] = 100
    model._food(4, np.where(west, 0., 2.))
    big = model.events[-1]
    model.year = 5
    opening, toll = model._famine_opening(0)
    assert opening == 1.0 and toll[2] == big['id']
    assert "this one made the full opening." in model._recent_famine(0)
    model.year = 4 + OPENING_YEARS + 1
    assert model._famine_opening(0) == (0.0, None) and model._recent_famine(0) is None


def test_a_famine_under_the_floor_shakes_no_realm_and_no_collapse_names_it():
    """A famine that killed under FAMINE_OPENING_FLOOR of the realm opened it
    to no war, yet it still cost stability and every collapse and secession
    of the next 25 years named it among the realm's shocks."""
    from world.history_engine import FAMINE_OPENING_FLOOR
    model = engine()
    model.food_store[:] = 0
    west = model.g.lon < 0
    realm = model.realms[0]
    realm['stability'] = 0.5
    model.pop[west] = 0.1  # a thinly peopled island of a populous realm
    model._food(0, np.where(west, 0., 2.))
    small, = [event for event in model.events if event['kind'] == 'famine']
    assert 0 < small['deaths_share'] < FAMINE_OPENING_FLOOR
    assert realm['stability'] == 0.5
    assert small['consequence'] == ("Stability held at 0.50: hunger that kills under 0.1% of a realm's people "
                                    "in a year does not shake it.")
    model.year = 1
    labels = [cause['label'] for cause in model._unrest_causes(0, model._sums())]
    assert 'Shocks' not in labels and 'Stability' in labels
    # Over the floor a famine costs stability in proportion and is a shock.
    model.pop[west] = 1.0
    model._food(2, np.where(west, 0., 2.))
    mid = model.events[-1]
    assert mid['kind'] == 'famine' and mid['id'] != small['id']
    assert mid['deaths_share'] >= FAMINE_OPENING_FLOOR
    assert realm['stability'] == pytest.approx(0.5 - 1.6 * mid['deaths_share'])
    fell = f"Stability fell to {realm['stability']:.2f}."
    assert mid['consequence'] == fell
    model.year = 3
    shocks = [plain(cause['value']) for cause in model._unrest_causes(0, model._sums()) if cause['label'] == 'Shocks']
    assert shocks == ["Realm 1 had suffered the famine of 2."]
    # The same famine running on under the floor costs nothing, and the
    # famine still says where its last fall left the realm.
    realm['stability'] = 0.7
    model.pop[west] = 0.1
    model._food(3, np.where(west, 0., 2.))
    assert model.events[-1] is mid and mid['end_year'] == 4
    assert realm['stability'] == 0.7 and mid['consequence'] == fell


def test_the_run_keeps_every_hunger_death_and_the_share_its_famines_tell():
    """Audit 3, finding 14: hunger on unclaimed ground, and hunger under the
    famine threshold, is told by no event, and no output said how much."""
    model = engine()
    model.food_store[:] = 0
    unclaimed = np.flatnonzero(model.g.lon >= 0)
    model.owner[unclaimed] = -1
    model._food(0, np.zeros(model.P))
    hunger = model.stats['hunger_deaths']
    deaths = 0.5 * model.last_food['unmet']
    assert hunger['total'] == pytest.approx(deaths.sum())
    assert hunger['unclaimed'] == pytest.approx(deaths[unclaimed].sum()) and hunger['unclaimed'] > 0
    famine, = [event for event in model.events if event['kind'] == 'famine']
    assert hunger['in_famines'] == pytest.approx(famine['deaths']) and hunger['under_threshold'] == 0
    from world.history_health import history_health
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.famine')
    assert "A famine is recorded when hunger kills 1.5% of one province's people in a year" in check['message']
    assert "fell on unclaimed ground, where no realm records a famine and hunger events tell them" in check['message']
    assert check['evidence']['hunger_deaths'] == round(hunger['total'])


def test_hunger_on_unclaimed_ground_is_told_by_one_event_a_decade():
    """Audit 3, finding 14: hunger deaths on unclaimed ground, where no realm
    records a famine, were told by no event, so the people they took went
    unexplained. One hunger event for each ten years of the run tells them all."""
    from world.history_engine import UNCLAIMED_HUNGER_YEARS
    from world.history_health import history_health
    model = engine()
    model.food_store[:] = 0
    unclaimed = np.flatnonzero(model.g.lon >= 0)
    model.owner[unclaimed] = -1
    told = []
    for year in (0, 1, UNCLAIMED_HUNGER_YEARS):
        model.year = year
        model._food(year, np.zeros(model.P))
        told.append(float((0.5 * model.last_food['unmet'])[unclaimed].sum()))
    first, second = [event for event in model.events if event['kind'] == 'hunger']
    assert (first['id'], first['year'], first['end_year']) == ('y0-hunger-unclaimed', 0, 2)
    assert second['id'] == f'y{UNCLAIMED_HUNGER_YEARS}-hunger-unclaimed' and 'end_year' not in second
    assert first['deaths'] == pytest.approx(told[0] + told[1]) and second['deaths'] == pytest.approx(told[2])
    assert [row[0] for row in first['deaths_by_year']] == [0, 1]
    assert first['realms'] == [] and first['type'] == 'disaster' and first['title'] == 'Hunger on unclaimed ground'
    assert sorted(first['affected_parcels']) == sorted(unclaimed.tolist())
    assert sum(d for _p, d in first['parcel_deaths']) == pytest.approx(first['deaths'])
    assert [cause['label'] for cause in first['causes']] == ['Food access', 'Granaries', 'Geography']
    granaries = first['causes'][1]['value']
    assert "deaths on unclaimed ground in 0–1; the worst year, 0, killed 50.0% of its people." in granaries
    assert "this tells every hunger death there in these years" in granaries
    assert first['consequence'].endswith("people died of hunger on ground no realm held.")
    # Half its people in a year is a famine-sized toll, told in the Chronicle.
    assert first['prominence'] == 2
    hunger = model.stats['hunger_deaths']
    assert hunger['unclaimed'] == pytest.approx(first['deaths'] + second['deaths'])
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.hunger_told')
    assert check['status'] == 'pass', check['message']
    assert check['evidence']['hunger_events'] == 2
    assert "2 hunger events on unclaimed ground tell" in check['message']
    # A told death that is not in the ledger, or a ledger death no part
    # holds, is an error.
    first['deaths'] += 1000
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.hunger_told')
    assert check['status'] == 'error' and "They do not add up" in check['message']


def test_a_lean_year_is_told_and_named_as_the_stability_it_cost():
    """Hunger under 1.5% of every province's people is no famine, yet one
    that killed 0.1% of the realm or more cost it stability by its toll, as
    a famine does, and no event told it, so no collapse or secession could
    name it among its shocks."""
    from world.history_engine import FAMINE_LOCAL_SHARE, FAMINE_OPENING_FLOOR
    from world.history_health import history_health
    model = engine()
    model.food_store[:] = 0
    realm = model.realms[0]
    realm['stability'] = 0.5
    model._food(0, np.full(model.P, 0.86))
    deaths = 0.5 * model.last_food['unmet']
    fraction = deaths.sum() / model.last_food['need'].sum()
    assert (deaths / model.last_food['need']).max() < FAMINE_LOCAL_SHARE and fraction >= FAMINE_OPENING_FLOOR
    assert not [event for event in model.events if event['kind'] in ('famine', 'hunger')]
    lean, = [event for event in model.events if event['kind'] == 'lean_year']
    assert (lean['id'], lean['title'], lean['type'], lean['prominence']) == (
        'y0-lean_year-realm_1', 'Lean year in Realm 1', 'disaster', 1)
    assert lean['deaths'] == pytest.approx(deaths.sum()) and lean['deaths_share'] == pytest.approx(fraction)
    assert sorted(lean['affected_parcels']) == list(range(model.P))
    assert [cause['label'] for cause in lean['causes']] == ['Food access', 'Granaries', 'Geography']
    from world.history_events import share_text
    granaries = lean['causes'][1]['value']
    assert f"({share_text(fraction)} of the realm's pre-harvest population), spread thinly over all " \
           f"{model.P} of its provinces." in granaries and "Other regions retain" not in granaries
    assert ("A lean year is recorded when hunger kills 0.1% of a realm's people in a year or more without "
            "killing 1.5% of any one province's, which would make it a famine; in 0 the worst-hit province "
            f"lost {share_text((deaths / model.last_food['need']).max())}.") in granaries
    assert realm['stability'] == pytest.approx(0.5 - 1.6 * fraction)
    assert lean['consequence'] == f"Stability fell to {realm['stability']:.2f}."
    hunger = model.stats['hunger_deaths']
    assert hunger['in_lean_years'] == pytest.approx(deaths.sum()) == pytest.approx(hunger['total'])
    assert hunger['under_threshold'] == 0 and hunger['in_famines'] == 0
    # A collapse or secession names it among the realm's shocks. The
    # famine-only helper stays empty; lean war openings use annual receipts.
    model.year = 1
    shocks = [plain(cause['value']) for cause in model._unrest_causes(0, model._sums()) if cause['label'] == 'Shocks']
    assert shocks == ["Realm 1 had suffered the lean year of 0."]
    assert model._famine_opening(0) == (0.0, None)
    # A lean year running on is one event, named for its years.
    model._food(1, np.full(model.P, 0.86))
    assert [event['id'] for event in model.events if event['kind'] == 'lean_year'] == ['y0-lean_year-realm_1']
    assert (lean['title'], lean['end_year']) == ('Lean years in Realm 1', 2)
    assert lean['deaths'] == pytest.approx(hunger['in_lean_years']) and 'Over 2 years' in lean['causes'][1]['value']
    model.year = 2
    shocks = [plain(cause['value']) for cause in model._unrest_causes(0, model._sums()) if cause['label'] == 'Shocks']
    assert shocks == ["Realm 1 had suffered the lean years of 0–1."]
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.hunger_told')
    assert check['status'] == 'pass', check['message']
    assert "famines tell 0, 1 lean year tell" in check['message']
    assert check['evidence']['lean_years'] == 1
    assert check['evidence']['in_lean_years'] == round(hunger['in_lean_years'])
    lean['deaths'] += 1000
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.hunger_told')
    assert check['status'] == 'error'


def test_a_realms_hunger_under_both_thresholds_shakes_nothing_and_is_counted_as_untold():
    """The only hunger no event tells: a realm's year that killed under 1.5%
    of every province's people and under 0.1% of the realm's. It cost the
    realm nothing, and the health check says how much it was."""
    from world.history_engine import FAMINE_OPENING_FLOOR
    from world.history_health import history_health
    model = engine()
    model.food_store[:] = 0
    model.realms[0]['stability'] = 0.5
    model._food(0, np.full(model.P, 0.999 / LABOUR_YIELD))
    deaths = 0.5 * model.last_food['unmet']
    assert 0 < deaths.sum() / model.last_food['need'].sum() < FAMINE_OPENING_FLOOR
    assert not [event for event in model.events if event['kind'] in ('famine', 'lean_year', 'hunger')]
    assert model.realms[0]['stability'] == 0.5
    hunger = model.stats['hunger_deaths']
    assert hunger['under_threshold'] == pytest.approx(deaths.sum()) == pytest.approx(hunger['total'])
    report = history_health(model.stats, model.events, model.realms, [], span=100, initial_realms=1)
    check = next(row for row in report['checks'] if row['id'] == 'history.hunger_told')
    assert check['status'] == 'pass'
    assert check['message'].endswith("fell in realms' years of hunger that killed under 1.5% of every "
                                     "province's people and under 0.1% of the realm's, which shook no realm "
                                     "and no event tells.")


def test_a_town_founded_during_the_run_tells_its_growth_from_its_founding():
    """Audit 3, finding 19: "grew from X" quoted the country's people at the
    start for a town founded long after."""
    from world.history_events import people
    model = engine()
    world_town = next(town for town in model.towns if town['parcel'] >= 0)
    p = world_town['parcel']
    model.pop[p] = 300
    assert plain(model._growth_text(world_town, p)) == (
        f"The country around {world_town['name']} grew from {people(model.initial_pop[p])} people in 0 to 300.")
    model.pop[p] = 180
    founded = model._found_town(40, p, model.realms[0])
    model.pop[p] = 260
    assert plain(model._growth_text(founded, p)) == (
        f"The country around {founded['name']} grew from 180 people when {founded['name']} was founded "
        "there in 40, settlers included, to 260.")


def test_a_founded_town_grows_from_its_founding_not_from_the_start():
    """A town founded during the run was promoted against its parcel's people
    at the start, so the settlers who founded it were growth enough."""
    from world.history_engine import TOWN_GROWTH_FACTOR

    class Always:
        def random(self):
            return 0.0

    model = engine()
    p = int(np.flatnonzero(model.g.lon < 0)[0])
    for town in model.towns:
        if town['parcel'] == p:
            town['alive'] = False
    model.initial_pop[p] = 100
    model.g.capacity[p] = 1000
    model.pop[p] = 900  # settlers have filled the country: 9x its people at the start
    founded = model._found_town(40, p, model.realms[0])
    assert model._growth_base(founded, p) == 900
    model._towns(41, Always())
    assert founded['tier'] == 2 and not [e for e in model.events if e['kind'] == 'town_grown']
    model.pop[p] = TOWN_GROWTH_FACTOR * 900
    model.g.capacity[p] = model.pop[p]
    model._towns(42, Always())
    assert founded['tier'] == 1
    grown, = [e for e in model.events if e['kind'] == 'town_grown']
    assert "grew from 900 people when" in grown['causes'][0]['value']


def test_turnover_counts_endings_against_every_realm_standing():
    """Audit 3, finding 19: realms founded during the run ended against the
    starting count."""
    from world.history_health import history_health
    realms = ([{'origin': 'world', 'ended': 50 if i < 2 else None, 'founded': None} for i in range(4)]
              + [{'origin': 'secession', 'founded': 10, 'ended': 60},
                 {'origin': 'secession', 'founded': 20, 'ended': None}])
    stats = {'realms': [5] * 100, 'max_share': [0.1] * 100, 'population': [1.0] * 100, 'transfers': [0] * 100}
    report = history_health(stats, [], realms, [], span=100, initial_realms=4)
    check = next(row for row in report['checks'] if row['id'] == 'history.turnover')
    assert check['evidence']['per_realm_century'] == 0.6
    assert check['message'] == ("3 realms ended over 100 years (2 of the 4 at the start and 1 of the 2 founded "
                                "during the run), with 5.0 standing in an average year: 0.60 endings per realm "
                                "per century.")
    early = next(row for row in report['checks'] if row['id'] == 'history.early_empire')
    assert "of the world's land outside lakes at the end of the first year" in early['message']


def test_unclaimed_ground_starts_with_a_store_like_claimed_ground():
    """Audit 3, finding 14: unclaimed provinces started with no food, so on the
    default world 99.8% of the first year's unmet need fell on 376 of them in
    the first lean year. They are lived on, and store food like any other."""
    from world.history_engine import START_STORE_YEARS
    from world.history_food import MODEL
    state = islands((50, 100))
    state['arrays']['realm'][state['arrays']['realm'] == 1] = -1
    state['lore']['realms'] = state['lore']['realms'][:1]
    ground = build_ground(state, state['seed'])
    model = Engine(ground, state['seed'], RunParams(span=100))
    unclaimed = model.owner < 0
    assert unclaimed.any() and (~unclaimed).any() and (model.pop[unclaimed] > 0).all()
    np.testing.assert_allclose(model.food_store, START_STORE_YEARS * model.pop)
    assert "claimed or not" in MODEL['storage']
