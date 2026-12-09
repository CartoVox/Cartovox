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
    assert ("realms:C1", "realms:C2", "stance", "At war (your canon)") in ties or ("realms:C2", "realms:C1", "stance", "At war (your canon)") in ties
    assert ("realms:C2", "realms:C1", "vassal", "vassal of") in ties
    assert ("characters:Alda", "characters:Mara", "family", "parent of") in ties
    assert ("named:Brun", "characters:Mara", "family", "parent of") in ties          # no page yet, still kin
    # The imported Westreach is merged with the realm, so the guild is allied with the realm itself.
    guild = next(key for key, name in names.items() if name == "The Salt Guild")
    assert (guild, "realms:C1", "imported", "allied with") in ties
    assert not any(name == "Westreach" and key.startswith("imported:") for key, name in names.items())


def test_languages_are_names_of_the_web_and_each_pair_gets_fitting_ties(tmp_path):
    """A tongue is a name with its own section, and the offered tie names
    fit the two groups joined: no mentor between realms, kin between
    tongues."""
    from tests.professionalization_world import build_professionalization_world
    from world.manifest import atomic_write_json
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary.setdefault("names", {})["tongues"] = {
        "vahlen": {"label": "Vahlen", "blurb": "Hard consonants."}}
    atomic_write_json(str(world / "world_summary.json"), summary)
    lore = json.loads((world / "world_lore.json").read_text())
    lore["cultures"] = [{"id": "culture_1", "name": "Seed People", "demonym": "Seeder"}]
    atomic_write_json(str(world / "world_lore.json"), lore)

    web = graph(str(world))
    groups = {row["id"]: row["group"] for row in web["nodes"]}
    assert groups["tongues:vahlen"] == "language"
    assert groups["cultures:culture_1"] == "culture"
    pairs = web["suggested_by_pair"]
    assert {"allied with", "at war with", "vassal of"} <= set(pairs["realm|realm"])
    assert "mentor of" not in pairs["realm|realm"]
    assert {"parent of", "mentor of", "rival of"} <= set(pairs["character|character"])
    assert {"parent culture of", "shares customs with"} <= set(pairs["culture|culture"])
    assert {"parent tongue of", "loanwords from"} <= set(pairs["language|language"])
    assert pairs["language|realm"] and pairs["character|realm"]


