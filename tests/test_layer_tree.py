"""The drawing-layer tree: nested groups inside layers, reordering and empty groups."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import cartography as cart, map_objects as objects, render_studio as rs

NODE = shutil.which("node")
WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def item(identifier, **values):
    return {**objects.DEFAULT, "id": identifier, "name": identifier.upper(), **values}


LAYERS = [dict(objects.LAYER_DEFAULT), {**objects.LAYER_DEFAULT, "id": "roofs", "name": "Roofs"}]
ITEMS = [
    item("a", group="town", group_path=["town", "keep"], group_names=["Town", "Keep"]),
    item("b"),
    item("c", group="town", group_path=["town", "keep"], group_names=["Town", "Keep"]),
    item("d", group="town", group_names=["Town"]),
    item("e", layer="roofs"),
    item("f", layer="roofs", group="wood", group_names=["Wood"]),
]


def run(script, payload):
    result = subprocess.run([NODE, "-e", "const tree=require(process.argv[1]+'/render-layer-tree.js'),"
                             "objects=require(process.argv[1]+'/render-objects.js'),input=JSON.parse(process.argv[2]);"
                             "const out=(v)=>process.stdout.write(JSON.stringify(v));" + script,
                             str(WEB), json.dumps(payload)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def clean(value):
    """The server's view of a moved composition: it must validate as saved."""
    return cart.clean_appearance(value, [layer["id"] for layer in rs.LAYERS])


def test_tree_lists_layers_top_first_with_groups_nested_at_their_topmost_member():
    rows = run("out(tree.rows(tree.tree(input.items,input.layers,{})).map(r=>[r.depth,r.key,r.title]));",
               {"items": ITEMS, "layers": LAYERS})
    assert rows == [
        [1, "layer:roofs", "Roofs"], [2, "group:roofs:wood", "Wood"], [3, "object:f", "F"], [2, "object:e", "E"],
        [1, "layer:base", "Base"], [2, "group:base:town", "Town"], [3, "object:d", "D"],
        [3, "group:base:keep", "Keep"], [4, "object:c", "C"], [4, "object:a", "A"], [2, "object:b", "B"]]


def test_moves_restack_regroup_and_change_layers():
    result = run("""
      const state={objects:input.items,layers:input.layers,groups:{}},ids=r=>r.objects.map(o=>o.id);
      const above=tree.move(state,'object:b','group:base:town','above');
      const below=tree.move(state,'object:a','object:c','above');
      const across=tree.move(state,'group:base:keep','layer:roofs','inside');
      const into=tree.move(state,'object:e','group:base:keep','inside');
      const layer=tree.move(state,'layer:base','layer:roofs','above');
      let loop='';try{tree.move(state,'group:base:town','group:base:keep','inside');}catch(e){loop=e.message;}
      out({above:ids(above),below:ids(below),across:across.objects,into:into.objects.find(o=>o.id==='e'),
           order:ids(into),layers:layer.object_layers.map(l=>l.id),loop,
           up:ids(tree.nudge(state,'object:b',-1)),top:tree.nudge(state,'layer:roofs',-1)});
    """, {"items": ITEMS, "layers": LAYERS})
    # B goes over the whole town group in the stack; the town's order is kept.
    assert result["above"] == ["a", "c", "d", "b", "e", "f"]
    assert result["below"] == ["b", "c", "a", "d", "e", "f"]
    moved = {o["id"]: o for o in result["across"]}
    assert moved["a"]["layer"] == moved["c"]["layer"] == "roofs"
    assert moved["a"]["group_path"] == [] and moved["a"]["group"] == "keep" and moved["a"]["group_names"] == ["Keep"]
    assert moved["d"]["layer"] == "base" and moved["d"]["group"] == "town"
    assert result["into"]["group_path"] == ["town", "keep"] and result["into"]["layer"] == "base"
    assert result["into"]["group_names"] == ["Town", "Keep"]
    assert result["order"] == ["a", "b", "c", "e", "d", "f"]
    assert result["layers"] == ["roofs", "base"]
    assert "itself" in result["loop"]
    assert result["up"] == ["a", "c", "d", "b", "e", "f"]
    assert result["top"] is None
    for value in (result["across"],):
        clean({"objects": value, "object_layers": LAYERS})


def test_empty_groups_hold_a_place_until_artwork_is_dropped_into_them():
    result = run("""
      let groups=tree.addEmpty({},{id:'yard',name:'Yard',parents:['town'],layer:'base'});
      groups=tree.addEmpty(groups,{id:'well',name:'',parents:['town','yard'],layer:'base'});
      const state={objects:input.items,layers:input.layers,groups};
      const rows=tree.rows(tree.tree(state.objects,state.layers,groups)).map(r=>[r.depth,r.key,r.title,!!r.empty]);
      const filled=tree.move(state,'object:b','group:base:well','inside');
      const clean=objects.validateGroups(filled.object_groups,filled.objects,['base','roofs']);
      const shifted=tree.move(state,'group:base:yard','layer:roofs','inside');
      out({rows,b:filled.objects.find(o=>o.id==='b'),clean,shifted:shifted.object_groups,kept:objects.validateGroups(groups,input.items,['base','roofs'])});
    """, {"items": ITEMS, "layers": LAYERS})
    assert result["rows"][4:9] == [[1, "layer:base", "Base", False], [2, "group:base:town", "Town", False],
                                   [3, "group:base:yard", "Yard", True], [4, "group:base:well", "Group 5", True],
                                   [3, "object:d", "D", False]]
    assert result["b"]["group_path"] == ["town", "yard", "well"] and result["b"]["group_names"] == ["Town", "Yard", ""]
    # Filled, both records go back to plain (default) flags, which are not kept.
    assert result["clean"] == {}
    assert result["shifted"]["yard"]["parents"] == [] and result["shifted"]["yard"]["layer"] == "roofs"
    assert result["shifted"]["well"]["parents"] == ["yard"] and result["shifted"]["well"]["layer"] == "roofs"
    server = objects.clean_groups(result["kept"], ITEMS, ["base", "roofs"])
    assert server == result["kept"] == {
        "yard": {"visible": True, "locked": False, "name": "Yard", "parents": ["town"], "layer": "base"},
        "well": {"visible": True, "locked": False, "name": "", "parents": ["town", "yard"], "layer": "base"}}
    saved = clean({"objects": ITEMS, "object_layers": LAYERS, "object_groups": result["kept"]})
    assert saved["object_groups"] == result["kept"]


def test_browser_and_server_refuse_the_same_empty_group_records():
    cases = [
        {"x": {"layer": "base", "parents": ["x"]}},
        {"x": {"layer": "gone"}},
        {"x": {"layer": "base", "parents": ["a", "b", "c", "d", "e", "f", "g", "h"]}},
        {"x": {"layer": "base", "name": "bad\u0001name"}},
        {"x y": {"layer": "base"}},
        {f"g{i}": {"layer": "base"} for i in range(65)},
        {"x": {"layer": "base", "name": " Kept "}},
    ]
    browser = run("out(input.cases.map(c=>{try{return objects.validateGroups(c,[],['base']);}catch(e){return 'refused';}}));",
                  {"cases": cases})
    server = []
    for case in cases:
        try:
            server.append(objects.clean_groups(case, [], ["base"]))
        except ValueError:
            server.append("refused")
    assert browser == server
    assert server[:-1] == ["refused"] * 6
    assert server[-1] == {"x": {"visible": True, "locked": False, "name": "Kept", "parents": [], "layer": "base"}}
