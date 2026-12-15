"""Stairs that link floors: a stamp on each floor names its partner, and a
tabletop token that steps onto one comes out at the other."""
import pytest

from world import map_documents as docs, scene_projects as scenes, tabletop as table
from world.map_objects import DEFAULT, clean_object, link_stairs
from test_scene_fog import edit
from test_tabletop import act, library  # noqa: F401  (the fixture)


def _stair(identifier, layer, x, y, partner=""):
    return {**DEFAULT, "id": identifier, "kind": "stairs", "name": "Stairs", "layer": layer,
            "x": x, "y": y, "size": 6, "stair_to": partner}


LAYERS = [{"id": "base", "name": "Ground", "visible": True, "locked": False, "level": 0},
          {"id": "cellar", "name": "Cellar", "visible": True, "locked": False, "level": -1}]


def test_only_stairs_lead_to_another_floor():
    with pytest.raises(ValueError, match="only stairs"):
        clean_object({**DEFAULT, "id": "box", "kind": "rectangle", "stair_to": "down"}, set(), None)
    with pytest.raises(ValueError, match="stair link"):
        clean_object(_stair("up", "base", 50, 50, "bad id!"), set(), None)
    assert clean_object(_stair("up", "base", 50, 50, "down"), set(), None)["stair_to"] == "down"


def test_a_link_holds_only_between_two_floors_both_ways():
    layers = [{**LAYERS[0]}, {**LAYERS[1]}]
    pair = [_stair("up", "base", 20, 20, "down"), _stair("down", "cellar", 20, 20, "up")]
    assert [item["stair_to"] for item in link_stairs(pair, layers)] == ["down", "up"]
    # A copy names the partner, which does not name it back: the copy lets go.
    copied = pair + [_stair("copy", "base", 60, 60, "down")]
    assert [item["stair_to"] for item in link_stairs(copied, layers)] == ["down", "up", ""]
    # A partner deleted, or both on one floor: neither is a way down.
    assert link_stairs([_stair("up", "base", 20, 20, "gone")], layers)[0]["stair_to"] == ""
    same = [_stair("a", "base", 20, 20, "b"), _stair("b", "base", 60, 60, "a")]
    assert [item["stair_to"] for item in link_stairs(same, layers)] == ["", ""]


def test_a_token_on_the_stairs_goes_down_to_the_cellar(library):
    identifier = scenes.create("Mill")["id"]

    def build(appearance):
        appearance["object_layers"] = LAYERS
        appearance["objects"] = [_stair("up", "base", 20, 30, "down"), _stair("down", "cellar", 70, 60, "up")]
    edit(identifier, build)
    saved = docs.read_document(scenes.resolve(identifier), "composition")["settings"]["appearance"]
    assert [item["stair_to"] for item in saved["objects"]] == ["down", "up"]
    act(identifier, "options", snap=False)
    act(identifier, "token", token=dict(id="hero", name="Aria", label="Aria", kind="party", x=60, y=60, hp=9))
    # Moving about the ground floor keeps the token there.
    stays = act(identifier, "move", id="hero", x=50, y=50)
    assert "stairs" not in stays and [row["id"] for row in stays["state"]["tokens"]] == ["hero"]
    went = act(identifier, "move", id="hero", x=20.5, y=30.5)
    assert went["stairs"] == {"token": "Aria", "stair": "Stairs", "floor": -1}
    assert went["state"]["tokens"] == []
    cellar = table.read(identifier, floor=-1)["state"]["tokens"]
    assert [(row["id"], row["x"], row["y"], row["hp"]) for row in cellar] == [("hero", 70, 60, 9)]
    # Arriving on the partner does not send it straight back; stepping off
    # and on again does.
    current = table.read(identifier, floor=-1)
    base = {k: current[k] for k in ("revision", "document", "map_revision", "floor")}
    nudged = table.save(identifier, base | dict(action="move", id="hero", x=70.5, y=60))
    assert "stairs" not in nudged
    current = table.read(identifier, floor=-1)
    base = {k: current[k] for k in ("revision", "document", "map_revision", "floor")}
    table.save(identifier, base | dict(action="move", id="hero", x=40, y=40))
    current = table.read(identifier, floor=-1)
    base = {k: current[k] for k in ("revision", "document", "map_revision", "floor")}
    back = table.save(identifier, base | dict(action="move", id="hero", x=70, y=60))
    assert back["stairs"]["floor"] == 0
    assert [row["id"] for row in table.read(identifier, floor=0)["state"]["tokens"]] == ["hero"]


def test_the_editor_checks_a_stair_link_as_the_server_does():
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from world import render_studio as rs
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = '''
      const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      const valid=api.validate([{id:'up',kind:'stairs',stair_to:'down'}],catalog);
      for(const bad of [{id:'box',kind:'rectangle',stair_to:'down'},{id:'up',kind:'stairs',stair_to:'no way'}]){
        let rejected=false;try{api.validate([bad],catalog);}catch(_){rejected=true;}
        if(!rejected)throw Error('Accepted '+JSON.stringify(bad));
      }
      process.stdout.write(JSON.stringify(valid));
    '''
    module = Path(__file__).resolve().parents[1] / "web/render-objects.js"
    result = subprocess.run([node, "-e", script, str(module), json.dumps(rs.catalog())],
                            text=True, capture_output=True, check=True)
    assert json.loads(result.stdout)[0]["stair_to"] == "down"


def test_editor_pairs_only_placed_or_moved_stairs_and_respects_the_override():
    import json
    import subprocess
    from world.floorplan.stairs import pair_adjacent_stairs

    levels = [*LAYERS, dict(LAYERS[0], id='upper', level=1)]
    rows = [_stair("top", "upper", 50, 50),
            _stair("far", "base", 52.25, 50),
            dict(_stair("near", "base", 50, 52), kind="trapdoor"),
            _stair("low", "cellar", 50, 40)]
    # 40 x 20 squares: two percent in y is nearer than 2.25 percent in x.
    reference = [dict(o) for o in rows]
    pair_adjacent_stairs(reference, levels, columns=40, rows=20)
    script = r"""
    const assert = require('node:assert/strict');
    const {pairEditedStairs} = require('./web/render-objects.js');
    const [items,layers,expected] = JSON.parse(process.argv[1]);
    function update(items, previous, oldLayers=layers) {
      pairEditedStairs(items, layers, {objects:previous,objectLayers:oldLayers}, 40, 20);
      return items.map(item => item.stair_to);
    }
    assert.deepEqual(update(items, items), ['', '', '', '']); // opening or changing floors
    assert.deepEqual(update(items, items.slice(1)), expected);
    const cleared = items.map(o => ({...o,stair_to:''}));
    assert.deepEqual(update(cleared, items), ['', '', '', '']); // explicit Nowhere
    const moved = cleared.map(o => o.id==='low' ? {...o,y:47} : o);
    assert.deepEqual(update(moved, cleared), ['', '', 'low', 'near']); // exactly one square
    const override = cleared.map(o => ({...o, stair_to:({low:'top',top:'low'})[o.id] || ''}));
    assert.deepEqual(update(override, []), ['low', '', '', 'top']);
    assert.deepEqual(update(override.slice(1), override), ['', '', '']); // delete the other end
    assert.deepEqual(update([cleared[0],{...cleared[3],y:50}], []), ['', '']); // two floors away
    """
    subprocess.run(['node', '-e', script, json.dumps([rows, levels, [o['stair_to'] for o in reference]])], check=True)
