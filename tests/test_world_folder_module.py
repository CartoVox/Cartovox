"""The page follows a world whose folder followed its name (web/world-folder.js).

A rename can move a world's folder, which changes its id. Everything the
browser keeps by id -- unsaved sculpt edits, chapter drafts, the open
world, staged edits, the map each world was left on -- must be carried to
the new id, and never lost on the way.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

STORE = """
function store(entries = {}) {
  const map = new Map(Object.entries(entries));
  return {
    get length() { return map.size; },
    key(i) { return [...map.keys()][i] ?? null; },
    getItem(k) { return map.has(k) ? map.get(k) : null; },
    setItem(k, v) { map.set(k, String(v)); },
    removeItem(k) { map.delete(k); },
    dump() { return Object.fromEntries(map); },
  };
}
"""


def _run(script):
    module = (WEB / "world-folder.js").as_posix()
    source = textwrap.dedent(f"""
        {STORE}
        const local = store(), session = store();
        const events = [];
        globalThis.localStorage = local;
        globalThis.sessionStorage = session;
        globalThis.setTimeout = () => 0;
        globalThis.CustomEvent = class {{ constructor(type, init) {{ this.type = type; this.detail = init.detail; }} }};
        globalThis.document = {{ dispatchEvent: event => events.push([event.type, event.detail]) }};
        const folder = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def test_every_record_an_old_id_holds_is_carried_across():
    result = _run("""
      const from = 'world-1a2b3c4d', to = 'dhurrond-1a2b3c4d';
      local.setItem('fantasymap.activeWorldId', from);
      local.setItem(`fantasymap.pendingEdits.${from}`, JSON.stringify({elevation_nudges: [{id: 'e1'}]}));
      local.setItem(`cartovox.manuscriptDraft.v1:${from}/b1/c1`, JSON.stringify({text: 'Unsaved words', at: 5}));
      local.setItem(`cartovox.mapMeasurements.v1.${from}`, '[1,2]');
      local.setItem('cartovox.stagedEdits.v1', JSON.stringify({schema_version: 1, queues: [
        {owner: from, origin: {world_id: from, seed: 11}, outcome: null, edits: [{bucket: 'x'}]}]}));
      local.setItem(`fantasymap.pendingEdits.world-99999999`, '{"other": true}');
      session.setItem('cartovox.lastJob', from);
      session.setItem('cartovox.mapView', JSON.stringify({[from]: 'relief', 'world-99999999': 'biomes'}));
      folder.moved(from, to);
      return {local: local.dump(), session: session.dump(), events};
    """)
    local, session = result["local"], result["session"]
    assert local["fantasymap.activeWorldId"] == "dhurrond-1a2b3c4d"
    assert "fantasymap.pendingEdits.world-1a2b3c4d" not in local
    assert json.loads(local["fantasymap.pendingEdits.dhurrond-1a2b3c4d"]) == {
        "elevation_nudges": [{"id": "e1"}]}
    assert json.loads(local["cartovox.manuscriptDraft.v1:dhurrond-1a2b3c4d/b1/c1"])["text"] \
        == "Unsaved words"
    assert local["cartovox.mapMeasurements.v1.dhurrond-1a2b3c4d"] == "[1,2]"
    queue = json.loads(local["cartovox.stagedEdits.v1"])["queues"][0]
    assert queue["owner"] == "dhurrond-1a2b3c4d"
    assert queue["origin"]["world_id"] == "dhurrond-1a2b3c4d"
    # Another world's records are its own.
    assert local["fantasymap.pendingEdits.world-99999999"] == '{"other": true}'
    assert session["cartovox.lastJob"] == "dhurrond-1a2b3c4d"
    assert json.loads(session["cartovox.mapView"]) == {
        "dhurrond-1a2b3c4d": "relief", "world-99999999": "biomes"}
    assert json.loads(local["cartovox.movedWorlds.v1"]) == {"world-1a2b3c4d": "dhurrond-1a2b3c4d"}
    assert result["events"] == [["cartovox:world-moved",
                                 {"from": "world-1a2b3c4d", "to": "dhurrond-1a2b3c4d"}]]


def test_an_authors_text_is_never_rewritten():
    result = _run("""
      const from = 'world-1a2b3c4d';
      local.setItem(`cartovox.manuscriptDraft.v1:${from}/b/c`,
        JSON.stringify({text: `my id is ${from}, see /api/worlds/${from}/file/x.png`, at: 1}));
      folder.moved(from, 'dhurrond-1a2b3c4d');
      return JSON.parse(local.getItem('cartovox.manuscriptDraft.v1:dhurrond-1a2b3c4d/b/c'));
    """)
    # The routes it names follow the world; its own words do not change.
    assert result["text"] == ("my id is world-1a2b3c4d, see "
                              "/api/worlds/dhurrond-1a2b3c4d/file/x.png")


