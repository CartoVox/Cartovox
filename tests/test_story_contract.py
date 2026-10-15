"""Story promises must have explicit measurements, misses and final checks."""
import copy
from unittest.mock import patch

import numpy as np
import pytest

from world.brief import read_thesis, starter_brief, validate_brief
from world.metrics import (describe_brief_contract, evaluate_brief_contract,
                           saved_continent_checks)
from world.presets import PRESETS
from world.search import search_candidates
from world.story_contract import continent_suggestion, exact_continent_count


def metrics(count=3, **extra):
    # Every structural metric a preview card carries that the story reading
    # uses (world.metrics.structural_metrics always measures all of them but
    # the rift valleys, which a rifted card's plates are measured for).
    return {**dict(major_continent_count=count, largest_land_share=.5,
                   second_land_share=.15, island_count=16, inland_sea_area_mkm2=1.,
                   coast_complexity=40, twin_mass_ratio=.3, land_pair_compactness=.7,
                   polar_land_share=.1, high_latitude_land_share=.12,
                   tropical_land_share=.2, rift_valley_depth_m=0.,
                   shape_signature=[0] * 288), **extra}


@pytest.mark.parametrize("key,mode", [("must_have", "must"), ("prefer", "prefer"), ("avoid", "avoid")])
@pytest.mark.parametrize("words,negated", [("many islands", False), ("not many islands", True), ("without many islands", True)])
def test_island_direction_agrees_in_reading_candidate_score_and_search(key, mode, words, negated):
    from world.search import _quality
    brief = starter_brief()
    brief[key] = [{"rule": words}]
    original = copy.deepcopy(brief)
    reading = read_thesis("", brief)
    declaration = next(c for c in reading["search_contract"]["checks"] if c["metric"] == "island_count")
    more = (mode != "avoid") != negated
    assert (declaration["low"], declaration["high"]) == ((12, None) if more else (None, 11))
    assert declaration["hard"] is (mode != "prefer")
    worlds = []
    for islands in (11, 12):
        fields = metrics()
        fields["island_count"] = islands
        contract = evaluate_brief_contract(brief, fields)
        check = next(c for c in contract["checks"] if c["id"] == declaration["id"])
        assert check["passed"] is ((islands == 12) == more)
        worlds.append({"metrics": fields, "contract": contract})
    wanted, other = (worlds[1], worlds[0]) if more else (worlds[0], worlds[1])
    assert _quality(wanted) > _quality(other)

    def preview(seed, archetype, width, height, overrides, include_image, tectonic_intent=None):
        row = copy.deepcopy(worlds[seed % 2])
        return {"seed": seed, "preset": archetype, "metrics": row["metrics"], "stats": {}}

    with patch("world.search._cached_preview", side_effect=preview):
        found = search_candidates(brief, count=2, budget=4, search_seed=17)
    first = next(c for c in found["results"][0]["contract"]["checks"] if c["id"] == declaration["id"])
    assert first["passed"] is True
    assert brief == original


@pytest.mark.parametrize(('text', 'count'), [
    ('exactly three continents', 3), ('3 continents', 3),
    ('Only 1 great continent.', 1), ('zero major continents', 0),
    ('twelve continents', 12), ('99 continents', 99),
])
def test_standalone_counts_are_measured_exactly(text, count):
    assert exact_continent_count(text) == count
    brief = starter_brief()
    brief['must_have'] = [{'rule': text}]
    for actual in [count, count + 1]:
        check = evaluate_brief_contract(brief, metrics(actual))['checks'][-1]
        assert check['scored'] and check['hard']
        assert check['passed'] == (actual == count)
        assert check['value'] == actual
        assert '2 million km²' in check['method']


@pytest.mark.parametrize('text', [
    'at least two continents', 'not three continents', 'two or three continents',
    'three continents around an inland sea', 'one great continent with a single strait',
    '3.5 continents', '-3 continents', 'a single narrow strait',
])
def test_compound_and_unsupported_requests_are_left_for_review(text):
    brief = starter_brief()
    brief['must_have'] = [text]
    check = evaluate_brief_contract(brief, metrics())['checks'][-1]
    assert check['scored'] is False and check['passed'] is None


