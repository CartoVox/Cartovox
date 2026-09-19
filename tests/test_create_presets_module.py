"""Executable contracts for the Create preset selector controller."""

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
    module = (WEB / "create-presets.js").as_posix()
    source = textwrap.dedent(f"""
        const createPresets=require({json.dumps(module)});
        function node(tag,id=''){{
          const classes=new Set();const listeners=new Map();
          const item={{tag,id,value:'',label:'',textContent:'',dataset:{{}},children:[],
            parent:null,className:'',
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}},
              contains:name=>classes.has(name)}},
            appendChild(child){{child.parent=this;this.children.push(child);return child;}},
            replaceChildren(...rows){{this.children=[];rows.forEach(row=>this.appendChild(row));}},
            contains(child){{for(let current=child;current;current=current.parent)
              if(current===this)return true;return false;}},
            querySelectorAll(selector){{if(selector!=='.pill-btn')return [];
              return this.children.filter(child=>child.dataset.preset!==undefined);}},
            closest(selector){{return selector==='.pill-btn[data-preset]'
              && this.dataset.preset!==undefined?this:null;}},
            addEventListener(type,handler){{const rows=listeners.get(type)||[];
              rows.push(handler);listeners.set(type,rows);}},
            removeEventListener(type,handler){{listeners.set(type,
              (listeners.get(type)||[]).filter(item=>item!==handler));}},
            async dispatch(type,target=this){{for(const handler of [...(listeners.get(type)||[])])
              await handler({{type,target}});}},
            listenerCount(){{return Array.from(listeners.values())
              .reduce((sum,rows)=>sum+rows.length,0);}},
          }};
          Object.defineProperty(item,'options',{{get(){{
            return this.children.flatMap(child=>child.tag==='optgroup'?child.children:
              child.tag==='option'?[child]:[]);}}}});
          Object.defineProperty(item,'selectedOptions',{{get(){{
            return this.options.filter(option=>option.value===this.value);}}}});
          return item;
        }}
        const select=node('select','header-preset-select');
        const pills=node('div','preset-pills');
        const document={{createElement:tag=>node(tag),querySelectorAll:()=>[]}};
        const elements={{headerPresetSelect:select,presetPills:pills}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_catalog_rendering_filters_shortcuts_and_keeps_recipe_names_as_text():
    result = _run("""
      const calls={contract:0,taxonomy:0};
      const state={activePreset:'pangaea',presets:[]};select.value='pangaea';
      const controller=createPresets.create({document,state,elements,
        fetch:async()=>({ok:true,async json(){return {presets:[
          {id:'balanced',name:'Balanced'},{id:'pangaea',name:'Pangaea'},
          {id:'slow_rotator',name:'Slow Rotator'}]};}}),
        readRecipes:()=>[{id:'recipe-1',name:'<My coast & sea>'}],
        renderContract:()=>calls.contract+=1,
        loadPlanetTaxonomy:async()=>calls.taxonomy+=1,
        geographyIds:()=>new Set(['balanced','pangaea'])});
      controller.init();controller.init();controller.load().then(rows=>{
        process.stdout.write(JSON.stringify({rows,state,calls,
          groups:select.children.map(child=>child.tag==='optgroup'
            ?{group:child.label,options:child.children.map(option=>(
              {value:option.value,text:option.textContent}))}
            :{option:{value:child.value,text:child.textContent}}),
          selected:select.value,pills:pills.children.map(button=>({
            preset:button.dataset.preset,text:button.textContent,
            className:button.className})),listeners:controller.listenerCount(),
          domListeners:select.listenerCount()+pills.listenerCount()}));
      });
    """)
    assert [row["id"] for row in result["rows"]] == [
        "balanced", "pangaea", "slow_rotator"]
    assert result["calls"] == {"contract": 0, "taxonomy": 1}
    # The shape the sheet is on, then your recipes -- and not the nine
    # geographies, which are the pill row directly above this control.
    #
    # Two things were wrong before. It held both families at once, so
    # choosing "Slow Rotator" put a planet id where the resolver expects a
    # geography: it 400s, no geography pill lights, and the Planet type row
    # goes on claiming Earth-like. Then it listed every geography beside the
    # pills that already list them, which is the same choice offered twice in
    # one panel.
    assert result["groups"] == [
        {"option": {"value": "pangaea", "text": "Pangaea"}},
        {"group": "Your recipes", "options": [
            {"value": "recipe-1", "text": "<My coast & sea>"},
        ]},
    ]
    assert result["selected"] == "pangaea"
    assert [pill["preset"] for pill in result["pills"]] == [
        "balanced", "pangaea"]
    assert result["pills"][1]["className"] == "pill-btn active"
    assert result["listeners"] == result["domListeners"] == 3


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pills_select_recipes_and_cancelled_changes_keep_one_action_each():
    result = _run("""
      (async()=>{
      const calls={confirm:[],starter:[],settings:[],planet:0,recipes:[],
        controls:0,status:[],contract:0};let allow=true;
      const state={activePreset:'balanced',presets:[
        {id:'balanced',name:'Balanced'},{id:'pangaea',name:'Pangaea'}]};
      const controller=createPresets.create({document,state,elements,
        renderContract:()=>calls.contract+=1,readRecipes:()=>[],
        geographyIds:()=>new Set(['balanced','pangaea']),
        confirmPresetChange:async label=>{calls.confirm.push(label);return allow;},
        applyStarterBrief:(...args)=>calls.starter.push(args),
        loadSettingsSchema:args=>calls.settings.push(args),
        resolvePlanetComposition:()=>calls.planet+=1,
        applyRecipe:async value=>{calls.recipes.push(value);return value==='recipe-1';},
        syncRecipeControls:()=>calls.controls+=1,
        setRecipeStatus:value=>calls.status.push(value)});
      controller.init();controller.renderPills();
      const pangaea=pills.children[1];await pills.dispatch('click',pangaea);
      select.replaceChildren();
      for(const [value,text] of [['pangaea','Pangaea'],['recipe-1','My recipe'],
          ['balanced','Balanced']]){const option=node('option');option.value=value;
        option.textContent=text;select.appendChild(option);}
      select.value='pangaea';await select.dispatch('focus');
      select.value='recipe-1';await select.dispatch('change');
      select.value='pangaea';await select.dispatch('focus');allow=false;
      select.value='balanced';await select.dispatch('change');
      const beforeDispose=JSON.parse(JSON.stringify(calls));
      controller.dispose();await pills.dispatch('click',pills.children[0]);
      process.stdout.write(JSON.stringify({calls,beforeDispose,state,
        selected:select.value,initialized:controller.isInitialized(),
        listeners:controller.listenerCount(),domListeners:
          select.listenerCount()+pills.listenerCount()}));
      })();
    """)
    before = result["beforeDispose"]
    assert before["confirm"] == ["Pangaea", "My recipe", "Balanced"]
    assert before["starter"] == [["pangaea", False]]
    assert before["settings"] == [{"reset": True}]
    assert before["planet"] == 1
    assert before["recipes"] == ["recipe-1"]
    assert before["controls"] == 0
    assert before["status"] == []
    # Twice: the pill went through sync, and loading a recipe repaints the
    # contract line itself because the recipe controller never returns
    # through sync -- the strip would otherwise go on naming the old shape.
    assert before["contract"] == 2
    assert result["selected"] == "pangaea"
    assert result["calls"] == before
    assert result["state"]["activePreset"] == "pangaea"
    assert result["initialized"] is False
    assert result["listeners"] == result["domListeners"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_catalog_cannot_cross_disposal():
    result = _run("""
      let resolveRequest;const errors=[];
      const pending=new Promise(resolve=>{resolveRequest=resolve;});
      const state={activePreset:'balanced',presets:[{id:'old',name:'Old'}]};
      const controller=createPresets.create({document,state,elements,
        fetch:()=>pending,readRecipes:()=>[],logError:(...args)=>errors.push(args)});
      controller.init();const load=controller.load();controller.dispose();
      resolveRequest({ok:true,async json(){return {presets:[{id:'new',name:'New'}]};}});
      load.then(value=>process.stdout.write(JSON.stringify({value,state,errors,
        pillCount:pills.children.length,groupCount:select.children.length,
        initialized:controller.isInitialized()})));
    """)
    assert result["value"] == []
    assert result["state"]["presets"] == [{"id": "old", "name": "Old"}]
    assert result["errors"] == []
    assert result["pillCount"] == result["groupCount"] == 0
    assert result["initialized"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_confirmation_cannot_apply_after_disposal():
    result = _run("""
      let resolveConfirmation;const calls=[];
      const pending=new Promise(resolve=>{resolveConfirmation=resolve;});
      const state={activePreset:'balanced',presets:[{id:'pangaea',name:'Pangaea'}]};
      const controller=createPresets.create({document,state,elements,
        geographyIds:()=>new Set(['pangaea']),confirmPresetChange:()=>pending,
        applyStarterBrief:()=>calls.push('starter'),
        loadSettingsSchema:()=>calls.push('settings'),
        resolvePlanetComposition:()=>calls.push('planet')});
      controller.init();controller.renderPills();
      const choosing=pills.dispatch('click',pills.children[0]);controller.dispose();
      resolveConfirmation(true);
      choosing.then(()=>process.stdout.write(JSON.stringify({calls,state,
        initialized:controller.isInitialized(),listeners:controller.listenerCount()})));
    """)
    assert result["calls"] == []
    assert result["state"]["activePreset"] == "balanced"
    assert result["initialized"] is False
    assert result["listeners"] == 0


def test_module_loads_before_app_and_keeps_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "create-presets.js").read_text(encoding="utf-8")
    assert index.index('src="create-presets.js"') < index.index('src="app.js"')
    assert "window.AtlasCreatePresets.create({" in app
    for name, owner in (
        ("setupCreatePresets", "init"),
        ("syncPresetUI", "sync"),
        ("loadPresets", "load"),
        ("renderPresetOptions", "renderOptions"),
        ("restorePresetSelection", "restoreSelection"),
    ):
        assert f"function {name}" in app
        assert f"createPresetsDomain.{owner}" in app
    assert "fetch('/api/presets'" not in app
    assert "request('/api/presets'" in source
    assert "removeEventListener" in source
    assert "version !== loadVersion" in source
    assert "version !== interactionVersion" in source
