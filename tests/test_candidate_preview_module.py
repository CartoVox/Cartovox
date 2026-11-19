"""Executable lifecycle contracts for approximate candidate previews."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "candidate-preview.js").as_posix()
    source = textwrap.dedent(f"""
        const candidatePreview = require({json.dumps(module)});
        function node(id) {{
          const classes = new Set(['hidden']);
          const attributes = new Map();
          return {{id,value:'',textContent:'',dataset:{{}},style:{{}},src:'',
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}},
              contains:name=>classes.has(name)}},
            setAttribute(name,value){{attributes.set(name,String(value));}},
            getAttribute(name){{return attributes.get(name)||null;}},
          }};
        }}
        const ids=['map-viewport','candidate-preview-context',
          'candidate-preview-title','candidate-preview-status',
          'candidate-preview-generate','climate-lab-panel','weather-year-panel',
          'director-audit-panel','erosion-lab-panel'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        const elements={{headerSeedInput:node('seed'),mapLoadingState:node('loading'),
          mapMouseCoords:node('coords'),activeWorldTitle:node('world-title'),
          activeWorldBadge:node('world-badge'),cellInspector:node('inspector'),
          regionExplorer:node('regions'),loreOverlayPanel:node('lore-overlay'),
          activeMapImg:node('map-image')}};
        const document={{getElementById:id=>controls[id]||null}};
        class Image {{
          set src(value) {{ this.value=value; queueMicrotask(()=>this.onload?.()); }}
        }}
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_candidate_selection_builds_an_explicit_unsaved_preview():
    result = _run("""
      const state={activeWorldId:'saved-1',activeWorldData:{name:'Old world'},
        previewReturnWorldId:null,activeSeed:1,activePreset:'balanced',
        candidateWorlds:[{seed:9,preset:'archipelago'}]};
      const calls={requests:[],worldStates:[],dashboards:[],stats:[],tabs:[],
        presets:[],travel:0,catalog:[],closed:0,codex:0,announced:[],globe:[]};
      const payload={thumbnail:'data:image/png;base64,preview-nine',
        stats:{continent_count:3},placed_regions:[
          {name:'Eastern desert',land_cells:0,climate_compatible_cells:0},
          {name:'Southern forest',land_cells:12,climate_compatible_cells:4}]};
      async function fetch(url,options){
        calls.requests.push([url,JSON.parse(options.body),state.activeWorldData]);
        return {ok:true,status:200,async json(){return payload;}};
      }
      const window={mapEditor:{activateWorld:value=>calls.editor=value},
        planetGlobe:{updateTexture:value=>calls.globe.push(value)}};
      const controller=candidatePreview.create({document,window,Image,state,elements,
        fetch,setWorldUIState:value=>calls.worldStates.push(value),
        resetTravelLab:()=>calls.travel+=1,
        clearMapCatalog:value=>calls.catalog.push(value),
        closeLoreFeature:()=>calls.closed+=1,
        renderWorldDashboard:value=>calls.dashboards.push(value),
        renderStatsStrip:value=>calls.stats.push(value),
        renderActiveCodexView:()=>calls.codex+=1,
        generationInputs:()=>({brief:{thesis:state.activeWorldId ? 'Inner sea' : ''},overrides:{rainfall:2},
          planet_profile:'thin_cold',tectonic_intent:null}),
        generationAction:()=>({label:'Create Quick world'}),
        syncPresetUI:value=>calls.presets.push(value),
        switchTab:value=>calls.tabs.push(value),
        announce:(...args)=>calls.announced.push(args)});
      controller.init();
      controller.inspect('9').then(data=>process.stdout.write(JSON.stringify({
        data,state,calls,header:elements.headerSeedInput.value,
        title:controls['candidate-preview-title'].textContent,
        status:controls['candidate-preview-status'].textContent,
        action:controls['candidate-preview-generate'].textContent,
        actionData:controls['candidate-preview-generate'].dataset,
        contextHidden:controls['candidate-preview-context'].classList.contains('hidden'),
        loadingHidden:elements.mapLoadingState.classList.contains('hidden'),
        busy:controls['map-viewport'].getAttribute('aria-busy'),
        map:elements.activeMapImg.src,badge:elements.activeWorldBadge.textContent,
        badgeHidden:elements.activeWorldBadge.hidden})));
    """)
    assert result["calls"]["requests"] == [["/api/preview", {
        "seed": 9,
        "preset": "archipelago",
        "width": 720,
        "height": 360,
        "brief": {"thesis": "Inner sea"},
        "overrides": {"rainfall": 2},
        "planet_profile": "thin_cold",
        "tectonic_intent": None,
    }, None]]
    assert result["state"]["activeWorldId"] is None
    assert result["state"]["previewReturnWorldId"] == "saved-1"
    assert result["state"]["activeWorldData"]["thumbnail"].startswith(
        "data:image/")
    assert result["calls"]["worldStates"] == ["preview"]
    assert result["badgeHidden"] is False
    assert result["calls"]["presets"] == ["archipelago"]
    assert result["calls"]["tabs"] == ["studio"]
    assert result["calls"]["catalog"] == ["Fast preview"]
    assert len(result["calls"]["dashboards"]) == 2
    assert result["calls"]["stats"] == [{"continent_count": 3}]
    assert result["calls"]["globe"] == ["data:image/png;base64,preview-nine"]
    assert result["calls"]["announced"] == []
    assert result["header"] == "9"
    assert result["title"] == "Candidate #9 · not saved"
    assert result["status"].startswith("Approximate preview ready.")
    assert 'Eastern desert has no land here; move it in Describe.' in result['status']
    assert 'Southern forest has no land' not in result['status']
    assert result["action"] == "Create Quick world"
    assert result["actionData"] == {"seed": "9", "preset": "archipelago"}
    assert result["contextHidden"] is False
    assert result["loadingHidden"] is True
    assert result["busy"] == "false"
    assert result["map"] == "data:image/png;base64,preview-nine"
    assert result["badge"] == "Approximate Preview"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_preview_cannot_replace_a_newer_candidate_or_clear_its_loader():
    result = _run("""
      const state={activeWorldId:null,activeWorldData:null,
        previewReturnWorldId:null,activePreset:'balanced',candidateWorlds:[]};
      const pending=[];
      const fetch=()=>new Promise(resolve=>pending.push(resolve));
      const window={planetGlobe:{updates:[],updateTexture(value){this.updates.push(value);}}};
      const controller=candidatePreview.create({document,window,Image,state,elements,
        fetch,setWorldUIState:()=>{},renderWorldDashboard:()=>{},
        renderStatsStrip:()=>{},renderActiveCodexView:()=>{},
        generationAction:()=>({label:'Generate'})});
      controller.init();
      const first=controller.preview(1,'balanced');
      const second=controller.preview(2,'archipelago');
      pending[0]({ok:true,status:200,async json(){return {
        thumbnail:'data:image/png;base64,old',stats:{continent_count:1}};}});
      first.then(async firstValue=>{
        const during={loadingHidden:elements.mapLoadingState.classList.contains('hidden'),
          busy:controls['map-viewport'].getAttribute('aria-busy'),
          map:elements.activeMapImg.src};
        pending[1]({ok:true,status:200,async json(){return {
          thumbnail:'data:image/png;base64,new',stats:{continent_count:2}};}});
        const secondValue=await second;
        process.stdout.write(JSON.stringify({firstValue,secondValue,during,
          map:elements.activeMapImg.src,data:state.activeWorldData,
          updates:window.planetGlobe.updates,
          loadingHidden:elements.mapLoadingState.classList.contains('hidden'),
          busy:controls['map-viewport'].getAttribute('aria-busy')}));
      });
    """)
    assert result["firstValue"] is None
    assert result["during"] == {
        "loadingHidden": False, "busy": "true", "map": ""}
    assert result["secondValue"]["stats"]["continent_count"] == 2
    assert result["data"]["thumbnail"] == "data:image/png;base64,new"
    assert result["map"] == "data:image/png;base64,new"
    assert result["updates"] == ["data:image/png;base64,new"]
    assert result["loadingHidden"] is True
    assert result["busy"] == "false"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_current_preview_failure_is_visible_and_keeps_the_shortlist_recovery():
    result = _run("""
      const state={activeWorldId:null,activeWorldData:null,
        previewReturnWorldId:null,activePreset:'balanced',candidateWorlds:[]};
      const calls={announced:[],errors:[]};
      const controller=candidatePreview.create({document,window:{},Image,state,elements,
        fetch:async()=>({ok:false,status:503,
          async json(){return {error:'preview service unavailable'};}}),
        setWorldUIState:()=>{},renderWorldDashboard:()=>{},
        announce:(...args)=>calls.announced.push(args),
        logError:(...args)=>calls.errors.push(args.map(value=>String(value)))});
      controller.init();controller.preview(5,'balanced').then(value=>
        process.stdout.write(JSON.stringify({value,calls,
          status:controls['candidate-preview-status'].textContent,
          coords:elements.mapMouseCoords.textContent,
          contextHidden:controls['candidate-preview-context'].classList.contains('hidden'),
          loadingHidden:elements.mapLoadingState.classList.contains('hidden'),
          busy:controls['map-viewport'].getAttribute('aria-busy')})));
    """)
    assert result["value"] is None
    assert result["status"] == "Preview failed: preview service unavailable"
    assert result["coords"] == "Preview failed: preview service unavailable"
    assert result["contextHidden"] is False
    assert result["loadingHidden"] is True
    assert result["busy"] == "false"
    assert result["calls"]["announced"][0][1] == (
        "Candidate preview could not be built")
    assert "candidate remains in your shortlist" in (
        result["calls"]["announced"][0][3].lower())
    assert result["calls"]["errors"][0][0] == "Failed to preview seed:"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_disposal_discards_pending_preview_without_reporting_a_late_failure():
    result = _run("""
      let resolveFetch;
      const state={activeWorldId:'saved',activeWorldData:{old:true},
        previewReturnWorldId:null,activePreset:'balanced',candidateWorlds:[]};
      const calls={announced:[],errors:[]};
      const controller=candidatePreview.create({document,window:{},Image,state,elements,
        fetch:()=>new Promise(resolve=>{resolveFetch=resolve;}),
        setWorldUIState:()=>{},renderWorldDashboard:()=>{},
        announce:(...args)=>calls.announced.push(args),
        logError:(...args)=>calls.errors.push(args)});
      controller.init();const pending=controller.preview(5,'balanced');
      controller.dispose();
      resolveFetch({ok:false,status:500,async json(){return {error:'late failure'};}});
      pending.then(value=>process.stdout.write(JSON.stringify({value,state,calls,
        initialized:controller.isInitialized(),
        contextHidden:controls['candidate-preview-context'].classList.contains('hidden'),
        loadingHidden:elements.mapLoadingState.classList.contains('hidden'),
        busy:controls['map-viewport'].getAttribute('aria-busy')})));
    """)
    assert result["value"] is None
    assert result["state"]["activeWorldId"] is None
    assert result["state"]["activeWorldData"] is None
    assert result["calls"] == {"announced": [], "errors": []}
    assert result["initialized"] is False
    assert result["contextHidden"] is True
    assert result["loadingHidden"] is True
    assert result["busy"] == "false"


def test_preview_composition_prepares_world_and_forwards_commands():
    from app_composition_probe import run_app_section
    result = run_app_section("create-candidates", """
      const calls=[];let config;
      services.workspaceAssets={ensure:async group=>{calls.push(['assets',group]);return 'ready';}};
      window.AtlasCandidatePreview={create:context=>{config=context;return {
        init:()=>calls.push(['init']),inspect:seed=>{calls.push(['inspect',seed]);return seed;},
        preview:(seed,preset)=>{calls.push(['preview',seed,preset]);return preset;},
        cancel:options=>{calls.push(['cancel',options]);return 12;}
      };}};
      services.candidatePreviewDomain=section.composeCandidatePreviewDomain();
      actions.syncGenerationAction=()=>calls.push(['generation']);
      await config.prepareWorld();section.setupCandidatePreview();
      const inspect=section.selectAndInspectWorld(9),preview=section.previewSeed(3,'islands');
      const cancel=section.cancelCandidatePreview({hide:true});
      return {calls,inspect,preview,cancel};
    """)
    assert result == {'calls':[['assets','world'],['init'],['inspect',9],['generation'],
                               ['preview',3,'islands'],['cancel',{'hide':True}]],
                      'inspect':9,'preview':'islands','cancel':12}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cancel_during_asset_loading_keeps_the_saved_world_and_skips_preview_request():
    result = _run("""
      const state={activeWorldId:'saved',activeWorldData:{name:'Saved'}};
      let ready,requests=0;
      const controller=candidatePreview.create({document,state,elements,
        prepareWorld:()=>new Promise(resolve=>ready=resolve),
        fetch:()=>{requests++;throw new Error('preview must not run');}}).init();
      const pending=controller.preview(3,'balanced');controller.cancel();ready();
      pending.then(result=>process.stdout.write(JSON.stringify({state,requests,result})));
    """)
    assert result == {'state':{'activeWorldId':'saved','activeWorldData':{'name':'Saved'}},
                      'requests':0,'result':None}