def test_a_draft_saved_under_the_old_id_after_the_move_is_never_lost():
    result = _run("""
      const from = 'world-1a2b3c4d', to = 'dhurrond-1a2b3c4d';
      const key = id => `cartovox.manuscriptDraft.v1:${id}/b/c`;
      local.setItem(key(to), JSON.stringify({text: 'older', at: 1}));
      local.setItem(key(from), JSON.stringify({text: 'newer', at: 9}));
      const first = folder.migrateStorage(local, from, to);
      const newerWon = JSON.parse(local.getItem(key(to))).text;
      // Two different records with no time to compare: both are kept.
      local.setItem(`cartovox.regionalRouteDraft.${from}.p1`, '[1]');
      local.setItem(`cartovox.regionalRouteDraft.${to}.p1`, '[2]');
      const second = folder.migrateStorage(local, from, to);
      return {first, newerWon, second, dump: local.dump()};
    """)
    assert result["newerWon"] == "newer"
    assert result["second"]["kept"] == ["cartovox.regionalRouteDraft.world-1a2b3c4d.p1"]
    assert result["dump"]["cartovox.regionalRouteDraft.world-1a2b3c4d.p1"] == "[1]"
    assert result["dump"]["cartovox.regionalRouteDraft.dhurrond-1a2b3c4d.p1"] == "[2]"


def test_old_ids_lead_to_where_the_world_is_now():
    result = _run("""
      folder.moved('world-1a2b3c4d', 'dhurrond-1a2b3c4d');
      folder.moved('dhurrond-1a2b3c4d', 'ember-coast-1a2b3c4d');
      return {
        first: folder.current('world-1a2b3c4d'),
        second: folder.current('dhurrond-1a2b3c4d'),
        other: folder.current('world-99999999'),
        url: folder.rewriteUrl('/api/worlds/world-1a2b3c4d/manuscript?x=1'),
        plain: folder.rewriteUrl('/api/worlds/world-99999999/file/a.png'),
        longer: folder.rewriteUrl('/api/worlds/world-1a2b3c4d5'),
        former: folder.formerIds().sort(),
      };
    """)
    assert result["first"] == result["second"] == "ember-coast-1a2b3c4d"
    assert result["other"] == "world-99999999"
    assert result["url"] == "/api/worlds/ember-coast-1a2b3c4d/manuscript?x=1"
    assert result["plain"] == "/api/worlds/world-99999999/file/a.png"
    assert result["longer"] == "/api/worlds/world-1a2b3c4d5"
    assert result["former"] == ["dhurrond-1a2b3c4d", "world-1a2b3c4d"]


def _node(source):
    result = subprocess.run([NODE, "-e", textwrap.dedent(source)], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_edits_staged_while_a_world_built_follow_it():
    staged = (WEB / "staged-edits.js").as_posix()
    result = _node(f"""
        const S = require({json.dumps(staged)});
        const map = new Map();
        const storage = {{ getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v),
                          removeItem: k => map.delete(k) }};
        const queue = S.createQueue({{ storage }});
        queue.bind({{ world_id: 'world-1a2b3c4d', seed: 11 }});
        queue.add('custom_pois', {{ lat: 1, lon: 2, name: 'Pin', kind: 'town' }});
        queue.settle('world-1a2b3c4d', 'completed');
        queue.rename('world-1a2b3c4d', 'dhurrond-1a2b3c4d');
        process.stdout.write(JSON.stringify({{
          old: queue.belongsTo('world-1a2b3c4d'), now: queue.belongsTo('dhurrond-1a2b3c4d'),
          origin: queue.origin(), saved: JSON.parse(map.get(S.STORAGE_KEY)) }}));
    """)
    assert result["old"] is False and result["now"] is True
    assert result["origin"]["world_id"] == "dhurrond-1a2b3c4d"
    assert result["saved"]["queues"][0]["owner"] == "dhurrond-1a2b3c4d"


def test_undo_histories_follow_a_moved_world():
    undo = (WEB / "persistent-undo.js").as_posix()
    result = _node(f"""
        const U = require({json.dumps(undo)});
        const store = U.create({{ backend: U.memoryBackend() }});
        (async () => {{
          await store.keep('sculpt:world-1a2b3c4d', {{ editor: 'sculpt', scope: 'world',
            world: 'world-1a2b3c4d', base: 'r1' }}, {{ undo: [{{ a: 1 }}], redo: [] }});
          await store.renameWorld('world-1a2b3c4d', 'dhurrond-1a2b3c4d');
          const rows = await store.list();
          const back = await store.take('sculpt:dhurrond-1a2b3c4d', 'r1');
          process.stdout.write(JSON.stringify({{ rows, status: back.status, undo: back.undo }}));
        }})();
    """)
    assert [(row["key"], row["world"]) for row in result["rows"]] == [
        ("sculpt:dhurrond-1a2b3c4d", "dhurrond-1a2b3c4d")]
    assert result["status"] == "ok" and result["undo"] == [{"a": 1}]


def test_nonsense_is_refused():
    result = _run("""
      return [folder.moved('', 'x'), folder.moved('a b', 'c'), folder.moved('same', 'same')];
    """)
    assert result == [False, False, False]
