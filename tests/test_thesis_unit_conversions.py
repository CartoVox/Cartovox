"""Familiar input units preserve the model's native settings and checks."""
import copy
import math

import pytest

from world.brief import read_thesis, starter_brief, vocabulary
from world.brief_units import UNITS, convert
from world.metric_requests import parse_request
from world.metrics import evaluate_brief_contract


@pytest.mark.parametrize('words,field,value',[
    ('planet radius 4000 miles','radius_km',6437.376),
    ('planet radius 6400000 metres','radius_km',6400),
    ('world radius 21,000,000 feet','radius_km',6400.8),
    ('day length 1800 minutes','day_length_hours',30),
    ('day length 86400 seconds','day_length_hours',24),
    ('year length 60 weeks','year_length_days',420),
    ('air pressure 101325 Pa','surface_pressure_bar',1.01325),
    ('air pressure 101.3250 kPa','surface_pressure_bar',1.01325),
    ('air pressure 1 atm','surface_pressure_bar',1.01325),
    ('air pressure 14.6959487755 psi','surface_pressure_bar',1.01325),
    ('surface gravity 1 g','gravity',9.80665),
    ('ocean salinity 3.5%','ocean_salinity_ppt',35),
    ('orbital distance 149597870.7 km','orbital_distance_au',1),
    ('moon distance 250,000 miles','moon_distance_km',402336),
    ('equatorial sea temperature 86 °F','equator_sst_c',30),
    ('polar sea temperature 261.15 K','polar_sst_c',-12),
    ('greenhouse warming 9 degrees Fahrenheit','atmospheric_greenhouse_c',5),
    ('global annual rainfall 40 inches/year','global_mean_precip_mm',1016),
    ('mountain height 26,000 ft','max_orogeny_m',7924.8),
    ('town spacing 100 miles','town_min_separation_km',160.9344),
])
def test_input_units_convert_before_bounds_and_do_not_mutate_the_brief(words,field,value):
    brief=starter_brief();original=copy.deepcopy(brief)
    result=read_thesis(words,brief)
    found=[cue['value'][field] for cue in result['cues'] if cue['kind']=='setting' and field in cue['value']]
    assert found==pytest.approx([value]),(words,result)
    assert brief==original


@pytest.mark.parametrize('words',[
    'day length 1 week','year length 1 year',
    'planet radius 5000 m/s','mountain height 3 m per second','mountain height 3 m^2',
    'equatorial sea temperature 7 °C/km','air pressure 999999 psi',
    'global annual rainfall 2 m/s','town spacing 10 m/km²','air pressure 101.325 kPa',
])
def test_incompatible_dimensions_calendar_guesses_and_converted_bounds_do_not_apply(words):
    result=read_thesis(words)
    assert not [cue for cue in result['cues'] if cue['kind']=='setting']
    assert result['unsupported'], words
    assert not [cue for cue in read_thesis(words)['cues'] if cue['kind']=='setting']


@pytest.mark.parametrize('words,metric,low,high',[
    ('highest peak 20000 ft','highest_peak_m',5486.4,6705.6),
    ('highest peak = 20,000 ft','highest_peak_m',6096,6096),
    ('highest peak 16000 ft to 6 km','highest_peak_m',4876.8,6000),
    ('highest peak 6 km ± 1000 feet','highest_peak_m',5695.2,6304.8),
    ('highest peak 20000 ± 1000 ft','highest_peak_m',5791.2,6400.8),
    ('trench elevation -30000 to -20000 feet','deepest_trench_m',-9144,-6096),
    ('land area 40 to 50 million square miles','land_area_mkm2',103.59952441344,129.4994055168),
    ('land area 100,000,000 km²','land_area_mkm2',90,110),
    ('continent separation 0.5 to 1 rad','primary_separation_deg',math.degrees(.5),math.degrees(1)),
    ('land 20 percent to 40%','land_fraction',.2,.4),
])
def test_measured_checks_share_the_conversion_rules_and_normalised_units(words,metric,low,high):
    request=parse_request(words)
    assert request and request['metric']==metric
    assert (request['min'],request['max'])==pytest.approx((low,high))
    brief=starter_brief();brief['must_have']=[request]
    check=next(row for row in evaluate_brief_contract(brief,{metric:(low+high)/2})['checks'] if row['label']==words)
    assert check['passed']


@pytest.mark.parametrize('words',['highest peak 5 km to 20 hours','highest peak 5 ft ± -1 m',
    'land 20 to 40 ft','2.5 islands','continent separation 1 hour',
    'land area 10 acres','highest peak 1e20 feet','highest peak 8.000 m','highest peak 8.000 to 9.000 m'])
def test_measurement_units_stay_complete_and_unambiguous(words):
    assert parse_request(words) is None


def test_native_unit_labels_are_discoverable_and_conversion_rejects_unknown_units():
    rows=vocabulary()['numbers']
    assert 'feet' in next(row['reads_as'] for row in rows if row['sets']=='max_orogeny_m')
    assert '°F' in next(row['reads_as'] for row in rows if row['sets']=='equator_sst_c')
    assert '800 to 40,000 km' in next(row['reads_as'] for row in rows if row['sets']=='radius_km')
    assert set(UNITS)>={'m','km','km²','M km²','°C','°C/km','m/s','bar'}
    with pytest.raises(ValueError): convert(4,'months','days')

