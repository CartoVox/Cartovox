"""Applying intent must not race a newer or failed description reading."""
import shutil

import pytest

from test_world_recipe_module import _run

pytestmark=pytest.mark.skipif(not shutil.which('node'),reason='node is required')


@pytest.mark.parametrize('action', ['applySelectedCues()', "applyCue('settings.a')"])
def test_an_inflight_reading_refreshes_before_either_apply_path(action):
    result=_run("""
      const cue=value=>({kind:'setting',field:'settings.a',value:{a:value},label:'A',agrees:false});
      let requests=0,release;const applied=[];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>{
          requests++;
          if(requests===2) return new Promise(resolve=>{release=()=>resolve({ok:true,json:async()=>({cues:[cue(99)]})});});
          return {ok:true,json:async()=>({cues:[cue(requests===1?1:2)]})};
        },applySettings:async values=>{applied.push(values);}});
      controller.init();await controller.readThesis();controller.selectCues();
      const older=controller.readThesis();const pending=controller.readingPending();
      const count=await controller.ACTION;
      release();await older;
      const current=controller.unappliedCues()[0].value.a;
      const after=controller.readingPending();controller.dispose();
      process.stdout.write(JSON.stringify({count,applied,current,pending,after}));
    """.replace('ACTION',action))
    assert result['count'] in (0,False) and not result['applied']
    assert result['current']==2 and result['pending'] is True and result['after'] is False


def test_a_failed_refresh_does_not_apply_an_old_selected_suggestion():
    result=_run("""
      let requests=0,applications=0;
      const cue={kind:'setting',field:'settings.a',value:{a:1},label:'A',agrees:false};
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>++requests===1?{ok:true,json:async()=>({cues:[cue]})}
          :{ok:false,json:async()=>({error:'unavailable'})},
        applySettings:async()=>{applications++;}});
      controller.init();await controller.readThesis();controller.selectCues();controller.refreshReading();
      const count=await controller.applySelectedCues();
      const html=node('brief-thesis-reading').innerHTML;
      const pending=controller.unappliedCues();controller.dispose();
      process.stdout.write(JSON.stringify({count,applications,pending,html}));
    """)
    assert result['count']==0 and result['applications']==0 and result['pending']==[]
    assert 'Retry search checks' in result['html']


def test_a_throwing_batch_releases_its_guard_and_retries_only_the_unfinished_choice():
    result=_run("""
      let fail=true,caught=false;const applied=[];
      const cues=['a','b'].map(field=>({kind:'setting',field:'settings.'+field,
        value:{[field]:1},label:field,agrees:false}));
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues})}),applySettings:async values=>{
          const field=Object.keys(values)[0];applied.push(field);
          if(field==='b' && fail) throw new Error('temporary failure');
        }});
      controller.init();await controller.readThesis();controller.selectCues();
      try {await controller.applySelectedCues();} catch(error) {caught=error.message==='temporary failure';}
      fail=false;const retried=await controller.applySelectedCues();controller.dispose();
      process.stdout.write(JSON.stringify({caught,retried,applied}));
    """)
    assert result==dict(caught=True,retried=1,applied=['a','b','b'])
