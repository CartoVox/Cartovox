"""A batch of forged names sent from the name forge becomes a roll table."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.roll_tables import NAMES_KIND, read, update

ROOT = Path(__file__).resolve().parents[1]


def test_forged_names_become_a_table_of_one_result_each(tmp_path, monkeypatch):
    import world.roll_tables as tables
    monkeypatch.setattr(tables, "describe", lambda world_dir, include_scopes=True: read(world_dir))
    world = str(tmp_path)
    update(world, {"action": "from_names", "title": "Aelorian Given names", "tongue": "aeloria",
                   "tongue_label": "Aelorian", "names": [{"name": "Celebi", "meaning": "silver stream"},
                                                         {"name": "Oren", "meaning": ""}]})
    saved = read(world)
    table = saved["tables"][0]
    assert (table["kind"], table["title"], table["scope"]["name"]) == (NAMES_KIND, "Aelorian Given names", "Aelorian")
    assert [row["text"] for row in table["entries"]] == ["Celebi — “silver stream”", "Oren"]
    assert saved["revision"] == 1
    # The saved file reads back through the same validation.
    assert read(world)["tables"][0]["entries"][1] == {"text": "Oren", "weight": 1}
    with pytest.raises(ValueError):
        update(world, {"action": "from_names", "names": []})


def test_the_forge_sends_its_batch():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = ROOT / "web" / "name-forge.js"
    script = f"""const forge=require({json.dumps(str(module))});
const calls=[];
const nodes=new Map();
const element=id=>({{id,value:'',innerHTML:'',textContent:'',options:[],checked:false,dataset:{{}},
  classList:{{toggle(){{}},add(){{}},remove(){{}}}},addEventListener(){{}},append(){{}},setAttribute(){{}},showModal(){{}},close(){{}},
  querySelector:()=>element('inner'),querySelectorAll(){{return [];}},focus(){{}}}});
const node=id=>{{if(!nodes.has(id))nodes.set(id,element(id));return nodes.get(id);}};
const doc={{getElementById:node,createElement:()=>element('host'),body:element('body'),readyState:'complete'}};
const fetch=async(url,options={{}})=>{{calls.push([url,options.method||'GET',options.body||'']);
  return {{ok:true,json:async()=>({{names:[{{name:'Celebi',meaning:'silver stream'}}],tongue:'aeloria',tongue_label:'Aelorian',kind:'person',kind_label:'Given names'}})}};}};
(async()=>{{
  forge.open({{document:doc,fetch,worldId:'w1'}});
  await new Promise(r=>setTimeout(r,0)); await new Promise(r=>setTimeout(r,0));
  await forge.sendToTable(null);
  const patch=calls.find(row=>row[1]==='PATCH');
  process.stdout.write(JSON.stringify({{url:patch[0],body:JSON.parse(patch[2])}}));
}})();"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["url"] == "/api/worlds/w1/roll-tables"
    assert result["body"] == {"action": "from_names", "title": "Aelorian Given names", "tongue": "aeloria",
                              "tongue_label": "Aelorian", "names": [{"name": "Celebi", "meaning": "silver stream"}]}
