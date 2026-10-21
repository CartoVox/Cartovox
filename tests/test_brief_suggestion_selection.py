"""A selected batch is exact, ordered, current and safe to retry."""
import shutil

import pytest

from test_world_recipe_module import _run

pytestmark=pytest.mark.skipif(not shutil.which('node'),reason='node is required')


def test_cue_identity_ignores_presentation_and_object_order_but_keeps_values():
    result=_run("""
      const cue={kind:'setting',field:'settings.a+b',value:{a:1,b:2},evidence:'first',label:'One'};
      const same={...cue,value:{b:2,a:1},evidence:'later',label:'Two',agrees:true};
      process.stdout.write(JSON.stringify({same:briefModule.cueKey(cue)===briefModule.cueKey(same),
        changed:briefModule.cueKey(cue)!==briefModule.cueKey({...same,value:{a:1,b:3}})}));
    """)
    assert result==dict(same=True,changed=True)


def test_selecting_one_group_applies_only_that_group_and_counts_successes():
    result=_run("""
      const cues=[
        {kind:'brief',field:'geology.age',value:'young',control:'brief-geology-age',label:'Young',agrees:false},
        {kind:'setting',field:'settings.day_length_hours',value:{day_length_hours:30},label:'Day',agrees:false},
        {kind:'setting',field:'settings.soil_profile_depth_m',value:{soil_profile_depth_m:2},label:'Soil',agrees:false}];
      const applied=[];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues})}),
        applySettings:async values=>{applied.push(values);return Object.keys(values);}});
      controller.init();await controller.readThesis();controller.selectCues('setting');
      const count=await controller.applySelectedCues();
      const again=await controller.applySelectedCues();
      controller.dispose();process.stdout.write(JSON.stringify({count,again,applied,age:node('brief-geology-age').value}));
    """)
    assert result['count']==2 and result['again']==0
    assert result['applied']==[{'day_length_hours':30},{'soil_profile_depth_m':2}]
    assert result['age']!='young'


def test_changed_or_agreeing_suggestions_lose_selection_after_a_fresh_reading():
    result=_run("""
      let cues=[
        {kind:'setting',field:'settings.a',value:{a:1},label:'A',agrees:false},
        {kind:'setting',field:'settings.b+c',value:{b:2,c:3},label:'B',agrees:false},
        {kind:'setting',field:'settings.d',value:{d:4},label:'D',agrees:false}];
      const applied=[];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues})}),applySettings:async values=>{applied.push(values);}});
      controller.init();await controller.readThesis();controller.selectCues();
      cues=[{...cues[0],value:{a:5}},{...cues[1],value:{c:3,b:2}},{...cues[2],agrees:true}];
      await controller.readThesis();const count=await controller.applySelectedCues();
      controller.dispose();process.stdout.write(JSON.stringify({applied,count}));
    """)
    assert result=={'applied':[{'c':3,'b':2}],'count':1}


def test_clearing_selection_preserves_pending_individual_and_apply_all_actions():
    result=_run("""
      const cue={kind:'setting',field:'settings.a',value:{a:1},label:'A',agrees:false};
      let applications=0;
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues:[cue]})}),applySettings:async()=>{applications++;}});
      controller.init();await controller.readThesis();controller.selectCues();controller.selectCues(null,false);
      const none=await controller.applySelectedCues();
      const one=await controller.applyCue('settings.a');const all=await controller.applyAllCues();
      controller.dispose();process.stdout.write(JSON.stringify({none,one,all,applications}));
    """)
    assert result==dict(none=0,one=True,all=1,applications=2)


def test_selected_batches_run_baselines_first_and_keep_declined_choices_for_retry():
    result=_run("""
      const cues=[
        {kind:'setting',field:'settings.a',value:{a:1},label:'A',agrees:false},
        {kind:'brief',field:'topology.archetype',value:'inland_sea',label:'Shape',agrees:false},
        {kind:'planet',field:'planet.profile',value:'macrotidal',label:'Planet',agrees:false}];
      const order=[];let accept=false;
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues})}),
        applyArchetype:async()=>{order.push('shape');return accept;},
        applyPlanetProfile:async()=>{order.push('planet');return false;},
        applySettings:async()=>{order.push('setting');}});
      controller.init();await controller.readThesis();controller.selectCues();
      const first=await controller.applySelectedCues();accept=true;
      const retry=await controller.applySelectedCues();controller.dispose();
      process.stdout.write(JSON.stringify({order,first,retry}));
    """)
    assert result==dict(order=['shape','planet','setting','shape','planet'],first=1,retry=1)


def test_overlapping_batches_do_not_apply_twice_and_failed_settings_can_retry():
    result=_run("""
      let release,fail=true;const applied=[];
      const cues=[{kind:'setting',field:'settings.a',value:{a:1},label:'A',agrees:false},
        {kind:'setting',field:'settings.b',value:{b:2},label:'B',agrees:false}];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues})}),applySettings:async values=>{
          applied.push(values);if(fail) {await new Promise(resolve=>{release=resolve;});return [];}
        }});
      controller.init();await controller.readThesis();controller.selectCues();
      const pending=controller.applySelectedCues();await new Promise(resolve=>setTimeout(resolve,0));
      const parallel=await controller.applySelectedCues();fail=false;release();
      const first=await pending;const retry=await controller.applySelectedCues();
      controller.dispose();process.stdout.write(JSON.stringify({parallel,first,retry,applied}));
    """)
    assert result['parallel']==0 and result['first']==1 and result['retry']==1
    assert result['applied']==[{'a':1},{'b':2},{'a':1}]
