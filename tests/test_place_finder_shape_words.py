"""A disc has a hub; a flat sheet has a middle. Find places says so."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason="Node is required")


def _html(place, extra=""):
    script = f'''
      const {{create}}=require({json.dumps(str(ROOT / "web/place-finder.js"))});
      const model=require({json.dumps(str(ROOT / "web/place-finder-model.js"))});
      globalThis.AtlasMapGeometry=require({json.dumps(str(ROOT / "web/map-geometry.js"))});
      const nodes=new Map();
      const node=id=>{{
        if(!nodes.has(id)) nodes.set(id,{{id,disabled:false,hidden:false,value:'',innerHTML:'',textContent:'',open:false,dataset:{{}},
          listeners:new Map(),attrs:new Map(),addEventListener(type,fn){{this.listeners.set(type,fn);}},
          removeEventListener(type){{this.listeners.delete(type);}},
          focus(){{}},showModal(){{this.open=true;}},close(){{this.open=false;}},
          setAttribute(key,value){{this.attrs.set(key,value);}},getAttribute(key){{return this.attrs.get(key);}},
          querySelectorAll(){{return [];}}}});
        return nodes.get(id);
      }};
      const state={{activeWorldId:'one'}};
      const empty={{version:1,world_name:'World',entries:[],coverage:{{}},warnings:[]}};
      const ok=value=>({{ok:true,json:async()=>value}});
      {extra}
      const controller=create({{document:{{getElementById:node}},state,model,
        fetch:async url=>ok(url.endsWith('place-finder') ? {{...empty,entries:[{json.dumps(place)}]}} : {{version:1,revision:0,shortlists:[]}}),
        escapeHtml:String,focusMap:async()=>{{}},openDossier:async()=>{{}}}});
      controller.init();
      (async()=>{{
        await controller.open();
        process.stdout.write(JSON.stringify(node('finder-results').innerHTML));
      }})().catch(e=>{{console.error(e);process.exit(1);}});
    '''
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout).lower()


PLACE = {
    "id": "cities:C1", "name": "Town", "kind": "cities", "kind_label": "Settlement",
    "lat": 18.0, "lon": -36.0, "facts": {"biome": "Grassland"}, "sources": {},
}


def test_a_globe_finder_still_names_degrees():
    said = _html(PLACE)
    assert "18.00°" in said or "18°" in said
    assert "-36" in said


def test_a_disc_finder_names_the_hub():
    said = _html({**PLACE, "hub": {"distance_km": 258, "bearing_deg": 61}})
    assert "hub" in said
    assert "18.00°" not in said


def test_a_flat_finder_names_the_middle_not_degrees():
    said = _html(PLACE, extra="globalThis.AtlasFlatSheet={width_km:8000,height_km:5000,wraps:false};")
    assert "middle" in said
    assert "18.00°" not in said
    assert "latitude" not in said
