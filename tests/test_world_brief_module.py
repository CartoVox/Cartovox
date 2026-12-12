"""Executable ownership, autosave, and lifecycle contracts for World Brief."""

import base64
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
          'brief-family-forbidden','brief-must-have','brief-prefer','brief-avoid',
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
        avoid:[{rule:'single empire',priority:'avoid'}],
        region_briefs:[{id:'edit_author_mountains',shape:'circle',text:'mountains',lat:45,lon:-90,radius_km:1000}],
        author_notes:'keep me'};
      const storageRows={{'fantasymap.worldBrief':JSON.stringify(saved)}};
      const writes=[];const touchedWrites=[];
      const storage={{getItem:key=>storageRows[key]||null,
        setItem(key,value){{storageRows[key]=value;
          (key==='fantasymap.worldBrief'?writes:touchedWrites).push(JSON.parse(value));}}}};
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
          touchedWrites,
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
        "must_have", "prefer", "avoid", "climate_zones", "region_briefs", "mountain_guide",
        "dismissed"}
    assert switched['region_briefs'] == collected['region_briefs']
    assert switched['region_briefs'][0]['lat'] == 45
    assert switched["naming"]["family_count"] == [1, 1]
    assert switched["civilisation"]["use_domestication_hearths"] is False
    assert result["familyMin"] == result["familyMax"] == "1"
    assert result["familyMinDisabled"] is True
    assert result["formThesis"] == "A coast shaped by living vows"
    assert result["domestication"] is False
    # 25 change fields + 4 live text fields + domestication + Adjust, and
    # again 25 change fields + all 4 live text inputs for the thesis reading.
    # Advanced settings is the brief's own section, opened from its index
    # (create-workspace.js), so the brief no longer switches tabs for it.
    # Prefer's typing also moves the Land step's shape checks that read it.
    assert result["firstListeners"] == result["secondListeners"] == 61
    assert result["removed"] == 61
    # An autosave from before the record was kept: what departs from its
    # geography's starter is the author's, and so is what they then set.
    touched = set(result["beforeDispose"]["touched"])
    assert {"brief-story-frame", "brief-coasts", "brief-family-relation",
            "brief-domestication-hearths"} <= touched
    assert set(result["touchedWrites"][-1]) == touched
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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("leaving", ["beforeunload", "pagehide"])
def test_starter_load_aborts_on_navigation_and_active_errors_are_logged(leaving):
    result = _run("""
      const errors=[];
      document.defaultView=node('window');
      let pending;
      const fetch=(url,{signal})=>new Promise((resolve,reject)=>{
        pending={url,signal,reject};
      });
      const controller=worldBrief.create({document,fetch,logError:(message,error)=>errors.push(error.message)});
      controller.init();
      (async()=>{
        const old=controller.load();
        document.defaultView.emit(LEAVING);
        const cancelled=pending.signal.aborted;
        // A navigation can race with a transport rejection that has already queued.
        pending.reject(new TypeError('Failed to fetch'));
        await old;
        const afterNavigation=errors.slice();
        const active=controller.load();
        pending.reject(new TypeError('Active transport failed'));
        await active;
        controller.dispose();
        process.stdout.write(JSON.stringify({url:pending.url,cancelled,afterNavigation,errors}));
      })();
    """.replace("LEAVING", json.dumps(leaving)))
    assert result == {"url": "/api/briefs", "cancelled": True,
                      "afterNavigation": [], "errors": ["Active transport failed"]}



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
    # Each message is said in the reader's language; its English stays on the
    # node, so the candidate search can tell what is already shown.
    assert ('<p class="brief-message error" data-message="Swap &lt;them&gt;.">Swap &lt;them&gt;.</p>'
            in result["shown"])
    assert ('<p class="brief-message warning" data-message="Temperate is used.">Temperate is used.</p>'
            in result["shown"])
    assert 'Left out' not in result["shown"]
    assert result["technicalOnly"] == ""
    assert result["cleared"] == "", "a brief that is fixed clears its messages"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_what_the_search_checks_says_which_checks_no_world_ocean_leaves_out():
    """Land coverage "No oceans" leaves out Balanced's continent checks;
    "What the search checks" says so instead of listing nothing."""
    result = _run("""
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      controls['brief-messages']=node('brief-messages');
      const replies=[
        {strength:'empty',cues:[],messages:[],search_contract:{checks:[],topology_checks:[],
          left_out:{band:'dry',reason:'No world ocean: the land is <one> mass.',
            labels:['Major continent variety (≥ 3 and ≤ 7)','No overwhelming landmass (≤ 82%)'] } } },
        {strength:'empty',cues:[],messages:[],search_contract:{checks:[],topology_checks:[],
          left_out:null} }];
      const state={activePreset:'balanced',activeBrief:{thesis:''} };
      const controller=worldBrief.create({document,state,
        escapeHtml:value=>String(value).replace(/</g,'&lt;').replace(/>/g,'&gt;'),
        fetch:async()=>({ok:true,json:async()=>replies.shift()})});
      controller.init();
      (async()=>{
        await controller.readThesis();
        const dry=controls['brief-thesis-reading'].innerHTML;
        const host=controls['brief-thesis-reading'];
        const summary={matches:selector=>selector==='summary',parentElement:{dataset:{fold:'search-checks'} } };
        document.activeElement=summary;
        host.contains=el=>el===summary;
        let refocused;
        host.querySelector=selector=>({focus:()=>{refocused=selector;} });
        await controller.readThesis();
        const ocean=controls['brief-thesis-reading'].innerHTML;
        controller.dispose();
        process.stdout.write(JSON.stringify({dry,ocean,refocused}));
      })();
    """)
    assert '<p data-checks-left-out="dry">No world ocean: the land is &lt;one&gt; mass.' in result["dry"]
    assert ('Left out: Major continent variety (≥ 3 and ≤ 7), '
            'No overwhelming landmass (≤ 82%).</p>') in result["dry"]
    assert 'What the search checks' in result["dry"]
    assert 'data-checks-left-out' not in result["ocean"]
    assert result["refocused"] == '[data-fold="search-checks"] > summary'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_delta_v6_autosave_heals_and_describe_says_nothing_about_it():
    """V6 kept the graded middles as words ("prominent", "temperate"). A
    restored autosave used to send them to every reading, and Describe
    listed one warning per control under the story."""
    result = _run("""
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      controls['brief-messages']=node('brief-messages');
      controls['brief-mountains'].options=['flat','subtle','auto','towering']
        .map(value=>({value,selected:false}));
      controls['brief-temperature'].options=['cold','auto','warm']
        .map(value=>({value,selected:false}));
      const sent=[];
      const state={activePreset:'balanced',activeBrief:{thesis:'',
        geology:{mountains:'prominent'},climate:{temperature:'temperate'} } };
      const controller=worldBrief.create({document,state,
        escapeHtml:value=>String(value),
        fetch:async(_url,options)=>{
          sent.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({strength:'empty',cues:[],
            search_contract:{checks:[]},messages:[
              {level:'warning',field:'geology.mountains',code:'unread_choice',
               message:'Mountains: "prominent" is not one of its choices.'},
              {level:'error',field:'topology.land_fraction',message:'Swap them.'}]})};
        } });
      controller.init();
      controller.fill(state.activeBrief);
      (async()=>{
        await controller.readThesis();
        const shown=controls['brief-messages'].innerHTML;
        controller.dispose();
        process.stdout.write(JSON.stringify({
          brief:state.activeBrief, sent:sent[0].brief, shown,
          form:[controls['brief-mountains'].value,controls['brief-temperature'].value]}));
      })();
    """)
    assert result["form"] == ["auto", "auto"]
    assert result["brief"]["geology"]["mountains"] == "auto"
    assert result["brief"]["climate"]["temperature"] == "auto"
    assert result["sent"]["geology"]["mountains"] == "auto"
    assert "prominent" not in result["shown"]
    assert "Swap them." in result["shown"], "real problems are still said"