def test_thesis_count_requires_explicit_application_and_plan_has_no_fake_observations():
    brief = starter_brief()
    brief['thesis'] = 'Three continents surround a warm inner sea.'
    before = copy.deepcopy(brief)
    reading = read_thesis(brief['thesis'], brief)
    cue = reading['cues'][0]
    assert cue['field'] == 'must_have.continent_count' and not cue['agrees']
    assert brief == before
    assert reading['search_contract']['checks'] == []
    brief['must_have'] = ['exactly 3 major continents', 'a single narrow strait']
    reading = read_thesis(brief['thesis'], brief)
    assert reading['cues'][0]['agrees']
    checks = reading['search_contract']['checks']
    assert checks[0]['scored'] and not checks[1]['scored']
    assert all(check['value'] is None and check['passed'] is None for check in checks)


@pytest.mark.parametrize('archetype', sorted(PRESETS))
@pytest.mark.parametrize('planet', [None, 'glaciated', 'tropical'])
@pytest.mark.parametrize('rules', [[], ['exactly 3 major continents', 'a single strait']])
def test_presearch_plan_describes_exactly_the_checks_the_search_will_use(archetype, planet, rules):
    brief = starter_brief()
    brief['topology']['archetype'] = archetype
    brief['must_have'] = rules
    plan = describe_brief_contract(brief, planet)
    declared = plan['topology_checks'] + plan['checks']
    contract = evaluate_brief_contract(brief, metrics(
        primary_separation_deg=90, high_latitude_land_share=.25,
        shallow_sea_share=.35), planet)
    measured = contract['checks']
    assert [(c['id'], c['label'], c['target'], c['scored'], c['hard']) for c in declared] == [
        (c['id'], c['label'], c['target'], c['scored'], c['hard']) for c in measured]
    assert all(c['value'] is None and c['passed'] is None for c in declared)
    assert all(c['value'] is not None for c in measured if c['scored'])
    assert all(c['kind'] in ('topology', 'unread') for c in plan['topology_checks'])
    # The margin the search ranks by stays off the checks themselves.
    assert not any(key.startswith('_') for c in measured for key in c)
    assert -1 <= contract['build_margin'] <= 1
    assert contract['planet_profile'] == planet


def test_every_geography_has_its_own_checks_and_a_planet_brings_its_land_rows():
    """Twelve shapes used to borrow balanced's checks under their own name:
    seven of twelve rifted cards were a 0% miss against "three to seven
    continents". Each geography now has its own; a planet preset chosen as
    the land shape keeps the Earth-like land's rows and adds its planet's."""
    from world.metrics import _TOPOLOGY_ROWS, topology_check_specs
    from world.planet_classes import GEOGRAPHY_PRESETS, PLANET_PROFILES
    assert set(GEOGRAPHY_PRESETS) == set(_TOPOLOGY_ROWS)
    labels = {shape: [c['label'] for c in topology_check_specs(shape)]
              for shape in GEOGRAPHY_PRESETS}
    assert labels['rifted'][0] == 'Land in a dominant continent'
    assert labels['drowned'] == ["Shallow seas, against the land's area"]
    assert labels['fjordland'][0] == 'Coast complexity'
    assert labels['equatorial_belt'][0] == 'Land inside the tropics'
    balanced = {c['id'] for c in topology_check_specs('balanced')}
    for profile in PLANET_PROFILES:
        if not profile['preset']:
            continue
        own = topology_check_specs(profile['preset'])
        # The land's rows, under the preset's own name, so their own ids.
        assert [c['label'] for c in own[:2]] == labels['balanced']
        assert not balanced & {c['id'] for c in own}
    assert [c['label'] for c in topology_check_specs('ice_age')][2:] == [
        'High-latitude land for ice sheets']


