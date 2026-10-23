"""Exact numbers in the description are acted on or reported, never guessed at."""
import copy

import pytest

from world.brief import read_thesis, starter_brief, vocabulary
from world.config import CONFIG, config_schema
from world.thesis_numbers import BARE, FORMER_NAMES, SPECS, matches


def setting_values(words, **options):
    return {key: value for row in read_thesis(words, **options)['cues'] if row['kind'] == 'setting'
            for key, value in row['value'].items()}


@pytest.mark.parametrize('field,names,unit,example', SPECS)
def test_every_numeric_example_proposes_its_visible_setting(field, names, unit, example):
    before = starter_brief(); original = copy.deepcopy(before)
    result = read_thesis(example, before)
    cues = [row for row in result['cues'] if row['kind'] == 'setting' and field in row['value']]
    assert len(cues) == 1, (example, result)
    assert cues[0]['control'] == 'settings-body' and not result['unsupported']
    assert field in {item['name'] for group in config_schema(CONFIG) for item in group['fields']}
    assert before == original


@pytest.mark.parametrize('field,names,unit,example', SPECS)
def test_every_qualified_name_reads_the_same_setting(field, names, unit, example):
    for name in names:
        hits, notes, _claims = matches(example.replace(names[0], name))
        assert [hit[1][1] for hit in hits] == [matches(example)[0][0][1][1]] and not notes, name


def test_the_numeric_vocabulary_is_the_author_level_set():
    """About 25 numbers an author writes, plus the tilt, which has its own reader."""
    assert len(SPECS) == 25
    assert {field for field, *_ in SPECS} >= {'radius_km', 'gravity', 'day_length_hours', 'year_length_days',
                                              'target_land_fraction', 'n_plates', 'n_towns', 'max_orogeny_m'}
    assert not {field for field, *_ in SPECS} & {'hydro_depression_epsilon_m', 'plate_junction_repair_passes',
                                                 'sst_advect_iterations', 'hadley_edge_deg', 'erosion_passes'}
    rows = vocabulary()['numbers']
    assert [row['sets'] for row in rows[:len(SPECS)]] == [field for field, *_ in SPECS]
    # Then the number-first shapes ("30% land", "nine tectonic plates"), then
    # the forms that are reported rather than read.
    assert [row['sets'] for row in rows[len(SPECS):len(SPECS) + 2]] == ['target_land_fraction', 'n_plates']
    for row in rows[len(SPECS):len(SPECS) + 2]:
        for phrase in row['phrases']:
            assert row['sets'] in {key for cue in read_thesis(phrase)['cues']
                                   for key in (cue['value'] if isinstance(cue['value'], dict) else {})}, phrase
    assert all(row['sets'] == '' and row['reads_as'].startswith('Reported, not read')
               for row in rows[len(SPECS) + 2:])


@pytest.mark.parametrize('words', ['A great island of radius 1200 km', 'In the year of 300 days of rain',
                                   'a radius 300 km lake', 'the gravity 2 g of grief', 'a day of 30 hours',
                                   'the ocean salinity of their tears; salinity 40 ppt', 'hotspots 12',
                                   'eccentricity 0.3'])
def test_a_story_sentence_never_sets_a_planet_setting(words):
    result = read_thesis(words)
    assert not setting_values(words)
    assert any('does not say whose it is' in note for note in result['unsupported']), result['unsupported']


@pytest.mark.parametrize('words', ['a day of 3 kings', 'the year of 300 riders', 'two plates of bread'])
def test_bare_names_without_a_unit_stay_prose(words):
    assert not matches(words)[0] and not matches(words)[1]


@pytest.mark.parametrize('words,field,value', [
    ('planet radius 1,000 km', 'radius_km', 1000), ('planet radius 1 000 km', 'radius_km', 1000),
    ('town count 1,200', 'n_towns', 1200), ('moon distance 400,000 km', 'moon_distance_km', 400000),
    ('planet radius 4000 miles', 'radius_km', 6437.376), ('land coverage 40%', 'target_land_fraction', .4),
    ('number of tectonic plates 24', 'n_plates', 24), ('tectonic plates: 24', 'n_plates', 24),
    ('day length is 30 hours.', 'day_length_hours', 30), ('greenhouse warming 9 °F', 'atmospheric_greenhouse_c', 5),
])
def test_grouped_thousands_units_and_connectors_are_read(words, field, value):
    assert setting_values(words) == {field: pytest.approx(value)}


