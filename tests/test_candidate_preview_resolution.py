"""Tier changes and late responses cannot pair the displayed map with stale facts."""
import pytest

from test_generation_inputs_module import NODE, _run

pytestmark = pytest.mark.skipif(not NODE, reason='node is required')


def test_choose_cache_facts_and_late_responses_follow_the_selected_tier():
    result = _run(r"""
      (async()=>{
        const radio=node('tier'); radio.value='sketch';
        const handlers=new Map();
        document.querySelector=()=>radio;
        document.querySelectorAll=selector=>selector.includes('header-tier')?[radio]:[];
        const stage=document.getElementById('create-stage-build');
        stage.hidden=false;stage.getClientRects=()=>[{}];
        const memory=document.getElementById('header-memory-profile');
        for(const control of [radio,memory]){
          control.addEventListener=(type,fn)=>handlers.set(control.id,fn);
          control.removeEventListener=()=>handlers.delete(control.id);
        }
        const pending=[];const shown=[];
        const request=(url,options)=>new Promise(resolve=>pending.push({body:JSON.parse(options.body),resolve}));
        const answer=item=>item.resolve({ok:true,json:async()=>({
          thumbnail:'data:image/png;base64,'+item.body.width,
          stats:{width:item.body.width},metrics:{largest_land_share:item.body.width/10000}
        })});
        const settle=async test=>{
          for(let i=0;i<50&&!test();i++)await new Promise(resolve=>setImmediate(resolve));
          if(!test())throw Error('Preview did not reach the expected state');
        };
        const world={seed:9,preset:'balanced'};
        const state={candidateSelected:9,activePreset:'balanced'};
        const controller=view.create({document,Image,state,window:{},fetch:request,
          results:{findCandidate:()=>world},seedValue:()=>9,onSharp:row=>shown.push(row.data.stats.width)});
        controller.init();controller.syncChoose('candidate',world);
        await settle(()=>pending.length===1);
        radio.value='full';handlers.get('tier')();
        await new Promise(resolve=>setImmediate(resolve));
        answer(pending[0]);await settle(()=>pending.length===2);
        const afterLate=shown.slice();
        answer(pending[1]);await settle(()=>pending.length===3);
        const draftFacts=controller.detailFor(world);
        answer(pending[2]);await settle(()=>controller.detailFor(world)?.stats.width===1440);
        const fullFacts=controller.sharpFor(9).stats.width;
        radio.value='sketch';handlers.get('tier')();
        await settle(()=>controller.detailFor(world)?.stats.width===360);
        const cachedSketch=controller.sharpFor(9).stats.width;
        radio.value='quick';handlers.get('header-memory-profile')();
        await settle(()=>pending.length===4);
        answer(pending[3]);await settle(()=>pending.length===5);
        answer(pending[4]);await settle(()=>controller.detailFor(world)?.stats.width===720);
        controller.dispose();
        process.stdout.write(JSON.stringify({requests:pending.map(p=>p.body),afterLate,
          draftFacts,fullFacts,cachedSketch,handlers:handlers.size}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """)
    assert [row.get('tier') for row in result['requests']] == ['sketch', None, 'full', None, 'quick']
    assert result['afterLate'] == []
    assert result['draftFacts'] is None
    assert result['fullFacts'] == 1440 and result['cachedSketch'] == 360
    assert result['handlers'] == 0


