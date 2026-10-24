"""Nothing Create remembers from an earlier session rides into a world unseen.

A realm typed into Create's roster weeks ago used to go into every world
built since, because the roster is kept in the browser and read back on
every visit. web/create-remembered.js tells what an earlier session left
from what this one made, shows it, and asks once before it is built; Start a
new brief (web/app-create-settings.js) clears every key Create keeps.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from app_composition_probe import run_app_section


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(script):
    """A nation roster and the remembered-inputs controller over shared stores."""
    source = textwrap.dedent(f"""
        const nationBrief = require({json.dumps((WEB / 'nation-brief.js').as_posix())});
        const Remembered = require({json.dumps((WEB / 'create-remembered.js').as_posix())});
        function node(id='') {{
          const listeners=new Map();
          return {{id, value:'', innerHTML:'', textContent:'', hidden:false, dataset:{{}},
            addEventListener(type,handler){{const rows=listeners.get(type)||[];rows.push(handler);listeners.set(type,rows);}},
            removeEventListener(){{}},
            emit(type,event={{}}){{for(const handler of listeners.get(type)||[]) handler(event);}},
            closest(){{return null;}}, querySelectorAll(){{return [];}}, querySelector(){{return null;}}}};
        }}
        function store(seed={{}}) {{
          const values={{...seed}};
          return {{values, getItem:key=>key in values?values[key]:null,
            setItem(key,value){{values[key]=String(value);}}, removeItem(key){{delete values[key];}}}};
        }}
        async function fetch() {{ return {{ok:true, async json(){{return {{}};}}}}; }}
        /* One window: a document, the roster and the remembered controller. */
        function open(local, session) {{
          const ids=['nation-brief-realms','nation-brief-count','nation-brief-verdicts',
            'btn-add-realm','btn-check-realms','create-remembered','create-build-nations'];
          const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
          const document={{getElementById:id=>controls[id]||null, querySelector:()=>null}};
          let remembered=null;
          const roster=nationBrief.create({{document, state:{{}}, storage:local, fetch,
            isEarlier:key=>remembered.isEarlier('nations',key),
            onEdited:key=>remembered.markEdited('nations',key),
            onRosterChange:()=>remembered?.render()}});
          const asked=[];
          let answer=true;
          remembered=Remembered.create({{document, session,
            requestConfirmation:async options=>{{asked.push(options);return answer;}},
            sources:()=>[{{kind:'nations', ready:()=>roster.isInitialized(),
              items:()=>roster.named().map(realm=>({{key:realm.key,name:realm.name}})),
              remove:keys=>roster.removeKeys(keys)}}]}});
          roster.init();
          remembered.init();
          return {{roster, remembered, controls, asked, answer:value=>{{answer=value;}}}};
        }}
        function type(window, index, field, value) {{
          window.controls['nation-brief-realms'].emit('input', {{target:{{dataset:{{realmField:field}}, value,
            closest(){{return {{dataset:{{realmIndex:String(index)}}, querySelector(){{return null;}}}};}}}}}});
        }}
        const names=window=>(window.roster.payload()?.realms||[]).map(realm=>realm.name);
        const earlier=window=>window.remembered.earlier().map(item=>item.name);
        (async()=>{{ {script} }})().then(value=>process.stdout.write(JSON.stringify(value)))
          .catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


OLD_ROSTER = json.dumps({"realms": [
    {"name": "Orvanne", "capital": "Arc", "identity": "magical"},
    {"name": "Halvenmark", "capital": ""},
]})


def test_a_roster_from_an_earlier_session_is_shown_and_one_typed_now_is_not():
    result = _run(f"""
      const local=store({{'cartovox.nationBrief':{json.dumps(OLD_ROSTER)}}});
      const window=open(local, store());
      const before=earlier(window);
      const notice=window.controls['create-remembered'];
      const shown={{hidden:notice.hidden, text:notice.innerHTML}};
      const build=window.controls['create-build-nations'].innerHTML;
      const tagged=window.controls['nation-brief-realms'].innerHTML.split('nation-earlier-tag').length-1;
      window.roster.addRealm();
      type(window, 2, 'name', 'Corvane');
      const afterTyping=earlier(window);
      type(window, 1, 'capital', 'Hal');
      return {{before, shown, build, tagged, afterTyping, afterEdit:earlier(window), sent:names(window)}};
    """)
    assert result["before"] == ["Orvanne", "Halvenmark"]
    assert result["shown"]["hidden"] is False
    assert "2 nations you named earlier will be in this world" in result["shown"]["text"]
    assert "Orvanne" in result["shown"]["text"] and "data-remembered-clear" in result["shown"]["text"]
    assert "Include these nations from an earlier session?" in result["build"]
    assert result["tagged"] == 2
    # Typed in this session: not asked about. Edited in this session: theirs now.
    assert result["afterTyping"] == ["Orvanne", "Halvenmark"]
    assert result["afterEdit"] == ["Orvanne"]
    assert result["sent"] == ["Orvanne", "Halvenmark", "Corvane"]


