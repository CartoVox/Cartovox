"""Executable contracts for world recipes on the client: export, import,
replicate, and the domain hooks a recipe is applied through."""

from app_composition_probe import run_app_sections


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _run(script):
    modules = {name: (WEB / f"{name}.js").as_posix() for name in (
        "world-recipe", "nation-brief", "tectonic-director", "import-workshop",
        "create-generation-controls", "world-brief")}
    source = textwrap.dedent(f"""
      const recipeModule=require({json.dumps(modules['world-recipe'])});
      const nationModule=require({json.dumps(modules['nation-brief'])});
      const directorModule=require({json.dumps(modules['tectonic-director'])});
      const workshopModule=require({json.dumps(modules['import-workshop'])});
      const controlsModule=require({json.dumps(modules['create-generation-controls'])});
      const briefModule=require({json.dumps(modules['world-brief'])});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        toggle(name,on){{if(on===undefined)on=!this.values.has(name);
          if(on)this.values.add(name);else this.values.delete(name);}},
        contains(name){{return this.values.has(name);}}}};}}
      const nodes={{}};
      function node(id){{return nodes[id]||(nodes[id]={{id,value:'',checked:false,files:[],
        disabled:false,hidden:false,title:'',textContent:'',innerHTML:'',dataset:{{}},
        style:{{}},options:[],classList:classList(),listeners:{{}},
        get selectedOptions(){{return this.options.filter(row=>row.selected);}},
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        removeEventListener(name,handler){{if(this.listeners[name]===handler)delete this.listeners[name];}},
        setAttribute(){{}},click(){{this.clicked=(this.clicked||0)+1;}},
        querySelector:()=>null,querySelectorAll:()=>[]}});}}
      const tierNodes=['sketch','quick','full'].map(value=>{{
        const radio=node(`header-tier-${{value}}`);radio.value=value;return radio;}});
      const document={{getElementById:node,createElement:()=>({{href:'',download:'',
        click(){{globalThis.downloaded=this.download;}}}}),
        querySelector(selector){{
          return selector==='input[name="header-tier"]:checked'
            ?(tierNodes.find(radio=>radio.checked)||null):null;}},
        querySelectorAll(selector){{
          if(selector==='input[name="header-tier"]') return tierNodes;
          const match=/^#([^ ]+) option$/.exec(selector);
          return match?(node(match[1]).options||[]):[];}}}};
      const stored=new Map();const storage={{getItem:key=>stored.get(key)??null,
        setItem:(key,value)=>stored.set(key,value),removeItem:key=>stored.delete(key)}};
      let timerId=0;const timers=new Map();
      const timing={{setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id)}};
      function runTimers(){{for(const [id,timer] of [...timers.entries()]){{timers.delete(id);timer.callback();}}}}
      class Blob {{constructor(parts,options){{this.text=parts.join('');this.type=options?.type;globalThis.lastBlob=this;}}}}
      const URL={{createObjectURL:()=>'blob:recipe',revokeObjectURL(){{}}}};
      const state={{activeWorldId:'world_1',activeWorldData:{{name:'Tapurangi'}},activeBrief:null,
        activePreset:'balanced',briefStarters:[],presets:[{{id:'balanced'}},{{id:'inland_sea'}}]}};
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=120)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


RECIPE = {
    "kind": "cartovox-world-recipe", "schema_version": 1, "world_name": "Tapurangi",
    "seed": 4471, "preset": "inland_sea", "tier": "quick", "atlas": False,
    "atlas_options": {"quality": "draft", "label_output": "named",
                      "include_continents": False},
    "overrides": {"relief_scale": 1.3},
    "brief": {"thesis": "A warm inner sea.", "topology": {"archetype": "inland_sea"}},
    "nation_brief": {"realms": [{"id": "realm_1", "name": "Ashford", "capital": "Ash",
                                 "homeland": {"lat": 12.5, "lon": -30, "radius_km": 600}}]},
    "tectonic_intent": {"name": "Ash plates",
                        "plates": [{"id": "p1", "name": "Ash", "lat": 10, "lon": 20,
                                    "drift_bearing_deg": 90, "bearing_is_authored": False},
                                   {"id": "p2", "name": "Bay", "lat": -10, "lon": 60,
                                    "drift_bearing_deg": 45, "bearing_is_authored": True}],
                        "cratons": [{"id": "c1", "name": "Old", "lat": 0, "lon": 0,
                                     "radius_km": 1400}],
                        "hotspots": [{"id": "h1", "name": "Plume", "lat": 5, "lon": 5,
                                      "chain_length": None}],
                        "margins": [{"id": "m1", "between": ["p1", "p2"],
                                     "kind": "converge"}]},
    "terrain_import": {"name": "source_map_original.png",
                       "data_url": "data:image/png;base64,AAAA", "size": 3,
                       "interpretation": {"kind": "heightfield", "sea_level": 0.5,
                                          "operations": [{"op": "despeckle"}],
                                          "complete_world": True,
                                          "coverage_fraction": 0.5, "confirmed": False},
                       "drawn": {"strokes": 3, "rivers": [], "labels": []}},
}


def test_pure_helpers_name_files_and_refuse_the_wrong_kind_of_file():
    result = _run("""
      const m=recipeModule;
      process.stdout.write(JSON.stringify({
        name:m.fileName({world_name:'Sea of Glass!',seed:12}),
        bare:m.fileName({}),
        ok:m.shapeProblems({kind:m.RECIPE_KIND,seed:1}),
        settings:m.shapeProblems({name:'x',preset:'balanced',overrides:{a:1}}),
        other:m.shapeProblems({hello:1}),array:m.shapeProblems([1]),
        line:m.describe({seed:4471,preset:'inland_sea',override_count:2,has_brief:true,
          has_thesis:true,realm_count:1,has_tectonic_intent:true,has_terrain:true,
          terrain_drawn:true,tier:'quick'}),
        noSeed:m.describe({preset:'balanced',override_count:0,tier:'full'},{includeSeed:false})}));
    """)
    assert result["name"] == "sea-of-glass-seed-12.atlas-recipe.json"
    assert result["bare"] == "atlas-world.atlas-recipe.json"
    assert result["ok"] == []
    assert "settings recipe" in result["settings"][0]
    assert "not a CartoVox world recipe" in result["other"][0]
    assert "JSON object" in result["array"][0]
    assert result["line"].startswith("Loads seed 4471, the inland_sea preset, 2 changed settings, "
                                     "the World Brief and thesis, a realm roster of 1 realm, "
                                     "a tectonic intent, the hand-drawn foundation")
    assert "same seed" in result["line"]
    assert "different world built the same way" in result["noSeed"]


def test_replicating_a_world_applies_every_input_in_dependency_order():
    result = _run(f"""
      const recipe={json.dumps(RECIPE)};
      const calls=[];const fetches=[];const announcements=[];const statuses=[];
      const hooks=Object.fromEntries(['switchTab','syncPresetUI','applyPlanetProfile','setSeed','fillBrief',
        'clearTerrainImport','updateOverrideCount','renderCreateContractInputs',
        'loadCreationChecklist','restoreTerrainUpload','applyGenerationOptions']
        .map(name=>[name,(...args)=>{{calls.push([name,...args]);return true;}}]));
      hooks.loadSettingsSchema=async options=>{{calls.push(['loadSettingsSchema',options]);}};
      hooks.applyNationBrief=doc=>{{calls.push(['applyNationBrief',doc]);return doc?doc.realms.length:0;}};
      hooks.applyTectonicIntent=doc=>{{calls.push(['applyTectonicIntent',doc]);return doc?{{}}:null;}};
      let confirmations=0;
      const controller=recipeModule.create({{document,state,Blob,URL,hooks,
        fetch:async(url,options)=>{{fetches.push({{url,method:options?.method||'GET'}});
          if(url.startsWith('/api/worlds/'))return {{ok:true,json:async()=>recipe}};
          const body=JSON.parse(options.body).recipe;
          return {{ok:true,json:async()=>({{recipe:body,notes:['one note'],problems:[],
            summary:{{seed:body.seed,preset:body.preset,override_count:1,has_brief:true,
              has_thesis:true,realm_count:1,has_tectonic_intent:true,has_terrain:true,
              terrain_drawn:true,tier:'quick',world_name:'Tapurangi'}}}})}};}},
        requestConfirmation:async options=>{{confirmations++;globalThis.dialog=options;return true;}},
        announce:(...args)=>announcements.push(args),setStatus:message=>statuses.push(message)}});
      const applied=await controller.replicateWorld('world_1');
      process.stdout.write(JSON.stringify({{applied,fetches,confirmations,dialog:globalThis.dialog,
        order:calls.map(call=>call[0]),
        schema:calls.find(c=>c[0]==='loadSettingsSchema')[1],
        seed:calls.find(c=>c[0]==='setSeed')[1],
        brief:calls.find(c=>c[0]==='fillBrief')[1],
        options:calls.find(c=>c[0]==='applyGenerationOptions')[1],
        terrain:calls.find(c=>c[0]==='restoreTerrainUpload')[1].name,
        cleared:calls.some(c=>c[0]==='clearTerrainImport'),
        statuses,announcements}}));
    """)
    assert result["fetches"] == [
        {"url": "/api/worlds/world_1/recipe?embed_terrain=0&terrain=current", "method": "GET"},
        {"url": "/api/recipe/inspect", "method": "POST"}]
    assert result["confirmations"] == 1
    assert result["dialog"]["title"] == "Load Tapurangi into Create?"
    assert "seed 4471" in result["dialog"]["description"]
    assert "one note" in result["dialog"]["description"]
    order = result["order"]
    # The preset decides the schema; the brief (and the planet) decide where
    # every setting starts, so they land before the settings on top of them.
    assert order[:5] == ["switchTab", "syncPresetUI", "applyPlanetProfile", "fillBrief", "loadSettingsSchema"], \
        "the preset, then the brief, before the settings that sit on them"
    assert order.index("loadSettingsSchema") < order.index("setSeed") \
        < order.index("applyNationBrief")
    assert order.index("restoreTerrainUpload") < order.index("applyGenerationOptions")
    assert order[-3:] == ["updateOverrideCount", "renderCreateContractInputs", "loadCreationChecklist"]
    assert result["schema"] == {"reset": True, "values": {"relief_scale": 1.3}}
    assert result["seed"] == 4471
    assert result["brief"]["thesis"] == "A warm inner sea."
    assert result["options"] == {"tier": "quick", "atlas": False,
                                 "atlas_options": RECIPE["atlas_options"]}
    assert result["terrain"] == "source_map_original.png"
    assert result["cleared"] is False
    assert result["applied"] == ["inland_sea preset", "1 setting", "seed 4471", "World Brief",
                                 "realm roster (1 realm)", "tectonic intent", "drawn foundation"]
    assert "Confirm the foundation coastline" in result["statuses"][-1]
    assert result["announcements"][-1][0] == "completed"


def test_a_recipe_without_a_brief_replaces_the_sheets_brief_with_an_empty_one():
    """The confirmation says the World Brief is replaced. A recipe with no
    brief used to skip the fill, so the last session's brief stayed on the
    sheet and went into the next build."""
    result = _run(f"""
      const filled=[];const statuses=[];
      const hooks={{fillBrief:brief=>filled.push(brief)}};
      const controller=recipeModule.create({{document,state,Blob,URL,hooks,
        fetch:async()=>({{}}),requestConfirmation:async options=>{{globalThis.dialog=options;return true;}},
        setStatus:message=>statuses.push(message)}});
      const recipe={{...{json.dumps(RECIPE)},brief:null,terrain_import:null}};
      const applied=await controller.confirmAndApply({{recipe,problems:[],notes:[],
        summary:{{seed:4471,preset:'inland_sea',override_count:1,has_brief:false,tier:'quick'}}}});
      const withBrief=await controller.apply({{...{json.dumps(RECIPE)},terrain_import:null}});
      process.stdout.write(JSON.stringify({{filled,applied,withBrief,statuses,
        description:globalThis.dialog.description}}));
    """)
    assert result["filled"][0] == {}, "an empty brief, not the one already on the sheet"
    assert result["filled"][1]["thesis"] == "A warm inner sea."
    assert "empty World Brief" in result["applied"]
    assert "World Brief" in result["withBrief"] and "empty World Brief" not in result["withBrief"]
    assert "an empty World Brief, as the recipe has none" in result["description"]
    assert "This replaces the World Brief" in result["description"]
    assert "empty World Brief" in result["statuses"][-1]


def test_a_loaded_recipe_answers_the_route_question_before_filling_the_sheet():
    """On a first visit "How do you want to begin?" stood over the sheet a
    recipe had just filled; the recipe settles it first."""
    result = _run(f"""
      const calls=[];
      const hooks={{settleCreateRoute:()=>calls.push('settle'),syncPresetUI:()=>calls.push('preset'),
        fillBrief:()=>calls.push('brief')}};
      const controller=recipeModule.create({{document,state,Blob,URL,hooks,fetch:async()=>({{}})}});
      await controller.apply({{...{json.dumps(RECIPE)},terrain_import:null}});
      process.stdout.write(JSON.stringify(calls));
    """)
    assert result[:3] == ["settle", "preset", "brief"]


def test_variation_choices_are_applied_only_when_a_recipe_carries_them():
    choices = {"axes": ["mountains"], "strength": 2, "ranking": "fit",
               "keep_disabled": True, "count": 6}
    result = _run(f"""
      const applied=[];
      const hooks={{applyVariationChoices:raw=>{{applied.push(raw);return true;}}}};
      const controller=recipeModule.create({{document,state,Blob,URL,hooks,fetch:async()=>({{}})}});
      const withChoices=await controller.apply({{...{json.dumps(RECIPE)},terrain_import:null,
        variation_choices:{json.dumps(choices)}}});
      const without=await controller.apply({{...{json.dumps(RECIPE)},terrain_import:null}});
      process.stdout.write(JSON.stringify({{applied,withChoices,without}}));
    """)
    assert result["applied"] == [choices], "a recipe without choices leaves the Candidates step's own"
    assert "variation choices" in result["withChoices"]
    assert "variation choices" not in result["without"]


def test_importing_a_file_checks_shape_first_and_a_refused_recipe_changes_nothing():
    result = _run("""
      const calls=[];const statuses=[];
      const hooks={switchTab:()=>calls.push('switchTab'),syncPresetUI:()=>calls.push('preset'),
        loadSettingsSchema:async()=>calls.push('schema')};
      class FileReader{readAsText(file){this.result=file.text;this.onload?.();}}
      const controller=recipeModule.create({document,state,Blob,URL,hooks,FileReader,
        fetch:async(url,options)=>({ok:false,status:422,json:async()=>({recipe:null,
          notes:[],problems:['The embedded foundation map could not be decoded.'],summary:{}})}),
        requestConfirmation:async()=>{calls.push('confirm');return true;},
        setStatus:message=>statuses.push(message)});
      const initialised=controller.init();
      const notJson=await controller.importFile({name:'a.json',size:10,text:'{nope'});
      const settings=await controller.importRaw({name:'x',preset:'balanced',overrides:{relief_scale:2}});
      const refused=await controller.importRaw({kind:'cartovox-world-recipe',seed:1});
      const huge=await controller.importFile({name:'d.json',size:recipeModule.MAX_RECIPE_BYTES+1,text:'{}'});
      process.stdout.write(JSON.stringify({initialised,notJson,settings,refused,huge,calls,statuses}));
    """)
    assert result["initialised"] is True, "the domain owns no controls but stays initialisable"
    assert result["notJson"] is None and result["settings"] is None
    assert result["refused"] is None and result["huge"] is None
    assert result["calls"] == [], "nothing touched the sheet"
    assert result["statuses"][0] == "That file is not valid JSON."
    assert "settings recipe" in result["statuses"][1]
    assert "could not be decoded" in result["statuses"][2]
    assert "larger than" in result["statuses"][3]


def test_exporting_downloads_the_recipe_as_one_json_file():
    result = _run(f"""
      const recipe={json.dumps(RECIPE)};
      const statuses=[];const announcements=[];
      const controller=recipeModule.create({{document,state,Blob,URL,hooks:{{}},
        fetch:async()=>({{ok:true,json:async()=>({{...recipe,notes:['cannot carry x']}})}}),
        announce:(...args)=>announcements.push(args),setStatus:m=>statuses.push(m)}});
      const exported=await controller.exportWorld('world_1');
      const failed=recipeModule.create({{document,state,Blob,URL,hooks:{{}},
        fetch:async()=>({{ok:false,json:async()=>({{error:'no manifest'}})}}),
        announce:(...args)=>announcements.push(args),setStatus:m=>statuses.push(m)}});
      const none=await failed.exportWorld('world_2');
      process.stdout.write(JSON.stringify({{seed:exported.seed,file:globalThis.downloaded,
        type:globalThis.lastBlob.type,parsed:JSON.parse(globalThis.lastBlob.text).world_name,
        none,statuses,kinds:announcements.map(a=>a[0])}}));
    """)
    assert result["seed"] == 4471
    assert result["file"] == "tapurangi-seed-4471.atlas-recipe.json"
    assert result["type"] == "application/json"
    assert result["parsed"] == "Tapurangi"
    assert result["none"] is None
    assert "1 note inside" in result["statuses"][0]
    assert result["statuses"][1] == "no manifest"
    assert result["kinds"] == ["completed", "failed"]


def test_domain_hooks_translate_a_recipe_into_each_editor():
    result = _run(f"""
      const recipe={json.dumps(RECIPE)};
      const nation=nationModule.create({{document,state,storage,fetch:async()=>({{ok:true,json:async()=>({{}})}}),
        escapeHtml:v=>String(v)}});
      const realms=nation.replace(recipe.nation_brief);
      const nationPayload=nation.payload();
      const cleared=nation.replace(null);
      const director=directorModule.create({{document,state,storage,fetch:async()=>({{ok:true,json:async()=>({{}})}}),
        escapeHtml:v=>String(v),...timing}});
      const intentPayload=director.replace(recipe.tectonic_intent);
      const applied=director.applied();
      const emptied=director.replace(null);
      const calls=[];let overrides=0;
      const workshop=workshopModule.create({{document,state:{{terrainImportUpload:null,settingsValues:{{}}}},
        escapeHtml:v=>String(v),updateOverrideCount:()=>overrides++,...timing,
        fetch:async(url,options)=>{{calls.push(JSON.parse(options.body));return {{ok:true,json:async()=>({{
          using_kind:'heightfield',preview_data_url:'',detected:{{}},after:{{land_share:.3}},applied:[]}})}};}}}});
      const restored=workshop.restoreUpload(recipe.terrain_import);
      await new Promise(resolve=>setTimeout(resolve,0));
      const html=nodes['import-workshop'].innerHTML;
      ['header-atlas','header-atlas-world','header-atlas-continents','header-atlas-regions']
        .forEach(id=>{{node(id).checked=true;}});
      const tierRadios=tierNodes;
      const controls=controlsModule.create({{document,state,storage,workflow:{{}},elements:{{}},
        fetch:async()=>({{}}),...timing}});
      const options=controls.applyOptions({{tier:'quick',atlas:false,
        atlas_options:{{quality:'draft',label_output:'named',lake_profile:'major',
          include_continents:false,label_profile:'imax'}}}});
      process.stdout.write(JSON.stringify({{realms,nationPayload,cleared,intentPayload,applied,emptied,
        restored,inspect:calls[0],overrides,
        drawnNote:html.includes('Carried by a recipe'),editLink:html.includes('data-import-draw'),
        tier:tierRadios.find(radio=>radio.checked)?.value||'',
        atlas:node('header-atlas').checked,
        quality:node('header-atlas-quality').value,output:node('header-atlas-label-output').value,
        lake:node('header-lake-display-profile').value,profile:node('header-atlas-label-profile').value,
        continents:node('header-atlas-continents').checked,world:node('header-atlas-world').checked}}));
    """)
    assert result["realms"] == 1
    realm = result["nationPayload"]["realms"][0]
    assert realm["name"] == "Ashford" and realm["homeland"] == {"lat": 12.5, "lon": -30, "radius_km": 600}
    assert result["cleared"] == 0
    intent = result["intentPayload"]
    assert [plate["id"] for plate in intent["plates"]] == ["p1", "p2"]
    assert intent["margins"][0]["between"] == ["p1", "p2"]
    applied = result["applied"]
    assert "drift_bearing_deg" not in applied["plates"][0], "a derived bearing is not authored"
    assert applied["plates"][1]["drift_bearing_deg"] == 45
    assert applied["margins"][0] == {"id": "m1", "name": "", "first": "p1", "second": "p2", "kind": "converge"}
    assert "chain_length" not in applied["hotspots"][0]
    assert result["emptied"] is None
    assert result["restored"] is True
    inspect = result["inspect"]
    assert inspect["kind"] == "heightfield" and inspect["sea_level"] == 0.5
    assert inspect["operations"] == [{"op": "despeckle", "min_cells": 8}]
    assert result["overrides"] >= 1
    assert result["drawnNote"] is True and result["editLink"] is False, \
        "a drawing carried by a recipe cannot be edited on a canvas that is not here"
    assert result["tier"] == "quick" and result["atlas"] is False
    assert result["quality"] == "draft" and result["output"] == "named" and result["lake"] == "major"
    assert result["profile"] == "", "an unknown profile is left alone"
    assert result["continents"] is False and result["world"] is True


def test_the_thesis_reading_suggests_and_applies_cues():
    result = _run("""
      const ids=['brief-thesis','brief-story-frame','brief-geology-age','brief-coasts','brief-land',
        'brief-mountains','brief-temperature','brief-wetness','brief-seasons','brief-rivers','brief-density',
        'brief-maritime','brief-magic','brief-magic-source','brief-magic-cost','brief-name-length',
        'brief-apostrophes','brief-family-relation','brief-family-min','brief-family-max',
        'brief-family-allowed','brief-family-forbidden','brief-must-have','brief-avoid',
        'brief-domestication-hearths','btn-generation-adjust',
        'brief-thesis-reading','btn-brief-example'];
      ids.forEach(node);
      node('brief-temperature').value='temperate';node('brief-maritime').value='mixed';
      node('brief-family-allowed').options=[{value:'',selected:true}];
      node('brief-family-forbidden').options=[{value:'',selected:true}];
      const requests=[];const archetypes=[];const confirmations=[];
      const reading={word_count:20,sentence_count:3,strength:'strong',conflict_count:2,advice:[],
        cues:[{field:'climate.temperature',value:'cold',label:'a cold world',evidence:'glaciated',
                current:'temperate',agrees:false,control:'brief-temperature'},
              {field:'topology.archetype',value:'inland_sea',label:'an inner sea',evidence:'inner sea',
                current:'balanced',agrees:false,control:'header-preset-select'},
              {field:'civilisation.maritime',value:'dominant',label:'a sea-dominant civilisation',
                evidence:'seafaring',current:'dominant',agrees:true,control:'brief-maritime'}]};
      state.briefStarters=[{id:'balanced',brief:{topology:{archetype:'balanced'}},example_thesis:'Example one.'}];
      const controller=briefModule.create({document,state,storage,escapeHtml:v=>String(v),...timing,
        fetch:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});
          if(url==='/api/briefs')return {ok:true,json:async()=>({briefs:state.briefStarters})};
          return {ok:true,json:async()=>reading};},
        applyArchetype:value=>archetypes.push(value),
        requestConfirmation:async()=>{confirmations.push(1);return true;}});
      controller.init();
      node('brief-thesis').value='A warm inner sea; the north is glaciated. Seafaring cities.';
      node('brief-thesis').listeners.input({target:node('brief-thesis')});
      const pending=timers.size;runTimers();
      await new Promise(resolve=>setTimeout(resolve,0));
      const html=nodes['brief-thesis-reading'].innerHTML;
      nodes['brief-thesis-reading'].listeners.click({target:{closest:selector=>
        selector==='[data-thesis-apply]'?{dataset:{thesisApply:'climate.temperature',thesisValue:'cold'}}:null}});
      const afterApply={temperature:node('brief-temperature').value,timers:timers.size};
      runTimers();await new Promise(resolve=>setTimeout(resolve,0));
      nodes['brief-thesis-reading'].listeners.click({target:{closest:selector=>
        selector==='[data-thesis-apply-all]'?{}:null}});
      const afterAll={archetypes,temperature:node('brief-temperature').value};
      nodes['btn-brief-example'].listeners.click({});
      await new Promise(resolve=>setTimeout(resolve,0));
      const afterExample={thesis:node('brief-thesis').value,confirmations:confirmations.length};
      controller.dispose();
      process.stdout.write(JSON.stringify({pending,requests:requests.map(r=>r.url),
        posted:requests.find(r=>r.url==='/api/brief/reading')?.body,
        html:{strong:html.includes('Strong description'),differs:html.includes('2 not applied yet'),
          apply:html.includes('data-thesis-apply="climate.temperature"'),
          all:html.includes('data-thesis-apply-all'),set:html.includes('<em>set</em>')},
        afterApply,afterAll,afterExample,timersLeft:timers.size}));
    """)
    assert result["pending"] == 1, "the reading is debounced, not fired per keystroke"
    assert result["posted"]["thesis"].startswith("A warm inner sea")
    assert result["html"] == {"strong": True, "differs": True, "apply": True, "all": True, "set": True}
    assert result["afterApply"]["temperature"] == "cold"
    assert result["afterApply"]["timers"] == 1, "applying a cue re-reads the thesis"
    assert result["afterAll"]["archetypes"] == ["inland_sea"], \
        "an archetype cue goes through the silhouette path, not a brief select"
    assert result["afterExample"] == {"thesis": "Example one.", "confirmations": 1}
    assert result["timersLeft"] == 0, "dispose cancels the pending reading"


def test_apply_all_puts_the_silhouette_before_the_advanced_cues():
    """Order is the whole correctness of Apply all.

    A silhouette reloads the settings baseline for its preset, which
    discards Advanced changes. Applied in the order the author happened to
    write the sentences, an Apply all could therefore throw away the very
    settings it had just applied — and differently each time, depending on
    which clause came first.
    """
    result = _run("""
      ['brief-thesis','brief-thesis-reading','brief-geology-age','brief-must-have',
       'brief-avoid'].forEach(node);
      const order=[];
      const reading={word_count:20,strength:'strong',conflict_count:3,advice:[],cues:[
        {kind:'setting',field:'settings.n_hotspots',value:{n_hotspots:15},
         label:'hotspot chains',evidence:'island arcs',agrees:false,control:'settings-body'},
        {kind:'brief',field:'geology.age',value:'young',label:'young geology',
         evidence:'volcanic',agrees:false,control:'brief-geology-age'},
        {kind:'brief',field:'topology.archetype',value:'inland_sea',label:'an inner sea',
         evidence:'inner sea',agrees:false,control:'header-preset-select'},
        {kind:'planet',field:'planet.profile',value:'macrotidal',label:'a great moon',
         evidence:'great moon',agrees:false,control:'planet-pills'}]};
      const controller=briefModule.create({document,state,storage,escapeHtml:v=>String(v),...timing,
        fetch:async()=>({ok:true,json:async()=>reading}),
        applyArchetype:async value=>{order.push('archetype:'+value);return true;},
        applyPlanetProfile:async value=>{order.push('planet:'+value);return true;},
        applySettings:values=>{order.push('settings:'+Object.keys(values).join(','));}});
      controller.init();
      node('brief-thesis').value='An inner sea under a great moon; volcanic island arcs.';
      node('brief-thesis').listeners.input({target:node('brief-thesis')});
      runTimers();await new Promise(resolve=>setTimeout(resolve,0));
      await controller.applyAllCues();
      const declined=briefModule.create({document,state,storage,escapeHtml:v=>String(v),...timing,
        fetch:async()=>({ok:true,json:async()=>reading}),
        applyArchetype:async()=>false});
      declined.init();node('brief-geology-age').value='mature';
      await declined.readThesis();
      const refused=await declined.applyCue('topology.archetype','inland_sea');
      controller.dispose();declined.dispose();
      process.stdout.write(JSON.stringify({order,refused,
        ageAfterRefusal:node('brief-geology-age').value}));
    """)
    assert result["order"][:2] == ["archetype:inland_sea", "planet:macrotidal"], (
        "the two that rebuild the settings baseline must go first")
    assert result["order"][-1] == "settings:n_hotspots", (
        "Advanced cues must land on the sheet that will be generated from")
    assert result["refused"] is False, (
        "a silhouette the author declined must not report itself applied")
    assert result["ageAfterRefusal"] == "mature", (
        "and it must not have changed anything else on its way out")


def test_applying_a_continent_check_is_explicit_replaces_only_counts_and_autosaves():
    result = _run("""
      const reading={strength:'workable',word_count:6,conflict_count:1,
        cues:[{field:'must_have.continent_count',value:'3',label:'exactly 3 major continents',
          evidence:'Three continents',current:['five continents'],replace_rules:['five continents']}],
        search_contract:{checks:[{mode:'must',label:'five continents',scored:true,target:'exactly 5 major continents'},
          {mode:'must',label:'a single strait',scored:false}],note:'Review other story details.'}};
      const controller=briefModule.create({document,state,storage,...timing,escapeHtml:String,
        fetch:async()=>({ok:true,json:async()=>reading})});
      controller.init();
      node('brief-thesis').value='Three continents surround a contested sea.';
      node('brief-must-have').value='five continents, a single strait';
      controller.collect();await controller.readThesis();
      const before=node('brief-must-have').value;
      const html=node('brief-thesis-reading').innerHTML;
      controller.applyCue('must_have.continent_count','3');
      controller.applyCue('must_have.continent_count','3');
      const after=node('brief-must-have').value;
      const saved=JSON.parse(stored.get('fantasymap.worldBrief'));
      controller.dispose();
      process.stdout.write(JSON.stringify({before,after,html,saved}));
    """)
    assert result['before'] == 'five continents, a single strait'
    assert result['after'] == 'a single strait, exactly 3 major continents'
    assert 'Replace check' in result['html']
    assert 'it measures 1 thing' in result['html']
    assert '1 is yours to judge' in result['html']
    assert [rule['rule'] for rule in result['saved']['must_have']] == [
        'a single strait', 'exactly 3 major continents']


def test_reading_invalidates_inflight_results_and_offers_retry_without_stale_guidance():
    result = _run("""
      const pending=[];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:()=>new Promise(resolve=>pending.push(resolve))});
      controller.init();
      const old=controller.readThesis();
      node('brief-thesis').value='Three continents';
      node('brief-thesis').listeners.input();
      pending.shift()({ok:true,json:async()=>({strength:'thin',word_count:1,
        cues:[],search_contract:{checks:[]}})});
      await old;
      const stale=state.briefReading;
      const fresh=controller.readThesis();
      pending.shift()({ok:true,json:async()=>({strength:'workable',word_count:2,
        cues:[{field:'must_have.continent_count',label:'exactly 3 continents',
          evidence:'Three continents',agrees:false}],
        search_contract:{topology_checks:[{label:'Major continent variety',
          scored:true,target:'3 to 7'}],checks:[]}})});
      await fresh;
      const ready=node('brief-thesis-reading').innerHTML;
      const failed=controller.readThesis();
      pending.shift()({ok:false,json:async()=>({error:'offline'})});await failed;
      const html=node('brief-thesis-reading').innerHTML;
      const cleared=state.briefReading;
      controller.dispose();
      process.stdout.write(JSON.stringify({stale:stale??null,ready,html,cleared}));
    """)
    assert result['stale'] is None
    assert 'it measures 1 thing' in result['ready']
    assert '1 suggestion not applied' in result['ready']
    assert 'data-reading-retry' in result['html']
    assert 'Retry search checks' in result['html']
    assert result['cleared'] is None
    assert 'Could not refresh' in result['html']
    assert 'Major continent variety' not in result['html']


def test_limits_choices_load_once_when_limits_is_opened_not_on_every_init():
    result = _run("""
      const urls=[];
      const limits={features:[{id:'islands',label:'Many islands',rule:'many islands',group:'Land',
          metric:'island_count',modes:['prefer'],targets:{prefer:'12 or more'}}],
        metrics:[{id:'island_count',label:'Mapped islands',min:0,max:500,unit:'',note:''}],presets:[]};
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async url=>{urls.push(url);return {ok:true,json:async()=>({limits})};}});
      controller.init();controller.dispose();controller.init();
      const atInit=urls.filter(url=>url.includes('vocabulary')).length;
      await node('brief-tab-limits').listeners.click();
      await node('brief-section-limits').listeners.focusin();
      await node('brief-tab-limits').listeners.click();
      controller.dispose();
      process.stdout.write(JSON.stringify({atInit,
        opened:urls.filter(url=>url.includes('vocabulary')).length}));
    """)
    assert result == {"atInit": 0, "opened": 1}


def test_each_applied_area_names_itself_on_its_remove_button():
    result = _run("""
      state.activeBrief={thesis:'Mountains in the north',region_briefs:[
        {id:'edit_thesis_aaaaaaaaaaaa',shape:'circle',name:'Mountains · north',text:'mountains',
         lat:45,lon:0,radius_km:1000,enabled:true}]};
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({strength:'thin',cues:[],places:{proposals:[],leftovers:[]},
          search_contract:{checks:[]}})})});
      controller.init();await controller.readThesis();controller.dispose();
      process.stdout.write(JSON.stringify(node('brief-placed-features').innerHTML));
    """)
    assert 'aria-label="Remove Mountains · north"' in result


def test_reading_uses_the_selected_shape_when_restoring_an_older_brief():
    result = _run("""
      state.activePreset='archipelago';
      state.activeBrief={topology:{archetype:'balanced'},thesis:'Three continents'};
      let body;
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async(url,options)=>{body=JSON.parse(options.body);
          return {ok:true,json:async()=>({strength:'empty',search_contract:{checks:[]}})};}});
      controller.init();await controller.readThesis();controller.dispose();
      process.stdout.write(JSON.stringify(body));
    """)
    assert result['brief']['topology']['archetype'] == 'archipelago'


def test_a_fold_the_author_opened_outlives_the_apply_that_rebuilds_the_reading():
    """Applying a folded cue must not shut the fold on its neighbours.

    The reading is re-read after every Apply and repainted from scratch, so
    a fold opened by the author is the one piece of the panel the author
    owns rather than the reading. Opening "3 more", applying one of the
    three and losing the other two is the whole of the bug this pins.
    """
    result = _run("""
      ['brief-thesis','brief-thesis-reading','brief-temperature','brief-wetness',
       'brief-geology-age','brief-coasts','brief-rivers','brief-must-have',
       'brief-avoid'].forEach(node);
      const cue=(field,value,control,evidence)=>({field,value,control,evidence,
        kind:'brief',label:evidence,agrees:false});
      const reading={word_count:40,strength:'strong',conflict_count:5,advice:[],
        cues:[cue('climate.temperature','cold','brief-temperature','glaciated'),
              cue('climate.wetness','arid','brief-wetness','arid'),
              cue('geology.age','ancient','brief-geology-age','eroded'),
              cue('geology.coasts','fjorded','brief-coasts','fjorded'),
              cue('hydrology.great_rivers','many','brief-rivers','few mighty rivers')],
        search_contract:{checks:[{mode:'must',label:'one continent',scored:true,
          target:'exactly 1 major continent'}],note:'Review the rest yourself.'}};
      const controller=briefModule.create({document,state,storage,escapeHtml:v=>String(v),
        ...timing,fetch:async()=>({ok:true,json:async()=>reading})});
      controller.init();
      node('brief-thesis').value='One great continent, ancient and eroded, arid within.';
      await controller.readThesis();
      const host=node('brief-thesis-reading');
      const closed=host.innerHTML;
      // A re-read that says exactly the same thing leaves the panel alone.
      host.innerHTML='UNTOUCHED';
      await controller.readThesis();
      const quiet=host.innerHTML;
      // The author opens the fold; the details reports its own new state.
      host.listeners.toggle({target:{open:true,dataset:{fold:'more-brief',foldOpen:'0'}}});
      await controller.applyCue('hydrology.great_rivers','many');
      runTimers();await new Promise(resolve=>setTimeout(resolve,0));
      const opened=host.innerHTML;
      // And closing it again is just as much the author's answer.
      host.listeners.toggle({target:{open:false,dataset:{fold:'more-brief',foldOpen:'1'}}});
      await controller.readThesis();
      const reclosed=host.innerHTML;
      controller.dispose();
      process.stdout.write(JSON.stringify({quiet,
        closed:{fold:closed.includes('data-fold="more-brief" data-fold-open="0"'),
          open:closed.includes('data-fold-open="0" open'),more:closed.includes('1 more'),
          checks:closed.includes('data-fold="search-checks" data-fold-open="1" open')},
        opened:opened.includes('data-fold="more-brief" data-fold-open="1" open'),
        reclosed:reclosed.includes('data-fold="more-brief" data-fold-open="0"'),
        rivers:node('brief-rivers').value}));
    """)
    assert result['quiet'] == 'UNTOUCHED', (
        "a reading that reads the same must not replace the panel under the cursor")
    assert result['closed'] == {'fold': True, 'open': False, 'more': True,
                                'checks': True}, (
        "the fold starts closed and is keyed; the search checks stand open "
        "in the reading's own column beside the brief")
    assert result['rivers'] == 'many', "the folded cue still applies to its control"
    assert result['opened'] is True, (
        "the repaint that follows Apply must bring the opened fold back open")
    assert result['reclosed'] is True, "and a fold the author closed stays closed"


def test_the_recipe_module_is_wired_into_the_app_and_the_markup():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    dashboard = (WEB / 'world-dashboard.js').read_text(encoding='utf-8')
    assert index.index('src="generation-recipes.js"') < index.index('src="world-recipe.js"') < index.index('src="app.js"')
    for identifier in ('btn-settings-import-recipe', 'settings-recipe-file', 'brief-thesis-reading', 'btn-brief-example'):
        assert f'id="{identifier}"' in index
    assert 'id="btn-settings-import-world-recipe"' not in index and 'id="settings-world-recipe-file"' not in index
    for action in ('replicate-world', 'export-world-recipe', 'reuse-world-recipe'):
        assert f'data-ui-action="{action}"' in dashboard
    result = run_app_sections({'settings': 'create-settings', 'shell': 'shell'}, """
      const calls=[];let recipe,generation;global.localStorage={};state.activeWorldId='saved';
      window.AtlasWorldRecipe={create:options=>{recipe=options;return {apply:(...args)=>{calls.push(['apply',...args]);return 'applied';},
        importRaw:(...args)=>{calls.push(['import',...args]);return 'imported';},
        replicateWorld:(world,options)=>calls.push(['replicate',world,options.control.dataset.uiAction]),
        exportWorld:(world,options)=>calls.push(['export',world,options.control.dataset.uiAction])};}};
      window.AtlasGenerationRecipes={create:options=>{generation=options;return {};}};
      services.worldRecipeDomain=settings.composeWorldRecipeDomain();settings.composeGenerationRecipesDomain();
      services.nationBriefDomain={replace:value=>calls.push(['nation',value])};
      services.importWorkshopDomain={restoreUpload:value=>calls.push(['terrain',value])};
      const collected={kind:'cartovox-world-recipe'};actions.collectWorldRecipe=()=>collected;
      // The generation recipe captures the callback at composition time.
      settings.composeGenerationRecipesDomain();
      generation.applyWorldRecipe({id:'recipe'},{includeSeed:false});generation.importWorldRecipe({kind:'world'},{label:'Imported'});
      recipe.hooks.applyNationBrief({realms:[{id:'r1'}]});recipe.hooks.restoreTerrainUpload({id:'drawing'});
      let click;document.addEventListener=(event,callback)=>{if(event==='click')click=callback;};
      actions.reuseWorldRecipe=()=>calls.push(['reuse']);shell.setupDelegatedActions();
      for(const uiAction of ['replicate-world','export-world-recipe','reuse-world-recipe']){
        const control={tagName:'BUTTON',dataset:{uiAction},hasAttribute:()=>false};
        click({target:{closest:()=>control},preventDefault(){}});
      }
      return {calls,collected:generation.collectWorldRecipe()};
    """)
    assert result == {'calls': [['apply', {'id': 'recipe'}, {'includeSeed': False}],
        ['import', {'kind': 'world'}, {'label': 'Imported'}], ['nation', {'realms': [{'id': 'r1'}]}],
        ['terrain', {'id': 'drawing'}], ['replicate', 'saved', 'replicate-world'],
        ['export', 'saved', 'export-world-recipe'], ['reuse']], 'collected': {'kind': 'cartovox-world-recipe'}}


def test_another_like_a_library_world_reads_its_foundation_not_its_current_terrain():
    """The Library card's "Build another like this" (app-shell.js
    replicate-library-world): no seed, the card's own name, and the recipe
    without the world's current terrain, which as JSON is larger than any
    request the studio reads."""
    result = _run(f"""
      const recipe={json.dumps(RECIPE)};
      const fetches=[];
      const hooks=new Proxy({{}},{{get:()=>async()=>true}});
      const controller=recipeModule.create({{document,state,Blob,URL,hooks,
        fetch:async(url,options)=>{{fetches.push(url);
          if(url.startsWith('/api/worlds/'))return {{ok:true,json:async()=>recipe}};
          return {{ok:true,json:async()=>({{recipe:JSON.parse(options.body).recipe,notes:[],problems:[],
            summary:{{seed:4471,preset:'balanced',world_name:'Other'}}}})}};}},
        requestConfirmation:async options=>{{globalThis.dialog=options;return false;}},
        announce:()=>{{}},setStatus:()=>{{}}}});
      await controller.replicateWorld('world_1',{{includeSeed:false,currentTerrain:false,
        label:'Satoshima',eyebrow:'Build another like this'}});
      process.stdout.write(JSON.stringify({{fetches,dialog:globalThis.dialog}}));
    """)
    assert result["fetches"][0] == "/api/worlds/world_1/recipe?embed_terrain=1"
    assert result["dialog"]["title"] == "Load Satoshima into Create?"
    assert result["dialog"]["eyebrow"] == "Build another like this"
    assert "seed 4471" not in result["dialog"]["description"]


def test_a_sharing_code_pasted_into_the_description_is_offered_as_a_code():
    result = _run("""
      const fetches=[];
      const controller=recipeModule.create({document,state,Blob,URL,hooks:{},
        fetch:async(url,options)=>{fetches.push([url,JSON.parse(options.body)]);
          return {ok:false,json:async()=>({error:'That code is from a newer CartoVox.'})};},
        requestConfirmation:async()=>true,
        announce:(...args)=>globalThis.announced=args,setStatus:()=>{}});
      const listeners={};document.addEventListener=(name,handler)=>{listeners[name]=handler;};
      controller.init();
      const paste=(text,target=node('brief-thesis'))=>{let stopped=false;
        listeners.paste({target,clipboardData:{getData:()=>text},preventDefault(){stopped=true;}});return stopped;};
      const elsewhere=paste('CVX1.abc',node('brief-must-have'));
      const story=paste('A warm inner sea.');
      const code=paste('  CVX1.eNptVMty2zAM_JWOzk6m  ');
      await new Promise(resolve=>setImmediate(resolve));
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({elsewhere,story,code,fetches,announced:globalThis.announced,
        check:[controller.isSharingCode('CVX1.abc_-.9f3a'),controller.isSharingCode('CVX1 abc')]}));
    """)
    assert result["elsewhere"] is False
    assert result["story"] is False
    assert result["code"] is True
    assert result["fetches"] == [["/api/recipe/code/decode", {"code": "CVX1.eNptVMty2zAM_JWOzk6m"}]]
    assert result["announced"][:2] == ["failed", "Sharing code not loaded"]
    assert result["check"] == [True, False]
