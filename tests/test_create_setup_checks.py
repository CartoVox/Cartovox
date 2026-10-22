"""Coupled-setting guidance uses effective values and never mutates author inputs."""
from dataclasses import asdict,replace
import copy

import pytest

from world.config import CONFIG,config_schema
from world.create_setup_checks import review
from world.brief import read_thesis,starter_brief
from tests.test_world_brief_module import _run,NODE


CASES=[
    ({'plate_speed_min':5,'plate_speed_max':1},[],{'plate_speed_min':.5},'plate_motion_order'),
    ({'slope_depth_m':-50},[],{'slope_depth_m':-1600},'ocean_profile_order'),
    ({'climate_samples_per_year':6},[],{'climate_samples_per_year':8},'climate_sample_groups'),
    ({'terrain_sea_level_auto':True},['terrain_sea_level_fraction'],{'terrain_sea_level_auto':False},'automatic_waterline'),
    ({'terrain_land_heights':'auto','terrain_sea_floor':'auto'},['terrain_guide_strength'],{'terrain_land_heights':'guide'},'foundation_guide_mode'),
    ({'fantasy_enabled':False},['n_themes'],{'fantasy_enabled':True},'fantasy_disabled'),
    ({'tides_enabled':False},['moon_distance_km'],{'tides_enabled':True},'tides_disabled'),
    ({'atlas_memory_guard':False},['atlas_memory_guard'],{'atlas_memory_guard':True},'atlas_memory_guard'),
]


@pytest.mark.parametrize('values,authored,fix,code',CASES)
def test_current_conflicts_are_explained_and_pending_fixes_are_identified(values,authored,fix,code):
    cfg=replace(CONFIG,**values);before=asdict(cfg);original=copy.deepcopy(fix)
    rows=review(cfg,authored,fix)
    row=next(row for row in rows if row['code']==code)
    assert row['scope']=='current' and row['resolved_by_suggestions']
    assert asdict(cfg)==before and fix==original
    assert code not in {row['code'] for row in review(replace(cfg,**fix),authored)}


@pytest.mark.parametrize('values,authored,_fix,code',CASES)
def test_checks_link_only_to_real_visible_settings(values,authored,_fix,code):
    visible={f['name'] for group in config_schema(CONFIG) for f in group['fields']}
    row=next(row for row in review(replace(CONFIG,**values),authored) if row['code']==code)
    assert row['fields'] and set(row['fields'])<=visible and row['message']
    assert row['level'] in ('info','warning')


def test_default_settings_do_not_raise_inactive_dependency_messages():
    assert review(CONFIG)==[]


def test_advanced_proposals_are_checked_before_apply_without_claiming_planet_proposals_are_applied():
    brief=starter_brief();before=copy.deepcopy(brief)
    result=read_thesis('tides off, moon mass 2 lunar masses',brief)
    row=next(row for row in result['setup_checks'] if row['code']=='tides_disabled')
    assert row['scope']=='proposed' and brief==before
    assert not read_thesis('moon mass 2 lunar masses',brief)['setup_checks']
    assert read_thesis('',brief,settings={'plate_speed_min':5,'plate_speed_max':1})['setup_checks'][0]['scope']=='current'


def test_derived_brief_values_are_used_and_inactive_drafts_are_quiet_without_authored_fields():
    assert not review(replace(CONFIG,terrain_sea_level_auto=True))
    rows=read_thesis('',settings={'terrain_guide_strength':.7})['setup_checks']
    assert [(row['code'],row['scope'],row['resolved_by_suggestions']) for row in rows]==[
        ('foundation_guide_mode','current',False)]
    rows=read_thesis('foundation land heights guide',settings={'terrain_guide_strength':.7})['setup_checks']
    assert [(row['code'],row['resolved_by_suggestions']) for row in rows]==[('foundation_guide_mode',True)]


@pytest.mark.skipif(not NODE,reason='Node exercises the rendered local module')
def test_check_markup_translates_escapes_and_omits_unavailable_targets():
    result=_run("""
      const tools=require('./web/brief-review-tools.js');
      const raw=[{code:'<script>',message:'<b>Private & text</b>',fields:['bad"><input'],scope:'proposed'},
        {code:'safe',message:'Safe',fields:['plate_speed_min'],scope:'current',resolved_by_suggestions:true}];
      const before=JSON.stringify(raw);globalThis.AtlasInterfaceLanguage={t:key=>'Translated '+key};
      const html=tools.setupMarkup(raw);
      process.stdout.write(JSON.stringify({html,unchanged:JSON.stringify(raw)===before,empty:tools.setupMarkup(null)}));
    """)
    assert result['unchanged'] and not result['empty']
    assert '<script>' not in result['html'] and '&lt;script&gt;' in result['html']
    assert 'data-setup-review-setting="plate_speed_min"' in result['html']
    assert result['html'].count('data-setup-review-setting=')==1
    assert 'Translated With pending Advanced suggestions' in result['html']


@pytest.mark.skipif(not NODE,reason='Node exercises the real brief renderer')
def test_current_setup_checks_are_visible_even_without_written_prose():
    result=_run("""
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      const state={activePreset:'balanced',activeBrief:{thesis:''} };
      const data={strength:'empty',cues:[],setup_checks:[{code:'plate_motion_order',scope:'current',
        message:'Check both motion rates.',fields:['plate_speed_min']} ]};
      const controller=worldBrief.create({document,state,fetch:async()=>({ok:true,json:async()=>data})});
      controller.init();controller.readThesis().then(()=>process.stdout.write(JSON.stringify(controls['brief-thesis-reading'].innerHTML)));
    """)
    assert 'data-setup-check="plate_motion_order"' in result
