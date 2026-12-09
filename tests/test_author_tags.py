"""Author-made tags: the store, the overlay promise, and what shows them."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from world import author_tags


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _lore_world(root: Path) -> Path:
    world = root / "tagged"
    world.mkdir()
    _write(world / "lore_overrides.json", {
        "notes": {"tide": "# Tide magic\n\nIt moves the sea.\n"},
        "note_meta": {"tide": {"category": "magic", "tags": ["sea-magic", "fire"]}},
    })
    return world


def test_lore_tags_become_author_tags_without_writing_anything(tmp_path):
    world = _lore_world(tmp_path)
    before = hashlib.sha256((world / "lore_overrides.json").read_bytes()).hexdigest()
    assert not (world / "codex" / "tags.json").exists()
    rows = author_tags.definitions(world)
    assert {row["name"] for row in rows.values()} == {"sea-magic", "fire"}
    story = author_tags.read(world)
    assert story["tags"] == [] and story["assignments"] == {}
    catalog = author_tags.catalog(world)
    fire = next(row for row in catalog["tags"] if row["name"] == "fire")
    assert fire["count"] == 1
    assert fire["uses"][0]["name"] == "Tide magic"
    # Reading migrated nothing: the lore file is the same, and no tag file
    # was made.
    assert hashlib.sha256((world / "lore_overrides.json").read_bytes()).hexdigest() == before
    assert not (world / "codex" / "tags.json").exists()
    # The first author edit writes the merged definitions, still leaving the
    # lore file alone.
    author_tags.update(world, {"action": "create", "name": "council",
                               "colour": "#123456", "explanation": "The ruling table.",
                               "revision": 0})
    saved = author_tags.read(world)
    assert {row["name"] for row in saved["tags"]} == {"council", "fire", "sea-magic"}
    assert hashlib.sha256((world / "lore_overrides.json").read_bytes()).hexdigest() == before


def test_create_assign_unassign_edit_and_delete(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    made = author_tags.update(world, {"action": "create", "name": "sea-folk",
                                      "colour": "#123456", "explanation": "People of the sea.",
                                      "revision": 0})
    assert made["revision"] == 1
    row = made["tags"][0]
    assert row["id"].startswith("tag_") and row["colour"] == "#123456"
    with pytest.raises(ValueError):
        author_tags.update(world, {"action": "create", "name": "Sea-Folk", "revision": 1})
    assigned = author_tags.update(world, {"action": "assign", "target": "realms:C1",
                                          "tags": ["sea-folk"], "revision": 1})
    assert assigned["assignments"] == {"realms:C1": [row["id"]]}
    assert [tag["name"] for tag in author_tags.tags_for(world, "realms:C1")] == ["sea-folk"]
    edited = author_tags.update(world, {"action": "edit", "id": row["id"],
                                        "colour": "#abcdef", "explanation": "Changed.",
                                        "revision": 2})
    assert edited["tags"][0]["colour"] == "#abcdef"
    with pytest.raises(author_tags.Conflict):
        author_tags.update(world, {"action": "edit", "id": row["id"], "colour": "#000000",
                                   "revision": 2})
    with pytest.raises(ValueError):
        author_tags.update(world, {"action": "delete", "id": row["id"], "revision": 3})
    unassigned = author_tags.update(world, {"action": "unassign", "target": "realms:C1",
                                            "tag": row["id"], "revision": 3})
    assert unassigned["assignments"] == {}
    author_tags.update(world, {"action": "delete", "id": row["id"], "revision": 4})
    assert author_tags.read(world)["tags"] == []
    assert not (world / "codex" / "tags.json").exists()


def test_names_colours_and_targets_are_checked(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    with pytest.raises(ValueError):
        author_tags.update(world, {"action": "create", "name": "1234", "revision": 0})
    with pytest.raises(ValueError):
        author_tags.update(world, {"action": "create", "name": "fire", "colour": "red", "revision": 0})
    with pytest.raises(ValueError):
        author_tags.update(world, {"action": "assign", "target": "elsewhere:1", "tags": [],
                                   "revision": 0})
    made = author_tags.update(world, {"action": "create", "name": "#sea folk", "revision": 0})
    assert made["tags"][0]["name"] == "sea folk"


def test_gazetteer_dossier_search_and_web_show_the_tag(tmp_path):
    from test_gazetteer import build_world
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
    from world.omni_search import search
    from world import relations_graph

    world = build_world(tmp_path)
    index = build_gazetteer_index(world)
    realm = next(row for row in index["entries"] if row["kind"] == "realms")
    author_tags.update(world, {"action": "create", "name": "sea-magic",
                               "colour": "#4f8fba", "explanation": "The tide's own.",
                               "revision": 0})
    author_tags.update(world, {"action": "assign", "target": realm["id"],
                               "tags": ["sea-magic"], "revision": 1})
    index = build_gazetteer_index(world)
    tagged = next(row for row in index["entries"] if row["id"] == realm["id"])
    assert tagged["tags"] == ["sea-magic"] and "#sea-magic" in tagged["search"]
    found = search_gazetteer(index, "sea-magic", "", "")
    assert any(row["id"] == realm["id"] for row in found["entries"])
    dossier = build_gazetteer_entry(world, realm["id"])
    assert [tag["name"] for tag in dossier["tags"]] == ["sea-magic"]
    web = relations_graph.graph(world)
    node = next(row for row in web["nodes"] if row["id"] == realm["id"])
    assert node["tags"] == ["sea-magic"]
    answer = search(world, "sea-magic")
    assert any(row["group"] == "tags" for row in answer["results"])
    assert any(row["id"] == realm["id"] and row["tags"] == ["sea-magic"]
               for row in answer["results"])


def test_a_scene_carries_a_tag_and_the_catalog_names_it(tmp_path):
    world = tmp_path / "world"
    (world / "codex" / "novels" / "Book").mkdir(parents=True)
    _write(world / "codex" / "novels" / "Book" / "manuscript.json", {
        "title": "Book",
        "chapters": [{"file": "chapter-01", "title": "The Gate",
                      "scenes": [{"id": "s1", "title": "At the gate"}]}],
    })
    (world / "codex" / "novels" / "Book" / "chapter-01.md").write_text(
        "# The Gate\n\n<!-- atlas:scene id=s1 -->\n\nThey waited.\n", encoding="utf-8")
    author_tags.update(world, {"action": "create", "name": "siege", "revision": 0})
    author_tags.update(world, {"action": "assign", "target": "scene:Book:chapter-01:s1",
                               "tags": ["siege"], "revision": 1})
    catalog = author_tags.catalog(world)
    tag = next(row for row in catalog["tags"] if row["name"] == "siege")
    assert tag["count"] == 1 and tag["uses"][0]["name"] == "At the gate"
    assert tag["uses"][0]["open"] == {"type": "chapter", "book": "Book",
                                      "chapter": "chapter-01", "scene": "s1"}
    from world.omni_search import search
    answer = search(world, "siege")
    scene = next(row for row in answer["results"] if row["group"] == "manuscript")
    assert scene["tags"] == ["siege"]


def test_the_tags_routes_read_and_save(tmp_path):
    from test_gazetteer import WORLD_ID, build_world
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from studio_routes.world_read import dispatch_world_read_route

    build_world(tmp_path)
    path = f"/api/worlds/{WORLD_ID}/tags"
    read = dispatch_world_read_route(path, query={}, worlds_root=str(tmp_path))
    assert read.status == 200 and read.body["tags"] == []
    made = dispatch_world_mutation_route(
        "PATCH", path, body={"action": "create", "name": "tide", "colour": "#4f8fba",
                             "explanation": "The sea's own.", "revision": 0},
        worlds_root=str(tmp_path))
    assert made.status == 200 and made.body["revision"] == 1
    again = dispatch_world_read_route(path, query={}, worlds_root=str(tmp_path))
    assert [row["name"] for row in again.body["tags"]] == ["tide"]


def test_one_tag_links_a_magic_system_with_a_faith(tmp_path):
    from test_gazetteer import build_world
    from world.gazetteer import build_gazetteer_index

    world = build_world(tmp_path)
    _write(world / "lore_overrides.json", {
        "notes": {"tide": "# Tide magic\n\nIt moves the sea.\n"},
        "note_meta": {"tide": {"category": "magic", "tags": ["tide-magic"],
                               "structured": {"kind": "magic_system", "summary": "",
                                              "sources": [], "rules": [], "costs": [],
                                              "practitioners": [], "links": []}}},
    })
    faith = next(row for row in build_gazetteer_index(world)["entries"]
                 if row["kind"] == "religions")
    author_tags.update(world, {"action": "assign", "target": faith["id"],
                               "tags": ["tide-magic"], "revision": 0})
    tag = next(row for row in author_tags.catalog(world)["tags"] if row["name"] == "tide-magic")
    labels = {use["kind_label"] for use in tag["uses"]}
    assert "Magic system" in labels and faith["kind_label"] in labels
    assert {use["name"] for use in tag["uses"]} >= {"Tide magic", faith["name"]}


def test_a_tag_keeps_the_body_of_the_named_place_on_a_ring_system(tmp_path):
    from shutil import copytree
    from test_gazetteer import build_world
    from world import ring_system
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
    from world.omni_search import search

    source = build_world(tmp_path)
    root = tmp_path / 'system'
    root.mkdir()
    system = ring_system.validate_system(ring_system.preset_spec('coplanar', 2))
    ring_system.save_system(str(root), system)
    for member in system['rings']:
        copytree(source, ring_system.ring_dir(str(root), member['id']))

    index = build_gazetteer_index(str(root))
    realms = [row for row in index['entries'] if row['kind'] == 'realms']
    second = next(row for row in realms if row['ring_id'] == 'ring-2')
    twin = second['id'].replace('ring:ring-2:', 'ring:ring-1:', 1)
    author_tags.update(str(root), {'action': 'create', 'name': 'Tidal oath', 'revision': 0})
    author_tags.update(str(root), {'action': 'assign', 'target': second['id'],
                                  'tags': ['Tidal oath'], 'revision': 1})
    index = build_gazetteer_index(str(root))
    assert [row['id'] for row in search_gazetteer(index, 'Tidal oath')['entries']] == [second['id']]
    assert [tag['name'] for tag in build_gazetteer_entry(str(root), second['id'])['tags']] == ['Tidal oath']
    assert not build_gazetteer_entry(str(root), twin).get('tags')
    tag = next(row for row in author_tags.catalog(str(root))['tags'] if row['name'] == 'Tidal oath')
    assert [item['id'] for item in tag['uses']] == [second['id']]
    hits = search(str(root), 'Tidal oath')['results']
    assert any(row['id'] == second['id'] and 'Tidal oath' in row['tags'] for row in hits)
    assert any(row['group'] == 'tags' and row['title'] == 'Tidal oath' for row in hits)
    author_tags.update(str(root), {'action': 'unassign', 'target': second['id'],
                                  'tags': ['Tidal oath'], 'revision': 2})
    assert not build_gazetteer_entry(str(root), second['id']).get('tags')
    assert all(row['id'] != second['id'] for row in search(str(root), 'Tidal oath')['results'])


def test_ring_tags_share_one_catalog_through_the_studio_routes(tmp_path):
    from shutil import copytree
    from test_gazetteer import build_world
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from studio_routes.world_read import dispatch_world_read_route
    from world import ring_system

    source = build_world(tmp_path)
    root = tmp_path / 'paired'
    copytree(source, root)
    (root / 'flat_world.json').write_text('{}')
    system = ring_system.validate_system(ring_system.preset_spec('coplanar', 2))
    ring_system.save_system(str(root), system)
    for member in system['rings']:
        copytree(source, ring_system.ring_dir(str(root), member['id']))
    first = ring_system.ring_dir(str(root), 'ring-1')
    author_tags.update(first, {'action': 'create', 'name': 'Pilots', 'revision': 0})
    author_tags.update(first, {'action': 'assign', 'target': 'realms:C1',
                               'tags': ['Pilots'], 'revision': 1})
    path = '/api/worlds/paired/tags'

    def catalog():
        return dispatch_world_read_route(path, query={}, worlds_root=str(tmp_path)).body

    def assign(target, tags):
        answer = dispatch_world_mutation_route('PATCH', path, worlds_root=str(tmp_path),
            body={'action': 'assign', 'target': target, 'tags': tags, 'revision': catalog()['revision']})
        assert answer.status == 200

    original = 'ring:ring-1:realms:C1'
    other = 'ring:ring-2:cities:C1'
    assert [row['id'] for row in catalog()['tags'][0]['uses']] == [original]
    assign(other, ['Pilots'])
    assert {row['id'] for row in catalog()['tags'][0]['uses']} == {original, other}
    assign(original, [])
    assert [row['id'] for row in catalog()['tags'][0]['uses']] == [other]

    # Older books live under the ring on which they were written. A scene
    # link must open that same book even if another member is active later.
    from world.manuscript.base import MANIFEST_NAME, NOVELS_DIR
    from world.manifest import atomic_write_json
    book = Path(ring_system.ring_dir(str(root))) / NOVELS_DIR / 'Logbook'
    book.mkdir(parents=True)
    (book / 'chapter-01.md').write_text('# Arrival\n\n<!-- atlas:scene id=s1 -->\n\nAt sea.\n')
    atomic_write_json(str(book / MANIFEST_NAME), {'title': 'Logbook', 'chapters': [
        {'file': 'chapter-01', 'title': 'Arrival', 'scenes': [{'id': 's1', 'title': 'At sea'}]}]})
    assign('scene:Logbook:chapter-01:s1', ['Pilots'])
    uses = catalog()['tags'][0]['uses']
    scene = next(use for use in uses if use['kind'] == 'scene')
    assert scene['open'] == {'type': 'chapter', 'ring_id': catalog()['active_ring_id'],
                             'book': 'Logbook', 'chapter': 'chapter-01', 'scene': 's1'}

@pytest.mark.skipif(shutil.which("node") is None, reason="requires Node to exercise the tag controller")
def test_tag_save_completing_after_switching_worlds_keeps_the_new_world_quiet():
    module = Path(__file__).resolve().parents[1] / "web" / "author-tags.js"
    script = """
        const {create} = require(process.argv[1]);
        const state = {activeWorldId: 'first'};
        const requests = [], notices = [];
        let finish;
        const response = {ok: true, json: async () => ({revision: 1, tags: []})};
        const api = create({
          state,
          announce: (...args) => notices.push(args),
          fetch: async (url, options) => {
            requests.push(url);
            if (options?.method === 'PATCH')
              return new Promise(resolve => { finish = () => resolve(response); });
            return response;
          }
        });
        (async () => {
          const saving = api.assign({kind: 'gazetteer', id: 'cities:C1'}, []);
          await new Promise(resolve => setImmediate(resolve));
          state.activeWorldId = 'second';
          finish();
          await saving;
          console.log(JSON.stringify({requests, notices}));
        })().catch(error => { console.error(error); process.exitCode = 1; });
    """
    result = subprocess.run(["node", "-e", script, str(module)], capture_output=True,
                            check=True, text=True, timeout=10)
    assert json.loads(result.stdout) == {
        "requests": ["/api/worlds/first/tags", "/api/worlds/first/tags"], "notices": [],
    }
