"""Explicit switches own their words and require the same reviewed Apply."""
import copy

import pytest

from world.brief import read_thesis, starter_brief, vocabulary
from world.config import CONFIG, config_schema
from world.thesis_switches import MODES, SWITCHES, matches


@pytest.mark.parametrize('words,field,value',[
    ('foundation image interpretation land water','terrain_image_mode','land-water'),
    ('foundation image interpretation transparent mask','terrain_image_mode','transparent-mask'),
    ('foundation image interpretation colour map','terrain_image_mode','colour-map'),
    ('foundation ground treatment as supplied','terrain_ground','as_supplied'),
    ('continental contact out of contact','continent_contact','out_of_contact'),
    ('name family relationship one family','name_family_relation','one_family'),
    ('name family relationship related cluster','name_family_relation','related_cluster'),
    ('language family relationship varied world','name_family_relation','varied_world'),
])
def test_readable_enum_separators_resolve_to_the_existing_saved_choice(words,field,value):
    assert [cue['value'] for cue in read_thesis(words)['cues']]==[{field:value}]


@pytest.mark.parametrize('words',['maybe foundation ground treatment as supplied',
    'foundation image interpretation land water or heightfield',
    'foundation image interpretation colour map and transparent mask',
    'name family relationship one family and varied world',
    'name family relationship related_cluster or one_family','not magic system source divine',
    'atlas memory guard off or on'])
def test_new_named_modes_do_not_guess_from_uncertain_or_competing_inputs(words):
    assert not matches(words)[0] and not read_thesis(words)['cues']


@pytest.mark.parametrize('field,names', SWITCHES)
def test_switch_forms_propose_only_the_named_visible_control(field,names):
    visible={item['name'] for group in config_schema(CONFIG) for item in group['fields']}
    assert field in visible or field=='generate_city_maps'
    for name in names:
        for phrase,value in [(f'{name} on',True),(f'{name} off',False),
                (f'enable {name}',True),(f'disable {name}',False),
                (f'turn on {name}',True),(f'turn off {name}',False),
                (f'{name} is enabled',True),(f'{name}: disabled',False)]:
            brief=starter_brief();before=copy.deepcopy(brief)
            result=read_thesis(phrase,brief)
            assert brief==before
            assert [cue['value'] for cue in result['cues']]==[{field:value}],(phrase,result)
            assert not result['places']['proposals']
            assert not result['places']['leftovers']
            assert read_thesis(phrase,settings={field:value},output_options={'city_maps':value})['cues'][0]['agrees']


@pytest.mark.parametrize('field,names,values',MODES)
def test_explicit_modes_do_not_replace_the_planet_or_other_settings(field,names,values):
    for name in names:
        for value in values:
            result=read_thesis(f'{name} {value}')
            assert [cue['value'] for cue in result['cues']]==[{field:value}]


@pytest.mark.parametrize('words',['maybe glaciation off','do not disable tides',
    'not fantasy regions on','perhaps rotation direction retrograde',
    'tides off or on','frost themes on and off'])
def test_uncertain_switches_do_not_fall_back_to_fuzzy_proposals(words):
    hits,claims=matches(words)
    assert not hits and claims
    assert read_thesis(words)['cues']==[]


@pytest.mark.parametrize('words',['settlement generation none and full','realm source authored or generated',
    'maybe generated lore none','not drawn roads off'])
def test_new_mode_choices_remain_review_only_and_ambiguous_words_do_not_apply(words):
    assert not matches(words)[0] and read_thesis(words)['cues']==[]


def test_new_enum_words_do_not_capture_unrelated_conjuncts_after_switches():
    for words,field in [('tides off and full moon','tides_enabled'),
                        ('authored roads off and full settlements','drawn_roads')]:
        settings={key:value for cue in read_thesis(words)['cues'] if cue['kind']=='setting'
                  for key,value in cue['value'].items()}
        assert settings=={field:False}


def test_explicit_switch_scope_keeps_separate_descriptive_requests():
    result=read_thesis('volcanic themes off, warm climate, glaciation off, mountains in the north')
    values={key:value for cue in result['cues'] if cue['kind']=='setting' for key,value in cue['value'].items()}
    assert values=={'theme_volcanic':False,'glaciation_enabled':False}
    assert any(cue['field']=='climate.temperature' and cue['value']=='warm' for cue in result['cues'])
    assert len(result['places']['proposals'])==1


def test_conflicting_explicit_switches_are_reported_and_catalog_examples_work():
    result=read_thesis('tides off, tides on')
    assert result['cues'][0]['value']=={'tides_enabled':False}
    assert any(not row['same'] for row in result['echoes'])
    rows=vocabulary()['switches']
    assert len(rows)==len(SWITCHES)+len(MODES)
    for row in rows:
        for phrase in row['phrases']:
            assert any(row['sets'] in cue['value'] for cue in read_thesis(phrase)['cues']),phrase


@pytest.mark.parametrize('words',['maybe automatic foundation waterline off',
    'foundation land heights guide or picture','foundation seafloor heights generated and guide',
    'do not disable automatic map centering'])
def test_foundation_modes_do_not_guess_from_uncertain_or_competing_choices(words):
    assert not matches(words)[0] and read_thesis(words)['cues']==[]


def test_manual_foundation_threshold_and_guidance_are_separate_reviewed_controls():
    result=read_thesis('automatic foundation waterline off, foundation water threshold 45%, '
        'foundation land heights guide, foundation guidance strength 70%')
    settings={key:value for cue in result['cues'] for key,value in cue['value'].items()}
    assert settings.pop('terrain_land_heights')=='guide'
    assert settings.pop('terrain_sea_level_auto') is False
    assert settings==pytest.approx(dict(terrain_sea_level_fraction=.45,terrain_guide_strength=.7))
