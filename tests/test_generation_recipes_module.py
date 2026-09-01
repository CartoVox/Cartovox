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
      values.set('atlasStudio.recipes.v1',JSON.stringify(saved));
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
      const draft=JSON.parse(values.get('atlasStudio.settingsDraft.v1'));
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
def test_pagehide_flushes_the_debounce_and_restored_draft_is_announced():
    result = _run("""
      const life={listeners:{},addEventListener(type,handler){this.listeners[type]=handler;},
        removeEventListener(type,handler){if(this.listeners[type]===handler)
          delete this.listeners[type];}};
      const controller=recipeModule.create({...base,window:life});
      await controller.restoreSettingsDraft();overrides={width:144};
      controller.queueSettingsDraft();life.listeners.pagehide();
      const saved=JSON.parse(values.get('atlasStudio.settingsDraft.v1'));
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
      values.set('atlasStudio.recipes.v1',JSON.stringify([{id:'recipe-1',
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


def test_module_loads_before_create_presets_and_app_keeps_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "generation-recipes.js").read_text(encoding="utf-8")
    assert index.index('src="generation-recipes.js"') < index.index(
        'src="create-presets.js"')
    assert "const generationRecipesDomain = window.AtlasGenerationRecipes.create({" in app
    for name in (
        "readRecipes", "writeRecipes", "validateRecipe", "saveCurrentRecipe",
        "rememberGenerationRecipe", "queueSettingsDraft",
        "restoreSettingsDraft", "setGenerationRecipeNote",
        "adjustGeneratedRecipe", "confirmPresetChange", "applyRecipe",
    ):
        assert f"function {name}" in app
        assert f"generationRecipesDomain.{name}" in app
    assert "function dispose()" in source
