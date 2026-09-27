"""The web of relations (F-5i): stances, vassals, peoples, families and imported relationships in one graph."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.relations_graph import graph


def test_every_kind_of_relation_meets_in_one_graph(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.lore_override import reapply_to_world, save_lore_overrides
    from world.manuscript.characters import create_character
    from world import lore_merges
    from test_lore_import import source
    from test_typed_lore_import import choice, save
    world = build_professionalization_world(tmp_path)
    save_lore_overrides(str(world), {"diplomacy": {"pairs": {"realm_0|realm_1": "war"}, "vassals": {"realm_1": "realm_0"}}})
    reapply_to_world(str(world))
    create_character(str(world), "Alda", {"spouses": "Brun"})
    create_character(str(world), "Mara", {"parents": "Alda, Brun"})
    saved = save(world, [source("lore.csv", "title,kind,body\nWestreach,faction,The council.\nThe Salt Guild,faction,Traders.\n")],
                 {"1": choice("faction"), "2": choice("faction")})
    batch = saved["report"]["id"]
    lore_merges.merge(str(world), batch, "1", "realms:C1")
    from world.lore_relationships import change, preview
    token = preview(str(world), batch, saved["revision"], "2", "1", "allied_with")["token"]
    change(str(world), batch, saved["revision"], source="2", target="1", kind="allied_with", token=token)

    web = graph(str(world))
    names = {row["id"]: row["name"] for row in web["nodes"]}
    ties = {(row["from"], row["to"], row["kind"], row["label"]) for row in web["edges"]}
    assert ("realms:C1", "realms:C2", "stance", "At war") in ties or ("realms:C2", "realms:C1", "stance", "At war") in ties
    assert ("realms:C2", "realms:C1", "vassal", "vassal of") in ties
    assert ("characters:Alda", "characters:Mara", "family", "parent of") in ties
    assert ("named:Brun", "characters:Mara", "family", "parent of") in ties          # no page yet, still kin
    # The imported Westreach is merged with the realm, so the guild is allied with the realm itself.
    guild = next(key for key, name in names.items() if name == "The Salt Guild")
    assert (guild, "realms:C1", "imported", "allied with") in ties
    assert not any(name == "Westreach" and key.startswith("imported:") for key, name in names.items())


def test_the_layout_is_the_same_every_time_and_friendly_ties_wait_to_be_asked():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "relations-graph.js"
    script = f"""const g=require({json.dumps(str(module))});
const nodes=[...'abcdef'].map(id=>({{id}})),edges=[{{from:'a',to:'b',kind:'stance',label:'At war'}},{{from:'b',to:'c',kind:'stance',label:'Friendly'}},{{from:'d',to:'e',kind:'family',label:'parent of'}}];
const one=g.layout(nodes,edges),two=g.layout(nodes,edges);
const same=[...one.keys()].every(k=>one.get(k).x===two.get(k).x&&one.get(k).y===two.get(k).y);
const inside=[...one.values()].every(p=>p.x>=30&&p.x<=870&&p.y>=20&&p.y<=600);
const tied=Math.hypot(one.get('a').x-one.get('b').x,one.get('a').y-one.get('b').y),loose=Math.hypot(one.get('a').x-one.get('f').x,one.get('a').y-one.get('f').y);
process.stdout.write(JSON.stringify({{same,inside,closer:tied<loose,hidden:g.visibleEdges(edges,new Set(['stance','family']),false).length,shown:g.visibleEdges(edges,new Set(['stance']),true).length}}));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out == {"same": True, "inside": True, "closer": True, "hidden": 2, "shown": 2}