def test_world_preview_rechecks_a_changed_tier_and_discards_the_old_response():
    result = _run(r"""
      (async()=>{
        const radio=node('tier');radio.value='full';
        let changed;
        radio.addEventListener=(type,fn)=>changed=fn;
        radio.removeEventListener=()=>changed=null;
        document.querySelector=()=>radio;
        document.querySelectorAll=()=>[radio];
        const pending=[];const state={};
        const request=(url,options)=>new Promise(resolve=>pending.push({body:JSON.parse(options.body),resolve}));
        const controller=preview.create({document,Image,state,fetch:request,elements:{},window:{}}).init();
        const original=controller.preview(991,'balanced');
        radio.value='sketch';changed();
        await new Promise(resolve=>setImmediate(resolve));
        const answer=(item,label)=>item.resolve({ok:true,json:async()=>({thumbnail:'data:image/png;base64,'+label,stats:{},metrics:{}})});
        answer(pending[1],'sketch');
        await new Promise(resolve=>setImmediate(resolve));
        answer(pending[0],'full');await original;
        const image=state.lastPreview.data.thumbnail;
        controller.cancel();radio.value='quick';changed();
        await new Promise(resolve=>setImmediate(resolve));
        controller.dispose();
        process.stdout.write(JSON.stringify({tiers:pending.map(p=>p.body.tier),image,disposed:changed===null}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """)
    assert result['tiers'] == ['full', 'sketch']
    assert result['image'].endswith('sketch') and result['disposed']


def test_seed_facts_only_reuse_a_world_preview_with_matching_inputs():
    from test_generation_inputs_module import WEB
    import json

    result = _run('const choice=require(' + json.dumps(str(WEB/'candidate-choice.js')) + r''');
      const radio=node('tier');radio.value='sketch';document.querySelector=()=>radio;
      const state={activePreset:'balanced',lastPreview:{seed:9,preset:'balanced',
        inputSignature:'current',data:{preview:{tier:'sketch'},story_affordances:['valid']}}};
      let signature='current',cached=null;
      const controller=choice.create({document,state,seedValue:()=>9,
        briefSignature:()=>signature,view:{sharpFor:()=>cached}});
      const read=()=>{controller.renderChoose();return document.getElementById('create-choose-stories').innerHTML;};
      const valid=read();
      radio.value='full';const tier=read();radio.value='sketch';
      state.activePreset='drowned';const preset=read();state.activePreset='balanced';
      signature='edited';const edited=read();signature='current';
      cached={story_affordances:['new detail']};const current=read();
      process.stdout.write(JSON.stringify({valid,tier,preset,edited,current}));
    ''')
    assert 'valid' in result['valid']
    assert result['tier'] == result['preset'] == result['edited'] == ''
    assert 'new detail' in result['current'] and 'valid' not in result['current']


def test_failed_final_pass_keeps_the_draft_and_retries_its_checks():
    result = _run(r"""
      (async()=>{
        const radio=node('tier');radio.value='full';document.querySelector=()=>radio;
        const stage=document.getElementById('create-stage-build');
        stage.hidden=false;stage.getClientRects=()=>[{}];
        let retry;
        document.getElementById('create-choose-preview-state').addEventListener=(type,fn)=>retry=fn;
        const widths=[];let fail=true;
        const world={seed:9,preset:'balanced'};
        const controller=view.create({document,Image,state:{activePreset:'balanced'},
          window:{},seedValue:()=>9,results:{findCandidate:()=>world},fetch:async(url,options)=>{
            const body=JSON.parse(options.body);widths.push(body.width);
            if(body.tier&&fail){fail=false;return{ok:false,json:async()=>({error:'interrupted'})};}
            return{ok:true,json:async()=>({thumbnail:'data:image/png;base64,'+body.width,stats:{},metrics:{}})};
          }}).init();
        const settle=async test=>{
          for(let i=0;i<50&&!test();i++)await new Promise(resolve=>setImmediate(resolve));
          if(!test())throw Error('Preview did not reach the expected state');
        };
        controller.syncChoose('candidate',world);
        await settle(()=>document.getElementById('create-choose').dataset.preview==='failed');
        const failed={facts:controller.detailFor(world),image:controller.previewImageFor(9),
          status:document.getElementById('create-choose-preview-state').textContent};
        retry({target:{closest:()=>true}});
        await settle(()=>controller.detailFor(world)!==null);
        controller.dispose();
        process.stdout.write(JSON.stringify({widths,failed}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """)
    assert result['widths'] == [480, 1440, 1440]
    assert result['failed']['facts'] is None
    assert result['failed']['image'].endswith('480')
    assert 'selected build detail' in result['failed']['status']