def test_a_dragged_arrangement_is_read_back_and_a_quiet_read_writes_nothing(tmp_path):
    """Reading the web leaves every world file as it was; arranging saves
    each dragged place, and a later tie keeps it and every label written."""
    import hashlib
    from tests.professionalization_world import build_professionalization_world
    from world.author_relations import read, update
    world = build_professionalization_world(tmp_path)

    def snapshot():
        return {str(path.relative_to(world)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(world.rglob("*")) if path.is_file()}

    before = snapshot()
    graph(str(world))
    assert snapshot() == before
    assert not (world / "relations.json").exists()

    update(str(world), {"action": "add", "from": "realms:C1", "to": "realms:C2",
                        "label": "sworn to", "revision": 0})
    arranged = update(str(world), {"action": "arrange", "revision": 1,
                                   "positions": {"realms:C1": [0.2, 0.3], "realms:C2": [0.8, 0.7]}})
    assert arranged["layout"] == {"realms:C1": [0.2, 0.3], "realms:C2": [0.8, 0.7]}
    assert read(str(world))["layout"] == arranged["layout"]
    web = graph(str(world))
    assert web["layout"] == arranged["layout"]
    assert [(row["from"], row["to"], row["label"]) for row in web["edges"] if row["kind"] == "drawn"] \
        == [("realms:C1", "realms:C2", "sworn to")]
    # A later edit of the ties is made beside the saved places, not over them.
    update(str(world), {"action": "retype", "id": arranged["relations"][0]["id"],
                        "label": "at war with", "revision": 2})
    assert read(str(world))["layout"] == arranged["layout"]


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
const saved=g.layout(nodes,edges,{{positions:{{a:[0.1,0.2],f:[2,-1]}}}});
process.stdout.write(JSON.stringify({{same,inside,closer:tied<loose,savedA:saved.get('a'),savedF:saved.get('f'),
  hidden:g.visibleEdges(edges,new Set(['stance','family']),false).length,shown:g.visibleEdges(edges,new Set(['stance']),true).length,
  pair:g.suggestionsFor('realm','realm',{{'realm|realm':['at war with']}},['related to']),
  pairFallback:g.suggestionsFor('imported','realm',{{'realm|realm':['at war with']}},['related to'])}}));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["same"] and out["inside"] and out["closer"]
    assert out["savedA"] == {"x": 90, "y": 124} and out["savedF"]["y"] == 28
    assert out["pair"] == ["at war with"] and out["pairFallback"] == ["related to"]
    assert out["hidden"] == 2 and out["shown"] == 2


def test_one_entry_and_its_neighbours_and_a_view_that_stays_on_the_web():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "relations-graph.js"
    script = f"""const g=require({json.dumps(str(module))});
const edges=[{{from:'a',to:'b'}},{{from:'b',to:'c'}},{{from:'c',to:'d'}},{{from:'x',to:'y'}}];
const whole={{x:0,y:0,w:900,h:600}};
const zin=g.zoomed(whole,2,0,0,whole),zout=g.zoomed(zin,0.1,0.5,0.5,whole),corner=g.zoomed(whole,2,1,1,whole);
process.stdout.write(JSON.stringify({{one:[...g.neighbourhood(edges,'b',1)].sort(),two:[...g.neighbourhood(edges,'a',2)].sort(),
  zin,zout,corner,deep:g.zoomed(whole,1000,0.5,0.5,whole).w}}));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["one"] == ["a", "b", "c"] and out["two"] == ["a", "b", "c"]
    assert out["zin"] == {"x": 0, "y": 0, "w": 450, "h": 300}
    assert out["corner"] == {"x": 450, "y": 300, "w": 450, "h": 300}
    assert out["zout"] == {"x": 0, "y": 0, "w": 900, "h": 600}      # never wider than the web
    assert out["deep"] == 75                                           # nor closer than a twelfth of it


def test_names_stay_inside_the_frame_and_step_aside_for_each_other():
    """A long name's dot keeps far enough from the frame for the name to
    show whole, and two dots side by side get their names in different
    places rather than printed over each other."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "relations-graph.js"
    script = f"""const g=require({json.dumps(str(module))});
const long='Confederacy of the Northern Marches';
const nodes=[{{id:'a',name:long}},{{id:'b',name:long}},{{id:'c',name:'Ix'}}];
const at=g.layout(nodes,[],{{width:900,height:420}});
const whole=[...at.entries()].every(([id,p])=>{{const half=10+4.2*nodes.find(n=>n.id===id).name.length;return p.x>=half-0.01&&p.x<=900-half+0.01;}});
const pinned=new Map([['a',{{x:300,y:200}}],['b',{{x:300,y:204}}],['c',{{x:600,y:200}}]]);
const spots=g.labelSpots(nodes,pinned,900);
process.stdout.write(JSON.stringify({{whole,a:spots.get('a').dy,b:spots.get('b').dy,c:spots.get('c').dy}}));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["whole"] is True
    assert out["a"] == -10 and out["b"] != -10 and out["c"] == -10


def test_relation_name_input_survives_passive_refresh_and_saves_against_its_drawn_revision():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed for the relations editor")
    module = Path(__file__).resolve().parents[1] / "web" / "relations-graph.js"
    script = """
      const graph = require(MODULE);
      (async () => {
        const state = {activeWorldId:'one', activeWorldData:{updated_at:1}};
        const requests = [], reads = [];
        const doc = {activeElement:null};
        const button = (value = '') => ({value, actions:{},
          focus() {doc.activeElement=this;},
          addEventListener(name, action) {this.actions[name] = action;},
        });
        let marked = '';
        let controls = {};
        const target = {
          set innerHTML(markup) {
            if (Object.values(controls).includes(doc.activeElement)) doc.activeElement = null;
            marked = markup;
            controls = {};
            const label = markup.match(/id="relations-pending-label"[^>]* value="([^"]*)"/);
            if (label) {
              controls['#relations-pending-label'] = button(label[1]);
              controls['#relations-pending-save'] = button();
              controls['#relations-pending-cancel'] = button();
            }
            if (markup.includes('id="relations-friendly"')) controls['#relations-friendly'] = button();
          },
          querySelector: selector => controls[selector] || null,
          querySelectorAll: () => [],
        };
        const page = graph.create({
          state, document:doc, host:()=>target, escapeHtml:String,
          fetch:async (url, options) => {
            if (options?.method === 'PATCH') {
              requests.push(JSON.parse(options.body));
              return {ok:false,json:async()=>({error:'The graph changed elsewhere'})};
            }
            reads.push(url);
            return {ok:true,json:async()=>({drawn_revision: reads.length + 5,
              nodes:[{id:'C1',name:'First',group:'realm'},{id:'C2',name:'Second',group:'realm'}],
              edges:[]})};
          },
        });
        const settle = () => new Promise(done=>setImmediate(done));
        page.render(); await settle();
        page.askForTie('C1','C2');
        let input = controls['#relations-pending-label'];
        input.value = 'sworn to'; input.actions.input();
        input.actions.keydown({key:'Enter',isComposing:true,preventDefault(){}});
        const composingDidNotSave = requests.length === 0;
        state.activeWorldData.updated_at = 2;
        page.render();
        const sameInput = input === controls['#relations-pending-label'] && doc.activeElement === input;
        controls['#relations-friendly'].actions.change({target:{checked:true}});
        const valueAfterFilter = controls['#relations-pending-label'].value;
        controls['#relations-pending-save'].actions.click(); await settle();
        const conflictVisible = marked.includes('The graph changed elsewhere') && !controls['#relations-pending-label'];
        page.askForTie('C1','C2');
        controls['#relations-pending-cancel'].actions.click();
        const cancelled = !controls['#relations-pending-label'];
        page.askForTie('C1','C2');
        state.activeWorldId = 'another';
        page.render(); await settle();
        process.stdout.write(JSON.stringify({sameInput, valueAfterFilter, requests, reads,
          composingDidNotSave, conflictVisible, cancelled, other:!controls['#relations-pending-label']}));
      })();
    """.replace("MODULE", json.dumps(str(module)))
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {
        "sameInput": True, "valueAfterFilter": "sworn to",
        "requests": [{"action": "add", "from": "C1", "to": "C2", "label": "sworn to", "revision": 6}],
        "reads": ["/api/worlds/one/relations-graph", "/api/worlds/one/relations-graph",
                  "/api/worlds/another/relations-graph"],
        "composingDidNotSave": True, "conflictVisible": True, "cancelled": True, "other": True,
    }