def test_the_chosen_planet_brings_its_own_check_wherever_the_land_lets_it():
    from world.metrics import topology_check_specs
    def planet_checks(shape, planet):
        land = {c['id'] for c in topology_check_specs(shape)}
        return [c for c in topology_check_specs(shape, planet) if c['id'] not in land]
    ice = planet_checks('balanced', 'glaciated')
    assert [(c['label'], c['mode'], c['target']) for c in ice] == [
        ('High-latitude land for ice sheets', 'must', '≥ 8%')]
    # One check, one id: the planet's, whichever land it stands on, and the
    # same as a brief that names the old Ice age land shape.
    assert planet_checks('pangaea', 'glaciated')[0]['id'] == ice[0]['id']
    assert ice[0]['id'] in {c['id'] for c in topology_check_specs('ice_age')}
    # An equatorial belt keeps every craton in the tropics: no seed has
    # ground for ice sheets, so the planet's check only ranks them.
    assert [c['mode'] for c in planet_checks('equatorial_belt', 'glaciated')] == ['prefer']
    # The belt already asks for more tropical land than a lush planet does.
    assert planet_checks('equatorial_belt', 'tropical') == []
    assert [c['target'] for c in planet_checks('archipelago', 'tropical')] == ['≥ 35%']
    for quiet in ('earthlike', 'high_obliquity', 'slow_rotator', 'greenhouse',
                  'thin_cold', 'young_violent', 'dim_star', None):
        assert planet_checks('balanced', quiet) == []
    brief = starter_brief('balanced')
    assert 'and planet' in describe_brief_contract(brief, 'glaciated')['note']
    assert 'and planet' not in describe_brief_contract(brief, 'earthlike')['note']
    cold = evaluate_brief_contract(brief, metrics(high_latitude_land_share=.05), 'glaciated')
    assert cold['passed'] is False and cold['planet_profile'] == 'glaciated'
    assert evaluate_brief_contract(brief, metrics(), 'earthlike')['planet_profile'] is None


def test_shallow_sea_is_measured_against_the_land():
    from world.metrics import structural_metrics
    from world.sphere import Grid
    grid = Grid(120, 60, 6100.0)
    land = np.zeros((60, 120), dtype=bool)
    land[20:40, 20:60] = True
    elevation = np.where(land, 500.0, -3000.0)
    shelf = np.zeros_like(land)
    shelf[20:40, 60:80] = True
    elevation[shelf] = -120.0
    measured = structural_metrics(grid, land, elevation)
    area = grid.cell_area_km2
    assert measured['shallow_sea_share'] == pytest.approx(
        area[shelf].sum() / area[land].sum())


@pytest.mark.parametrize('shape', ['rifted', 'drowned', 'fjordland', 'equatorial_belt',
                                   'twin_hemispheres'])
def test_a_geographys_own_worlds_pass_its_own_must_haves(shape):
    """Calibrated on 48 previews each (metrics._TOPOLOGY_ROWS); here, the
    first ten seeds the default search draws. Five was one world's luck
    from failing: 96 drowned seeds pass at 83-88% however their interior
    basins are drawn, and its first five happened to hold two of the misses.
    Twin hemispheres passed 56% when it counted 2 M km² pieces as continents."""
    from world.generation_inputs import compiled_overrides
    from world.preview import generate_preview
    brief = starter_brief(shape)
    archetype, compiled = compiled_overrides({'brief': brief, 'overrides': {}})
    seeds = np.random.default_rng(60613).integers(1, 2_147_483_647, size=10)
    passed = 0
    for seed in seeds:
        preview = generate_preview(int(seed), preset=archetype, width=240, height=120,
                                   overrides=compiled, include_image=False)
        passed += evaluate_brief_contract(brief, preview['metrics'])['passed']
    assert passed >= 8


@pytest.mark.parametrize('shape,other', [('rifted', 'pangaea'),
                                         ('twin_hemispheres', 'balanced')])
def test_the_shape_a_geography_is_not_fails_its_must_haves(shape, other):
    """A pangaea passed the Rifted checks 85% of the time -- a dominant
    continent with seas inside it -- and a balanced world the Twin checks
    6%. Measured on the plates and land the first ten seeds draw for the
    other shape, as its own card is, with the rifts measured too."""
    import dataclasses
    from world.config import apply_dict_overrides
    from world.generation_inputs import compiled_overrides
    from world.metrics import structural_metrics
    from world.presets import get_preset_config
    from world.preview import structure_for_config
    archetype, compiled = compiled_overrides({'brief': starter_brief(other), 'overrides': {}})
    seeds = np.random.default_rng(60613).integers(1, 2_147_483_647, size=10)
    passed = 0
    for seed in seeds:
        cfg = apply_dict_overrides(dataclasses.replace(
            get_preset_config(archetype), seed=int(seed), width=240, height=120), compiled)
        grid, tec, elevation, land = structure_for_config(cfg, int(seed))
        measured = structural_metrics(grid, land, elevation, tec.btype)
        passed += evaluate_brief_contract(starter_brief(shape), measured)['passed']
    assert passed == 0


