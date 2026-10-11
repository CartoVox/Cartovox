"""Executable ownership, autosave, and lifecycle contracts for World Brief."""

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
    module = (WEB / "world-brief.js").as_posix()
    script = script.replace("{{", "{").replace("}}", "}")
    source = textwrap.dedent(f"""
        const worldBrief = require({json.dumps(module)});
        globalThis.added = 0;
        globalThis.removed = 0;
        function node(id, value = '') {{
          const listeners = new Map();
          return {{id, value, checked:false, disabled:false, dataset:{{}},
            options:[],
            get selectedOptions() {{return this.options.filter(row=>row.selected);}},
            addEventListener(type, handler) {{
              const rows=listeners.get(type)||[]; rows.push(handler);
              listeners.set(type,rows); globalThis.added+=1;
            }},
            removeEventListener(type, handler) {{
              const rows=listeners.get(type)||[]; const index=rows.indexOf(handler);
              if(index>=0){{rows.splice(index,1);globalThis.removed+=1;}}
            }},
            emit(type) {{for(const handler of listeners.get(type)||[]) handler({{target:this}});}},
          }};
        }}
        const ids = [
          'brief-thesis','brief-story-frame','brief-geology-age','brief-coasts',
          'brief-land','brief-mountains','brief-temperature','brief-wetness',
          'brief-seasons','brief-rivers','brief-density','brief-maritime',
          'brief-magic','brief-magic-source','brief-magic-cost',
          'brief-name-length','brief-apostrophes','brief-family-relation',
          'brief-family-min','brief-family-max','brief-family-allowed',
          'brief-family-forbidden','brief-must-have','brief-avoid',
          'brief-domestication-hearths','btn-generation-adjust'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        controls['brief-family-allowed'].options=[
          {{value:'',selected:true}},{{value:'motu',selected:false}},
          {{value:'shen',selected:false}}];
        controls['brief-family-forbidden'].options=[
          {{value:'',selected:true}},{{value:'qadir',selected:false}}];
        const document={{
          getElementById:id=>controls[id]||null,
          querySelectorAll(selector) {{
            const match=/^#([^ ]+) option$/.exec(selector);
            return match ? (controls[match[1]]?.options||[]) : [];
          }},
        }};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_brief_round_trips_and_a_new_shape_preserves_creative_work():
    result = _run("""
      const saved={
        schema_version:2, thesis:'A coast shaped by vows', story_frame:'mystery',
        topology:{archetype:'balanced',land_fraction:[0.26,0.36]},
        geology:{age:'ancient',coasts:'broken',mountains:'subtle'},
        climate:{temperature:'cool',wetness:'wet',seasonality:'strong'},
        hydrology:{great_rivers:'many'},
        civilisation:{density:'sparse',maritime:'strong',
          use_domestication_hearths:true},
        magic:{prevalence:'common',source:'celestial',cost:'low'},
        naming:{max_syllables:5,apostrophes:'forbid',family_relation:'varied_world',
          family_count:[2,5],allowed_families:['motu'],forbidden_families:['qadir']},
        must_have:[{rule:'ringed harbour',priority:'must'}],
        avoid:[{rule:'single empire',priority:'avoid'}], author_notes:'keep me'};
      const storageRows={{'fantasymap.worldBrief':JSON.stringify(saved)}};
      const writes=[];
      const storage={{getItem:key=>storageRows[key]||null,
        setItem(key,value){{storageRows[key]=value;writes.push(JSON.parse(value));}}}};
      const starters=[
        {{id:'balanced',brief:{{topology:{{archetype:'balanced'}},
          thesis:'starter',story_frame:'epic',geology:{{age:'mature'}},
          climate:{{}},hydrology:{{}},civilisation:{{}},magic:{{}},naming:{{}},
          must_have:[],avoid:[]}}}},
        {{id:'pangaea',brief:{{topology:{{archetype:'pangaea',land_fraction:[.4,.5]}},
          thesis:'replacement',story_frame:'epic',geology:{{age:'young'}},
          climate:{{temperature:'hot'}},hydrology:{{}},civilisation:{{}},
          magic:{{}},naming:{{}},must_have:[],avoid:[]}}}},
      ];
      async function fetch(){{return {{ok:true,async json(){{return {{briefs:starters}};}}}};}}
      const calls={{contract:0,reconcile:0,override:0,checklist:0,tabs:[],adjust:0}};
      const state={{activePreset:'balanced',activeBrief:null,briefStarters:[],
        briefSaveFailed:false}};
      const controller=worldBrief.create({{document,state,storage,fetch,
        renderContract:()=>calls.contract+=1,
        reconcileDomestication:()=>calls.reconcile+=1,
        updateOverrideCount:()=>calls.override+=1,
        loadCreationChecklist:()=>calls.checklist+=1,
        switchTab:id=>calls.tabs.push(id),
        adjustGeneratedRecipe:()=>calls.adjust+=1}});
      controller.init(); const firstListeners=globalThis.added; controller.init();
      controller.load().then(()=>{{
        controls['brief-thesis'].value='A coast shaped by living vows';
        controls['brief-thesis'].emit('input');
        controls['brief-family-relation'].value='one_family';
        controls['brief-family-relation'].emit('change');
        controls['brief-domestication-hearths'].checked=false;
        controls['brief-domestication-hearths'].emit('change');
        controls['btn-generation-adjust'].emit('click');
        state.activePreset='pangaea';
        const switched=controller.applyStarter('pangaea',false);
        const beforeDispose=controller.state();
        controller.dispose();
        process.stdout.write(JSON.stringify({{switched,beforeDispose,calls,writes,
          firstListeners,secondListeners:globalThis.added,removed:globalThis.removed,
          familyMin:controls['brief-family-min'].value,
          familyMax:controls['brief-family-max'].value,
          familyMinDisabled:controls['brief-family-min'].disabled,
          formThesis:controls['brief-thesis'].value,
          domestication:controls['brief-domestication-hearths'].checked}}));
      }});
    """)
    switched = result["switched"]
    assert switched["topology"]["archetype"] == "pangaea"
    assert switched["thesis"] == "A coast shaped by living vows"
    assert switched["story_frame"] == "mystery"
    assert switched["must_have"][0]["rule"] == "ringed harbour"
    assert switched["avoid"][0]["rule"] == "single empire"
    # The autosave predates the schema: its dead fields do not survive the
    # first collect, and the rules lose the priority nobody read.
    collected = result["writes"][0]
    for dead in ("author_notes", "title"):
        assert dead not in collected and dead not in switched
    assert collected["must_have"] == [{"rule": "ringed harbour"}]
    assert collected["avoid"] == [{"rule": "single empire"}]
    assert set(collected) == {
        "schema_version", "thesis", "story_frame", "topology", "geology",
        "climate", "hydrology", "civilisation", "magic", "naming",
        "must_have", "prefer", "avoid", "climate_zones"}
    assert switched["naming"]["family_count"] == [1, 1]
    assert switched["civilisation"]["use_domestication_hearths"] is False
    assert result["familyMin"] == result["familyMax"] == "1"
    assert result["familyMinDisabled"] is True
    assert result["formThesis"] == "A coast shaped by living vows"
    assert result["domestication"] is False
    # 24 change fields + 3 live text fields + domestication + Adjust, and
    # again 24 change fields + all 3 live text inputs for the thesis reading.
    # Advanced settings is the brief's own section, opened from its index
    # (create-workspace.js), so the brief no longer switches tabs for it.
    assert result["firstListeners"] == result["secondListeners"] == 56
    assert result["removed"] == 56
    assert result["calls"]["tabs"] == []
    assert result["calls"]["adjust"] == 1
    assert result["calls"]["override"] == result["calls"]["checklist"] == 1
    assert result["calls"]["contract"] >= 3
    assert result["writes"][-1] == switched
    assert result["beforeDispose"]["saveFailed"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_disposed_controller_ignores_a_late_starter_catalog():
    result = _run("""
      let resolveRequest;
      const fetch=()=>new Promise(resolve=>{{resolveRequest=resolve;}});
      const state={{activePreset:'balanced',activeBrief:null,briefStarters:[]}};
      const controller=worldBrief.create({{document,state,fetch}});
      controller.init();
      const pending=controller.load();
      controller.dispose();
      resolveRequest({{ok:true,async json(){{return {{briefs:[{{id:'late'}}]}};}}}});
      pending.then(value=>process.stdout.write(JSON.stringify({{value,
        starters:state.briefStarters,active:state.activeBrief}})));
    """)
    assert result == {"value": None, "starters": [], "active": None}


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-brief', 'worldBriefDomain', [
        ('loadBriefStarters', 'load', []),
        ('applyStarterBrief', 'applyStarter', ['sample-archetype', 'sample-overwriteCreativeFields']),
        ('fillBriefForm', 'fill', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('syncBriefFamilyRange', 'syncFamilyRange', []),
        ('collectBrief', 'collect', []),
        ('saveBrief', 'save', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_custom_options_are_populated_before_saved_selections_are_restored():
    result = _run("""
      const saved = {topology:{archetype:'balanced'}, naming:{
        allowed_families:['tongue:valric','tongue:skeldic'],
        forbidden_families:['qadir'], tongues:[{id:'valric'},{id:'skeldic'}]} };
      const state = {activeBrief:saved};
      const controller = worldBrief.create({document,state,
        prepareOptions(brief) {
          for (const id of ['brief-family-allowed','brief-family-forbidden']) {
            controls[id].options.push(...brief.naming.tongues.map(t=>({value:`tongue:${t.id}`,selected:false})));
          }
        } });
      controller.fill(saved);
      const brief = controller.collect();
      process.stdout.write(JSON.stringify(brief.naming));
    """)
    assert result["allowed_families"] == ["tongue:valric", "tongue:skeldic"]
    assert result["forbidden_families"] == ["qadir"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_briefs_own_messages_are_shown_while_it_is_written():
    """Warnings and errors used to appear only after a candidate search."""
    result = _run("""
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      controls['brief-messages']=node('brief-messages');
      const replies=[
        {strength:'empty',cues:[],search_contract:{checks:[]},messages:[
          {level:'error',field:'topology.land_fraction',message:'Swap <them>.'},
          {level:'warning',field:'climate.temperature',message:'Temperate is used.'},
          {level:'warning',field:'brief',code:'unknown_fields',
            message:'Left out title, author_notes: they are not part of a World Brief.'}]},
        {strength:'empty',cues:[],search_contract:{checks:[]},messages:[
          {level:'warning',field:'brief',code:'unknown_fields',
            message:'Left out title: it is not part of a World Brief.'}]},
        {strength:'empty',cues:[],search_contract:{checks:[]},messages:[]}];
      const state={activePreset:'balanced',activeBrief:{thesis:''} };
      const controller=worldBrief.create({document,state,
        escapeHtml:value=>String(value).replace(/</g,'&lt;').replace(/>/g,'&gt;'),
        fetch:async()=>({ok:true,json:async()=>replies.shift()})});
      controller.init();
      (async()=>{
        await controller.readThesis();
        const shown=controls['brief-messages'].innerHTML;
        await controller.readThesis();
        const technicalOnly=controls['brief-messages'].innerHTML;
        await controller.readThesis();
        const cleared=controls['brief-messages'].innerHTML;
        controller.dispose();
        process.stdout.write(JSON.stringify({shown,technicalOnly,cleared}));
      })();
    """)
    assert '<p class="brief-message error">Swap &lt;them&gt;.</p>' in result["shown"]
    assert '<p class="brief-message warning">Temperate is used.</p>' in result["shown"]
    assert 'Left out' not in result["shown"]
    assert result["technicalOnly"] == ""
    assert result["cleared"] == "", "a brief that is fixed clears its messages"
