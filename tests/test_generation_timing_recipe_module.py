"""Cost reads the same ready choice as Build without collecting the UI again."""
import json
from pathlib import Path
import shutil

import pytest
from tests.test_candidate_results_module import _run

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node required')


def test_cost_composition_reads_model_without_reentrant_collect_and_gates_choice():
    result = _run("""
      global.document=document;global.localStorage={};
      const workflow=require(WORKFLOW);
      global.window={AtlasCreateWorkflow:workflow,AtlasCreationChecklist:{create:context=>context}};
      const factory=require(APP_GENERATION);
      const state={activeBrief:{topology:{archetype:'archipelago'}},candidateSelected:3000000002,
        terrainImportUpload:null,candidateWorlds:[],candidateVariations:[
          {seed:7,choice_id:3000000001,variation_overrides:{coast_raggedness:.95}},
          {seed:7,choice_id:3000000002,variation_overrides:{coast_raggedness:1.05}}]};
      let ready=7;
      const services={candidateResultsDomain:candidateResults.create({document,state,elements}),
        createRoutingDomain:{route:{},skipped:'skip'},
        createGenerationControlsDomain:{chosenSeed:()=>ready},
        planetClassificationDomain:{currentProfile:()=> 'earthlike'}};
      const app=factory.create({state,elements,services,Formatting:{},InteractionState:{},
        actions:{collectBrief:()=>{throw Error('Cost must not collect and synchronize the UI');},
          collectSettingsOverrides:()=>({n_plates:17}),directorPayload:()=>null,nationBriefPayload:()=>null}});
      const cost=app.composeCreationChecklistDomain();
      const selected=cost.generationInputs();ready=null;
      const shortcut=cost.generationInputs();
      process.stdout.write(JSON.stringify({selected,shortcut,brief:state.activeBrief}));
    """.replace('WORKFLOW', json.dumps(str(ROOT / 'web/create-workflow.js')))
          .replace('APP_GENERATION', json.dumps(str(ROOT / 'web/app-create-generation.js'))))
    assert result['selected']['overrides'] == {'n_plates': 17, 'coast_raggedness': 1.05}
    assert result['shortcut']['overrides'] == {'n_plates': 17}
    assert result['selected']['brief'] == result['shortcut']['brief'] == result['brief']