#: What a world with no world ocean measures (metrics.NO_OCEAN_WORLD and the
#: 2026-10-12 previews): one mass, a few islets in its seas on an inland one,
#: whose rifts, when it has them, are grabens 520 m deep or more (2026-10-15).
ONE_MASS = {
    'dry': {**metrics(1), 'largest_land_share': 1., 'island_count': 0,
            'land_component_count': 1, 'inland_sea_area_mkm2': 0.,
            'coast_complexity': 0., 'twin_mass_ratio': 0., 'second_land_share': 0.,
            'primary_separation_deg': 0., 'shallow_sea_share': 0.,
            'polar_land_share': .086, 'tropical_land_share': .407,
            'high_latitude_land_share': .176},
    'inland': {**metrics(1), 'largest_land_share': .998, 'island_count': 5,
               'land_component_count': 6, 'inland_sea_area_mkm2': 18.,
               'coast_complexity': 13., 'twin_mass_ratio': .001,
               'second_land_share': .001, 'primary_separation_deg': 0.,
               'shallow_sea_share': .03, 'polar_land_share': .08,
               'tropical_land_share': .41, 'high_latitude_land_share': .17,
               'rift_valley_depth_m': 600.},
}


def _no_ocean(shape, band, **rules):
    from world.brief import LAND_BANDS
    brief = starter_brief(shape)
    brief['topology']['land_fraction'] = list(LAND_BANDS[band])
    brief.update(rules)
    return brief


@pytest.mark.parametrize('band', ['dry', 'inland'])
@pytest.mark.parametrize('shape', ['balanced', 'archipelago', 'twin_hemispheres',
                                   'pangaea', 'inland_sea', 'rifted', 'drowned',
                                   'fjordland', 'equatorial_belt'])
def test_no_world_ocean_leaves_out_the_checks_that_need_one(shape, band):
    """With Land coverage "No oceans" or "Inland seas only" the land is one
    mass: Balanced's three to seven continents and no landmass over 82%
    failed every card, the Choose step and the saved promise. They are left
    out, said so, and what still means something keeps its id."""
    from world.metrics import LEFT_OUT_WITHOUT_OCEAN, topology_check_specs
    brief = _no_ocean(shape, band)
    plan = describe_brief_contract(brief)
    kept = plan['topology_checks']
    assert not {c['metric'] for c in kept} & LEFT_OUT_WITHOUT_OCEAN[band]
    # What stays is the check the ocean brief has, by the same id.
    ocean = {c['id']: c for c in topology_check_specs(shape) if c['scored']}
    assert all(c['id'] in ocean for c in kept)
    left = plan['left_out']
    assert left['band'] == band and 'No world ocean' in left['reason']
    assert len(left['labels']) + len(kept) == len(ocean)
    assert all(label.split(' (')[0] in {c['label'] for c in ocean.values()}
               for label in left['labels'])
    # Nothing impossible is left: a one-mass world passes what remains, and
    # the plan, the card and the saved world hold the same checks.
    contract = evaluate_brief_contract(brief, ONE_MASS[band])
    assert contract['passed'] is True
    assert not [c['label'] for c in contract['checks'] if c['passed'] is False]
    assert [c['id'] for c in contract['checks']] == [c['id'] for c in kept]
    assert contract['left_out'] == left


