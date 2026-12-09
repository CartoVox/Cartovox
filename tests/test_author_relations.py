"""Ties the author draws in the web of relations: added, retyped, removed, 409 when stale."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.author_relations import Conflict, read, update
from world.storage import classify_path

ROOT = Path(__file__).resolve().parents[1]


def test_a_drawn_tie_is_added_retyped_and_removed_and_a_stale_save_is_refused(tmp_path):
    world = str(tmp_path)
    added = update(world, {"action": "add", "from": "realms:C1", "to": "characters:Mara",
                           "label": "  owes a   debt to ", "revision": 0})
    tie = added["relations"][0]
    assert (tie["from"], tie["to"], tie["label"], added["revision"]) == ("realms:C1", "characters:Mara", "owes a debt to", 1)
    with pytest.raises(Conflict):
        update(world, {"action": "remove", "id": tie["id"], "revision": 0})
    retyped = update(world, {"action": "retype", "id": tie["id"], "label": "rival of", "revision": 1})
    assert retyped["relations"][0]["label"] == "rival of"
    with pytest.raises(ValueError):
        update(world, {"action": "add", "from": "realms:C1", "to": "realms:C1", "label": "x", "revision": 2})
    with pytest.raises(ValueError):
        update(world, {"action": "add", "from": "realms:C1", "to": "realms:C2", "label": " ", "revision": 2})
    assert update(world, {"action": "remove", "id": tie["id"], "revision": 2})["relations"] == []
    assert read(world)["revision"] == 3
    assert classify_path("relations.json") == "authored"


def test_an_arrangement_saves_only_when_asked_and_merges_a_sections_places(tmp_path):
    world = str(tmp_path)
    assert read(world) == {"schema": 1, "revision": 0, "relations": [], "layout": {}}
    assert not (Path(world) / "relations.json").exists()
    first = update(world, {"action": "arrange", "revision": 0,
                           "positions": {"realms:C1": [0.2, 0.3]}})
    assert first["layout"] == {"realms:C1": [0.2, 0.3]} and first["revision"] == 1
    with pytest.raises(Conflict):
        update(world, {"action": "arrange", "revision": 0,
                       "positions": {"realms:C2": [0.4, 0.5]}})
    second = update(world, {"action": "arrange", "revision": 1,
                            "positions": {"realms:C2": [0.4, 0.5], "bad": [float("nan"), 2]}})
    assert second["layout"] == {"realms:C1": [0.2, 0.3], "realms:C2": [0.4, 0.5]}
    with pytest.raises(ValueError):
        update(world, {"action": "arrange", "revision": 2, "positions": {}})
    with pytest.raises(ValueError):
        update(world, {"action": "arrange", "revision": 2, "positions": {"realms:C1": [0]}})


def test_drawn_ties_join_the_web_between_names_it_holds(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.relations_graph import graph
    world = str(build_professionalization_world(tmp_path))
    update(world, {"action": "add", "from": "realms:C1", "to": "realms:C2", "label": "sworn to", "revision": 0})
    update(world, {"action": "add", "from": "realms:C1", "to": "nobody:here", "label": "haunts", "revision": 1})
    web = graph(world)
    drawn = [row for row in web["edges"] if row["kind"] == "drawn"]
    assert [(row["from"], row["to"], row["label"]) for row in drawn] == [("realms:C1", "realms:C2", "sworn to")]
    assert web["drawn_revision"] == 2 and "rival of" in web["suggested_relations"]
    assert {"id": "drawn", "label": "Relations you drew"} in web["kinds"]


def test_the_web_lists_drawn_ties_to_rename_or_remove():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = ROOT / "web" / "relations-graph.js"
    script = f"""const g=require({json.dumps(str(module))});
const host={{innerHTML:'', querySelector(){{return null;}}, querySelectorAll(){{return [];}}}};
const web={{nodes:[{{id:'realms:C1',name:'Amber',group:'realm',kind_label:'Realm',entry:true}},{{id:'realms:C2',name:'Salt',group:'realm',kind_label:'Realm',entry:true}}],
  edges:[{{from:'realms:C1',to:'realms:C2',kind:'drawn',label:'sworn to',directed:true,relation_id:'r1'}}],kinds:[],drawn_revision:4,suggested_relations:['rival of']}};
const calls=[];
const fetch=async(url,options={{}})=>{{calls.push([url,options.method||'GET',options.body||'']);return {{ok:true,json:async()=>web}};}};
const state={{activeWorldId:'w1',activeWorldData:{{updated_at:1}}}};
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[c]));
const view=g.create({{document:{{}},state,fetch,escapeHtml:esc,host:()=>host}});
(async()=>{{
  view.render(); await new Promise(r=>setTimeout(r,0)); await new Promise(r=>setTimeout(r,0));
  const listed=host.innerHTML.includes('data-relation-id="r1"') && host.innerHTML.includes('Amber → Salt');
  await view.changeTie({{action:'retype',id:'r1',label:'rival of'}});
  const patch=calls.find(row=>row[1]==='PATCH');
  process.stdout.write(JSON.stringify({{listed,url:patch[0],body:JSON.parse(patch[2])}}));
}})();"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["listed"] is True
    assert out["url"] == "/api/worlds/w1/drawn-relations"
    assert out["body"] == {"action": "retype", "id": "r1", "label": "rival of", "revision": 4}
