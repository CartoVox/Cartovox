"""Executable ownership and payload contracts for the Nations brief."""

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
    module = (WEB / "nation-brief.js").as_posix()
    source = textwrap.dedent(f"""
        const nationBrief = require({json.dumps(module)});
        function node(id = '') {{
          const listeners = new Map();
          return {{id, value:'', innerHTML:'', textContent:'', dataset:{{}},
            addEventListener(type, handler) {{
              const rows=listeners.get(type)||[]; rows.push(handler);
              listeners.set(type,rows); globalThis.added += 1;
            }},
            removeEventListener(type, handler) {{
              const rows=listeners.get(type)||[]; const index=rows.indexOf(handler);
              if(index>=0){{rows.splice(index,1);globalThis.removed+=1;}}
            }},
            emit(type,event={{}}) {{
              for(const handler of listeners.get(type)||[]) handler(event);
            }},
            closest() {{return null;}},
          }};
        }}
        globalThis.added=0; globalThis.removed=0;
        const ids=['nation-brief-realms','nation-brief-count',
          'nation-brief-verdicts','btn-add-realm','btn-check-realms'];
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
def test_numeric_homeland_survives_input_change_and_reaches_the_check_payload():
    result = _run("""
      const stored={}, writes=[], calls=[];
      const storage={getItem:key=>stored[key]||null,
        setItem(key,value){stored[key]=value;writes.push([key,JSON.parse(value)]);}};
      async function fetch(url, options={}) {
        calls.push([url,options.method||'GET',options.body?JSON.parse(options.body):null]);
        if(url==='/api/workflows') return {ok:true,async json(){return {};}};
        if((options.method||'GET')==='GET') return {ok:true,async json(){return {
          identities:[{id:'maritime',label:'Maritime world'}],
          language_families:[{id:'vahlen',label:'Vahlen world'}]};}};
        return {ok:true,async json(){return {report:{realms:[{realm:'Aster',
          findings:[{verdict:'satisfied',detail:'Grounded',remedy:''}]}],
          brief_findings:[]}};}};
      }
      const state={activeWorldId:null};
      const controller=nationBrief.create({document,state,storage,fetch,
        escapeHtml:value=>String(value).replaceAll('<','&lt;')});
      controller.init();
      const firstListeners=globalThis.added;
      controller.init();
      controller.addRealm();
      function field(name,value){return {dataset:{realmField:name},value,
        closest(){return {dataset:{realmIndex:'0'}};}};}
      const host=controls['nation-brief-realms'];
      for(const [name,value] of [['name','Aster'],['capital','Harbour'],
          ['lat','12.5'],['lon','-44.25'],['radius_km','650']]) {
        const target=field(name,value); host.emit('input',{target});
        host.emit('change',{target});
      }
      const before=controller.payload();
      state.activeWorldId='world one';
      controller.refresh().then(()=>controller.check()).then(report=>{
        const after=controller.payload();
        const verdicts=controls['nation-brief-verdicts'].innerHTML;
        controller.dispose();
        process.stdout.write(JSON.stringify({before,after,report,verdicts,calls,writes,
          firstListeners,secondListeners:globalThis.added,removed:globalThis.removed,
          count:controls['nation-brief-count'].textContent,
          model:controller.state()}));
      });
    """)
    expected = {
        "name": "Aster",
        "capital": "Harbour",
        "identity": "",
        "language_family": "",
        "language_family_mode": "",
        "homeland": {"lat": 12.5, "lon": -44.25, "radius_km": 650},
    }
    assert result["before"] == {"realms": [expected]}
    assert result["after"] == result["before"]
    assert result["model"]["realms"][0]["lat"] == 12.5
    assert isinstance(result["model"]["realms"][0]["lat"], float)
    assert result["calls"][-2:] == [
        ["/api/worlds/world%20one/nation-brief", "GET", None],
        ["/api/worlds/world%20one/nation-brief/check", "POST", {
            "brief": result["after"],
        }],
    ]
    assert "Aster" in result["verdicts"]
    assert "Grounded" in result["verdicts"]
    assert result["count"] == "1 realm"
    assert result["firstListeners"] == result["secondListeners"] == 5
    assert result["removed"] == 5
    assert result["writes"][-1][0] == "cartovox.nationBrief"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_stale_ground_check_cannot_replace_an_edited_brief():
    result = _run("""
      let resolveCheck;
      function fetch(url,options={}) {
        if(url==='/api/workflows') return Promise.resolve({ok:true});
        if((options.method||'GET')==='GET') return Promise.resolve({ok:true,
          async json(){return {identities:[],language_families:[]};}});
        return new Promise(resolve=>{resolveCheck=resolve;});
      }
      const state={activeWorldId:'w1'};
      const controller=nationBrief.create({document,state,fetch});
      controller.init(); controller.addRealm();
      const host=controls['nation-brief-realms'];
      const name={dataset:{realmField:'name'},value:'Before',
        closest(){return {dataset:{realmIndex:'0'}};}};
      host.emit('input',{target:name});
      const pending=controller.check();
      name.value='After'; host.emit('input',{target:name});
      resolveCheck({ok:true,async json(){return {report:{realms:[],
        brief_findings:[{verdict:'satisfied',detail:'STALE'}]}};}});
      pending.then(value=>process.stdout.write(JSON.stringify({value,
        verdicts:controls['nation-brief-verdicts'].innerHTML,
        name:controller.payload().realms[0].name})));
    """)
    assert result == {"value": None, "verdicts": "", "name": "After"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_global_create_reset_can_clear_the_saved_nation_draft():
    result = _run("""
      const stored={};const storage={getItem:key=>stored[key]||null,
        setItem:(key,value)=>stored[key]=value};
      const controller=nationBrief.create({document,storage,
        fetch:async()=>({ok:true,async json(){return {};}})});
      controller.init();controller.addRealm();
      const before=controller.state().realms.length;
      const cleared=controller.clear();
      process.stdout.write(JSON.stringify({before,cleared,
        after:controller.state().realms.length,
        persisted:JSON.parse(stored['cartovox.nationBrief'])}));
    """)
    assert result == {
        "before": 1, "cleared": True, "after": 0,
        "persisted": {"realms": []},
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-brief', 'nationBriefDomain', [
        ('setupNationBrief', 'init', []),
        ('nationBriefPayload', 'payload', []),
        ('renderNationBriefRealms', 'render', []),
        ('renderNationVerdicts', 'renderVerdicts', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('checkNationBrief', 'check', []),
        ('refreshNationBriefVocabulary', 'refresh', ['sample-worldId']),
    ])


@pytest.mark.skipif(not NODE, reason='node is required')
def test_map_coordinates_and_search_circle_use_the_same_geography():
    result = _run('''
      console.log(JSON.stringify({middle:nationBrief.homelandPoint(500,250),
        corner:nationBrief.homelandPoint(1000,0),outside:nationBrief.homelandPoint(-1,30),
        invalid:nationBrief.homelandPoint(NaN,30),
        ring:nationBrief.homelandRing(45,179,600,6100)}));
    ''')
    assert result['middle'] == {'lat': 0, 'lon': 0}
    assert result['corner'] == {'lat': 90, 'lon': 180}
    assert result['outside'] is None and result['invalid'] is None
    import math
    import re
    previous = None
    for command, sx, sy in re.findall(r'([ML])([\d.]+),([\d.]+)', result['ring']):
        x, y = float(sx), float(sy)
        latitude, longitude = math.radians(90-y/500*180), math.radians(x/1000*360-180)
        cosine = (math.sin(math.radians(45))*math.sin(latitude)
                  + math.cos(math.radians(45))*math.cos(latitude)*math.cos(longitude-math.radians(179)))
        assert abs(math.acos(min(1, max(-1, cosine)))*6100 - 600) < 1
        if previous is not None and command == 'L':
            assert abs(x-previous) <= 500, 'A search circle must not draw across the map seam'
        previous = x
    assert result['ring'].count('M') >= 2


@pytest.mark.skipif(not NODE, reason='node is required')
def test_government_is_optional_persists_and_clear_preserves_the_realm():
    result = _run('''
      const stored={}; const storage={getItem:key=>stored[key]||null,setItem:(key,value)=>stored[key]=value};
      const fetch=async url=>({ok:true,async json(){return url.endsWith('/catalog') ? {government:{origins:[],values:[],pillars:[],authorities:[],limits:{values:4,pillars:3,origin_story:800}}} : {};}});
      const controller=nationBrief.create({document,storage,fetch}); controller.init();
      controller.replace({realms:[{name:'Old realm'}]}); const legacy=controller.payload();
      const government={schema_version:1,origin:'custom',origin_story:'A shared refuge.',values:['trade'],pillars:['clan_houses'],authority:'council'};
      controller.replace({realms:[{name:'Refuge',government}]}); const recipe=controller.payload();
      controller.dispose(); controller.init(); const restored=controller.payload();
      const row={dataset:{realmIndex:'0'}};
      controls['nation-brief-realms'].emit('click',{target:{closest(selector){return selector.includes('data-government-clear') ? row : selector==='[data-realm-index]' ? row : null;}}});
      const cleared=controller.payload(); controller.dispose();
      console.log(JSON.stringify({legacy,recipe,restored,cleared,persisted:JSON.parse(stored['cartovox.nationBrief'])}));
    ''')
    assert 'government' not in result['legacy']['realms'][0]
    assert result['recipe'] == result['restored']
    assert result['recipe']['realms'][0]['government']['origin_story'] == 'A shared refuge.'
    assert result['cleared']['realms'][0]['name'] == 'Refuge'
    assert 'government' not in result['cleared']['realms'][0]
    assert 'government' not in result['persisted']['realms'][0]


@pytest.mark.skipif(not NODE, reason='node is required')
def test_government_caps_and_late_preview_do_not_overwrite_current_choices():
    result = _run('''
      const pending=[]; const preview={innerHTML:''}; document.querySelector=()=>preview;
      const fetch=async(url,options={})=>{
        if(url.endsWith('/preview')) return new Promise(resolve=>pending.push({resolve,body:JSON.parse(options.body)}));
        return {ok:true,async json(){return {government:{origins:[],values:[],pillars:[],authorities:[],limits:{values:4,pillars:3,origin_story:800}}};}};
      };
      const controller=nationBrief.create({document,fetch,escapeHtml:value=>String(value).replaceAll('<','&lt;')}); controller.init();
      controller.replace({realms:[{name:'Refuge'}]});
      const row={dataset:{realmIndex:'0'}};
      function choose(field,value,checked=true){const target={dataset:{governmentField:field},value,checked,closest:()=>row}; controls['nation-brief-realms'].emit('change',{target});return target.checked;}
      for(const value of ['trade','faith','openness','collective']) choose('values',value);
      const fifth=choose('values','hive');
      setTimeout(()=>{
        choose('authority','council');
        setTimeout(()=>{
          pending[1].resolve({ok:true,async json(){return {government:{government_type:'CURRENT <Council>',government_desc:'Current',ruler_title:'Speaker',authority_source:'chosen',warnings:[]}};}});
          setTimeout(()=>{
            pending[0].resolve({ok:true,async json(){return {government:{government_type:'STALE',government_desc:'Old',ruler_title:'Old',warnings:[]}};}});
            setTimeout(()=>{console.log(JSON.stringify({fifth,payload:controller.payload(),html:preview.innerHTML,requests:pending.map(p=>p.body)}));controller.dispose();},0);
          },0);
        },10);
      },10);
    ''')
    assert result['fifth'] is False
    assert len(result['payload']['realms'][0]['government']['values']) == 4
    assert result['payload']['realms'][0]['government']['authority'] == 'council'
    assert 'CURRENT &lt;Council>' in result['html'] and 'STALE' not in result['html']
    assert len(result['requests']) == 2


@pytest.mark.skipif(not NODE, reason='node is required')
def test_unavailable_catalog_retains_saved_government_and_late_preview_after_dispose_is_ignored():
    result = _run('''
      let finish; const preview={innerHTML:''}; document.querySelector=()=>preview;
      const government={schema_version:1,origin:'custom',origin_story:'Saved <story>',values:['trade'],pillars:[],authority:''};
      const storage={getItem:()=>JSON.stringify({realms:[{name:'Saved realm',government}]}),setItem:()=>{}};
      const fetch=async(url)=>{
        if(url.endsWith('/catalog')) throw new Error('Catalog unavailable');
        if(url.endsWith('/preview')) return new Promise(resolve=>finish=resolve);
        return {ok:true,async json(){return {};}};
      };
      const controller=nationBrief.create({document,storage,fetch});controller.init();
      setTimeout(()=>{
        const before=preview.innerHTML; const payload=controller.payload(); const editor=controls['nation-brief-realms'].innerHTML;
        controller.dispose(); finish({ok:true,async json(){return {government:{government_type:'STALE',government_desc:'Late',ruler_title:'Late',warnings:[]}};}});
        setTimeout(()=>console.log(JSON.stringify({before,after:preview.innerHTML,payload,editor})),0);
      },10);
    ''')
    assert result['before'] == result['after']
    assert 'STALE' not in result['after']
    assert result['payload']['realms'][0]['government']['origin_story'] == 'Saved <story>'
    assert 'Catalog unavailable' in result['editor']
    assert 'Retry government choices' in result['editor']


@pytest.mark.skipif(not NODE, reason='node is required')
def test_malformed_saved_government_remains_visible_until_new_choices_or_clear(tmp_path):
    from world.nation_brief import ROSTER_FILE, load_roster

    (tmp_path / ROSTER_FILE).write_text(json.dumps({
        'realms': [{'id': 'kept', 'name': 'Keep this realm',
                    'government': {'<unreadable>': True}}],
    }))
    saved = load_roster(str(tmp_path))
    assert saved['realms'][0]['government_error']
    assert 'government' not in saved['realms'][0]
    result = _run('''
      const saved=SAVED_FIXTURE;
      const stored={}; const storage={getItem:key=>stored[key]||null,setItem:(key,value)=>stored[key]=value};
      const fetch=async()=>({ok:true,async json(){return {};}});
      const controller=nationBrief.create({document,storage,fetch,
        escapeHtml:value=>String(value).replaceAll('<','&lt;').replaceAll('>','&gt;')});
      controller.init(); controller.replace(saved);
      const visible=controls['nation-brief-realms'].innerHTML;
      const retained=controller.state().realms[0];
      controller.dispose(); controller.init();
      const restored=controller.state().realms[0];
      const row={dataset:{realmIndex:'0'}};
      controls['nation-brief-realms'].emit('change',{target:{dataset:{governmentField:'authority'},value:'council',closest:()=>row}});
      controller.render(); const edited=controller.state().realms[0]; const editedHTML=controls['nation-brief-realms'].innerHTML;
      controller.replace(saved);
      controls['nation-brief-realms'].emit('click',{target:{closest(selector){return selector.includes('data-government-clear') ? row : selector==='[data-realm-index]' ? row : null;}}});
      const cleared=controller.state().realms[0]; const clearedHTML=controls['nation-brief-realms'].innerHTML;
      const payload=controller.payload(); controller.dispose();
      console.log(JSON.stringify({visible,retained,restored,edited,editedHTML,cleared,clearedHTML,payload}));
    '''.replace('SAVED_FIXTURE', json.dumps(saved)))
    assert result['retained']['government_error'] == result['restored']['government_error']
    assert 'Saved choices need attention' in result['visible']
    assert 'data-government-error role="alert"' in result['visible']
    assert '&lt;unreadable&gt;' in result['visible']
    assert '<unreadable>' not in result['visible']
    assert 'government_error' not in result['edited']
    assert result['edited']['government']['authority'] == 'council'
    assert 'data-government-error' not in result['editedHTML']
    assert 'government_error' not in result['cleared']
    assert 'government' not in result['cleared']
    assert 'data-government-error' not in result['clearedHTML']
    assert result['payload']['realms'][0]['name'] == 'Keep this realm'
    assert 'government_error' not in result['payload']['realms'][0]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_realms_claim_sliders_round_trip_through_the_roster_payload():
    """Strength, naval reach and natural borders: the Nations panel's three
    sliders, sent only off their defaults and clamped as the server clamps
    them (world/nation_brief.REALM_POWERS), and read back from a saved roster."""
    result = _run("""
      const stored={};
      const storage={getItem:key=>stored[key]||null,setItem(key,value){stored[key]=value;}};
      const fetch=()=>Promise.resolve({ok:true,async json(){return {};}});
      const controller=nationBrief.create({document,state:{activeWorldId:null},storage,fetch});
      controller.init(); controller.addRealm();
      const host=controls['nation-brief-realms'];
      const markup=host.innerHTML;
      function field(name,value){return {dataset:{realmField:name},value,
        closest(){return {dataset:{realmIndex:'0'}};}};}
      for(const [name,value] of [['name','Aster'],['strength','2.5'],['naval_reach','0'],
          ['natural_borders','1']]) {
        const target=field(name,value); host.emit('input',{target}); host.emit('change',{target});
      }
      const sent=controller.payload();
      controller.replace({realms:[{name:'Bryn',strength:9,naval_reach:1,natural_borders:0.5}]});
      const back=controller.payload();
      const again=nationBrief.create({document,state:{activeWorldId:null},storage,fetch});
      controller.dispose(); again.init();
      const reloaded=again.payload();
      process.stdout.write(JSON.stringify({sent,back,reloaded,markup,
        none:nationBrief.powerText('naval_reach',0),text:nationBrief.powerText('strength',1.5)}));
    """)
    assert result["sent"]["realms"][0]["strength"] == 2.5
    assert result["sent"]["realms"][0]["naval_reach"] == 0
    assert "natural_borders" not in result["sent"]["realms"][0]
    assert result["back"]["realms"][0]["strength"] == 4
    assert result["back"]["realms"][0]["natural_borders"] == 0.5
    assert result["back"]["realms"][0]["naval_reach"] == 1   # as the roster wrote it
    assert result["reloaded"] == result["back"]
    markup = result["markup"]
    for key, low, high in (("strength", "0.25", "4"), ("naval_reach", "0", "4"),
                           ("natural_borders", "0.25", "4")):
        assert f'min="{low}" max="{high}" step="0.25" value="1" data-realm-field="{key}"' in markup
    for text in ("Strength", "Naval reach", "Natural borders", "How it claims ground",
                 "At 0 it claims nothing overseas.", "Above 1 it stops at them."):
        assert text in markup
    assert (result["none"], result["text"]) == ("none", "×1.5")


def test_the_create_sliders_match_the_nations_panel_and_the_server():
    """One set of ranges, labels and help for the same three parameters."""
    import re
    from world.nation_brief import REALM_POWERS
    brief = (WEB / "nation-brief.js").read_text(encoding="utf-8")
    panel = (WEB / "nations.js").read_text(encoding="utf-8")
    for key, (default, low, high) in REALM_POWERS.items():
        spec = f"{key}: [{default:g}, {low:g}, {high:g}]"
        assert spec in brief and spec in panel, spec
    for note in re.findall(r"t\('(How [^']+)'\)", panel):
        assert note in brief, note
    assert "const POWER_STEP = 0.25;" in brief and "const POWER_STEP = 0.25;" in panel


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_saved_roster_goes_back_as_it_came_but_for_what_was_edited():
    """Reading a saved roster into the editor and sending it back changed it:
    a realm's colour, traced border, its mark as added to a built world and
    anything the editor has no field for were dropped. Unedited, it now goes
    back byte for byte; an edit changes only the field it edits."""
    from world.nation_brief import normalise
    realms = [{"name": "Ember", "capital": "Cinderfall", "colour": "#aa3311",
               "border": [[-40, 30], [10, 30], [10, -30], [-40, -30]], "added": True,
               "strength": 2.5, "naval_reach": 0, "language_family": "vahlen",
               "homeland": {"lat": 12.5, "lon": -44.25, "pinned": True, "radius_km": 400},
               "government": {"origin": "conquest", "values": ["honour"]}}]
    realms += [{"name": f"Realm {index}", "cities": [f"Town {index}"]} for index in range(30)]
    saved = normalise({"realms": realms})
    saved["realms"][0]["future_field"] = {"kept": [1, 2]}
    saved["future_top"] = "kept"
    result = _run(f"""
      const stored={{}};
      const storage={{getItem:key=>stored[key]||null,setItem(key,value){{stored[key]=value;}}}};
      const fetch=()=>Promise.resolve({{ok:false,async json(){{return {{}};}}}});
      const saved={json.dumps(saved)};
      const controller=nationBrief.create({{document,state:{{activeWorldId:null}},storage,fetch}});
      controller.init();
      controller.replace(saved);
      const untouched=JSON.stringify(controller.payload());
      const original=JSON.stringify(saved);
      const reloaded=nationBrief.create({{document,state:{{activeWorldId:null}},storage,fetch}});
      controller.dispose(); reloaded.init();
      const afterReload=JSON.stringify(reloaded.payload());
      const host=controls['nation-brief-realms'];
      function field(name,value){{return {{dataset:{{realmField:name}},value,
        closest(){{return {{dataset:{{realmIndex:'0'}}}};}}}};}}
      for(const [name,value] of [['name','Emberhold'],['strength','1'],['lat','20']]) {{
        const target=field(name,value); host.emit('input',{{target}}); host.emit('change',{{target}});
      }}
      process.stdout.write(JSON.stringify({{untouched,original,afterReload,edited:reloaded.payload()}}));
    """)
    assert result["untouched"] == result["original"]
    assert result["afterReload"] == result["untouched"]
    edited = result["edited"]
    first = edited["realms"][0]
    expected = dict(saved["realms"][0], name="Emberhold",
                    homeland=dict(saved["realms"][0]["homeland"], lat=20))
    del expected["strength"]                     # back at the default, not kept
    assert first == expected
    assert edited["realms"][1:] == saved["realms"][1:] and len(edited["realms"]) == 31
    assert edited["future_top"] == "kept"
