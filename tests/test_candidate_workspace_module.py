"""Executable persistence and lifecycle contracts for candidate workspaces."""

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
    module = (WEB / "candidate-workspace.js").as_posix()
    source = textwrap.dedent(f"""
        const candidates = require({json.dumps(module)});
        globalThis.added=0; globalThis.removed=0;
        function node(id) {{
          const listeners=new Map();
          return {{id,value:'',innerHTML:'',textContent:'',
            addEventListener(type,handler) {{
              const rows=listeners.get(type)||[];rows.push(handler);
              listeners.set(type,rows);globalThis.added+=1;
            }},
            removeEventListener(type,handler) {{
              const rows=listeners.get(type)||[];const index=rows.indexOf(handler);
              if(index>=0){{rows.splice(index,1);globalThis.removed+=1;}}
            }},
            async emit(type) {{
              await Promise.all((listeners.get(type)||[]).map(
                handler=>handler({{target:this}})));
            }},
          }};
        }}
        const ids=['candidate-filter','candidate-sort','candidate-taste-influence',
          'btn-clear-curation','candidate-taste-summary',
          'candidate-search-summary','compare-count','candidate-search-history',
          'btn-candidate-search-previous','btn-candidate-search-next','candidate-history-status'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        const document={{getElementById:id=>controls[id]||null}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_restore_migrates_old_decisions_and_controls_are_owned_once():
    result = _run("""
      const record={results:[
        {seed:11,thumbnail:'data:image/png;base64,one',metrics:{land:1}},
        {seed:12,thumbnail:'data:image/png;base64,two',metrics:{land:2}}],
        searchResult:{budget:18,pass_count:6,result_count:2},
        curation:{'11':{favorite:true,note:'Keep the coast'}},
        compareSeeds:[11,12],filter:'favorites',sort:'diversity',
        tasteInfluence:'gentle'};
      const rows={'fantasymap.candidateWorkspace':JSON.stringify(record)};
      const writes=[];
      const storage={getItem:key=>rows[key]||null,
        setItem(key,value){rows[key]=value;writes.push(JSON.parse(value));},
        removeItem:key=>delete rows[key]};
      const state={candidateWorlds:[],searchResult:null,candidateCuration:{},
        compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score',
        candidateTasteInfluence:'balanced'};
      const calls={candidate:0,comparison:0,confirm:0};
      const controller=candidates.create({document,state,storage,
        compareCount:controls['compare-count'],escapeHtml:String,
        requestConfirmation:async()=>{calls.confirm+=1;return true;},
        renderCandidates:()=>calls.candidate+=1,
        renderComparison:()=>calls.comparison+=1});
      controller.restore(); controller.init();
      const firstListeners=globalThis.added;controller.init();
      controls['candidate-filter'].value='kept';
      controls['candidate-filter'].emit('change').then(async()=>{
        controls['candidate-sort'].value='seed';
        await controls['candidate-sort'].emit('change');
        controls['candidate-taste-influence'].value='strong';
        await controls['candidate-taste-influence'].emit('change');
        await controls['btn-clear-curation'].emit('click');
        controller.dispose();
        process.stdout.write(JSON.stringify({state:{...state,
          compareSeeds:Array.from(state.compareSeeds)},calls,writes,
          firstListeners,secondListeners:globalThis.added,removed:globalThis.removed,
          controls:Object.fromEntries(Object.entries(controls).map(
            ([key,value])=>[key,{value:value.value,text:value.textContent,
              html:value.innerHTML}]))}));
      });
    """)
    assert result["firstListeners"] == result["secondListeners"] == 7
    assert result["removed"] == 7
    assert result["calls"] == {"candidate": 3, "comparison": 1, "confirm": 1}
    assert result["state"]["candidateFilter"] == "kept"
    assert result["state"]["candidateSort"] == "seed"
    assert result["state"]["candidateTasteInfluence"] == "strong"
    assert result["state"]["candidateCuration"] == {}
    assert result["state"]["compareSeeds"] == []
    assert result["controls"]["candidate-search-summary"]["text"].startswith(
        "6 of 18 passed")
    assert result["controls"]["compare-count"]["text"] == "0"
    # Nothing to say before the first favourite or rejection.
    assert result["controls"]["candidate-taste-summary"]["html"] == ""
    # The migrated structural example was present in the first saved update.
    assert result["writes"][0]["curation"]["11"]["example"] == {
        "seed": 11, "metrics": {"land": 1}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_quota_fallback_drops_only_regenerable_thumbnails():
    result = _run("""
      let attempts=0;let stored=null;
      const storage={getItem:()=>null,setItem(key,value){attempts+=1;
        if(attempts===1)throw new Error('quota');stored=JSON.parse(value);}};
      const state={candidateWorlds:[{seed:9,thumbnail:'data:image/png;base64,large',
        metrics:{land:3}}],searchResult:null,
        candidateCuration:{'9':{favorite:true,note:'Authored'}},
        compareSeeds:new Set([9]),candidateFilter:'all',candidateSort:'score',
        candidateTasteInfluence:'balanced'};
      const controller=candidates.create({document,state,storage});
      process.stdout.write(JSON.stringify({saved:controller.save(),attempts,stored,
        liveThumbnail:state.candidateWorlds[0].thumbnail}));
    """)
    assert result["saved"] is True
    assert result["attempts"] == 2
    assert result["stored"]["results"][0]["thumbnail"] is None
    assert result["stored"]["curation"]["9"]["note"] == "Authored"
    assert result["stored"]["compareSeeds"] == [9]
    assert result["liveThumbnail"].startswith("data:image/")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_search_summary_keeps_the_search_snapshot_of_unapplied_suggestions():
    result = _run("""
      const result={budget:36,pass_count:36,result_count:12,
        search_contract:{unapplied_cue_count:2}};
      const state={briefReading:{conflict_count:8},searchResult:result};
      let saved;
      const controller=candidates.create({document,state,
        storage:{setItem:(key,value)=>saved=value,getItem:()=>saved}});
      controller.save();state.searchResult=null;controller.restore();
      process.stdout.write(JSON.stringify(controller.searchSummary(state.searchResult)));
    """)
    assert result == '36 of 36 passed required checks · 2 suggestions not applied'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_disposal_cancels_a_pending_clear_confirmation():
    result = _run("""
      let resolveConfirmation;
      const confirmation=new Promise(resolve=>{resolveConfirmation=resolve;});
      const state={candidateWorlds:[{seed:5}],searchResult:null,
        candidateCuration:{'5':{favorite:true}},compareSeeds:new Set([5]),
        candidateFilter:'all',candidateSort:'score',
        candidateTasteInfluence:'balanced'};
      const controller=candidates.create({document,state,
        requestConfirmation:()=>confirmation});
      controller.init();const pending=controller.clearCuration();controller.dispose();
      resolveConfirmation(true);
      pending.then(value=>process.stdout.write(JSON.stringify({value,
        curation:state.candidateCuration,compare:Array.from(state.compareSeeds)})));
    """)
    assert result == {
        "value": False,
        "curation": {"5": {"favorite": True}},
        "compare": [5],
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-brief', 'candidateWorkspaceDomain', [
        ('setupCandidateWorkspace', 'init', []),
        ('saveCandidateWorkspace', 'save', []),
        ('restoreCandidateWorkspace', 'restore', []),
        ('candidateSearchSummary', 'searchSummary', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('candidateTasteExample', 'tasteExample', ['sample-candidate']),
        ('buildTasteProfile', 'tasteProfile', []),
        ('updateTasteSummary', 'renderTaste', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_chosen_world_and_the_variations_survive_a_reload():
    """Step 2's choice is part of the workspace: the chosen seed, the 24
    variations of one world and which set the grid shows come back after a
    reload. A choice that names a world in neither set does not."""
    result = _run("""
      const rows={};
      const storage={getItem:key=>rows[key]||null,
        setItem(key,value){rows[key]=value;},removeItem:key=>delete rows[key]};
      const state={candidateWorlds:[{seed:11,label:'World A'},{seed:12,label:'World B'}],
        candidateVariations:[{seed:91,label:'World B·1'},{seed:92,label:'World B·2'}],
        variationResult:{budget:24,pass_count:20,parent_seed:12},
        candidateVariationParent:12,candidateView:'variations',candidateSelected:92,
        searchResult:{budget:36,pass_count:30,results:[{},{}]},candidateCuration:{},
        compareSeeds:new Set([11,92]),candidateFilter:'all',candidateSort:'score',
        candidateTasteInfluence:'balanced'};
      candidates.create({document,state,storage}).save();
      const fresh={};
      candidates.create({document,state:fresh,storage,
        compareCount:controls['compare-count']}).restore();
      const stale=JSON.parse(rows['fantasymap.candidateWorkspace']);
      stale.selected=4242;delete stale.results[0].label;
      rows['fantasymap.candidateWorkspace']=JSON.stringify(stale);
      const migrated={};
      candidates.create({document,state:migrated,storage}).restore();
      process.stdout.write(JSON.stringify({
        selected:fresh.candidateSelected,view:fresh.candidateView,
        parent:fresh.candidateVariationParent,
        variations:fresh.candidateVariations.map(row=>row.label),
        compare:Array.from(fresh.compareSeeds),
        count:controls['compare-count'].textContent,
        staleSelected:migrated.candidateSelected,
        named:migrated.candidateWorlds.map(row=>row.label)}));
    """)
    assert result == {
        "selected": 92,
        "view": "variations",
        "parent": 12,
        "variations": ["World B·1", "World B·2"],
        "compare": [11, 92],
        "count": 2,
        "staleSelected": None,
        "named": ["World A", "World B"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_history_restores_sets_and_choices_without_changing_current_settings():
    result = _run("""
      let stored='';const storage={getItem:()=>stored,setItem:(key,value)=>stored=value};
      const state={candidateWorlds:[{seed:11,label:'World A',thumbnail:'first',metrics:{land:1}}],
        candidateVariations:[{seed:12,label:'World A·1'}],candidateVariationParent:11,
        variationResult:{parent_seed:11},candidateView:'variations',candidateSelected:12,
        compareSeeds:new Set([11,12]),candidateCuration:{'11':{favorite:true,note:'Keep'}},
        candidateFilter:'all',candidateSort:'score',createCandidateBrief:'original inputs',
        searchResult:{brief:{thesis:'First coast'},budget:24,pass_count:1},
        settingsValues:{rain:2}};
      const controller=candidates.create({document,state,storage});controller.init();
      controller.save();const first=state.candidateSearchId;
      controller.beginSearch({kind:'matches'});
      state.candidateWorlds[0].metrics.land=99;
      state.candidateWorlds=[{seed:21,label:'World B',thumbnail:'second'}];
      state.candidateVariations=[];state.candidateVariationParent=null;
      state.variationResult=null;state.candidateView='matches';state.candidateSelected=21;
      state.compareSeeds=new Set([21]);state.createCandidateBrief='new inputs';
      state.searchResult={brief:{thesis:'Second coast'},budget:72,pass_count:1};
      state.settingsValues.rain=7;controller.save();const second=state.candidateSearchId;
      const restored=controller.restoreSearch(first);
      const previous={seeds:state.candidateWorlds.map(row=>row.seed),
        variation:state.candidateVariations[0].seed,selected:state.candidateSelected,
        compare:[...state.compareSeeds],signature:state.createCandidateBrief,
        land:state.candidateWorlds[0].metrics.land,rain:state.settingsValues.rain};
      const restoredState={};const reopened=candidates.create({document,state:restoredState,storage});
      reopened.restore();
      const forward=controller.restoreSearch(second);
      process.stdout.write(JSON.stringify({restored,previous,forward,
        current:state.candidateWorlds.map(row=>row.seed),curation:state.candidateCuration,
        reopened:{history:restoredState.candidateSearchHistory.length,
          selected:restoredState.candidateSelected,signature:restoredState.createCandidateBrief},
        menu:controls['candidate-search-history'].innerHTML}));
    """)
    assert result['restored'] and result['forward']
    assert result['previous'] == {'seeds': [11], 'variation': 12, 'selected': 12,
                                  'compare': [11, 12], 'signature': 'original inputs', 'land': 1, 'rain': 7}
    assert result['current'] == [21]
    assert result['curation']['11'] == {'favorite': True, 'note': 'Keep'}
    assert result['reopened'] == {'history': 2, 'selected': 12, 'signature': 'original inputs'}
    assert 'First coast' in result['menu'] and 'Second coast' in result['menu']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_history_is_bounded_and_cannot_switch_during_a_search():
    result = _run("""
      const state={candidateWorlds:[],compareSeeds:new Set(),candidateCuration:{}};
      const controller=candidates.create({document,state});
      for(let index=0;index<14;index++){
        controller.beginSearch({kind:'matches'});
        state.candidateWorlds=[{seed:index+1}];
        state.searchResult={budget:24};controller.save();
      }
      state.isScanning=true;
      const refused=controller.restoreSearch(state.candidateSearchHistory[0].id);
      controller.renderHistory();
      process.stdout.write(JSON.stringify({refused,count:state.candidateSearchHistory.length,
        ids:state.candidateSearchHistory.map(row=>row.id),selected:state.candidateSearchId,
        menuDisabled:controls['candidate-search-history'].disabled,
        previousDisabled:controls['btn-candidate-search-previous'].disabled}));
    """)
    assert result['refused'] is False and result['count'] == 10
    assert result['ids'] == [str(number) for number in range(5, 15)]
    assert result['selected'] == '14'
    assert result['menuDisabled'] and result['previousDisabled']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_history_quota_fallback_preserves_inputs_choices_and_reports_unsaved_state():
    result = _run("""
      let attempts=0;let stored=null;
      const state={candidateWorlds:[{seed:5,thumbnail:'large',metrics:{land:2}}],
        candidateSelected:5,compareSeeds:new Set([5]),candidateCuration:{'5':{note:'Keep coast'}},
        searchResult:{budget:24},createCandidateBrief:'original'};
      const storage={setItem:(key,value)=>{if(++attempts===1)throw Error('quota');stored=JSON.parse(value);}};
      const controller=candidates.create({document,state,storage});const saved=controller.save();
      const failed=candidates.create({document,state,storage:{setItem:()=>{throw Error('quota');}}}).save();
      process.stdout.write(JSON.stringify({saved,failed,stored,live:state.candidateWorlds[0].thumbnail,
        notice:controls['candidate-history-status'].textContent}));
    """)
    assert result['saved'] and not result['failed']
    record = result['stored']['history'][0]
    assert record['results'][0]['thumbnail'] is None
    assert record['results'][0]['metrics'] == {'land': 2}
    assert record['submittedBrief'] == 'original' and record['selected'] == 5
    assert result['live'] == 'large'
    assert 'could not be saved' in result['notice']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_24_more_set_is_listed_as_more_worlds_and_old_saves_are_named_on():
    """The 24 more come from a second search: Recent searches lists them as
    more worlds, and a save from before cards had names names them on from
    the twelve, never as variations of one card."""
    result = _run("""
      let stored=JSON.stringify({results:[{seed:1,label:'World A'},{seed:2,label:'World B'}],
        variations:[{seed:5},{seed:6}],view:'variations',variationParent:1,searchId:'2',
        history:[{id:'1',kind:'matches',results:[{seed:1},{seed:2}],searchResult:{budget:36}},
          {id:'2',kind:'variations',results:[{seed:1},{seed:2}],variations:[{seed:5},{seed:6}],
           searchResult:{budget:36}}]});
      const storage={getItem:()=>stored,setItem:(key,value)=>stored=value,removeItem:()=>{}};
      const state={};
      const controller=candidates.create({document,state,storage});controller.restore();
      process.stdout.write(JSON.stringify({names:state.candidateVariations.map(row=>row.label),
        menu:controls['candidate-search-history'].innerHTML}));
    """)
    assert result['names'] == ['World C', 'World D']
    assert 'Search 2 · 2 more worlds' in result['menu']
    assert 'Search 1 · Thorough · 2 worlds' in result['menu']
    assert 'Variation' not in result['menu']
