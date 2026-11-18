"""Seed inputs validate before replacing cards and survive busy/reload boundaries."""
import json

import pytest

from tests.test_candidate_results_module import _run, NODE

pytestmark=pytest.mark.skipif(not NODE,reason='Node exercises the browser controllers')

SETUP="""
const seeds=require('./web/candidate-seeds.js');
for(const id of ['candidate-seed-source','candidate-stream-seed','candidate-seed-start',
  'candidate-seed-step','candidate-seed-list','candidate-seed-status','candidate-seed-use-last',
  'candidate-search-options','candidate-seed-options','candidate-search-depth',
  'candidate-seed-stream-fields','candidate-seed-sequential-fields','candidate-seed-list-fields']) controls[id]=node(id);
seeds.restore(document,null);
"""


@pytest.mark.parametrize('raw,expected',[
    ({'mode':'auto'},None),({'mode':'stream','seed':'0'},{'mode':'stream','seed':0}),
    ({'mode':'sequential','start':'2147483600','step':'2'},{'mode':'sequential','start':2147483600,'step':2}),
    ({'mode':'list','seeds':'0,42;0\n2147483647, '},{'mode':'list','seeds':[0,42,2147483647]})])
def test_source_reading_and_roundtrip(raw,expected):
    result=_run(SETUP+f"""
      seeds.restore(document,{json.dumps(raw)});
      const snapshot=seeds.snapshot(document);seeds.restore(document,snapshot);
      process.stdout.write(JSON.stringify(seeds.read(document)));
    """)
    assert result==expected


@pytest.mark.parametrize('raw',[{'mode':'list','seeds':'-1,2'},{'mode':'list','seeds':'1.5'},
    {'mode':'list','seeds':'1e3'}, {'mode':'list','seeds':'2 '*513},
    {'mode':'stream','seed':''},{'mode':'stream','seed':'2147483648'},
    {'mode':'sequential','start':'0','step':'0'}])
def test_invalid_source_keeps_existing_cards_and_does_not_fetch(raw):
    result=_run(SETUP+f"""
      const state={{candidateWorlds:[{{seed:42}}],candidateCuration:{{}},compareSeeds:new Set()}};
      let calls=0;seeds.restore(document,{json.dumps(raw)});
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        fetch:async()=>{{calls++;throw Error('must not fetch');}}}});
      controller.init();controller.search().then(value=>process.stdout.write(JSON.stringify({{
        calls,worlds:state.candidateWorlds,value,error:controls['candidate-seed-status'].textContent,
        open:controls['candidate-seed-options'].attributes.open}})));
    """)
    assert result['calls']==0 and result['worlds']==[{'seed':42}] and result['value'] is None
    assert result['error'] and result['open']==''


def test_list_search_payload_and_finally_unlock_preserve_world_settings():
    result=_run(SETUP+"""
      const state={candidateWorlds:[],candidateCuration:{},compareSeeds:new Set()};
      seeds.restore(document,{mode:'list',seeds:'0,42,0'});
      let body;
      const controller=candidateResults.create({document,state,elements,escapeHtml,
        generationInputs:()=>({overrides:{n_plates:17},planet_profile:'earthlike'}),
        fetch:async(url,options)=>{body=JSON.parse(options.body);return {ok:true,json:async()=>({
          status:'completed',seed_plan:body.seed_plan,search_seed:null,budget:2,results:[]})};}});
      controller.init();controller.search().then(()=>process.stdout.write(JSON.stringify({body,
        busy:state.isScanning,modeDisabled:controls['candidate-seed-source'].disabled,
        listDisabled:controls['candidate-seed-list'].disabled,depthDisabled:controls['candidate-search-depth'].disabled,
        repeatDisabled:controls['candidate-seed-use-last'].disabled})));
    """)
    assert result['body']['seed_plan']=={'mode':'list','seeds':[0,42]}
    assert result['body']['budget']==2 and result['body']['count']==2
    assert result['body']['overrides']=={'n_plates':17}
    assert result['busy'] is False and result['modeDisabled'] is False and result['listDisabled'] is False
    assert result['depthDisabled'] is True and result['repeatDisabled'] is False


def test_last_source_copy_accepts_zero_and_retains_separate_defaults():
    result=_run(SETUP+"""
      const zero=seeds.useLast(document,{search_seed:0});const stream=seeds.read(document);
      const list=seeds.useLast(document,{seed_plan:{mode:'list',seeds:[0,42]}});
      const plan=seeds.read(document);seeds.sync(document,{busy:true,last:{seed_plan:plan}});
      const disabled=controls['candidate-seed-use-last'].disabled;
      process.stdout.write(JSON.stringify({zero,stream,list,plan,disabled,retained:seeds.snapshot(document).seed}));
    """)
    assert result==dict(zero=True,stream={'mode':'stream','seed':0},list=True,
                        plan={'mode':'list','seeds':[0,42]},disabled=True,retained='0')


def test_list_cost_counts_unique_entries_instead_of_the_disabled_depth():
    from tests.test_create_generation_controls_module import _run as run_controls
    result=run_controls("""
      for(const id of ['candidate-seed-source','candidate-seed-list','candidate-search-options']) controls[id]=node(id);
      controls['candidate-seed-source'].value='list';
      controls['candidate-seed-list'].value='0,42;0';controls['brief-budget'].value='512';
      const controller=createControls.create({document,state:{},elements,workflow:createWorkflow});
      const valid=controller.renderSearchCost();
      controls['candidate-seed-list'].value='-1';const invalid=controller.renderSearchCost();
      controls['candidate-seed-source'].value='auto';const automatic=controller.searchCost();
      // A finished Thorough search of 2 s sets the pace for every depth.
      controller.recordSearchPace(36,2);const paced=controller.searchCost();
      process.stdout.write(JSON.stringify({valid,invalid,automatic,paced}));
    """)
    # Until this machine's pace is known the depth names its seeds, not a time.
    assert result==dict(valid='2 listed seeds · time not measured',invalid='Check the seed list',
                        automatic='512 seeds',paced='about 28 s')