def test_what_still_has_meaning_without_a_world_ocean_is_kept():
    from world.metrics import (DRY_FLOOR_METRICS, LEFT_OUT_WITHOUT_OCEAN, SEA_METRICS,
                               _TOPOLOGY_ROWS)
    def kept(shape, band, planet=None):
        return [(c['label'], c['target']) for c in
                describe_brief_contract(_no_ocean(shape, band), planet)['topology_checks']]
    # Balanced, twin hemispheres and archipelago have nothing left to promise.
    for shape in ('balanced', 'twin_hemispheres', 'archipelago'):
        assert kept(shape, 'dry') == kept(shape, 'inland') == []
    # An inland world still has its seas, and its rifts' grabens; a dry one
    # has no seas, and its drained basins sit in its rifts' flanks.
    assert kept('inland_sea', 'inland') == [('Enclosed sea area', '≥ 3M km²')]
    assert kept('rifted', 'inland') == [('Rift valleys sunk below their flanks', '≥ 150 m')]
    assert kept('inland_sea', 'dry') == kept('rifted', 'dry') == []
    # A planet's own check is kept; a land row it gave way to no longer stands in.
    assert kept('equatorial_belt', 'dry', 'tropical') == [('Land inside the tropics', '≥ 35%')]
    assert kept('balanced', 'inland', 'glaciated') == [
        ('High-latitude land for ice sheets', '≥ 8%')]
    # A geography's new row must be sorted into kept or left out on purpose.
    measured = {row[1] for rows in _TOPOLOGY_ROWS.values() for row in rows}
    assert measured <= LEFT_OUT_WITHOUT_OCEAN['dry']
    assert measured <= LEFT_OUT_WITHOUT_OCEAN['inland'] | SEA_METRICS | DRY_FLOOR_METRICS
    # An ocean brief, and Land left to the world, leave nothing out.
    for land in (None, [0.26, 0.36], [0.34, 0.45]):
        brief = starter_brief('balanced')
        brief['topology']['land_fraction'] = land
        assert describe_brief_contract(brief)['left_out'] is None
        assert evaluate_brief_contract(brief, metrics())['left_out'] is None


def test_what_the_search_checks_on_describe_is_the_searchs_own_plan():
    """The reading listed the land shape's checks but not the planet's, so
    an Ice age's "ground for ice sheets" was checked on every card and never
    named on Describe; with no world ocean it can be the only check left."""
    for brief, planet in ((starter_brief('balanced'), 'glaciated'),
                          (_no_ocean('balanced', 'dry'), 'glaciated'),
                          (_no_ocean('equatorial_belt', 'inland'), 'tropical'),
                          (starter_brief('rifted'), 'earthlike')):
        reading = read_thesis('', brief, planet_profile=planet)['search_contract']
        plan = describe_brief_contract(brief, planet)
        assert reading['topology_checks'] == plan['topology_checks']
        assert reading['left_out'] == plan['left_out']
    labels = [c['label'] for c in read_thesis('', _no_ocean('balanced', 'dry'),
                                              planet_profile='glaciated')
              ['search_contract']['topology_checks']]
    assert labels == ['High-latitude land for ice sheets']


def test_an_empty_contract_is_a_match_not_a_miss():
    contract = evaluate_brief_contract(_no_ocean('balanced', 'dry'), ONE_MASS['dry'])
    assert contract['checks'] == []
    assert (contract['passed'], contract['status'], contract['score']) == (True, 'match', 100.0)


@pytest.mark.parametrize('band', ['dry', 'inland'])
def test_an_authors_continent_rule_is_kept_and_reported_against_the_land_choice(band):
    """The land shape's checks go quietly, with a line saying why; the
    author's own rules are kept, measured, and named as contradicting."""
    brief = _no_ocean('balanced', band, must_have=['exactly 3 major continents'],
                      prefer=['twin continents'], avoid=['one round blob'])
    plan = describe_brief_contract(brief)
    assert [c['label'] for c in plan['checks']] == [
        'exactly 3 major continents', 'twin continents', 'one round blob']
    contract = evaluate_brief_contract(brief, ONE_MASS[band])
    assert [c['passed'] for c in contract['checks']] == [False, False, False]
    messages = [m for m in validate_brief(brief) if 'Land coverage “' in m['message']]
    assert [(m['field'], m['level']) for m in messages] == [
        ('must_have', 'error'), ('prefer', 'warning'), ('avoid', 'warning')]
    land = {'dry': 'No oceans', 'inland': 'Inland seas only'}[band]
    assert all(f'Land coverage “{land}”' in m['message'] for m in messages)
    assert '“exactly 3 major continents” can\'t be met' in messages[0]['message']
    assert 'every world has what Avoid: “one round blob” rules out' in messages[2]['message']
    # A rule a one-mass world meets, or one the band leaves to the seed, is not.
    calm = _no_ocean('balanced', band, must_have=['exactly 1 major continent'],
                     prefer=['a great continent', 'high mountains'],
                     avoid=['many islands'])
    assert not [m for m in validate_brief(calm) if 'Land coverage “' in m['message']]