@pytest.mark.parametrize('words,reason', [
    ('planet radius 1.000 km', '1.000 could mean 1 or 1,000'),
    ('town count 3e2', 'write the number in digits'),
    ('air pressure 1,5 bar', 'write the number in digits'),
    ('plate count 24.5', 'Plate count takes a whole number'),
    ('land coverage 140%', 'Land coverage runs from 2% to 100%'),
    ('land coverage 0.4', 'Land coverage needs a percentage, as in “land coverage 40%”'),
    ('planet radius 7000', 'Planet radius needs one of these units: km, m, miles, feet'),
    ('planet radius 5000 m/s', 'Planet radius needs one of these units'),
    ('planet radius 100 miles', 'Planet radius runs from 497.1 to 24,855 miles'),
    ('equatorial sea temperature 300 °F', 'runs from -148 to 212 °F'),
    ('maybe day length 30 hours', 'uncertain or negate'),
    ('no plate count 24', 'uncertain or negate'),
    ('day length 30 hours or 40 hours', 'begins a range or choice'),
    ('plate count 20 to 30', 'begins a range or choice'),
])
def test_every_number_with_a_known_name_that_cannot_be_used_is_reported(words, reason):
    result = read_thesis(words)
    assert not setting_values(words)
    assert len(result['unsupported']) == 1 and reason in result['unsupported'][0], result['unsupported']


@pytest.mark.parametrize('words,read', [
    ('air pressure 101.325 kPa', {'surface_pressure_bar': 1.01325}),
    ('moon mass 1.250 lunar masses', {'moon_mass_lunar': 1.25}),
    ('planet radius 6.371 km', {}), ('moon distance 384.400 km', {}),
])
def test_a_dotted_thousand_is_unclear_only_when_the_thousand_could_be_meant(words, read):
    result = read_thesis(words)
    assert setting_values(words) == pytest.approx(read)
    assert bool(result['unsupported']) == (not read)
    assert all('could mean' in note for note in result['unsupported'])


@pytest.mark.parametrize('words,where', [
    ('erosion passes 3', 'Erosion passes, under Hydrology'),
    ('plate junction repair passes 4', 'Plate junction repair passes, under Tectonics'),
    ('SST advection iterations 90', 'SST advection iterations, under Climate'),
    ('hydrology depression epsilon 0.5 m', 'Hydrology depression epsilon, under Hydrology'),
    ('drainage flat relief 0.5 m', 'Hydrology depression epsilon, under Hydrology'),
    ('Hadley cell edge 30 degrees', 'Hadley edge, under Climate — circulation'),
    ('treeline latitude falloff 200 feet per degree', 'Treeline fall, under Biomes'),
    ('lapse rate 2 degrees fahrenheit per kilometre', 'Lapse rate, under Climate'),
])
def test_advanced_settings_written_with_a_number_are_reported_with_where_they_live(words, where):
    result = read_thesis(words)
    assert not result['cues']
    assert len(result['unsupported']) == 1 and where in result['unsupported'][0], result['unsupported']
    assert result['unsupported'][0].startswith(f'“{words}” was not read')


@pytest.mark.parametrize('field,names', sorted(FORMER_NAMES.items()))
def test_every_former_numeric_name_is_reported_not_read(field, names):
    for name in names:
        result = read_thesis(f'{name} 5')
        assert not [cue for cue in result['cues'] if cue['kind'] == 'setting'], name
        assert any('Advanced has this one' in note for note in result['unsupported']), name


def test_measured_checks_point_to_must_have():
    result = read_thesis('The highest peak 8000 m stands over a continent separation of 40 degrees.')
    assert not result['cues']
    assert [note.split(' was not read')[0] for note in result['unsupported']] == [
        '“highest peak 8000 m”', '“continent separation of 40 degrees”']
    assert all('Add it to Must have or Prefer' in note for note in result['unsupported'])


def test_reports_follow_the_text_and_values_keep_saved_units():
    result = read_thesis('plate count 24.5, planet radius 7000 km, erosion passes 3, land coverage 35%')
    assert [note.split('”')[0] for note in result['unsupported']] == ['“plate count 24.5', '“erosion passes 3']
    assert setting_values('planet radius 7000 km, land coverage 35%') == {'radius_km': 7000,
                                                                         'target_land_fraction': .35}
    assert read_thesis('day length 30 hours', settings={'day_length_hours': 30})['cues'][0]['agrees']


def test_numbers_own_their_words_so_no_vaguer_cue_reads_them():
    assert not [cue for cue in read_thesis('maybe surface gravity 3 g')['cues']]
    assert not [cue for cue in read_thesis('gravity 3 g')['cues']]
    assert set(BARE) <= {field for field, *_ in SPECS}