def test_the_answer_lasts_for_the_window_and_a_new_session_asks_again():
    result = _run(f"""
      const local=store({{'cartovox.nationBrief':{json.dumps(OLD_ROSTER)}}});
      const session=store();
      const first=open(local, session);
      first.remembered.keep();
      const reload=open(local, session);
      const added=open(local, session);
      added.roster.addRealm();
      type(added, 2, 'name', 'Corvane');
      const relaunch=open(local, store());
      return {{reload:earlier(reload), relaunch:earlier(relaunch)}};
    """)
    assert result["reload"] == []
    # A new session: everything left in storage is from an earlier one again,
    # including the realm typed in the session before it.
    assert result["relaunch"] == ["Orvanne", "Halvenmark", "Corvane"]


def test_build_asks_once_and_remove_keeps_the_realms_out_of_the_world():
    result = _run(f"""
      const local=store({{'cartovox.nationBrief':{json.dumps(OLD_ROSTER)}}});
      const window=open(local, store());
      window.answer(null);
      const cancelled=await window.remembered.confirmBuild();
      window.answer('alternative');
      const removed=await window.remembered.confirmBuild();
      const again=await window.remembered.confirmBuild();
      return {{cancelled, removed, again, asked:window.asked.map(row=>[row.title,row.confirmLabel,row.alternativeLabel]),
        description:window.asked[0].description, sent:window.roster.payload(),
        stored:JSON.parse(local.values['cartovox.nationBrief']).realms.length}};
    """)
    assert result["cancelled"] is False
    assert result["removed"] is True and result["again"] is True
    # Asked twice: once cancelled, once answered; the third build did not ask.
    assert result["asked"] == [["Include these nations from an earlier session?", "Include them", "Remove them"]] * 2
    assert "Orvanne, Halvenmark" in result["description"]
    assert result["sent"] is None and result["stored"] == 0


def test_include_sends_the_remembered_realms_as_they_were():
    result = _run(f"""
      const local=store({{'cartovox.nationBrief':{json.dumps(OLD_ROSTER)}}});
      const window=open(local, store());
      const going=await window.remembered.confirmBuild();
      return {{going, sent:names(window), left:earlier(window), asked:window.asked.length}};
    """)
    assert result == {"going": True, "sent": ["Orvanne", "Halvenmark"], "left": [], "asked": 1}


def test_a_roster_typed_this_session_builds_without_a_question():
    result = _run("""
      const window=open(store(), store());
      window.roster.addRealm();
      type(window, 0, 'name', 'Corvane');
      const going=await window.remembered.confirmBuild();
      return {going, asked:window.asked.length, sent:names(window), build:window.controls['create-build-nations'].innerHTML};
    """)
    assert result["going"] is True and result["asked"] == 0
    assert result["sent"] == ["Corvane"]
    assert "1 nation you named" in result["build"] and "from an earlier session" not in result["build"]


def test_the_row_key_never_reaches_the_roster_sent_to_a_build():
    result = _run(f"""
      const local=store({{'cartovox.nationBrief':{json.dumps(OLD_ROSTER)}}});
      const window=open(local, store());
      return {{sent:window.roster.payload(), stored:JSON.parse(local.values['cartovox.nationBrief']).realms.map(row=>Boolean(row.key))}};
    """)
    assert result["stored"] == [True, True]
    assert all("key" not in realm for realm in result["sent"]["realms"])


def _create_keys():
    source = (WEB / "app-create-settings.js").read_text(encoding="utf-8")
    block = source[source.index("const CREATE_STORAGE_KEYS = Object.freeze(["):]
    return re.findall(r"'([^']+)'", block[:block.index("]")])


