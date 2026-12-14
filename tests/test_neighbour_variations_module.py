"""Same-seed neighbour choices retain their own preview/build settings in the browser."""
import json
import shutil
from pathlib import Path

import pytest

from tests.test_candidate_results_module import _run
from tests.test_candidate_preview_module import _run as _run_preview

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node required')


def test_two_same_seed_choices_can_be_selected_compared_and_curated_independently():
    script = """
      const variants=[{seed:7,choice_id:3000000001,label:'World A·1',preset:'balanced',
        variation_overrides:{coast_raggedness:.95}},
        {seed:7,choice_id:3000000002,label:'World A·2',preset:'balanced',
        variation_overrides:{coast_raggedness:1.05}}];
      const state={candidateWorlds:[{seed:7,label:'World A'}],candidateVariations:variants,
        candidateView:'variations',candidateSelected:7,candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score'};
      const controller=candidateResults.create({document,state,elements,escapeHtml});
      controller.init();
      controller.toggleCompare(3000000001);controller.toggleCompare(3000000002);
      const choice=require(CHOICE_MODULE).create({document,state,elements,results:controller});
      choice.select(3000000002);
      (async()=>{await controller.curate(3000000001,'favorite');
        process.stdout.write(JSON.stringify({selected:state.candidateSelected,seed:elements.headerSeedInput.value,
          lookup:controller.findCandidate(state.candidateSelected),compare:[...state.compareSeeds],
          favourite:state.candidateCuration,first:controller.cardMarkup(variants[0]),
          second:controller.cardMarkup(variants[1])}));})();
    """.replace('CHOICE_MODULE', json.dumps(str(ROOT / 'web/candidate-choice.js')))
    result = _run(script)
    assert result['selected'] == 3000000002 and result['seed'] == '7'
    assert result['lookup']['variation_overrides'] == {'coast_raggedness': 1.05}
    assert result['compare'] == [3000000001, 3000000002]
    assert set(result['favourite']) == {'3000000001'}
    assert 'aria-checked="false"' in result['first'] and 'aria-checked="true"' in result['second']


def test_progress_merges_two_same_seed_pictures_without_collapsing_names():
    result = _run("""
      const state={candidateWorlds:[{seed:7,label:'World A'}],candidateSelected:7,
        candidateCuration:{},compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score'};
      let polls=0;
      const controller=candidateResults.create({document,state,elements,escapeHtml,
        generationSeedValue:()=>7,briefSignature:()=>'',pause:async()=>{},
        fetch:async(url,opts)=>({ok:true,json:async()=>++polls===1
          ? {job_id:'job',status:'running',completed:1,budget:2,rev:1,variation_kind:'neighbour',
             order:[3000000001,3000000002],results:[
             {seed:7,choice_id:3000000001,thumbnail:'first'},
             {seed:7,choice_id:3000000002,thumbnail:'second'}]}
          : {job_id:'job',status:'completed',completed:2,budget:2,rev:2,variation_kind:'neighbour',
             order:[3000000002,3000000001],results:[{seed:7,choice_id:3000000002,parent_distance:.01}]}})});
      controller.init();controller.search(24,7).then(()=>process.stdout.write(JSON.stringify({
        rows:state.candidateVariations,kind:state.variationResult.variation_kind})));
    """)
    assert result['kind'] == 'neighbour'
    assert [row['choice_id'] for row in result['rows']] == [3000000002, 3000000001]
    assert [row['thumbnail'] for row in result['rows']] == ['second', 'first']
    assert len({row['label'] for row in result['rows']}) == 2


