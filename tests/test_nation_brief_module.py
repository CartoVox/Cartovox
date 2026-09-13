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
    assert result["count"] == "1 described"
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


def test_module_loads_before_app_and_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "nation-brief.js").read_text(encoding="utf-8")
    assert index.index('src="nation-brief.js"') < index.index('src="app.js"')
    assert "const nationBriefDomain = window.AtlasNationBrief.create({" in app
    for name, owner in (
        ("setupNationBrief", "init"),
        ("nationBriefPayload", "payload"),
        ("renderNationBriefRealms", "render"),
        ("renderNationVerdicts", "renderVerdicts"),
        ("checkNationBrief", "check"),
        ("refreshNationBriefVocabulary", "refresh"),
    ):
        assert f"function {name}" in app
        assert f"nationBriefDomain.{owner}" in app
    assert "const nationBrief =" not in app
    assert source.count("target.addEventListener(") == 1
    assert source.count("listener.target.removeEventListener?.(") == 1
    assert "state.activeWorldId !== worldId" in source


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