def test_islands_and_seas_are_ruled_out_only_where_the_band_decides_them():
    dry = _no_ocean('balanced', 'dry', prefer=['many islands', 'an inland sea'])
    assert len([m for m in validate_brief(dry) if 'Land coverage “' in m['message']]) == 2
    # An inland world's islets and seas vary with the seed: a fjordland had
    # 12-32 islands in its seas, so "many islands" is measured, not refused.
    inland = _no_ocean('fjordland', 'inland', prefer=['many islands', 'an inland sea'])
    assert not [m for m in validate_brief(inland) if 'Land coverage “' in m['message']]


@pytest.mark.parametrize('band', ['dry', 'inland'])
def test_a_real_search_with_no_world_ocean_shows_no_impossible_checks(band):
    """Through the search itself, on its own previews: every card a match,
    nothing failed, and the wire carries what was left out for Choose."""
    from world.search import wire_result
    result = wire_result(search_candidates(_no_ocean('balanced', band), count=3,
                                           budget=4, search_seed=60613))
    assert result['search_contract']['topology_checks'] == []
    assert result['pass_count'] == 4 and len(result['results']) == 3
    for card in result['results']:
        assert card['contract']['passed'] is True
        assert card['contract']['status'] == 'match'
        assert not [c for c in card['contract']['checks'] if c['passed'] is False]
        assert card['contract']['left_out']['band'] == band
        assert card['stats']['continent_count'] == 1


@pytest.mark.parametrize('thesis', [
    'A merchant visits three continents.', 'Not three continents.',
    'Three continents or four would work.', 'Three continents. Four continents.',
])
def test_ambiguous_prose_does_not_become_an_exact_count_suggestion(thesis):
    assert continent_suggestion(thesis, []) is None


def test_preference_avoidance_and_saved_world_use_the_same_count_definition():
    brief = starter_brief()
    brief['prefer'] = ['exactly three continents']
    check = evaluate_brief_contract(brief, metrics(5))['checks'][-1]
    assert check['passed'] is False and check['hard'] is False
    brief['avoid'] = brief.pop('prefer')
    assert evaluate_brief_contract(brief, metrics(3))['passed'] is False
    assert evaluate_brief_contract(brief, metrics(5))['passed'] is True
    brief['avoid'] = []
    brief['must_have'] = ['exactly three continents']
    check = saved_continent_checks(brief, 5)[0]
    assert check['passed'] is False and check['basis'] == 'saved_simulation'
    assert check['value'] == 5 and check['gap'] == 2
    # The saved world's re-check is the candidate's check: the same id.
    assert check['id'] == evaluate_brief_contract(brief, metrics(5))['checks'][-1]['id']


def test_impossible_count_combination_reports_the_conflict_without_generating():
    for must, avoid in [(['three continents', 'four continents'], []),
                        (['three continents'], ['three continents'])]:
        brief = starter_brief()
        brief.update(must_have=must, avoid=avoid)
        assert describe_brief_contract(brief)['conflicts']
        assert any(message['level'] == 'error' for message in validate_brief(brief))
        with patch('world.search._cached_preview') as preview:
            result = search_candidates(brief, budget=6)
        preview.assert_not_called()
        assert result['budget'] == 0 and not result['results']


def test_unknown_structured_metrics_are_not_promised_as_measured():
    brief = starter_brief()
    brief['must_have'] = [{'metric': 'dragon_population', 'min': 3}]
    assert not describe_brief_contract(brief)['checks'][0]['scored']
    assert not evaluate_brief_contract(brief, metrics())['checks'][-1]['scored']


