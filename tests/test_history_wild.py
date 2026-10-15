"""Food beyond the fields: fisheries, herds, foraging and technology in Living History."""
import numpy as np
import pytest

from tests.test_history_food import assert_budget, engine
from tests.test_history_lean_war import scenario
from world import history_events as ev
from world.biomes import BIOME_INDEX
from world.history_engine import (ERA_YEARS, FAMINE_LOCAL_SHARE, FISH_YIELD, FORAGE_YIELD, HARD_YEAR_REACH,
                                  LABOUR_YIELD, TECH_FIELD_GAIN, Engine, RunParams, year_rng)
from world.history_ground import build_ground
from world.history_wild import WILD_FIELDS, measure


def fed(model, harvest, **ceilings):
    """One year of food with these ceilings (person-years) on every parcel and no stores."""
    for name, value in ceilings.items():
        setattr(model, name, np.full(model.P, float(value)))
    model.food_store[:] = 0
    model._food(0, np.full(model.P, float(harvest)))
    assert_budget(model.last_food)
    return model.last_food


def test_fisheries_feed_the_people_the_fields_cannot():
    plain, fishing = engine(), engine()
    for model in (plain, fishing):
        # The fields employ half the people (57.5 / 1.15 = 50 hands).
        model.g.food_capacity[:] = 57.5
    assert fed(plain, 1.0)['unmet'].sum() == pytest.approx(42.5 * plain.P)
    ledger = fed(fishing, 1.0, fish=200)
    assert ledger['unmet'].sum() == 0
    np.testing.assert_allclose(fishing.last_sources[1], 50 * FISH_YIELD)
    np.testing.assert_allclose(ledger['production'], 57.5 + 50 * FISH_YIELD)


def test_a_fishing_country_weathers_a_failed_harvest_better():
    plain, fishing = engine(), engine()
    for model in (plain, fishing):
        model.g.food_capacity[:] = 1000.0     # every hand farms in a normal year
    assert fed(plain, 0.5)['unmet'].sum() == pytest.approx(42.5 * plain.P)
    ledger = fed(fishing, 0.5, fish=200)
    # Half the fields failed: their 50 hands could take up to half of half
    # the fish ceiling (HARD_YEAR_REACH), 50 person-years, and it was enough.
    np.testing.assert_allclose(fishing.last_sources[1], HARD_YEAR_REACH * 0.5 * 200)
    assert ledger['unmet'].sum() == 0
    assert [e['kind'] for e in plain.events] == ['famine']
    assert not [e for e in fishing.events if e['kind'] in ('famine', 'lean_year')]


def test_hands_go_to_the_water_before_the_wild():
    model = engine()
    model.g.food_capacity[:] = 57.5
    fed(model, 1.0, fish=30, forage=100)
    np.testing.assert_allclose(model.last_sources[1], 30)
    np.testing.assert_allclose(model.last_sources[3], (50 - 30 / FISH_YIELD) * FORAGE_YIELD)


def test_herds_carry_a_realm_through_a_failed_harvest_and_the_chronicle_says_so():
    model = engine()
    model.g.food_capacity[:] = 1000.0
    ledger = fed(model, 0.6, herds=200)
    assert ledger['unmet'].sum() == 0
    event, = model.events
    assert event['kind'] == 'hunger_averted' and event['type'] == 'disaster'
    assert event['title'] == 'Herds carry Realm 1 through the failed harvest of 0'
    assert event['source'] == 'herds' and event['prominence'] == 2
    # Without the hard year's 40 person-years of herds a parcel would have
    # fallen 31 short: 15.5% of its people dead by the scenario's rule.
    assert event['would_be_local_share'] == pytest.approx(0.155) and 0.155 >= FAMINE_LOCAL_SHARE
    assert event['spared_deaths'] == pytest.approx(0.5 * 31 * model.P)
    labels = [cause['label'] for cause in event['causes']]
    assert labels == ['Harvest', 'Food beyond the fields', 'Geography']
    assert "gave 60% of a normal harvest" in event['causes'][0]['value']
    assert event['causes'][1]['value'].startswith("In the hard year, beyond a normal year's, herds 240")
    # A failed harvest the next year is the same hard time running on.
    model.food_store[:] = 0
    model._food(1, np.full(model.P, 0.6))
    assert [e['kind'] for e in model.events] == ['hunger_averted']
    assert event['title'] == 'Herds carry Realm 1 through the failed harvests of 0–1' and event['end_year'] == 2
    # Without the herds it is a famine, and nothing was averted.
    hungry = engine()
    hungry.g.food_capacity[:] = 1000.0
    fed(hungry, 0.6)
    assert [e['kind'] for e in hungry.events] == ['famine']