def test_start_a_new_brief_clears_every_key_create_keeps_and_undo_puts_them_back():
    keys = _create_keys()
    assert {"fantasymap.worldBrief", "fantasymap.worldBriefTouched", "cartovox.nationBrief",
            "cartovox.generationOptions", "fantasymap.planetProfile"} <= set(keys)
    result = run_app_section('create-settings', f"""
      const keys={json.dumps(keys)};
      const values=Object.fromEntries(keys.map(key=>[key,'remembered '+key]));
      values['cartovox.recipes.v1']='named recipes';
      global.localStorage={{getItem:key=>key in values?values[key]:null,
        setItem(key,value){{values[key]=String(value);}},removeItem(key){{delete values[key];}}}};
      const calls=[],nodes={{'header-seed-input':{{value:'42'}},'create-new-brief-undo':{{hidden:true}},
        'create-new-brief-status':{{textContent:''}}}};
      document.getElementById=id=>nodes[id]||null;
      state.settingsValues={{}};state.settingsBaseline={{}};state.activePreset='archipelago';
      elements.headerSeedInput=nodes['header-seed-input'];
      Object.setPrototypeOf(actions,new Proxy({{}}, {{get:(_target,name)=>(...args)=>{{calls.push([name,...args]);return Promise.resolve();}}}}));
      Object.setPrototypeOf(services,new Proxy({{}}, {{get:(_target,name)=>new Proxy({{}}, {{get:(_c,method)=>(...args)=>{{
        calls.push([name,method,...args]);return Promise.resolve();}}}})}}));
      services.nationBriefDomain={{payload:()=>null,clear:()=>{{values['cartovox.nationBrief']='{{"realms":[]}}';}},
        reload:()=>calls.push(['nations','reload'])}};
      services.tectonicDirectorDomain={{payload:()=>null,clearAll:()=>{{}},reload:()=>calls.push(['plan','reload'])}};
      services.worldCanvasDomain={{flushDraft:async()=>true,clearDraft:async()=>{{}}}};
      services.planetClassificationDomain={{currentProfile:()=>'glaciated',reset:async()=>{{}},
        select:async(profile,options)=>calls.push(['planet',profile,options])}};
      services.createRememberedDomain=webModule('create-remembered.js').create({{document,state,services,actions,
        storage:global.localStorage,session:{{getItem:()=>null,setItem(){{}}}},sources:()=>[]}});
      actions.applyStarterBrief=()=>{{values['fantasymap.worldBrief']='{{"thesis":""}}';}};
      actions.requestConfirmation=async()=>true;actions.trackWork=work=>work();
      const reset=await section.resetAllCreateInputs();
      const left=keys.filter(key=>key in values);
      const kept=values['cartovox.recipes.v1'];
      const offered={{hidden:nodes['create-new-brief-undo'].hidden,text:nodes['create-new-brief-status'].textContent}};
      const resetSeed=nodes['header-seed-input'].value;
      calls.length=0;
      const undone=await services.createRememberedDomain.undo();
      const back=keys.filter(key=>values[key]==='remembered '+key);
      const again=await services.createRememberedDomain.undo();
      const undoneSeed=nodes['header-seed-input'].value;
      const steps=calls.map(call=>call.slice(0,2).join('.'));
      // The app settings reset runs the same reset, with nothing to undo.
      const settings=await section.resetAllCreateInputs({{confirmed:true,undo:false}});
      return {{reset,left,kept,offered,resetSeed,undone,back,again,undoneSeed,steps,settings,
        hiddenAfter:nodes['create-new-brief-undo'].hidden}};
    """)
    assert result["reset"] is True
    assert result["left"] == []
    assert result["kept"] == "named recipes"
    assert result["offered"] == {
        "hidden": False, "text": "A new brief is started. Everything Create remembered is cleared."}
    assert result["resetSeed"] == "60613"
    assert result["undone"] is True and result["again"] is False
    assert result["back"] == keys
    assert result["undoneSeed"] == "42"
    for step in ("syncPresetUI.archipelago", "planet.glaciated", "nations.reload", "plan.reload",
                 "worldBriefDomain.load", "generationRecipesDomain.restoreSettingsDraft",
                 "restoreCandidateWorkspace"):
        assert step in result["steps"]
    assert result["settings"] is True and result["hiddenAfter"] is True


def test_the_app_settings_reset_names_every_key_start_a_new_brief_clears():
    settings = (WEB / "app-settings.js").read_text(encoding="utf-8")
    block = settings[settings.index("const RESET_KEYS = ["):]
    block = block[:block.index("];")]
    listed = set(re.findall(r"'([^']+)'", block))
    assert set(_create_keys()) <= listed
    # And the page resets Create itself on that event, not only its storage.
    startup = (WEB / "app-startup.js").read_text(encoding="utf-8")
    assert "event.detail?.resetAll" in startup
    assert "resetAllCreateInputs({ confirmed: true, undo: false })" in startup