def test_saved_world_rechecks_actual_landmasses_instead_of_preview_or_cached_counts(tmp_path):
    import json
    from world.manager import get_world

    folder = tmp_path / 'world_contract'
    folder.mkdir()
    (folder / 'world.json').write_text(json.dumps({
        'preview': {'stats': {'continent_count': 3}},
    }))
    (folder / 'world_brief.json').write_text(json.dumps({'must_have': ['three continents']}))
    (folder / 'world_summary.json').write_text(json.dumps({
        'landmasses': [{'area_km2': 2_000_000}] * 5 + [{'area_km2': 1_999_999}],
    }))
    with patch('world.paths.worlds_root', return_value=tmp_path):
        world = get_world(folder.name)
        assert world['stats']['continent_count'] == 5
        assert world['story_checks'][0]['value'] == 5
        assert world['story_checks'][0]['passed'] is False
        (folder / 'world_summary.json').unlink()
        assert get_world(folder.name)['story_checks'] == []


def test_a_scarce_hard_match_precedes_better_scoring_alternatives():
    brief = starter_brief()
    brief['must_have'] = ['three continents']
    brief['prefer'] = ['many islands', 'broken coast', 'inner sea']
    worlds = {}

    def preview(seed, archetype, width, height, overrides, include_image,
                tectonic_intent=None):
        if seed not in worlds:
            # One continent off, so the near misses still outscore the match
            # on everything else: a miss is ranked by how far it misses, and
            # five against three would sink them below it anyway.
            fields = metrics(3 if not worlds else 4)
            if not worlds:
                fields.update(largest_land_share=.9, island_count=0,
                              coast_complexity=0, inland_sea_area_mkm2=0)
            worlds[seed] = dict(seed=seed, preset=archetype, metrics=fields,
                                stats={'continent_count': fields['major_continent_count']})
        return copy.deepcopy(worlds[seed])

    with patch('world.search._cached_preview', side_effect=preview):
        result = search_candidates(brief, count=3, budget=4)
    assert result['pass_count'] == 1
    first, *others = result['results']
    assert first['contract']['passed'] is True
    assert all(not row['contract']['passed'] for row in others)
    assert others[0]['quality_score'] > first['quality_score']


def test_one_check_shape_with_the_same_id_in_the_plan_every_candidate_and_the_saved_world():
    from world.metrics import CHECK_KINDS, CHECK_SCHEMA_VERSION
    brief = starter_brief()
    brief['topology']['archetype'] = 'twin_hemispheres'
    brief.update(must_have=['many islands', 'exactly 2 major continents', 'a dragon'],
                 prefer=['broken coast'], avoid=['high mountains', 'many islands'])
    world = dict(primary_separation_deg=80, highest_peak_m=4000)
    declared = describe_brief_contract(brief)
    contract = evaluate_brief_contract(brief, metrics(2, **world))
    shape = {'id', 'schema', 'kind', 'mode', 'hard', 'scored', 'metric', 'label',
             'target', 'low', 'high', 'unit', 'value', 'passed'}
    retired = {'source', 'multiplier', 'requires_author_review', 'actual',
               'expected_count', 'count_band', 'count_target', 'count_gap'}
    for check in contract['checks']:
        assert shape <= set(check) and not retired & set(check)
        assert check['schema'] == CHECK_SCHEMA_VERSION
        assert check['kind'] in CHECK_KINDS and check['mode'] in ('must', 'prefer', 'avoid')
        assert check['scored'] == (check['kind'] != 'unread')
        assert (check['passed'] is None) == (check['kind'] == 'unread')
        if check['kind'] == 'count':
            assert {'aim', 'gap', 'method'} <= set(check)
    ids = [check['id'] for check in contract['checks']]
    assert len(set(ids)) == len(ids)
    assert ids == [check['id'] for check in
                   declared['topology_checks'] + declared['checks']]
    # Another candidate measures differently but holds the same checks.
    assert ids == [check['id'] for check in
                   evaluate_brief_contract(brief, metrics(5, **world))['checks']]
    count = next(check for check in contract['checks'] if check['kind'] == 'count')
    assert [check['id'] for check in saved_continent_checks(brief, 2)] == [count['id']]
    # What was measured is in the units the target is written in.
    islands = next(check for check in contract['checks']
                   if check['metric'] == 'island_count' and check['mode'] == 'must')
    assert (islands['value'], islands['low'], islands['passed']) == (16, 12, True)
    second = next(check for check in contract['checks'] if check['metric'] == 'second_land_share')
    assert (second['value'], second['unit']) == (15.0, '%')