# --- the geography switch, the Prefer box, the examples, the rules' Rainfall --

def _run_verbatim(script, **data):
    """Run a script as written. ``data`` arrives as base64 JSON constants, so
    a starter list's braces never meet `_run`'s brace unescaping."""
    for name, value in data.items():
        encoded = base64.b64encode(json.dumps(value).encode("utf-8")).decode("ascii")
        script = (f"const {name}=JSON.parse(Buffer.from('{encoded}','base64')"
                  ".toString());\n" + script)
    return _run(script.replace("{", "{{").replace("}", "}}"))


#: Single-value controls and the brief field each holds.
SIMPLE_CONTROLS = {
    "brief-story-frame": "story_frame", "brief-geology-age": "geology.age",
    "brief-coasts": "geology.coasts", "brief-mountains": "geology.mountains",
    "brief-temperature": "climate.temperature", "brief-wetness": "climate.wetness",
    "brief-seasons": "climate.seasonality", "brief-rivers": "hydrology.great_rivers",
    "brief-maritime": "civilisation.maritime", "brief-magic": "magic.prevalence",
    "brief-magic-source": "magic.source", "brief-magic-cost": "magic.cost",
    "brief-apostrophes": "naming.apostrophes",
    "brief-family-relation": "naming.family_relation",
}


def _field(brief, path):
    for key in path.split("."):
        brief = (brief or {}).get(key)
    return brief


