"""Executable contracts for the extracted Advanced Settings controller."""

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
    module = (WEB / "advanced-settings.js").as_posix()
    source = textwrap.dedent(f"""
      const settingsModule=require({json.dumps(module)});
      function classList(initial=[]){{return {{values:new Set(initial),
        add(name){{this.values.add(name);}},remove(name){{this.values.delete(name);}},
        toggle(name,force){{if(force)this.values.add(name);else this.values.delete(name);}}}};}}
      function node(id){{return {{id,innerHTML:'',textContent:'',hidden:false,
        className:'setting-row',classList:classList(),dataset:{{}},listeners:{{}},
        querySelectorAll:()=>[],querySelector:()=>null,
        addEventListener(name,handler){{this.listeners[name]=handler;}},
        getAttribute(name){{return this[name];}}}};}}
      const body=node('settings-body');const nav=node('settings-group-nav');
      const status=node('settings-override-count');const badge=node('advanced-settings-count');
      const resolved=node('settings-resolved');const nodes=new Map([
        [body.id,body],[nav.id,nav],[status.id,status],[badge.id,badge],
        [resolved.id,resolved]]);
      const document={{getElementById:id=>nodes.get(id)||null,querySelector:()=>null}};
      const saved=new Map();const storage={{getItem:key=>saved.get(key)||null,
        setItem:(key,value)=>saved.set(key,value)}};
      const state={{activePreset:'balanced',terrainImportUpload:null}};
      const select={{value:'balanced'}};const calls=[];let overrides={{}};
      let timerId=0;const timers=new Map();
      const escapeHtml=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;')
        .replaceAll('>','&gt;').replaceAll('"','&quot;');
      const base={{document,state,storage,elements:{{headerPresetSelect:select}},
        escapeHtml,CSS:{{escape:value=>String(value)}},
        fetch:async()=>({{ok:false,json:async()=>({{}})}}),
        setTimeout:(callback,delay)=>{{const id=++timerId;timers.set(id,{{callback,delay}});return id;}},
        clearTimeout:id=>timers.delete(id),collectSettingsOverrides:()=>overrides,
        readRecipes:()=>[],queueSettingsDraft:()=>calls.push('draft'),
        renderCreateContractInputs:()=>calls.push('contract')}};
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recipe_selection_resolves_to_real_preset_and_unknown_values_are_dropped():
    result = _run("""
      select.value='recipe-7';
      const schema={groups:[{id:'shape',name:'Shape',fields:[
        {name:'count',type:'int',value:4,min:1,max:9,note:'How many'},
        {name:'mode',type:'str',value:'calm',min:null,max:null,
          choices:[{value:'calm',label:'Calm'},{value:'wild',label:'Wild'}]}]}]};
      const controller=settingsModule.create({...base,
        readRecipes:()=>[{id:'recipe-7',preset:'islands'}],
        compositionInputs:()=>({brief:{climate:{temperature:'warm'}},planet_profile:'thin_cold'}),
        fetch:async(url,options)=>{calls.push([url,options?.method||'GET',
          options?.body ? JSON.parse(options.body) : null]);
          return url.startsWith('/api/config')
            ? {ok:true,json:async()=>schema}:{ok:false,json:async()=>({})};}});
      await controller.loadSettingsSchema({values:{count:7,retired:99}});
      await Promise.resolve();
      process.stdout.write(JSON.stringify({calls,state,html:body.innerHTML}));
    """)
    # The sheet starts from the composed values: the preset, the brief and
    # the planet type (POST /api/config, world/composition.py).
    assert result["calls"][0] == ["/api/config", "POST", {
        "preset": "islands", "brief": {"climate": {"temperature": "warm"}},
        "planet_profile": "thin_cold"}]
    assert result["state"]["settingsPreset"] == "islands"
    assert result["state"]["settingsValues"] == {"count": 7, "mode": "calm"}
    assert 'data-type="str"' in result["html"]
    assert 'value="calm" selected' in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_change_made_while_starting_values_load_is_kept_and_an_older_one_reset():
    """Choosing a planet or a land shape asks for its starting values. On a
    slow machine the reply came after the next change in Advanced and put it
    back without a word. A change from before the choice still goes."""
    result = _run("""
      const reply=(radius,tilt)=>({groups:[{id:'planet',name:'Planet',fields:[
        {name:'radius_km',type:'float',value:radius,min:800,max:40000},
        {name:'axial_tilt',type:'float',value:tilt,min:0,max:180}]}]});
      const waiting=[];
      const controller=settingsModule.create({...base,compositionInputs:()=>({}),
        fetch:(url,options)=>options?.method==='POST'&&url==='/api/config'
          ? new Promise(done=>waiting.push(data=>done({ok:true,json:async()=>data})))
          : Promise.resolve({ok:false,json:async()=>({})})});
      const change=(name,value)=>controller.onSettingChange({type:'input',target:{
        dataset:{setting:name,type:'float'},value:String(value)}});
      const first=controller.loadSettingsSchema();
      waiting.shift()(reply(6100,24.5));await first;
      change('axial_tilt',40);
      const second=controller.loadSettingsSchema({reset:true});
      change('radius_km',6101);
      waiting.shift()(reply(3400,25));await second;
      process.stdout.write(JSON.stringify({values:state.settingsValues,start:state.settingsBaseline}));
    """)
    assert result == {"values": {"radius_km": 6101, "axial_tilt": 25},
                      "start": {"radius_km": 3400, "axial_tilt": 25}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_group_on_screen_is_restored_and_each_choice_is_remembered():
    """One group is shown beside the list of groups (Describe's Advanced
    section); the sheet reopens on the group that was on screen."""
    result = _run("""
      saved.set('cartovox.advancedGroup.v1','physical');
      const schema=[{id:'IDENTITY AND GRID',name:'IDENTITY AND GRID',fields:[]},
        {id:'THE PLANET',name:'THE PLANET',fields:[]},
        {id:'physical',name:'PHYSICAL',fields:[]}];
      const controller=settingsModule.create(base);state.settingsSchema=schema;
      controller.renderSettings();
      const restored=controller.currentGroup();
      const html=body.innerHTML;
      controller.showGroup('IDENTITY AND GRID');
      const stored=saved.get('cartovox.advancedGroup.v1');
      controller.showGroup('recipes');
      const recipes=saved.get('cartovox.advancedGroup.v1');
      controller.showGroup('gone');
      const kept=controller.currentGroup();
      saved.clear();
      const fresh=settingsModule.create(base);state.settingsSchema=schema;
      const sections=html.split('<section class="settings-group"').length - 1;
      process.stdout.write(JSON.stringify({restored,stored,recipes,kept,
        first:fresh.currentGroup(),sections,
        title:html.includes('>The planet</h3>'),
        nav:nav.innerHTML.includes('data-settings-group-link="recipes"')}));
    """)
    assert result == {"restored": "physical", "stored": "IDENTITY AND GRID",
                      "recipes": "recipes", "kept": "recipes",
                      "first": "THE PLANET", "sections": 3, "title": True,
                      "nav": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_numeric_inputs_clamp_and_gate_help_refresh_is_debounced():
    result = _run("""
      const controller=settingsModule.create(base);
      const range={type:'number',min:'2',max:'8',value:'1',classList:classList()};
      const clamped=controller.clampSetting(range);
      state.settingsBaseline={rain:4};state.settingsValues={rain:4};
      state.settingsHelpMeta={};state.settingsHelp={rain:{field:'rain',
        warnings:[{kind:'gate'}],cost:{id:'deep'}}};overrides={rain:7};
      const row={classList:classList()};
      const control={type:'number',value:'7',dataset:{setting:'rain',type:'int'},
        classList:classList(),closest:()=>row};
      controller.onSettingChange({type:'input',target:control});
      const delays=[...timers.values()].map(timer=>timer.delay).sort();
      controller.dispose();
      process.stdout.write(JSON.stringify({clamped,value:range.value,delays,
        dirty:row.classList.values.has('dirty'),status:status.textContent,
        badge:badge.textContent,changed:badge.dataset.changed,timers:timers.size,calls}));
    """)
    assert result["clamped"] == 2
    assert result["value"] == 2
    assert result["delays"] == [200, 900]
    assert result["dirty"] is True
    assert result["status"] == "1 override will apply to the next generate."
    # The index entry's word for Advanced: its search (no schema is loaded
    # here, so no field count) and how many differ from the preset.
    assert result["badge"] == "Search settings · 1 changed"
    # The count on its own, for the brief's reading: the words lead with
    # the field total once the schema is loaded.
    assert result["changed"] == "1"
    assert result["timers"] == 1  # the transient clamp highlight remains
    assert result["calls"] == ["draft", "contract"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_change_from_the_creation_checklist_is_recorded_without_a_settings_row():
    # Delta V1 tester report, 2026-09-25: "Cannot read properties of null
    # (reading 'classList')" at advanced-settings.js:665 of the shipped pack,
    # which is onSettingChange's row lookup. creation-checklist.js hands its
    # own fields (label.checklist-field, no .setting-row) to this handler.
    result = _run("""
      const controller=settingsModule.create(base);
      state.settingsBaseline={rain:4,seed:1};state.settingsValues={rain:4,seed:1};
      state.settingsHelp={};
      const field={classList:classList()};
      const checklistControl={type:'number',value:'7',dataset:{setting:'rain',type:'int'},
        classList:classList(),
        closest:selector=>selector.split(',').map(part=>part.trim())
          .includes('.checklist-field')?field:null};
      controller.onSettingChange({type:'change',target:checklistControl});
      const loose={type:'number',value:'3',dataset:{setting:'seed',type:'int'},
        classList:classList(),closest:()=>null};
      controller.onSettingChange({type:'change',target:loose});
      controller.dispose();
      process.stdout.write(JSON.stringify({values:state.settingsValues,
        dirty:field.classList.values.has('dirty'),calls}));
    """)
    assert result["values"] == {"rain": 7, "seed": 3}
    assert result["dirty"] is True, "the checklist field shows it was changed"
    assert result["calls"].count("contract") == 2, "both changes ran past the row lookup"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_help_rendering_escapes_content_and_keeps_measured_provenance():
    result = _run("""
      const controller=settingsModule.create(base);
      state.settingsValues={mode:'wild'};state.settingsBaseline={mode:'calm'};
      state.settingsHelpOpen.add('mode');
      const help={field:'mode',label:'Mode <unsafe>',definition:'Choose <one>',
        unit:{label:'choice'},step:null,cost:{id:'late',label:'People only',detail:'Moves people'},
        affects:[{kind:'society',name:'Settlements',detail:'Placement'}],
        does_not_affect:[{name:'Terrain'}],warnings:[],
        provenance:{preset:'calm',default:'calm',from_preset:false}};
      state.settingsHelp={mode:help};
      const html=controller.renderSettingField({name:'mode',type:'str',value:'calm',
        min:null,max:null,choices:['calm','wild']});
      process.stdout.write(JSON.stringify({html,
        provenance:controller.settingProvenanceText(help)}));
    """)
    assert "Mode &lt;unsafe&gt;" in result["html"]
    assert "Choose &lt;one&gt;" in result["html"]
    assert 'data-help="mode" open' in result["html"]
    assert "You changed this to <strong>wild</strong>" in result["provenance"]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-settings', 'advancedSettingsDomain', [
        ('loadSettingsHelp', 'loadSettingsHelp', [{'force': True, 'persist': False}]),
        ('renderSettingField', 'renderSettingField', ['sample-field']),
        ('renderSettingChoiceOptions', 'renderSettingChoiceOptions', ['sample-choices', 'sample-selectedValue']),
        ('clampSetting', 'clampSetting', ['sample-input']),
        ('updateOverrideCount', 'updateOverrideCount', []),
        ('renderResolvedSettings', 'renderResolvedSettings', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_sheet_edits_undo_and_redo_with_labels_and_an_outside_change_starts_afresh():
    result = _run("""
      const undo=node('btn-settings-undo');const redo=node('btn-settings-redo');
      const draft=node('settings-draft-status');
      for (const n of [undo,redo,draft]) {n.setAttribute=function(k,v){this[k]=v;};nodes.set(n.id,n);}
      const schema={groups:[{id:'shape',name:'Shape',fields:[
        {name:'sea_level',type:'float',value:0.5,min:0,max:1,note:''},
        {name:'n_plates',type:'int',value:12,min:4,max:30,note:''}]}]};
      let clock=1000;
      const changed=[];
      const controller=settingsModule.create({...base,now:()=>clock,
        onSettingChange:(name,value)=>changed.push([name,value]),
        fetch:async url=>url.startsWith('/api/config')
          ? {ok:true,json:async()=>schema}:{ok:false,json:async()=>({})}});
      await controller.loadSettingsSchema({});
      const edit=(name,value,type)=>controller.onSettingChange({type:'input',target:{
        dataset:{setting:name,type},value:String(value),checked:false,
        closest:()=>({classList:classList()})}});
      const out={};
      out.fresh=[undo.disabled,redo.disabled,undo['aria-description']];
      edit('sea_level',0.55,'float'); clock+=200; edit('sea_level',0.6,'float');   // one drag
      clock+=5000; edit('n_plates',20,'int');
      out.afterEdits=controller.historyState();
      out.label=undo['aria-description'];
      controller.undo();
      out.afterUndo=[state.settingsValues.n_plates,state.settingsValues.sea_level,controller.historyState(),
        redo['aria-description'],draft.textContent];
      controller.undo();
      out.afterSecondUndo=[state.settingsValues.sea_level,undo.disabled];
      controller.redo();
      out.afterRedo=[state.settingsValues.sea_level,controller.historyState()];
      out.changed=changed.slice(-2);
      controller.applyValues({n_plates:8});
      out.applied=controller.historyState();
      // A change made somewhere else (an imported map writing its settings)
      // is not the sheet's to undo; the history starts again after it.
      state.settingsValues.sea_level=0.9; controller.updateOverrideCount();
      out.outside=[controller.historyState(),undo.disabled];
      process.stdout.write(JSON.stringify(out));
    """)
    assert result["fresh"] == [True, True, "Nothing to undo"]
    assert result["afterEdits"] == {"undo": ["changing Sea level", "changing Number of plates"], "redo": []}
    assert result["label"] == "Undo changing Number of plates"
    assert result["afterUndo"][:2] == [12, 0.6]
    assert result["afterUndo"][2] == {"undo": ["changing Sea level"], "redo": ["changing Number of plates"]}
    assert result["afterUndo"][3] == "Redo changing Number of plates"
    assert result["afterUndo"][4] == "Undid changing Number of plates."
    assert result["afterSecondUndo"] == [0.5, True]
    assert result["afterRedo"][0] == 0.6
    assert ["sea_level", 0.6] in result["changed"]
    assert result["applied"]["undo"][-1] == "changing Number of plates" and result["applied"]["redo"] == []
    assert result["outside"] == [{"undo": [], "redo": []}, True]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_rules_of_the_world_save_load_export_and_import_as_a_set():
    result = _run("""
      const statusNode=node('rules-preset-status');const select=node('rules-preset-select');
      for (const n of [statusNode,select]) nodes.set(n.id,n);
      const schema={groups:[
        {id:'RULES OF THE WORLD',name:'RULES OF THE WORLD',fields:[
          {name:'wind_strength',type:'float',value:1,min:0.4,max:2.5,note:''},
          {name:'dry_line_scale',type:'float',value:1,min:0.5,max:2,note:''}]},
        {id:'THE PLANET',name:'THE PLANET',fields:[
          {name:'radius_km',type:'float',value:6000,min:1000,max:20000,note:''}]}]};
      const downloads=[];
      const controller=settingsModule.create({...base,
        Blob:class{constructor(parts){this.text=parts.join('');}},
        URL:{createObjectURL:blob=>{downloads.push(blob.text);return 'blob:1';},revokeObjectURL(){}},
        fetch:async url=>url.startsWith('/api/config')
          ? {ok:true,json:async()=>schema}:{ok:false,json:async()=>({})}});
      document.createElement=()=>({click(){}});
      await controller.loadSettingsSchema({});
      const out={};
      state.settingsValues.wind_strength=2; state.settingsValues.radius_km=7000;
      out.saved=controller.saveRules('  Windy   world ');
      out.stored=JSON.parse(saved.get('cartovox.worldRules.v1'));
      state.settingsValues.wind_strength=1;
      controller.updateOverrideCount();
      out.used=controller.useRules(controller.ruleSets()[0]);
      out.afterUse=[state.settingsValues.wind_strength,state.settingsValues.radius_km,
        controller.historyState().undo.slice(-1)[0]];
      out.exported=JSON.parse(controller.exportRules('Windy world'));
      out.downloads=downloads.length;
      out.imported=controller.importRules(JSON.stringify({kind:'cartovox-world-rules',schema:1,
        name:'Dry',rules:{dry_line_scale:9,radius_km:9000,wind_strength:'fast'}}));
      out.afterImport=[state.settingsValues.dry_line_scale,state.settingsValues.radius_km,
        controller.ruleSets().map(set=>set.name),statusNode.textContent];
      out.notRules=controller.importRules(JSON.stringify({kind:'cartovox-recipe',rules:{}}));
      out.notRulesStatus=statusNode.textContent;
      out.deleted=[controller.deleteRules('Dry'),controller.ruleSets().map(set=>set.name)];
      process.stdout.write(JSON.stringify(out));
    """)
    # Only the group's settings are kept, under a tidied name.
    assert result["saved"]["name"] == "Windy world"
    assert result["stored"][0]["rules"] == {"wind_strength": 2, "dry_line_scale": 1}
    # Using a set is one step of Undo and leaves every other setting alone.
    assert result["afterUse"] == [2, 7000, "using the rules “Windy world”"]
    # Schema 2 carries the author's own biomes beside the rules (none here).
    assert result["exported"] == {"kind": "cartovox-world-rules", "schema": 2,
                                  "name": "Windy world",
                                  "rules": {"wind_strength": 2, "dry_line_scale": 1},
                                  "biomes": []}
    assert result["downloads"] == 1
    # An imported file is clamped to each rule's range; what is not a rule,
    # or not a number, is named and skipped rather than applied.
    assert result["afterImport"][:3] == [2, 7000, ["Dry", "Windy world"]]
    assert sorted(result["imported"]["skipped"]) == ["radius_km", "wind_strength"]
    assert "Skipped 2" in result["afterImport"][3]
    assert result["notRules"] is None
    assert result["notRulesStatus"] == "That file is not a CartoVox rules file."
    assert result["deleted"] == [True, ["Windy world"]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_rules_say_how_far_they_are_from_earths_and_go_back_in_one_step():
    result = _run("""
      const note=node('rules-earth-note');nodes.set(note.id,note);
      const schema={groups:[
        {id:'RULES OF THE WORLD',name:'RULES OF THE WORLD',fields:[
          {name:'wind_strength',type:'float',value:1,min:0.4,max:2.5,note:''},
          {name:'dry_line_scale',type:'float',value:1,min:0.5,max:2,note:''}]},
        {id:'THE PLANET',name:'THE PLANET',fields:[
          {name:'radius_km',type:'float',value:6000,min:1000,max:20000,note:''}]}]};
      const controller=settingsModule.create({...base,
        fetch:async url=>url.startsWith('/api/config')
          ? {ok:true,json:async()=>schema}:{ok:false,json:async()=>({})}});
      await controller.loadSettingsSchema({});
      const out={};
      state.settingsValues.wind_strength=2; state.settingsValues.radius_km=7000;
      out.off=controller.rulesOffEarth();
      out.applied=controller.useEarthRules();
      out.after=[state.settingsValues.wind_strength,state.settingsValues.radius_km,
        controller.historyState().undo.slice(-1)[0],note.textContent];
      process.stdout.write(JSON.stringify(out));
    """)
    assert result["off"] == ["wind_strength"]
    # Only the rules go back to Earth's, as one step of Undo.
    assert result["after"] == [1, 7000, "using Earth’s rules", "These are Earth’s rules."]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_drawn_sheet_out_of_sight_is_redrawn_when_advanced_opens():
    result = _run("""
      const create={id:'tab-explorer',dataset:{}};nodes.set(create.id,create);
      document.body={classList:{contains:name=>name==='create-workspace-ready'}};
      const field=value=>({groups:[{id:'shape',name:'Shape',fields:[
        {name:'count',type:'int',value,min:1,max:9,note:'How many'}]}]});
      let schema=field(4);
      const controller=settingsModule.create({...base,
        fetch:async url=>url.startsWith('/api/config')
          ? {ok:true,json:async()=>schema}:{ok:false,json:async()=>({})}});
      // The first drawing always happens, out of sight or not.
      body.children=[];
      await controller.loadSettingsSchema();
      const first=body.innerHTML;body.children=[{}];
      // Out of sight, a new schema updates the state but not the sheet.
      schema=field(6);
      await controller.loadSettingsSchema({reset:true});
      const held=body.innerHTML===first;
      const value=state.settingsValues.count;
      // Advanced opens: the sheet is drawn from the state as it is now.
      create.dataset.advancedOpen='true';
      controller.flushSettings();
      const drawn=body.innerHTML;
      // On screen, a redraw happens at once.
      schema=field(8);
      await controller.loadSettingsSchema({reset:true});
      process.stdout.write(JSON.stringify({held,value,
        first:first.includes('value="4"'),drawn:drawn.includes('value="6"'),
        now:body.innerHTML.includes('value="8"')}));
    """)
    assert result == {"held": True, "value": 6, "first": True, "drawn": True, "now": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_signature_biome_entry_keeps_the_preselected_species_in_a_rules_code():
    module = json.dumps((WEB / "custom-biomes.js").as_posix())
    result = _run(f"""
      const biomes=require({module});
      const host=node('world-custom-biomes');
      const editor=biomes.createEditor({{host, species:[
        {{id:'oak',name:'Oaks'}}, {{id:'author_reed',name:'Glow reed',author:true}}
      ]}});
      editor.addBiome('author_reed');
      const carried=biomes.signatureRecords(editor.get(), [
        {{id:'author_reed',links:[{{target:'author_moth'}}]}},
        {{id:'author_moth'}}, {{id:'author_unrelated'}},
      ]);
      const restored=biomes.decodeCode(biomes.encodeCode({{biomes:editor.get(),custom_species:carried}}));
      process.stdout.write(JSON.stringify({{
        rule:restored.biomes[0].match, keys:restored.biomes[0].signature_species,
        carried:restored.custom_species.map(row => row.id),
        selectedFirst:host.innerHTML.includes('value="author_reed" selected>Glow reed</option><option value="oak"'),
      }}));
    """)
    assert result == {"rule": "species", "keys": ["author_reed"], "selectedFirst": True,
                      "carried": ["author_reed", "author_moth"]}
