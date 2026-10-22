"""Exact instructions propose visible settings without mutating author inputs."""
import copy

import pytest

from world.brief import read_thesis, starter_brief, vocabulary
from world.config import CONFIG, config_schema
from world.thesis_numbers import SPECS, matches


@pytest.mark.parametrize('field,names,unit,example', SPECS)
def test_every_numeric_example_proposes_its_visible_setting(field, names, unit, example):
    before = starter_brief(); original = copy.deepcopy(before)
    result = read_thesis(example, before)
    cues = [row for row in result['cues'] if row['kind']=='setting' and field in row['value']]
    assert len(cues)==1, (example,result)
    assert cues[0]['control']=='settings-body'
    assert field in {item['name'] for group in config_schema(CONFIG) for item in group['fields']}
    assert before == original


def test_numeric_values_replace_overlapping_fuzzy_cues_and_report_other_requests():
    result = read_thesis('a year of 600 days, wave erosion 0.8, coastal deposition 1.4')
    values = {key:value for row in result['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values['year_length_days']==600
    assert values['coastal_erosion']==.8
    assert values['coastal_deposition']==1.4
    assert read_thesis('day length 30 hours', settings={'day_length_hours':30})['cues'][0]['agrees']


@pytest.mark.parametrize('words', ['day length 0 hours', 'plate count 2.5', 'wave erosion 40'])
def test_invalid_numeric_instructions_are_reported_without_fuzzy_fallback(words):
    result = read_thesis(words)
    assert result['unsupported']
    assert not [row for row in result['cues'] if row['kind']=='setting']


@pytest.mark.parametrize('words', ['maybe day length 30 hours', 'no plate count 24',
    'day length 30 hours or 40 hours', 'plate count 20 to 30'])
def test_uncertain_or_ranged_instructions_do_not_become_exact_numbers(words):
    hits,notes,claims = matches(words)
    assert not hits


def test_numeric_units_and_storage_are_exact_and_catalogued():
    result = read_thesis('land coverage 40%, trench depth 9 km, soil depth 3 m')
    values = {key:value for row in result['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values['target_land_fraction']==.4 and values['trench_depth_m']==-9000
    assert values['soil_profile_depth_m']==3
    assert len(vocabulary()['numbers'])==len(SPECS)


def test_extended_units_and_fractions_keep_saved_native_units():
    result=read_thesis('river drainage threshold 12000 square kilometres, lake seepage 120 mm per year, '
        'drainage age 40 million years, groundwater return share 75%, rift floor elevation -3 km')
    values={key:value for row in result['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values['river_threshold_km2']==12000 and values['lake_seepage_mm_yr']==120
    assert values['landscape_erosional_age_myr']==40 and values['groundwater_baseflow_fraction']==.75
    assert values['rift_floor_m']==-3000


@pytest.mark.parametrize('words',['groundwater return share 120%','rift floor elevation 3 km',
    'river drainage threshold 0 km²','moon inclination 190 degrees','forest density 10'])
def test_new_numeric_parameters_report_invalid_bounds(words):
    hits,notes,claims=matches(words)
    assert not hits and notes


def test_climate_units_ice_target_and_large_areas_are_bounded_in_native_units():
    result=read_thesis('stellar irradiance 1500 watts per square metre, maximum wind speed 40 metres per second, '
        'temperature lapse rate 6 degrees Celsius per kilometre, polar sea temperature -12 °C, '
        'target ice coverage 20%, delta drainage threshold 90000 km²')
    values={key:value for cue in result['cues'] if cue['kind']=='setting' for key,value in cue['value'].items()}
    assert values==dict(solar_constant=1500,max_wind_ms=40,lapse_rate_c_per_km=6,
        polar_sst_c=-12,target_ice_fraction=.2,delta_min_drainage_km2=90000)
    assert not matches('target ice coverage -1%')[0]
    assert not matches('polar sea temperature -200 °C')[0]


@pytest.mark.parametrize('field,names,unit,example',SPECS[-25:])
def test_extended_aliases_are_exact_reviewed_and_do_not_consume_ranges(field,names,unit,example):
    for alias in names:
        words=example.replace(names[0],alias)
        hits,notes,claims=matches(words)
        assert len(hits)==1 and field in hits[0][1][1],(words,hits,notes)
    assert not matches('perhaps '+example)[0]
    assert not matches(example+' or 99')[0]