def test_a_good_year_or_a_country_that_never_farmed_averts_nothing():
    good = engine()
    good.g.food_capacity[:] = 1000.0
    fed(good, 0.95, herds=200)     # a 95% harvest is no failed harvest
    assert not good.events
    herders = engine()
    herders.g.food_capacity[:] = 0.0
    fed(herders, 0.6, herds=200)
    assert not [e for e in herders.events if e['kind'] == 'hunger_averted']


def test_a_famine_names_the_food_beyond_the_fields_it_had():
    model = engine()
    model.g.food_capacity[:] = 1000.0
    fed(model, 0.3, fish=20)
    famine, = [e for e in model.events if e['kind'] == 'famine']
    assert famine['causes'][-1]['label'] == 'Food beyond the fields'
    assert famine['causes'][-1]['value'].startswith('Beyond the fields, fisheries 42 person-years of food')


def test_a_town_living_by_its_fisheries_is_told_once():
    model = engine()
    town = model.towns[0]
    p = town['parcel']
    model.era_food[:, p] = [40.0, 50.0, 5.0, 5.0]
    model._livelihoods(ERA_YEARS - 1, 0)
    event, = model.events
    assert (event['kind'], event['type'], event['title']) == ('livelihood', 'settlement', 'Seat 1 lives by its fisheries')
    assert event['prominence'] == 2 and event['settlements'] == [town['id']]
    assert event['participants'] == ['Realm 1', 'Seat 1']
    assert event['causes'][0]['value'] == ("Over 0–99 the country around Seat 1 drew its food 50% from its fisheries, "
                                           "5% from its herds, 5% from wild food and 40% from its fields.")
    assert town['history'][-1] == [ERA_YEARS - 1, 'livelihood', 'fisheries']
    model._livelihoods(2 * ERA_YEARS - 1, ERA_YEARS)
    assert len(model.events) == 1
    # A country fed by its fields is no livelihood to tell.
    other = model.towns[1]['parcel']
    model.era_food[:, other] = [90.0, 10.0, 0.0, 0.0]
    model._livelihoods(3 * ERA_YEARS - 1, 2 * ERA_YEARS)
    assert len(model.events) == 1


def test_technology_is_earned_in_peace_learned_from_neighbours_and_raises_the_fields():
    model = scenario()
    lead, follow = model.realms
    lead['technology'] = 1
    # A century of order, peace and busy trade; and one a step behind.
    lead['era'] = {'years': 100, 'stability': 90.0, 'war_years': 0, 'openness': 200.0}
    follow['era'] = {'years': 100, 'stability': 66.0, 'war_years': 4, 'openness': 140.0}
    model._era_end(ERA_YEARS - 1)
    steps = [e for e in model.events if e['kind'] == 'advance']
    assert [(e['title'], e['prominence'], e['technology']) for e in steps] == [
        ('Realm 1 takes up a rotation of its fields', 2, 2),
        ('Realm 2 learns heavier ploughs from Realm 1', 1, 1)]
    assert steps[0]['consequence'].endswith('ahead of every other realm of the world.')
    assert [cause['label'] for cause in steps[1]['causes']] == ['Peace and order', 'Trade', 'Neighbours', 'Score']
    assert model.stats['technology'] == [[ERA_YEARS - 1, [2, 1]]]
    assert lead['era']['years'] == 0
    # A realm at war and in disorder learns nothing.
    follow['era'] = {'years': 100, 'stability': 40.0, 'war_years': 60, 'openness': 100.0}
    model._era_end(2 * ERA_YEARS - 1)
    assert follow['technology'] == 1
    # The fields of the realm ahead give more for the same hands.
    model.g.food_capacity[:] = 50.0
    normal = model._supply(slice(None), model.pop, model.owner)[0]
    for r, realm in enumerate(model.realms):
        np.testing.assert_allclose(normal[model.owner == r], 50.0 * (1 + TECH_FIELD_GAIN * realm['technology']))


def test_a_realm_founded_from_another_keeps_what_it_knew():
    model = engine()
    model.realms[0]['technology'] = 3
    parcels = np.flatnonzero(model.g.lon < 0)
    new = model._new_realm(0, parcels, int(parcels[0]), parent=0, origin='test', name='New crown')
    assert model.realms[new]['technology'] == 3


def test_the_catch_draws_on_its_own_stream_and_leaves_the_years_politics_alone():
    model = engine()
    model.year = 7
    model.anom[:] = 0.0
    rng = year_rng(model.seed, 0, 7)
    model._weather(rng)
    rain, catch = model.rain.copy(), model.fish_year.copy()
    reference = year_rng(model.seed, 0, 7)
    reference.standard_normal(len(model.zones))
    reference.standard_normal(model.P)
    assert rng.random() == reference.random()
    model.anom[:] = 0.0      # last year's drought carries over; start from the same one
    model._weather(year_rng(model.seed, 0, 7))
    np.testing.assert_array_equal(model.rain, rain)
    np.testing.assert_array_equal(model.fish_year, catch)
    assert np.all(catch > 0) and not np.allclose(catch, 1.0)


