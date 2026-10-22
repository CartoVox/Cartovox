"""Exact instructions propose visible settings without mutating author inputs."""
import copy

import pytest

from world.brief import read_thesis, starter_brief, vocabulary
from world.config import CONFIG, config_schema
from world.thesis_numbers import SPECS, matches


def test_story_magic_border_and_atlas_values_keep_native_units_and_scope():
    result=read_thesis('story generation seed -1, magic theme count 4, place of power radius 100 miles, '
        'maximum leyline length 8000 km, authored border hold 80%, maximum continental atlas plates 0, '
        'maximum regional atlas plates 8, painted stamp variants 8')
    values={key:value for row in result['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values==dict(story_seed=-1,n_themes=4,power_radius_km=pytest.approx(160.9344),leyline_max_km=8000,
        drawn_realm_hold=.8,plate_max_continents=0,plate_max_regions=8,brush_variants=8)
    assert not result['places']['proposals']


@pytest.mark.parametrize('words',['story generation seed -2','story generation seed 2147483648',
    'magic theme count 0','magic theme count 7','magic theme count 3.5','place of power radius 0 km',
    'maximum leyline length 40001 km','authored border hold 101%','maximum continental atlas plates 41',
    'maximum regional atlas plates 2.5','painted stamp variants 0','painted stamp variants 33'])
def test_story_magic_border_and_atlas_invalid_values_are_not_proposed(words):
    assert not matches(words)[0] and matches(words)[1]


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


@pytest.mark.parametrize('field,names,unit,example',SPECS[100:])
def test_extended_aliases_are_exact_reviewed_and_do_not_consume_ranges(field,names,unit,example):
    for alias in names:
        words=example.replace(names[0],alias)
        hits,notes,claims=matches(words)
        assert len(hits)==1 and field in hits[0][1][1],(words,hits,notes)
    assert not matches('perhaps '+example)[0]
    assert not matches(example+' or 99')[0]


def test_temperature_differences_and_fraction_units_keep_model_meaning():
    reading=read_thesis('ice albedo cooling 10.8 °F, ice sheet summer tolerance 3.6 °F, '
        'ocean current temperature influence 14.4 °F, ocean seasonal swing share 25%, '
        'land rainfall recycling 65%, storm track wandering speed 10 knots, volcanic island radius 50 miles')
    values={key:value for row in reading['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values==pytest.approx(dict(ice_albedo_cooling_c=6,ice_sheet_hold_c=2,current_sst_gain=8,
        ocean_thermal_damping=.25,land_recycle=.65,storm_wander_ms=10*1852/3600,hotspot_island_km=80.4672))


@pytest.mark.parametrize('words',['land rainfall recycling 120%','ocean seasonal swing share -1%',
    'sinking air rain suppression 110%','latitude temperature exponent 0','volcanic island radius 0 km',
    'pressure smoothing distance 0 km','storm moisture transport distance -1 km',
    'heat transport passes 1.5','sea temperature advection passes 2001',
    'ice sheet summer tolerance 16 °C','ocean current temperature influence -1 °C'])
def test_extra_climate_and_terrain_instructions_reject_invalid_values(words):
    hits,notes,claims=matches(words)
    assert not hits and notes and claims


@pytest.mark.parametrize('words,expected',[
    ('volcanic island radius 1200 km',{'hotspot_island_km':1200}),
    ('interior basin radius 1200 km',{'interior_basin_km':1200}),
    ('volcanic island radius 1200 km, planet radius 7000 km',{'hotspot_island_km':1200,'radius_km':7000}),
    ('volcanic island radius 0 km',{}),
    ('perhaps volcanic island radius 1200 km',{}),
    ('no interior basin radius 1200 km',{}),
    ('volcanic island radius 1000 km or 1200 km',{}),
])
def test_explicit_feature_radii_own_numbers_and_do_not_request_global_geology(words,expected):
    result=read_thesis(words)
    assert not [cue for cue in result['cues'] if cue['kind']!='setting']
    values={field:value for cue in result['cues'] for field,value in cue['value'].items()}
    assert values==expected


def test_routes_settlement_priorities_and_groundwater_keep_native_units_and_scope():
    result=read_thesis('maximum road link distance 2000 miles, maximum port coast distance 50 miles, '
        'freshwater settlement weight 0.3, maximum delta water depth 1000 ft, '
        'maximum delta slope 0.2%, groundwater drainage rate 1.2 per year, '
        'major river drainage threshold 100000 square miles')
    values={key:value for row in result['cues'] if row['kind']=='setting' for key,value in row['value'].items()}
    assert values==pytest.approx(dict(road_max_link_km=3218.688,port_max_coast_km=80.4672,
        w_water=.3,delta_max_depth_m=-304.8,delta_max_slope=.002,
        groundwater_recession_per_year=1.2,major_river_threshold_km2=258998.8110336))


@pytest.mark.parametrize('words',['groundwater drainage rate 0 per year','groundwater drainage rate 2 per day',
    'maximum delta slope 101%','minimum basin elongation 0.5','maximum basin elongation 9',
    'freshwater settlement weight -1','maximum road link distance -1 km'])
def test_invalid_routing_hydrology_and_priority_values_do_not_apply(words):
    assert not matches(words)[0]


@pytest.mark.parametrize('source',['1.51/year','1.51/yr','1.51 1/year','1.51 1/yr',
    '1.51 per year','1.51 yr^-1','1.51 year^-1','1.51 / year'])
def test_annual_rate_notation_keeps_every_decimal_digit(source):
    hits,notes,claims=matches('groundwater drainage rate '+source)
    assert len(hits)==1 and not notes
    assert hits[0][1][1]=={'groundwater_recession_per_year':1.51}


@pytest.mark.parametrize('words,field,value',[
    ('treeline latitude falloff 200 feet per degree','treeline_fall_m_per_deg',60.96),
    ('minimum reef temperature 77 °F','reef_min_temp_c',25),
    ('temperate rainforest threshold 70 inches/year','temperate_rain_mm',1778),
])
def test_new_biome_vocabulary_converts_before_review(words,field,value):
    from world.brief import read_thesis
    result=read_thesis(words)
    assert [cue['value'][field] for cue in result['cues'] if cue['kind']=='setting' and field in cue['value']]==pytest.approx([value])


@pytest.mark.parametrize('words',['treeline latitude falloff 600 m/degree','minimum reef temperature 200 °C',
    'continental lobe taper 0','continental gulf frequency -1','continental shape variability 3',
    'volcanic relief strength 10','basin outline irregularity 5','ocean ridge influence width 0 km',
    'tropical wetness floor -1 mm/year','treeline latitude falloff 60 m/km'])
def test_invalid_biome_and_terrain_instructions_do_not_apply(words):
    assert not matches(words)[0]


@pytest.mark.parametrize('unit',['m/degree','m/deg','m/°','metres per degree'])
def test_treeline_gradient_notations_keep_native_height_per_latitude(unit):
    hits,notes,claims=matches('treeline latitude falloff 60 '+unit)
    assert len(hits)==1 and not notes and hits[0][1][1]=={'treeline_fall_m_per_deg':60}


@pytest.mark.parametrize('words,expected',[
    ('foundation water threshold 45%',{'terrain_sea_level_fraction':.45}),
    ('foundation guidance strength 70%',{'terrain_guide_strength':.7}),
    ('foundation maximum ocean depth 9 km',{'terrain_ocean_depth_m':9000}),
    ('village label density 60%',{'atlas_village_label_density':.6}),
    ('maximum atlas dimension 10000 pixels',{'plate_max_dimension':10000}),
    ('atlas coast stroke width 1.5 px',{'atlas_coast_weight_px':1.5}),
])
def test_foundation_and_output_units_keep_native_meaning(words,expected):
    result=read_thesis(words)
    assert {k:v for row in result['cues'] if row['kind']=='setting' for k,v in row['value'].items()}==pytest.approx(expected)


@pytest.mark.parametrize('words',['foundation water threshold 100%','foundation guidance strength 110%',
    'foundation maximum ocean depth -9000 m','painted climate steering 2',
    'terrain noise octaves 2.5','terrain noise persistence 1.5','terrain noise lacunarity 0.5',
    'atlas supersampling 5','maximum atlas dimension 10000 km','maximum atlas dimension 1200.5 px',
    'atlas coast stroke width 0 px','data map detail multiplier 0'])
def test_invalid_foundation_noise_and_atlas_instructions_stay_unapplied(words):
    assert not matches(words)[0]


@pytest.mark.parametrize('unit',['degrees/Myr','deg/Myr','°/Myr','degrees per million years'])
def test_plate_motion_uses_native_angular_rates(unit):
    hits,notes,claims=matches('minimum plate motion rate 0.8 '+unit)
    assert len(hits)==1 and not notes and hits[0][1][1]=={'plate_speed_min':.8}


@pytest.mark.parametrize('words,expected',[
    ('abyssal floor elevation -6 km',{'abyssal_floor_m':-6000}),
    ('inner shelf floor elevation -200 feet',{'shelf_depth_inner_m':-60.96}),
    ('world atlas width 5000 px',{'plate_width_world':5000}),
    ('atlas memory allowance 60%',{'atlas_memory_headroom':.6}),
])
def test_ocean_profiles_and_render_inputs_keep_signed_and_native_units(words,expected):
    values={key:value for cue in read_thesis(words)['cues'] if cue['kind']=='setting' for key,value in cue['value'].items()}
    assert values==pytest.approx(expected)


@pytest.mark.parametrize('words',['minimum plate motion rate -1 °/Myr','minimum plate motion rate 1 km/Myr',
    'abyssal floor elevation 6000 m','inner shelf floor elevation 100 m','outer continental shelf width -5 km',
    'hillshade light azimuth 361 degrees','graticule spacing 2.5 degrees','world atlas width 500 pixels',
    'atlas memory allowance 99%','offshore coast stroke count 2.5','atlas coast detail 101%'])
def test_invalid_ocean_profile_and_output_instructions_stay_unapplied(words):
    assert not matches(words)[0]
