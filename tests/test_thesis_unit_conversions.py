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
    ('soil depth 8 feet','soil_profile_depth_m',2.4384),
    ('soil depth 200 cm','soil_profile_depth_m',2),
    ('soil depth 40 inches','soil_profile_depth_m',1.016),
    ('trench depth 30000 ft','trench_depth_m',-9144),
    ('day length 1800 minutes','day_length_hours',30),
    ('day length 86400 seconds','day_length_hours',24),
    ('year length 60 weeks','year_length_days',420),
    ('air pressure 101325 Pa','surface_pressure_bar',1.01325),
    ('air pressure 101.325 kPa','surface_pressure_bar',1.01325),
    ('air pressure 1 atm','surface_pressure_bar',1.01325),
    ('air pressure 14.6959487755 psi','surface_pressure_bar',1.01325),
    ('gravity 1 g','gravity',9.80665),
    ('ocean salinity 3.5%','ocean_salinity_ppt',35),
    ('orbital distance 149597870.7 km','orbital_distance_au',1),
    ('equatorial sea temperature 86 °F','equator_sst_c',30),
    ('polar sea temperature 261.15 K','polar_sst_c',-12),
    ('greenhouse warming 9 degrees Fahrenheit','atmospheric_greenhouse_c',5),
    ('maximum seasonal swing 54 °F','max_seasonal_swing_c',30),
    ('ice age cooling 9 kelvins','glacial_max_cooling_c',9),
    ('moon inclination 0.2 radians','moon_inclination_deg',math.degrees(.2)),
    ('global annual rainfall 40 inches/year','global_mean_precip_mm',1016),
    ('lake seepage 12 cm/year','lake_seepage_mm_yr',120),
    ('river drainage threshold 5000 square miles','river_threshold_km2',12949.94055168),
    ('substantial lake area threshold 800000 hectares','lake_min_area_km2',8000),
    ('drainage age 40000 kyr','landscape_erosional_age_myr',40),
    ('stellar irradiance 1.4 kW/m²','solar_constant',1400),
    ('temperature lapse rate 17.3809152 °F/mile','lapse_rate_c_per_km',6),
    ('maximum wind speed 50 mph','max_wind_ms',22.352),
    ('maximum wind speed 72 km/h','max_wind_ms',20),
    ('maximum wind speed 20 knots','max_wind_ms',20*1852/3600),
    ('minimum mean river flow 1000 L/s','river_min_mean_discharge_m3s',1),
    ('minimum peak river flow 100 cfs','river_min_peak_discharge_m3s',100*.3048**3),
    ('perennial river minimum flow 2 cubic metres per second','river_perennial_min_discharge_m3s',2),
    ('coastal land rise 100 feet per mile','coastal_rise_m_per_km',100*.3048/1.609344),
    ('active nearshore depth gradient 50 m/km','active_nearshore_depth_m_per_km',50),
    ('snowmelt base temperature 32 °F','snowmelt_base_temperature_c',0),
])
def test_input_units_convert_before_bounds_and_do_not_mutate_the_brief(words,field,value):
    brief=starter_brief();original=copy.deepcopy(brief)
    result=read_thesis(words,brief)
    found=[cue['value'][field] for cue in result['cues'] if cue['kind']=='setting' and field in cue['value']]
    assert found==pytest.approx([value]),(words,result)
    assert brief==original


@pytest.mark.parametrize('words',[
    'soil depth 500 feet','day length 1 week','year length 1 year',
    'planet radius 5000 m/s','soil depth 3 m per second','soil depth 3 m^2',
    'equatorial sea temperature 7 °C/km','air pressure 999999 psi',
    'moon inclination 8 radians','maximum wind speed 1 m/s²',
    'minimum mean river flow 2 m/s','minimum mean river flow 2 m³/s²',
    'minimum peak river flow 2 L/s per year','coastal land rise 10 m/km²',
    'perennial river minimum flow -1 cfs','coastal land rise 1000 feet per mile',
])
def test_incompatible_dimensions_calendar_guesses_and_converted_bounds_do_not_apply(words):
    assert not [cue for cue in read_thesis(words)['cues'] if cue['kind']=='setting']


@pytest.mark.parametrize('words,metric,low,high',[
    ('highest peak 20000 ft','highest_peak_m',6096,6096),
    ('highest peak 16000 ft to 6 km','highest_peak_m',4876.8,6000),
    ('highest peak 6 km ± 1000 feet','highest_peak_m',5695.2,6304.8),
    ('highest peak 20000 ± 1000 ft','highest_peak_m',5791.2,6400.8),
    ('trench elevation -30000 to -20000 feet','deepest_trench_m',-9144,-6096),
    ('land area 40 to 50 million square miles','land_area_mkm2',103.59952441344,129.4994055168),
    ('land area 100000000 km²','land_area_mkm2',100,100),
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
    'land area 10 acres','highest peak 1e20 feet'])
def test_measurement_units_stay_complete_and_unambiguous(words):
    assert parse_request(words) is None


def test_native_unit_labels_are_discoverable_and_conversion_rejects_unknown_units():
    rows=vocabulary()['numbers']
    assert 'feet' in next(row['reads_as'] for row in rows if row['sets']=='soil_profile_depth_m')
    assert '°F' in next(row['reads_as'] for row in rows if row['sets']=='equator_sst_c')
    assert set(UNITS)>={'m','km','km²','M km²','°C','°C/km','m/s','bar'}
    with pytest.raises(ValueError): convert(4,'months','days')