def _differs(one, other):
    """The controls whose starter values differ between two geographies."""
    from world.brief import _land_band
    out = {control for control, path in SIMPLE_CONTROLS.items()
           if _field(one, path) != _field(other, path)}
    if _land_band(one["topology"]["land_fraction"]) != _land_band(
            other["topology"]["land_fraction"]):
        out.add("brief-land")
    return out


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_new_geography_brings_its_starter_values_to_every_field_not_set_by_the_author():
    from world.brief import list_starter_briefs, starter_brief
    starters = list_starter_briefs()
    geographies = [row["id"] for row in starters
                   if not row["planet_profile"] and row["id"] != "balanced"]
    base = starter_brief("balanced")
    # Read through the starters, not copied from them: whichever geography
    # differs most from Balanced, then whichever differs most from that.
    first = max(geographies, key=lambda key: len(_differs(base, starter_brief(key))))
    second = max((key for key in geographies if key != first),
                 key=lambda key: len(_differs(starter_brief(first), starter_brief(key))))
    result = _run_verbatim(f"""
      const rows={{}};
      const storage={{getItem:key=>rows[key]??null,setItem(key,value){{rows[key]=value;}}}};
      controls['brief-geography-note']=node('brief-geography-note');
      const state={{activePreset:'balanced',activeBrief:null,briefStarters:[]}};
      const fetch=async()=>({{ok:true,json:async()=>({{briefs:STARTERS}})}});
      const make=()=>worldBrief.create({{document,state,storage,fetch}});
      const controller=make();
      controller.init();
      (async()=>{{
        await controller.load();
        const fresh=controller.state().touched;
        state.activePreset='{first}';
        const one=controller.applyStarter('{first}',false);
        const oneSwitch=controller.state().lastSwitch;
        const note={{text:controls['brief-geography-note'].textContent,
          hidden:controls['brief-geography-note'].hidden}};
        // Two choices of the author's own.
        controls['brief-wetness'].value='lush';controls['brief-wetness'].emit('change');
        controls['brief-coasts'].value='broken';controls['brief-coasts'].emit('change');
        state.activePreset='{second}';
        const two=controller.applyStarter('{second}',false);
        const twoSwitch=controller.state().lastSwitch;
        const touched=controller.state().touched;
        controller.dispose();
        // A reload remembers what the author set rather than guessing at it.
        state.activeBrief=null;
        const reloaded=make();reloaded.init();await reloaded.load();
        const afterReload=reloaded.state().touched;
        state.activePreset='balanced';
        const three=reloaded.applyStarter('balanced',false);
        reloaded.applyStarter('balanced',true);
        const afterReset={{touched:reloaded.state().touched,
          lastSwitch:reloaded.state().lastSwitch,
          hidden:controls['brief-geography-note'].hidden}};
        reloaded.dispose();
        process.stdout.write(JSON.stringify({{fresh,one,oneSwitch,note,two,twoSwitch,
          touched,afterReload,three,afterReset}}));
      }})();
    """, STARTERS=starters)
    assert result["fresh"] == []
    # Nothing was set by the author yet, so the first geography's own values
    # land on every field: on a sheet opened on Balanced, not only a fresh one.
    one, own = result["one"], starter_brief(first)
    for control, path in SIMPLE_CONTROLS.items():
        assert _field(one, path) == _field(own, path), (first, path)
    expected = _differs(base, own)
    changed = {row["control"] for row in result["oneSwitch"]["changed"]}
    assert expected <= changed, (first, expected, changed)
    assert all(control not in SIMPLE_CONTROLS or control in expected
               for control in changed), changed
    name = next(row["name"] for row in starters if row["id"] == first)
    assert result["note"]["hidden"] is False
    assert result["note"]["text"] == result["oneSwitch"]["text"]
    # A plain sentence, not the engine's "Fjordland set Coasts to Fjorded".
    assert result["note"]["text"].startswith(
        f"Choosing {name} also changed " if expected else f"Choosing {name} changed nothing")
    # The author's two choices survive the next geography; the rest is its own.
    two, own = result["two"], starter_brief(second)
    assert (two["climate"]["wetness"], two["geology"]["coasts"]) == ("lush", "broken")
    for control, path in SIMPLE_CONTROLS.items():
        if control not in ("brief-wetness", "brief-coasts"):
            assert _field(two, path) == _field(own, path), (second, path)
    kept = {row["control"] for row in result["twoSwitch"]["kept"]}
    assert kept == {control for control, value in
                    (("brief-wetness", "lush"), ("brief-coasts", "broken"))
                    if _field(own, SIMPLE_CONTROLS[control]) != value}
    for row in result["twoSwitch"]["changed"]:
        assert row["control"] not in ("brief-wetness", "brief-coasts")
    assert set(result["touched"]) == {"brief-wetness", "brief-coasts"}
    assert result["afterReload"] == result["touched"]
    three = result["three"]
    assert (three["climate"]["wetness"], three["geology"]["coasts"]) == ("lush", "broken")
    assert _field(three, "geology.mountains") == _field(base, "geology.mountains")
    assert _field(three, "civilisation.maritime") == _field(base, "civilisation.maritime")
    # Starting again is a fresh sheet: nothing on it is the author's.
    assert result["afterReset"] == {"touched": [], "lastSwitch": None, "hidden": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_prefer_box_round_trips_and_keeps_a_measured_rule_whole():
    result = _run_verbatim("""
      const state={activePreset:'balanced',activeBrief:null};
      const controller=worldBrief.create({document,state});
      controller.init();
      // As a recipe arrives (app-create-settings.js fillBrief).
      state.activeBrief={topology:{archetype:'balanced'},must_have:['a great range'],
        prefer:[{rule:'many islands'},
          {metric:'island_count',min:3,label:'Islands',colour:'red'}],
        avoid:[{rule:'deserts'}]};
      controller.fill(state.activeBrief);
      const shown=controls['brief-prefer'].value;
      const kept=controller.collect().prefer;
      controls['brief-prefer'].value='many islands, high mountains';
      controls['brief-prefer'].emit('input');
      const typed=state.activeBrief.prefer;
      controller.dispose();
      process.stdout.write(JSON.stringify({shown,kept,typed,
        must:state.activeBrief.must_have,avoid:state.activeBrief.avoid}));
    """)
    assert result["shown"] == "many islands, Islands"
    assert result["kept"] == [{"rule": "many islands"},
                              {"metric": "island_count", "min": 3, "label": "Islands"}]
    assert result["typed"] == [{"rule": "many islands"}, {"rule": "high mountains"}]
    assert result["must"] == [{"rule": "a great range"}]
    assert result["avoid"] == [{"rule": "deserts"}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_starters_example_is_reachable_from_a_geography_and_a_planet_type():
    from world.brief import EXAMPLE_THESES, list_starter_briefs
    starters = list_starter_briefs()
    result = _run_verbatim("""
      controls['btn-brief-example']=node('btn-brief-example');
      let profile='earthlike';const asked=[];
      const state={activePreset:'balanced',activeBrief:null,briefStarters:STARTERS};
      const controller=worldBrief.create({document,state,planetProfile:()=>profile,
        requestConfirmation:async()=>{asked.push(1);return true;}});
      controller.init();
      (async()=>{
        const reached=[];
        for (const starter of STARTERS) {
          profile=starter.planet_profile||'earthlike';
          state.activePreset=starter.planet_profile?'balanced':starter.id;
          state.activeBrief={topology:{archetype:state.activePreset}};
          controls['brief-thesis'].value='';
          await controller.useExample();
          reached.push(controls['brief-thesis'].value);
        }
        const quiet=asked.length;
        // A planet type on a geography: the planet's example, then the
        // geography's, then round again, with nothing of the author's lost.
        profile='glaciated';state.activePreset='fjordland';
        state.activeBrief={topology:{archetype:'fjordland'}};
        controls['brief-thesis'].value='';
        const cycle=[];
        for (let step=0;step<3;step+=1) {
          await controller.useExample();cycle.push(controls['brief-thesis'].value);
        }
        const cycleAsked=asked.length;
        controls['brief-thesis'].value='My own world.';
        await controller.useExample();
        controller.dispose();
        process.stdout.write(JSON.stringify({reached,quiet,cycle,cycleAsked,
          ownAsked:asked.length}));
      })();
    """, STARTERS=starters)
    assert len(starters) == 19
    assert set(result["reached"]) == set(EXAMPLE_THESES.values())
    assert result["reached"] == [row["example_thesis"] for row in starters]
    assert result["quiet"] == 0, "an empty description is replaced without asking"
    assert result["cycle"] == [EXAMPLE_THESES["ice_age"], EXAMPLE_THESES["fjordland"],
                               EXAMPLE_THESES["ice_age"]]
    assert result["cycleAsked"] == 0, "one example replacing another loses nothing"
    assert result["ownAsked"] == 1, "the author's own words are asked about"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_rules_rainfall_is_offered_with_an_apply_and_applied_only_by_the_author():
    from world.brief import read_thesis, validate_brief
    raw = {"avoid": ["jungles"], "climate": {"wetness": "auto"}}
    reading = {**read_thesis("", raw), "messages": validate_brief(raw)}
    result = _run_verbatim("""
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      const state={activePreset:'balanced',
        activeBrief:{topology:{archetype:'balanced'},avoid:[{rule:'jungles'}]}};
      const controller=worldBrief.create({document,state,escapeHtml:v=>String(v),
        fetch:async()=>({ok:true,json:async()=>READING})});
      controller.init();
      (async()=>{
        controls['brief-wetness'].value='auto';
        await controller.readThesis();
        const html=controls['brief-thesis-reading'].innerHTML;
        const before=controls['brief-wetness'].value;
        await controller.applyCue('climate.wetness','arid');
        const after=controls['brief-wetness'].value;
        const touched=controller.state().touched;
        const wetness=controller.state().activeBrief.climate.wetness;
        controller.dispose();
        process.stdout.write(JSON.stringify({html,before,after,touched,wetness}));
      })();
    """, READING=reading)
    html = result["html"]
    assert "Rainfall: Arid (from “Avoid: jungles”)" in html
    assert 'data-thesis-apply="climate.wetness" data-thesis-value="arid"' in html
    assert "From your rules" in html, "an empty description still shows the rules' suggestion"
    assert "data-keyword-cue" not in html, "a rule is not a vocabulary phrase to preview"
    assert result["before"] == "auto", "reading the rules changes nothing"
    assert (result["after"], result["wetness"]) == ("arid", "arid")
    assert result["touched"] == ["brief-wetness"], "an applied suggestion is the author's choice"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_explicit_planet_starter_composes_geography_and_preserves_authored_choices():
    from world.brief import list_starter_briefs
    result = _run_verbatim("""
      let profile='earthlike';
      const rows={};
      const storage={getItem:key=>rows[key]??null,setItem(key,value){rows[key]=value;}};
      const state={activePreset:'drowned',activeBrief:null,briefStarters:[]};
      const fetch=async()=>({ok:true,json:async()=>({briefs:STARTERS})});
      const make=()=>worldBrief.create({document,state,storage,fetch,planetProfile:()=>profile});
      const controller=make();controller.init();
      (async()=>{
        await controller.load();
        profile='glaciated';
        const ice=structuredClone(controller.applyPlanetStarter());
        const untouched=controller.state().touched;
        profile='earthlike';
        const earth=structuredClone(controller.applyPlanetStarter());
        controls['brief-coasts'].value='broken';controls['brief-coasts'].emit('change');
        profile='glaciated';
        const authored=structuredClone(controller.applyPlanetStarter());
        controller.dispose();state.activeBrief=null;
        const restored=make();restored.init();await restored.load();
        const saved=restored.state();restored.dispose();
        process.stdout.write(JSON.stringify({ice,earth,authored,untouched,saved}));
      })();
    """, STARTERS=list_starter_briefs())
    assert result['ice']['geology']['coasts'] == 'fjorded'
    assert result['ice']['geology']['mountains'] == 'subtle'
    assert result['ice']['climate']['temperature'] == 'auto'
    assert result['ice']['topology']['archetype'] == 'drowned'
    assert result['untouched'] == []
    assert result['earth']['geology']['coasts'] == 'auto'
    assert result['authored']['geology']['coasts'] == 'broken'
    assert result['saved']['activeBrief']['geology']['coasts'] == 'broken'
    assert 'brief-coasts' in result['saved']['touched']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_recipe_and_legacy_restore_infer_choices_against_the_ready_planet():
    from world.brief import list_starter_briefs
    result = _run_verbatim("""
      let profile='earthlike';
      const state={activePreset:'balanced',activeBrief:null,briefStarters:[]};
      const rows={'fantasymap.worldBrief':JSON.stringify(STARTERS.find(r=>r.id==='ice_age').brief)};
      // A legacy draft has no touched record; profile readiness must win the
      // /api/briefs race before inferring ownership of its automatic fjords.
      const controller=worldBrief.create({document,state,
        storage:{getItem:key=>rows[key]??null,setItem:(key,value)=>rows[key]=value},
        fetch:async()=>({ok:true,json:async()=>({briefs:STARTERS})}),
        planetProfile:()=>profile,prepareRestore:async()=>{await Promise.resolve();profile='glaciated';}});
      controller.init();
      (async()=>{
        await controller.load();
        const initial=controller.state().touched;
        const automatic=JSON.parse(JSON.stringify(STARTERS.find(r=>r.id==='ice_age').brief));
        automatic.topology.archetype='balanced';state.activeBrief=automatic;controller.fill(automatic);
        profile='earthlike';const released=JSON.parse(JSON.stringify(controller.applyPlanetStarter()));
        profile='glaciated';automatic.geology.coasts='broken';state.activeBrief=automatic;controller.fill(automatic);
        profile='earthlike';const authored=controller.applyPlanetStarter();
        controller.dispose();process.stdout.write(JSON.stringify({initial,released,authored}));
      })();
    """, STARTERS=list_starter_briefs())
    assert 'brief-coasts' not in result['initial']
    assert result['released']['geology']['coasts'] == 'auto'
    assert result['authored']['geology']['coasts'] == 'broken'


LAND_RECOVERY_DOM = """
  const landAttributes=new Map([['aria-describedby','existing-land-hint']]);
  const landHolder={children:[],appendChild(child){this.children.push(child);controls[child.id]=child;}};
  controls['brief-land-field']=landHolder;
  controls['brief-land'].closest=selector=>selector==='label'?landHolder:null;
  controls['brief-land'].getAttribute=name=>landAttributes.get(name)||null;
  controls['brief-land'].setAttribute=(name,value)=>landAttributes.set(name,String(value));
  controls['brief-land'].options=['auto','low','balanced','high','inland','dry']
    .map(value=>({value,textContent:value==='auto'?'From land shape & planet':value}));
  document.createElement=tag=>{const element=node('');element.tagName=tag.toUpperCase();
    element.setAttribute=()=>{};return element;};
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("touched", [None, [], ["brief-land"]], ids=["legacy-unknown", "empty-record", "authored-record"])
def test_explicit_saved_land_target_is_only_released_by_author_and_survives_starter_save_reload(touched):
    from world.brief import list_starter_briefs, starter_brief
    from world.composition import compose
    saved = starter_brief()
    saved.update(schema_version=2, thesis="Keep the named islands as authored lore.")
    saved["topology"]["land_fraction"] = [.26, .36]
    result = _run_verbatim(LAND_RECOVERY_DOM + """
      let profile='thin_cold';
      const rows={'fantasymap.worldBrief':JSON.stringify(SAVED)};
      if(TOUCHED!==null) rows['fantasymap.worldBriefTouched']=JSON.stringify(TOUCHED);
      const original=rows['fantasymap.worldBrief'];
      const storage={getItem:key=>rows[key]??null,setItem:(key,value)=>rows[key]=value};
      const state={activePreset:'balanced',activeBrief:null,briefStarters:[]};
      const make=state=>worldBrief.create({document,state,storage,planetProfile:()=>profile,
        fetch:async()=>({ok:true,json:async()=>({briefs:STARTERS})})});
      const controller=make(state);controller.init();controller.init();
      (async()=>{
        await controller.load();
        const restored=controller.state();
        const untouchedAutosave=rows['fantasymap.worldBrief']===original;
        const note=controls['brief-land-source-note'].textContent;
        const action={hidden:controls['btn-brief-land-auto'].hidden,
          text:controls['btn-brief-land-auto'].textContent,
          automatic:controls['brief-land'].options[0].textContent,
          described:controls['brief-land'].getAttribute('aria-describedby')};
        controls['btn-brief-land-auto'].emit('click');
        const released=controller.state();
        const noTargetHidden=controls['btn-brief-land-auto'].hidden;
        profile='earthlike';state.activePreset='pangaea';controller.applyStarter('pangaea',false);
        const switched=controller.state();
        controller.save();controller.dispose();
        const secondState={activePreset:'pangaea',activeBrief:null};
        const second=make(secondState);second.init();await second.load();
        const reload=second.state();
        const children=landHolder.children.map(child=>child.id);
        second.dispose();
        process.stdout.write(JSON.stringify({restored,untouchedAutosave,note,action,
          released,noTargetHidden,switched,reload,children,added:globalThis.added,removed:globalThis.removed}));
      })();
    """, SAVED=saved, TOUCHED=touched, STARTERS=list_starter_briefs())
    assert result["restored"]["activeBrief"]["topology"]["land_fraction"] == [.26, .36]
    assert result["untouchedAutosave"] is True
    assert "targets 31% land" in result["note"] and "overriding land shape and planet" in result["note"]
    assert result["action"]["hidden"] is False
    assert result["action"]["text"] == "Use land shape & planet"
    assert result["action"]["automatic"] == "From land shape & planet"
    assert result["action"]["described"] == "existing-land-hint brief-land-source-note"
    assert result["noTargetHidden"] is True
    for phase in ["released", "switched", "reload"]:
        assert result[phase]["activeBrief"]["topology"]["land_fraction"] is None
        assert result[phase]["activeBrief"]["thesis"] == saved["thesis"]
        assert "brief-land" in result[phase]["touched"]
    assert result["children"] == ["brief-land-source-note", "btn-brief-land-auto"]
    assert result["added"] == result["removed"]
    before = compose(result["restored"]["activeBrief"], "thin_cold", {})
    after = compose(result["released"]["activeBrief"], "thin_cold", {})
    assert before["config"].target_land_fraction == .31
    assert before["sources"]["target_land_fraction"]["layer"] == "brief"
    assert after["config"].target_land_fraction == .52
    assert after["sources"]["target_land_fraction"]["layer"] == "planet"
    again = compose(result["reload"]["activeBrief"], "earthlike", {})
    assert again["sources"]["target_land_fraction"]["layer"] == "preset"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_custom_recipe_land_range_stays_exact_until_its_control_is_deliberately_changed():
    from world.brief import list_starter_briefs, starter_brief
    from world.composition import compose
    recipe = starter_brief()
    recipe["topology"]["land_fraction"] = [.285, .325]
    recipe["thesis"] = "My custom coast and exact land target."
    result = _run_verbatim(LAND_RECOVERY_DOM + """
      const state={activePreset:'balanced',activeBrief:RECIPE,briefStarters:STARTERS};
      const rows={};
      const controller=worldBrief.create({document,state,
        storage:{getItem:key=>rows[key]??null,setItem:(key,value)=>rows[key]=value},
        fetch:async()=>({ok:true,json:async()=>({briefs:STARTERS})})});
      controller.init();controller.fill(RECIPE);
      const restored=controller.state();
      const note=controls['brief-land-source-note'].textContent;
      controls['brief-thesis'].value='My custom coast with another authored sentence.';
      controls['brief-thesis'].emit('input');
      const proseEdit=controller.state();
      state.activePreset='pangaea';controller.applyStarter('pangaea',false);
      const shapeChange=controller.state();
      // Selecting this same visible band is an explicit request for its
      // canonical range; unrelated form edits must never do that conversion.
      controls['brief-land'].value='balanced';controls['brief-land'].emit('change');
      const bandChoice=controller.state();
      controller.dispose();
      process.stdout.write(JSON.stringify({restored,note,proseEdit,shapeChange,bandChoice}));
    """, RECIPE=recipe, STARTERS=list_starter_briefs())
    assert "targets 30.5% land" in result["note"]
    for phase in ["restored", "proseEdit", "shapeChange"]:
        assert result[phase]["activeBrief"]["topology"]["land_fraction"] == [.285, .325]
        assert compose(result[phase]["activeBrief"], "earthlike", {})["config"].target_land_fraction == pytest.approx(.305)
    assert result["bandChoice"]["activeBrief"]["topology"]["land_fraction"] == [.26, .36]
    assert result["bandChoice"]["activeBrief"]["thesis"] == result["proseEdit"]["activeBrief"]["thesis"]


@pytest.mark.skipif(not NODE,reason='Node is required for rule collection')
def test_comma_labels_and_repeated_labels_preserve_their_separate_measurements():
    result=_run("""
      const old=[{rule:'Sea, coast and islands',metric:'land_fraction',min:.25,max:.35,weight:3},
        {rule:'Same name',metric:'island_count',min:20,weight:5},
        {rule:'Same name',metric:'highest_peak_m',min:6000,weight:2}];
      const before=JSON.stringify(old);
      const collected=worldBrief.collectRules('Sea, coast and islands, Same name, Same name, high mountains',old);
      process.stdout.write(JSON.stringify({collected,unchanged:before===JSON.stringify(old),old}));
    """)
    assert result['collected'][:3]==result['old']
    assert result['collected'][3]=={'rule':'high mountains'}
    assert result['unchanged']



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_build_account_names_the_choices_that_beat_the_shape_and_drops_one_back():
    from world.brief import list_starter_briefs, starter_brief
    starters = list_starter_briefs()
    shape = next(row["id"] for row in starters if not row["planet_profile"]
                 and row["id"] != "balanced"
                 and starter_brief(row["id"])["climate"]["wetness"] != "lush"
                 and starter_brief(row["id"])["geology"]["coasts"] != "broken")
    result = _run_verbatim(f"""
      const rows={{}};
      const storage={{getItem:key=>rows[key]??null,setItem(key,value){{rows[key]=value;}}}};
      for (const id of ['brief-geography-note','brief-thesis-reading','create-build-account'])
        controls[id]=node(id);
      const state={{activePreset:'balanced',activeBrief:null,briefStarters:[]}};
      // The reading reports the coasts as beating a phrase of the description.
      const ACCOUNT={{used:[{{state:'set',field:'geology.age',label:'young geology',clause:'young land'}},
        {{state:'set',field:'settings.itcz_land_boost+itcz_shift_deg',label:'strong monsoon',clause:'monsoon sky'}}],
        yours:[{{state:'manual',field:'geology.coasts',label:'drowned coasts',
          clause:'drowned shores',overrides:{{by:'brief',current:'Broken'}}}}],
        unresolved:[{{state:'pending',field:'civilisation.maritime',label:'a sea-dominant civilisation',
          clause:'seafaring cities'}}]}};
      const fetch=async url=>({{ok:true,json:async()=>(String(url).includes('/reading')
        ? {{account:ACCOUNT,cues:[],ledger:{{rows:[]}}}} : {{briefs:STARTERS}})}});
      const controller=worldBrief.create({{document,state,storage,fetch,
        advancedChanges:()=>[{{name:'sea_level',label:'Sea level',value:0.6,preset:0.5,unit:''}},
          {{name:'itcz_shift_deg',label:'ITCZ shift',value:13,preset:9,unit:'°'}}]}});
      controller.init();
      (async()=>{{
        await controller.load();
        controls['brief-wetness'].value='lush';controls['brief-wetness'].emit('change');
        controls['brief-coasts'].value='broken';controls['brief-coasts'].emit('change');
        state.activePreset='{shape}';
        controller.applyStarter('{shape}',false);
        const before=controller.keptChoices();
        await controller.readThesis();
        const reported=controller.keptChoices();
        const markup=controls['create-build-account'].innerHTML;
        const dropped=controller.useStarterValue('brief-wetness');
        process.stdout.write(JSON.stringify({{before,reported,markup,dropped,
          wetness:state.activeBrief.climate.wetness,touched:controller.state().touched,
          after:controller.keptChoices()}}));
        controller.dispose();
      }})();
    """, STARTERS=starters)
    own = starter_brief(shape)
    name = next(row["name"] for row in starters if row["id"] == shape)
    assert {row["control"] for row in result["before"]} == {"brief-wetness", "brief-coasts"}
    assert all(row["kind"] == "brief" and row["shape"] == name for row in result["before"])
    # Said once: the coasts beat a phrase, so the reading's row carries them.
    assert [row["control"] for row in result["reported"]] == ["brief-wetness"]
    markup = result["markup"]
    for title in ("Will be used", "Your earlier choices that win",
                  "Will not be applied or unresolved"):
        assert title in markup
    assert 'data-account-starter="brief-wetness"' in markup
    assert 'data-account-apply="geology.coasts"' in markup
    assert 'data-account-apply="civilisation.maritime"' in markup
    assert 'data-account-revert="sea_level"' in markup
    assert 'data-account-revert="itcz_shift_deg"' not in markup
    assert "3 of your choices win" in markup
    # Dropping the override puts the shape's value back, and the control is
    # no longer the author's.
    assert result["dropped"] is True
    assert result["wetness"] == own["climate"]["wetness"]
    assert "brief-wetness" not in result["touched"]
    assert result["after"] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_reload_puts_the_saved_land_shape_back_before_the_sheet_is_read():
    """A reload starts the sheet at Balanced; a saved archipelago brief used to
    be read back as Balanced, so Build made a world unlike the chosen candidate."""
    from world.brief import list_starter_briefs
    saved = next(row for row in list_starter_briefs() if row['id'] == 'archipelago')['brief']
    result = _run_verbatim("""
      const run=async(shape, presets)=>{
        const brief=JSON.parse(JSON.stringify(SAVED));brief.topology.archetype=shape;
        const rows={'fantasymap.worldBrief':JSON.stringify(brief)};
        const state={activePreset:'balanced',activeBrief:null,briefStarters:[],
          presets:presets.map(id=>({id}))};
        const restored=[];
        const controller=worldBrief.create({document,state,
          storage:{getItem:key=>rows[key]??null,setItem:(key,value)=>rows[key]=value},
          fetch:async()=>({ok:true,json:async()=>({briefs:STARTERS})}),
          restoreGeography:id=>{restored.push(id);state.activePreset=id;}});
        controller.init();
        await controller.load();
        const collected=controller.collect();
        controller.dispose();
        return {restored, preset:state.activePreset, archetype:collected.topology.archetype};
      };
      (async()=>{
        const known=await run('archipelago',['balanced','archipelago']);
        const unknown=await run('retired_shape',['balanced','archipelago']);
        process.stdout.write(JSON.stringify({known,unknown}));
      })();
    """, SAVED=saved, STARTERS=list_starter_briefs())
    assert result['known'] == {'restored': ['archipelago'], 'preset': 'archipelago',
                               'archetype': 'archipelago'}
    assert result['unknown']['restored'] == []
    assert result['unknown']['preset'] == 'balanced'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_choosing_a_feature_to_place_keeps_the_map_and_controls_mounted():
    result = _run_verbatim("""
      const placements = [{id:'a', lat:10, lon:20}, {id:'b', lat:30, lon:40}];
      const state = {activeBrief:{region_briefs:placements}};
      const host = controls['brief-placed-features'] = node('brief-placed-features');
      const status = {textContent:''};
      const pressed = {};
      const buttons = placements.map(({id}) => ({
        dataset:{placePick:id},
        setAttribute(name, value) { if (name === 'aria-pressed') pressed[id] = value; },
        closest(selector) { return selector === '[data-place-pick]' ? this : null; },
      }));
      host.querySelectorAll = selector => selector === '[data-place-pick]' ? buttons : [];
      host.querySelector = selector => selector === '[data-place-map-note]' ? status : null;
      let repaintCount = 0;
      Object.defineProperty(host, 'innerHTML', {set() { repaintCount++; }});
      let click;
      host.addEventListener = (type, handler) => { if (type === 'click') click = handler; };
      const controller = worldBrief.create({document, state});
      controller.init();
      document.activeElement = buttons[0];
      click({target:buttons[0]});
      const first = {...pressed};
      document.activeElement = buttons[1];
      click({target:buttons[1]});
      const second = {...pressed};
      const focused = document.activeElement === buttons[1];
      controller.dispose();
      process.stdout.write(JSON.stringify({first, second, focused, repaintCount,
        note:status.textContent, placements:state.activeBrief.region_briefs}));
    """)
    assert result["first"] == {"a": "true", "b": "false"}
    assert result["second"] == {"a": "false", "b": "true"}
    assert result["focused"] and result["repaintCount"] == 0
    assert result["note"] == "Click the map to move the selected area, or type it under Exact position."
    assert result["placements"] == [
        {"id": "a", "lat": 10, "lon": 20}, {"id": "b", "lat": 30, "lon": 40},
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_feature_picker_defers_reading_only_until_the_pointer_or_focus_finishes():
    result = _run_verbatim("""
      controls['brief-thesis-reading'] = node('brief-thesis-reading');
      const host = controls['brief-placed-features'] = node('brief-placed-features');
      const outside = {closest:() => null};
      const button = {dataset:{placePick:'a'},
        closest:q => q === '[data-place-pick]' || q === '#brief-placed-features' ? button : null};
      const map = {closest:q => q === '[data-place-map]' ? map : null};
      const hostHandlers = {}, documentHandlers = {};
      host.addEventListener = (type, handler) => { hostHandlers[type] = handler; };
      document.addEventListener = (type, handler) => { documentHandlers[type] = handler; };
      let paints = 0, release;
      Object.defineProperty(host, 'innerHTML', {set() { paints++; }});
      const state = {activeBrief:{region_briefs:[{id:'a', lat:10, lon:20}]}};
      const controller = worldBrief.create({document, state,
        fetch:async() => ({ok:true,json:async() => ({strength:'empty',cues:[],messages:[]})}),
        setTimeout:callback => { release = callback; return 1; }});
      controller.init();

      const focusButton = () => {
        document.activeElement = button;
        hostHandlers.click({target:button});
      };
      const blur = () => {
        document.activeElement = outside;
        hostHandlers.focusout({relatedTarget:outside});
      };
      const pressMap = () => hostHandlers.pointerdown({target:map, button:0, pointerId:7});
      (async()=>{
        await controller.readThesis();
        paints = 0;
        focusButton();
        await controller.readThesis();
        pressMap();
        blur();
        const heldOnFocusout = paints;
        documentHandlers.pointercancel({type:'pointercancel', pointerId:7});
        const afterCancel = paints;

        focusButton();
        await controller.readThesis();
        blur();
        const afterKeyboardFocus = paints;

        focusButton();
        await controller.readThesis();
        pressMap();
        blur();
        documentHandlers.pointerup({type:'pointerup', pointerId:7});
        const heldOnRelease = paints;
        release();
        const afterRelease = paints;
        controller.dispose();
        process.stdout.write(JSON.stringify({
          heldOnFocusout, afterCancel, afterKeyboardFocus, heldOnRelease, afterRelease
        }));
      })();
    """)
    assert result == {"heldOnFocusout": 0, "afterCancel": 1, "afterKeyboardFocus": 2,
                      "heldOnRelease": 2, "afterRelease": 3}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("live_apply", [False, True])
def test_local_geology_world_option_uses_explicit_unchecked_control(live_apply):
    from world.brief import read_thesis
    from world.ui_text import sidecars

    reading = sidecars(read_thesis("The western continent has a ragged coastline."))
    result = _run_verbatim("""
      const callbacks = {};
      const host = controls['brief-thesis-reading'] = node('brief-thesis-reading');
      host.addEventListener = (type, handle) => { callbacks[type] = handle; };
      controls['create-build-account'] = node('create-build-account');
      const offer = READING.optional_proxies[0];
      const select = {checked:false};
      const apply = {disabled:true, dataset:{thesisProxyApply:worldBrief.cueKey(offer)}};
      const group = {querySelector:selector => selector === '[data-thesis-proxy-select]' ? select : apply};
      select.closest = selector => selector === '[data-thesis-proxy]' ? group : select;
      apply.closest = selector => selector === '[data-thesis-proxy-apply]' ? apply
        : selector === '[data-thesis-proxy]' ? group : null;
      const state = {activeBrief:null, activePreset:'balanced'};
      const controller = worldBrief.create({document, state, liveApply:LIVE,
        fetch:async () => ({ok:true,json:async () => READING})});
      controller.init();
      (async () => {
        await controller.readThesis();
        const initial = controls['brief-coasts'].value;
        const bulk = await controller.applyAllCues();
        callbacks.click({target:apply});
        await new Promise(resolve => setImmediate(resolve));
        const before = controls['brief-coasts'].value;
        const markup = host.innerHTML;
        select.checked = true;
        callbacks.change({target:select});
        const enabled = !apply.disabled;
        callbacks.click({target:apply});
        await new Promise(resolve => setImmediate(resolve));
        const after = controls['brief-coasts'].value;
        const account = controls['create-build-account'].innerHTML;
        controller.dispose();
        process.stdout.write(JSON.stringify({initial, bulk, before, after, enabled, markup, account}));
      })();
    """, READING=reading, LIVE=live_apply)
    assert result["bulk"] == 0
    assert result["initial"] == result["before"]
    assert result["after"] == "broken"
    assert result["enabled"]
    assert 'type="checkbox" data-thesis-proxy-select>' in result["markup"]
    assert "Not built — local detail" in result["markup"]
    assert "Not built — local detail" in result["account"]
