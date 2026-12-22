"""Executable lifecycle and data-boundary contracts for generation recipes."""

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
    module = (WEB / "generation-recipes.js").as_posix()
    source = textwrap.dedent(f"""
      const recipeModule=require({json.dumps(module)});
      function control(id){{return {{id,value:'balanced',hidden:false,
        textContent:'',classList:{{values:new Set(['hidden']),
          add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}}}},
        click(){{this.clicked=true;}}}};}}
      const nodes=new Map(['settings-recipe-status','settings-draft-status',
        'generation-recipe-note',
        'generation-recipe-text'].map(id=>[id,control(id)]));
      const select=control('header-preset-select');
      const modal=control('generation-modal');
      const links=[];
      const document={{getElementById:id=>nodes.get(id)||null,
        createElement:()=>{{const link=control('a');links.push(link);return link;}}}};
      const values=new Map();
      const storage={{getItem:key=>values.has(key)?values.get(key):null,
        setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)}};
      const state={{presets:[{{id:'balanced',name:'Balanced'}},{{id:'islands',name:'Islands'}}],
        activePreset:'balanced',settingsBaseline:{{width:100,height:50}}}};
      let overrides={{}};const calls=[];let timerId=0;const timers=new Map();
      const base={{document,state,storage,elements:{{headerPresetSelect:select,
        generationModal:modal}},Blob:class {{constructor(parts,options){{this.parts=parts;this.options=options;}}}},
        URL:{{createObjectURL:()=> 'blob:recipe',revokeObjectURL:url=>calls.push(['revoke',url])}},
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>{{calls.push(['cancel',id]);timers.delete(id);}},
        collectSettingsOverrides:()=>overrides,
        requestTextInput:async()=> 'My recipe',renderPresetOptions:()=>calls.push(['render']),
        syncPresetUI:preset=>{{calls.push(['preset',preset]);state.activePreset=preset;select.value=preset;}},
        loadSettingsSchema:async options=>{{calls.push(['schema',options]);overrides={{...options.values}};}},
        switchTab:tab=>calls.push(['tab',tab]),
        requestConfirmation:async options=>{{calls.push(['confirm',options.title]);return true;}}}};
      (async()=>{{{script}}})().catch(error=>{{console.error(error);process.exit(1);}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_store_sanitizes_records_and_caps_only_authored_slots():
    result = _run("""
      const controller=recipeModule.create(base);
      const saved=[{id:'recipe-auto',name:' Last generated ',preset:'balanced',overrides:{width:2}}];
      for(let index=1;index<=27;index+=1)saved.push({id:`recipe-${index}`,
        name:` Recipe ${index} `,preset:'balanced',overrides:{width:index}});
      saved.push({id:'bad',name:'',overrides:null});
      values.set('cartovox.recipes.v1',JSON.stringify(saved));
      const read=controller.readRecipes();
      process.stdout.write(JSON.stringify({length:read.length,first:read[0],
        last:read.at(-1),clean:controller.cleanRecipeName(' a\\u0000  b '),
        next:controller.newRecipeId(read)}));
    """)
    assert result["length"] == 25
    assert result["first"]["id"] == "recipe-auto"
    assert result["last"]["id"] == "recipe-24"
    assert result["clean"] == "a b"
    assert result["next"] == "recipe-25"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_last_generation_recipe_names_the_world_and_keeps_its_starting_preset():
    result = _run("""
      const controller=recipeModule.create(base);
      overrides={width:120};
      const provisional=controller.rememberGenerationRecipe('islands');
      const named=controller.nameGenerationRecipe(provisional, 'Narrows');
      controller.setGenerationRecipeNote(named);
      const typed=controller.rememberGenerationRecipe('islands','Tern Coast');
      process.stdout.write(JSON.stringify({
        provisional,named,typed,note:nodes.get('generation-recipe-text').textContent,
        saved:controller.readRecipes()[0],
      }));
    """)
    assert result["provisional"]["name"] == "Last generated · from Islands"
    assert result["named"]["name"] == "Last generated · Narrows"
    assert result["named"]["preset"] == "islands"
    assert result["named"]["overrides"] == {"width": 120}
    assert "Last generated · Narrows" in result["note"]
    assert result["typed"] == result["saved"]
    assert result["typed"]["name"] == "Last generated · Tern Coast"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_import_validation_rejects_hostile_shape_and_reports_preset_fallback():
    result = _run("""
      const controller=recipeModule.create(base);
      const invalid=controller.validateRecipe('{broken',[]);
      const checked=controller.validateRecipe({name:'Imported',preset:'gone',
        overrides:{width:120,'../../path':1,nested:{bad:true},height:60}},[]);
      process.stdout.write(JSON.stringify({invalid,checked}));
    """)
    assert result["invalid"]["recipe"] is None
    assert "not valid JSON" in result["invalid"]["problems"][0]
    assert result["checked"]["recipe"]["preset"] == "balanced"
    assert result["checked"]["recipe"]["overrides"] == {
        "width": 120, "height": 60,
    }
    assert len(result["checked"]["notes"]) == 3


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_draft_waits_for_restore_filters_non_settings_and_disposes_timer():
    result = _run("""
      const controller=recipeModule.create(base);overrides={width:120,brief_flag:true};
      controller.writeSettingsDraft();const before=values.size;
      await controller.restoreSettingsDraft();controller.writeSettingsDraft();
      const draft=JSON.parse(values.get('cartovox.settingsDraft.v1'));
      controller.queueSettingsDraft();const pending=[...timers.values()][0];
      controller.dispose();
      process.stdout.write(JSON.stringify({before,draft,pendingDelay:pending.delay,
        timers:timers.size,calls}));
    """)
    assert result["before"] == 0
    assert result["draft"]["overrides"] == {"width": 120}
    assert result["pendingDelay"] == 400
    assert result["timers"] == 0
    assert result["calls"] == [["cancel", 1]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_change_still_debouncing_is_not_undone_by_a_restore():
    # Continue to Build reopens Create, which restores the draft; a change
    # made less than the debounce before must survive it.
    result = _run("""
      const controller=recipeModule.create(base);
      await controller.restoreSettingsDraft();overrides={width:120};
      controller.writeSettingsDraft();overrides={width:144};
      controller.queueSettingsDraft();
      await controller.restoreSettingsDraft();
      controller.dispose();
      process.stdout.write(JSON.stringify({overrides,timers:timers.size}));
    """)
    assert result["overrides"] == {"width": 144}
    assert result["timers"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pagehide_flushes_the_debounce_and_restored_draft_is_announced():
    result = _run("""
      const life={listeners:{},addEventListener(type,handler){this.listeners[type]=handler;},
        removeEventListener(type,handler){if(this.listeners[type]===handler)
          delete this.listeners[type];}};
      const controller=recipeModule.create({...base,window:life});
      await controller.restoreSettingsDraft();overrides={width:144};
      controller.queueSettingsDraft();life.listeners.pagehide();
      const saved=JSON.parse(values.get('cartovox.settingsDraft.v1'));
      const savedStatus=nodes.get('settings-draft-status').textContent;
      const second=recipeModule.create({...base,window:{}});
      await second.restoreSettingsDraft();
      const recovered=nodes.get('settings-draft-status').textContent;
      controller.dispose();second.dispose();
      process.stdout.write(JSON.stringify({saved,savedStatus,recovered,
        pagehideStillInstalled:Boolean(life.listeners.pagehide)}));
    """)
    assert result["saved"]["overrides"] == {"width": 144}
    assert result["saved"]["savedAt"].endswith("Z")
    assert "Draft saved locally" in result["savedStatus"]
    assert "Recovered 1 Advanced change" in result["recovered"]
    assert result["pagehideStillInstalled"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recipe_applies_preset_before_schema_and_reports_partial_application():
    result = _run("""
      values.set('cartovox.recipes.v1',JSON.stringify([{id:'recipe-1',
        name:'Coast study',preset:'islands',overrides:{width:144,height:72}}]));
      const controller=recipeModule.create({...base,
        loadSettingsSchema:async options=>{calls.push(['schema',options]);overrides={width:144};}});
      const applied=await controller.applyRecipe('recipe-1');
      process.stdout.write(JSON.stringify({applied,calls,selection:select.value,
        status:nodes.get('settings-recipe-status').textContent}));
    """)
    assert result["applied"] is True
    assert result["calls"][0] == ["preset", "islands"]
    assert result["calls"][1][0] == "schema"
    assert result["selection"] == "recipe-1"
    assert "1 of 2 settings applied" in result["status"]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-settings', 'generationRecipesDomain', [
        ('readRecipes', 'readRecipes', []),
        ('writeRecipes', 'writeRecipes', ['sample-recipes']),
        ('validateRecipe', 'validateRecipe', ['sample-raw', 'sample-existing']),
        ('saveCurrentRecipe', 'saveCurrentRecipe', []),
        ('rememberGenerationRecipe', 'rememberGenerationRecipe', ['sample-preset', 'sample-name']),
        ('nameGenerationRecipe', 'nameGenerationRecipe', ['sample-record', 'sample-name']),
        ('queueSettingsDraft', 'queueSettingsDraft', []),
        ('restoreSettingsDraft', 'restoreSettingsDraft', []),
        ('setGenerationRecipeNote', 'setGenerationRecipeNote', ['sample-record']),
        ('adjustGeneratedRecipe', 'adjustGeneratedRecipe', []),
        ('confirmPresetChange', 'confirmPresetChange', ['sample-label']),
        ('applyRecipe', 'applyRecipe', ['sample-recipeId']),
    ])


WORLD = {
    "seed": 4471, "brief": {"thesis": "A warm inner sea."},
    "nation_brief": {"realms": [{"name": "Ashford"}]},
    "tectonic_intent": {"plates": [{"id": "p1"}]},
    "tier": "quick", "atlas": False, "atlas_options": {"quality": "draft"},
    "terrain_import": {"name": "map.png", "data_url": "data:image/png;base64,AAAA",
                       "interpretation": {"kind": "heightfield", "confirmed": True},
                       "drawn": {"strokes": 2}},
}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_save_keeps_the_whole_sheet_and_export_writes_the_world_recipe_file():
    result = _run(f"""
      const world={json.dumps(WORLD)};
      class CapturingBlob extends base.Blob {{constructor(parts,options){{super(parts,options);globalThis.blob=this;}}}}
      const controller=recipeModule.create({{...base,Blob:CapturingBlob,collectWorldRecipe:()=>({{...world,
        preset:'balanced',overrides:{{width:120}}}})}});
      overrides={{width:120}};
      await controller.saveCurrentRecipe();
      const saved=controller.readRecipes()[0];
      select.value=saved.id;
      controller.exportCurrentRecipe();
      const big={{...world,terrain_import:{{...world.terrain_import,
        data_url:'data:image/png;base64,'+'A'.repeat(2*1024*1024)}}}};
      const bigController=recipeModule.create({{...base,collectWorldRecipe:()=>big,
        requestTextInput:async options=>{{globalThis.prompt=options.description;return 'Big';}}}});
      await bigController.saveCurrentRecipe();
      const bigSaved=controller.readRecipes().find(row=>row.name==='Big');
      process.stdout.write(JSON.stringify({{saved,exported:JSON.parse(globalThis.blob.parts[0]),
        file:links[0].download,prompt:globalThis.prompt,bigTerrain:bigSaved.world.terrain_import,
        status:nodes.get('settings-recipe-status').textContent}}));
    """)
    saved = result["saved"]
    assert saved["schemaVersion"] == 2 and saved["overrides"] == {"width": 120}
    assert saved["world"]["seed"] == 4471
    assert saved["world"]["nation_brief"]["realms"][0]["name"] == "Ashford"
    assert saved["world"]["terrain_import"]["interpretation"]["confirmed"] is False, \
        "a kept map is confirmed again when it is loaded"
    assert saved["world"]["terrain_import"]["drawn"] == {"strokes": 2}
    exported = result["exported"]
    assert exported["kind"] == "cartovox-world-recipe"
    assert exported["world_name"] == "My recipe" and exported["seed"] == 4471
    assert exported["overrides"] == {"width": 120}
    assert exported["terrain_import"]["data_url"] == "data:image/png;base64,AAAA"
    assert result["file"] == "my-recipe.atlas-recipe.json"
    assert "too large to keep in the list" in result["prompt"]
    assert result["bigTerrain"]["data_url"] == "" and result["bigTerrain"]["interpretation"]["kind"] == "heightfield"
    assert "was not kept in the list" in result["status"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saving_says_when_a_guide_layer_is_left_out():
    result = _run(f"""
      const world={json.dumps(WORLD)};
      const guided={{...world,terrain_import:{{...world.terrain_import,
        guides:{{height:{{name:'h.png',data_url:'data:image/png;base64,'+'A'.repeat(2*1024*1024)}}}}}}}};
      const controller=recipeModule.create({{...base,collectWorldRecipe:()=>guided,
        requestTextInput:async options=>{{globalThis.prompt=options.description;return 'Guided';}}}});
      await controller.saveCurrentRecipe();
      const saved=controller.readRecipes().find(row=>row.name==='Guided');
      process.stdout.write(JSON.stringify({{prompt:globalThis.prompt,terrain:saved.world.terrain_import,
        status:nodes.get('settings-recipe-status').textContent}}));
    """)
    assert result["terrain"]["data_url"] and "guides" not in result["terrain"]
    assert "guide layers are too large" in result["prompt"]
    assert "guide layers are too large" in result["status"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_variation_choices_travel_through_save_export_and_import():
    """The Candidates step's variation choices are part of the sheet: a saved
    recipe keeps them, its file carries them, and an imported file that the
    importer validated is kept with them."""
    choices = {"axes": ["mountains"], "strength": 2, "ranking": "fit",
               "keep_disabled": True, "count": 6, "trial_budget": 48}
    result = _run(f"""
      const world={{...{json.dumps(WORLD)},variation_choices:{json.dumps(choices)}}};
      class CapturingBlob extends base.Blob {{constructor(parts,options){{super(parts,options);globalThis.blob=this;}}}}
      const controller=recipeModule.create({{...base,Blob:CapturingBlob,
        collectWorldRecipe:()=>({{...world,preset:'balanced',overrides:{{width:120}}}}),
        importWorldRecipe:async raw=>({{applied:['x'],recipe:raw,summary:{{}},notes:[]}})}});
      overrides={{width:120}};
      await controller.saveCurrentRecipe();
      select.value=controller.readRecipes()[0].id;
      controller.exportCurrentRecipe();
      const exported=JSON.parse(globalThis.blob.parts[0]);
      await controller.importRecipeText(JSON.stringify({{...exported,world_name:'Shared'}}),'shared.json');
      process.stdout.write(JSON.stringify({{saved:controller.readRecipes()[0].world.variation_choices,
        exported:exported.variation_choices,
        imported:controller.readRecipes().find(row=>row.name==='Shared').world.variation_choices}}));
    """)
    assert result["saved"] == result["exported"] == result["imported"] == choices


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_recipes_are_listed_in_advanced_settings_and_a_row_loads_one():
    # Testers saved a recipe in Advanced settings and found nothing there:
    # it only ever went to the World shape picker. The list beside Save,
    # Export and Import shows every saved recipe and loads it on a click.
    result = _run(f"""
      function element(tag){{const node={{tag,children:[],attributes:{{}},dataset:{{}},
        classList:{{values:new Set(),add(name){{this.values.add(name);}}}},
        textContent:'',appendChild(child){{this.children.push(child);return child;}},
        append(...kids){{this.children.push(...kids);}},
        replaceChildren(...kids){{this.children=kids;}},
        setAttribute(name,value){{this.attributes[name]=value;}}}};
        Object.defineProperty(node,'className',{{set(value){{value.split(' ').forEach(name=>this.classList.add(name));}},
          get(){{return Array.from(this.classList.values).join(' ');}}}});return node;}}
      const list=element('ul');let clickHandler=null;
      list.addEventListener=(type,handler)=>{{if(type==='click')clickHandler=handler;}};
      const listDocument={{getElementById:id=>id==='settings-recipe-list'?list:nodes.get(id)||null,
        createElement:tag=>element(tag)}};
      const controller=recipeModule.create({{...base,document:listDocument,
        collectWorldRecipe:()=>({{seed:9,preset:'balanced',overrides:{{width:120}},tier:'quick'}})}});
      await controller.restoreSettingsDraft();
      const emptyText=list.children[0].textContent;
      overrides={{width:120}};
      await controller.saveCurrentRecipe();
      const rows=list.children.map(row=>({{current:row.classList.values.has('is-current'),
        id:row.children[0].dataset.recipeId,name:row.children[0].children[0].textContent,
        meta:row.children[0].children[1].textContent}}));
      select.value='islands';controller.syncRecipeControls();
      const afterSwitch=list.children.map(row=>row.classList.values.has('is-current'));
      const load=list.children[0].children[0];
      await clickHandler({{target:{{closest:()=>load}}}});
      await new Promise(resolve=>setImmediate(resolve));
      process.stdout.write(JSON.stringify({{emptyText,rows,afterSwitch,selected:select.value,
        status:nodes.get('settings-recipe-status').textContent}}));
    """)
    assert "No saved recipes yet" in result["emptyText"]
    assert result["rows"] == [{
        "current": True, "id": "recipe-1", "name": "My recipe",
        "meta": "seed 9, 1 setting, Quick output",
    }]
    assert result["afterSwitch"] == [False]
    assert result["selected"] == "recipe-1"
    assert result["status"].startswith('Loaded "My recipe"')


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_saved_world_recipe_is_applied_whole_and_the_tab_stays_put():
    result = _run(f"""
      const world={json.dumps(WORLD)};
      const applied=[];
      values.set('cartovox.recipes.v1',JSON.stringify([
        {{id:'recipe-1',name:'Whole',preset:'islands',overrides:{{width:144}},world}},
        {{id:'recipe-2',name:'Settings only',preset:'balanced',overrides:{{width:99}}}}]));
      const controller=recipeModule.create({{...base,
        applyWorldRecipe:async(recipe,options)=>{{applied.push({{recipe,options}});}}}});
      const whole=await controller.applyRecipe('recipe-1');
      const wholeStatus=nodes.get('settings-recipe-status').textContent;
      const selection=select.value;
      const legacy=await controller.applyRecipe('recipe-2');
      process.stdout.write(JSON.stringify({{whole,legacy,applied,wholeStatus,selection,calls}}));
    """)
    assert result["whole"] is True and result["legacy"] is True
    (call,) = result["applied"]
    assert call["options"] == {"includeSeed": True, "stay": True}
    assert call["recipe"]["kind"] == "cartovox-world-recipe"
    assert call["recipe"]["seed"] == 4471 and call["recipe"]["preset"] == "islands"
    assert call["recipe"]["overrides"] == {"width": 144}
    assert result["selection"] == "recipe-1"
    assert "seed 4471" in result["wholeStatus"] and "a realm roster of 1 realm" in result["wholeStatus"]
    # The settings-only record still takes the old road.
    assert ["preset", "balanced"] in result["calls"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_one_import_routes_by_file_kind_and_keeps_a_world_recipe_in_the_list():
    result = _run(f"""
      const world={json.dumps(WORLD)};
      const imported=[];
      const controller=recipeModule.create({{...base,
        importWorldRecipe:async(raw,options)=>{{imported.push(options);
          return {{applied:['x'],recipe:{{...raw,overrides:{{width:7}},preset:'islands'}},summary:{{}},notes:[]}};}}}});
      const worldFile=JSON.stringify({{kind:'cartovox-world-recipe',schema_version:1,world_name:'Shared',
        seed:9,preset:'islands',overrides:{{width:7}},...world}});
      const fromWorld=await controller.importRecipeText(worldFile,'shared.atlas-recipe.json');
      const afterWorld=controller.readRecipes();
      const legacy=await controller.importRecipeText(JSON.stringify({{name:'Old',preset:'balanced',
        overrides:{{width:3}}}}),'old.json');
      const afterLegacy=controller.readRecipes();
      const bad=await controller.importRecipeText('{{nope','x.json');
      process.stdout.write(JSON.stringify({{fromWorld:Boolean(fromWorld),imported,
        stored:afterWorld.map(row=>({{name:row.name,seed:row.world?.seed,preset:row.preset}})),
        legacy:Boolean(legacy),afterLegacy:afterLegacy.map(row=>row.name),bad,
        confirmed:calls.filter(call=>call[0]==='confirm').map(call=>call[1]),
        status:nodes.get('settings-recipe-status').textContent}}));
    """)
    assert result["fromWorld"] is True
    assert result["imported"][0]["eyebrow"] == "Import recipe"
    assert result["imported"][0]["label"] == "Shared"
    assert result["stored"] == [{"name": "Shared", "seed": 4471, "preset": "islands"}]
    assert result["legacy"] is True
    assert result["afterLegacy"] == ["Shared", "Old"]
    assert result["confirmed"] == ['Import "Old"?'], "only the settings-only road confirms here; the world road confirms inside its importer"
    assert result["bad"] is None
    assert result["status"] == "That file is not valid JSON."