def test_food_by_source_survives_a_checkpoint():
    model = engine()
    model.fish[:] = 100
    model.g.food_capacity[:] = 57.5
    model.food_store[:] = 0
    model._food(0, np.full(model.P, 1.0))
    state = model.snapshot()
    again = engine()
    again.restore(state)
    np.testing.assert_array_equal(again.era_food, model.era_food)
    assert model.stats['food_budget'][-1]['sources']['fisheries'] == pytest.approx(50 * FISH_YIELD * model.P)


def _wild_world():
    """Three islands: on a shallow shelf in grassland, in deep water in forest, and one round a lake."""
    shape = (60, 120)
    land = np.zeros(shape, bool)
    owner = np.full(shape, -1, np.int16)
    elevation = np.full(shape, -4000.0)
    biome = np.zeros(shape, np.int16)
    lake = np.zeros(shape, bool)
    places = []
    for i, (col, kind) in enumerate(((20, 'temperate_grass'), (60, 'temperate_forest'), (100, 'tall_grass_prairie'))):
        land[28:32, col:col + 4] = True
        owner[28:32, col:col + 4] = i
        biome[28:32, col:col + 4] = BIOME_INDEX[kind]
        elevation[28:32, col:col + 4] = 300.0
        places.append({'row': 29, 'col': col + 1, 'lat': 2.0, 'lon': -180 + (col + 1.5) * 3, 'port': True,
                       'suitability': .7})
    elevation[24:36, 16:28][~land[24:36, 16:28]] = -40.0          # the first island's shelf
    lake[30, 102] = True                                           # the third island's lake
    canopy = np.where(biome == BIOME_INDEX['temperate_forest'], 0.85, 0.1)
    arrays = {'land': land, 'realm': owner, 'suitability': land * .7, 'elevation': elevation, 'lake': lake,
              'biome_id': biome, 'temp_annual': np.full(shape, 12.0), 'temp_coldest': np.full(shape, 2.0),
              'temp_warmest': np.full(shape, 21.0), 'precip_annual': np.full(shape, 700.0),
              'canopy': canopy, 'soil_fertility': np.full(shape, .5), 'soil_drainage': np.full(shape, .5),
              'is_river': np.zeros(shape, bool), 'ice_fraction': np.zeros(shape)}
    return {'seed': 5150, 'arrays': arrays,
            'summary': {'planet': {'radius_km': 3200, 'seed': 5150}, 'cradles': places,
                        'names': {'cities': {f'C{i + 1}': f'Seat {i + 1}' for i in range(3)}}},
            'lore': {'realms': [{'id': f'realm_{i + 1}', 'name': f'Realm {i + 1}', 'capital': f'Seat {i + 1}',
                                 'provenance': {'realm_owner_id': i}} for i in range(3)]},
            'routes': [], 'tongue_specs': {}}


def test_each_parcel_measures_its_waters_its_pasture_and_its_wild():
    world = _wild_world()
    ground = build_ground(world, world['seed'])
    evidence = measure(world, ground)
    by_island = [ground.initial_owner == i for i in range(3)]
    area = [ground.area[mask].sum() for mask in by_island]
    fish = [ground.fish[mask].sum() for mask in by_island]
    # A shallow shelf feeds more than the deep ocean; a lake feeds its shore.
    assert fish[0] > 2 * fish[1] > 0
    assert fish[2] > 0
    # Grassland grazes better than forest; the forest gives more wild food.
    herds = [ground.herds[mask].sum() / a for mask, a in zip(by_island, area)]
    forage = [ground.forage[mask].sum() / a for mask, a in zip(by_island, area)]
    assert herds[0] > 0 and herds[0] > 3 * herds[1] and forage[1] > forage[0] > 0
    assert evidence['fallback_fields'] == [] and ground.evidence['wild_food'] is evidence
    assert evidence['fisheries'] == pytest.approx(ground.fish.sum())
    # Without the saved biomes there is no pasture or wild food to read.
    del world['arrays']['biome_id']
    bare = build_ground(world, world['seed'])
    assert 'biome_id' in measure(world, bare)['fallback_fields']
    assert bare.herds.sum() == 0 and bare.forage.sum() == 0 and bare.fish.sum() == pytest.approx(ground.fish.sum())


def test_new_kinds_are_filed_where_the_chronicle_expects_them():
    assert ev.KINDS['hunger_averted'] == ('disaster', 1)
    assert ev.KINDS['livelihood'] == ('settlement', 1)
    assert ev.KINDS['advance'] == ('other', 1)
    assert set(WILD_FIELDS) >= {'ice_fraction', 'biome_id', 'canopy'}


def test_living_history_eras_are_the_chronicles():
    from world import living_history as lh
    assert lh.ERA_YEARS == ERA_YEARS