def test_app_generation_merges_only_the_requested_choice_and_leaves_author_settings_intact():
    result = _run("""
      const workflow=require(WORKFLOW_MODULE);
      const factory=require(APP_GENERATION_MODULE);
      global.window={AtlasCreateWorkflow:workflow};
      const settings={n_plates:17};
      const state={candidateSelected:3000000002,candidateWorlds:[],candidateVariations:[
        {seed:7,choice_id:3000000001,variation_overrides:{coast_raggedness:.95}},
        {seed:7,choice_id:3000000002,variation_overrides:{coast_raggedness:1.05}}]};
      const results=candidateResults.create({document,state,elements});
      const app=factory.create({state,elements,actions:{collectBrief:()=>({}),
        collectSettingsOverrides:()=>settings,directorPayload:()=>null},services:{candidateResultsDomain:results},
        Formatting:{},InteractionState:{}});
      process.stdout.write(JSON.stringify({base:app.generationInputs(),
        first:app.generationInputs({candidate:3000000001}),second:app.generationInputs({candidate:state.candidateSelected}),settings}));
    """.replace('WORKFLOW_MODULE', json.dumps(str(ROOT / 'web/create-workflow.js')))
          .replace('APP_GENERATION_MODULE', json.dumps(str(ROOT / 'web/app-create-generation.js'))))
    assert result['base']['overrides'] == result['settings'] == {'n_plates': 17}
    assert result['first']['overrides'] == {'n_plates': 17, 'coast_raggedness': .95}
    assert result['second']['overrides'] == {'n_plates': 17, 'coast_raggedness': 1.05}


def test_inspecting_another_same_seed_choice_selects_its_recipe_and_shortcut_clears_it():
    result = _run_preview("""
      const state={candidateSelected:3000000001,createSeedShortcut:false,
        candidateWorlds:[],candidateVariations:[
        {seed:7,choice_id:3000000001,variation_overrides:{coast_raggedness:.95}},
        {seed:7,choice_id:3000000002,variation_overrides:{coast_raggedness:1.05}}]};
      const requests=[],saved=[];
      const controller=candidatePreview.create({document,window:{},Image,state,elements,
        saveWorkspace:()=>saved.push(state.candidateSelected),
        generationInputs:options=>({overrides:{coast_raggedness:
          options.candidate===3000000002?1.05:1}}),
        fetch:async(url,options)=>{requests.push(JSON.parse(options.body));return {
          ok:true,json:async()=>({thumbnail:'data:image/png;base64,test',stats:{}})}}});
      controller.init();
      (async()=>{await controller.inspect(3000000002);
        const selected=state.candidateSelected;
        state.createSeedShortcut=true;
        await controller.preview(7,'balanced');
        process.stdout.write(JSON.stringify({selected,requests,saved,header:elements.headerSeedInput.value}));})();
    """)
    assert result['selected'] == 3000000002 and result['header'] == '7'
    assert result['saved'] == [3000000002]
    assert [request['seed'] for request in result['requests']] == [7, 7]
    assert [request['overrides']['coast_raggedness'] for request in result['requests']] == [1.05, 1]


def test_variations_of_a_variation_keep_unvaried_axes_without_mutating_the_parent():
    result = _run("""
      const parent={seed:7,choice_id:3000000001,variation_overrides:{n_plates:13, coast_raggedness:.9}};
      const state={candidateWorlds:[{seed:7}],candidateVariations:[parent],candidateSelected:parent.choice_id,
        candidateCuration:{},compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score'};
      const controller=candidateResults.create({document,state,elements,escapeHtml,
        generationSeedValue:()=>7,briefSignature:()=>'',generationInputs:()=>({overrides:{width:720}}),
        fetch:async(url,opts)=>({ok:true,json:async()=>({status:'completed',results:[
          {seed:7,choice_id:3000000002,variation_overrides:{coast_raggedness:1.2}}]})})});
      controller.init();
      controller.search(6,parent.choice_id).then(()=>process.stdout.write(JSON.stringify({
        parent:parent.variation_overrides, child:state.candidateVariations[0].variation_overrides})));
    """)
    assert result['parent'] == {'n_plates': 13, 'coast_raggedness': .9}
    assert result['child'] == {'n_plates': 13, 'coast_raggedness': 1.2}
