"""The command palette's search of the open world (world/omni_search.py)."""

import json

import pytest

from world import omni_search
from world.omni_search import Shard, _slips, fold, record, search


@pytest.fixture(autouse=True)
def _fresh_cache():
    omni_search._CACHE.clear()
    yield
    omni_search._CACHE.clear()


def _gazetteer(monkeypatch, entries):
    index = {"entries": entries}
    import world.gazetteer as gazetteer
    monkeypatch.setattr(gazetteer, "build_gazetteer_index", lambda *_args, **_kwargs: index)
    return index


def _place(fid, name, kind="cities", **extra):
    return {"id": f"{kind}:{fid}", "kind": kind, "kind_label": "Settlement", "name": name,
            "subtitle": "Town", "lat": 10.0, "lon": 20.0, "search": name.casefold(), "rank": 2, **extra}


def _world(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    return world


def test_typing_slips_find_the_name_but_never_a_different_one():
    shard = Shard(record("gazetteer", "places", f"cities:{i}", name, "Town")
                  for i, name in enumerate(["Aurun", "Auburn", "Kingsbridge", "Zhár Mire", "Old Harbour"]))
    titles = lambda query: {shard.records[i]["title"] for i in shard.match(query, True)}  # noqa: E731
    assert titles("aurn") == {"Aurun"}
    assert titles("kingsbrdg") == {"Kingsbridge"}
    assert titles("kings") == {"Kingsbridge"}
    # Accents and case are not part of a word.
    assert titles("zhar") == {"Zhár Mire"}
    assert titles("harbor") == {"Old Harbour"}
    # Two slips are allowed only from eight letters.
    assert _slips("aurun", "auburn", 1) == 2
    assert fold("Zhár") == "zhar"


def test_places_chronicle_views_and_canvases_are_found_grouped_with_snippets(tmp_path, monkeypatch):
    world = _world(tmp_path)
    _gazetteer(monkeypatch, [_place("C1", "Kingsbridge"), _place("C2", "Saltmere"),
                             {**_place("U1", "The Sunless Sea", "underworld"), "kind_label": "Underground sea"},
                             {"id": "characters:mira", "kind": "characters", "kind_label": "Character",
                              "name": "Mira Vell", "subtitle": "Ferrywoman", "lat": None, "lon": None,
                              "search": "mira vell ferrywoman", "rank": 0}])
    (world / "historical_map.json").write_text(json.dumps({"eras": [{
        "id": "era1", "title": "The Drowning Years", "year_label": "300", "start_year": 300,
        "events": [{"id": "ev1", "title": "The weir fails",
                    "description": "Floodwater takes the lower town of Kingsbridge in one night."}]}]}))
    (world / "map_views.json").write_text(json.dumps({"version": 1, "revision": 1, "views": [{
        "id": "v1", "name": "The Salt Coast", "layer": "relief", "layer_title": "Relief",
        "camera": {"x": 0, "y": 0, "zoom": 1},
        "presentation": {"projection": "equirectangular", "map_style": "atlas", "shallows": "on"},
        "turn": 0, "filters": None, "landmarks": {"enabled": False, "categories": [], "realm": ""},
        "grid": {"mode": "off", "size": {"square": "5", "hex": "500"}}}]}))
    from world import story_canvas
    board = story_canvas.create(str(world), "The ferry murders")
    story_canvas.save(str(world), board["id"], board["revision"], {
        "title": board["title"], "links": [],
        "cards": [{"id": "card-a", "type": "note", "x": 0, "y": 0, "text": "Who paid the ferrywoman at Saltmere?"}]})

    answer = search(str(world), "kingsbridge")
    groups = [row["group"] for row in answer["results"]]
    assert groups[0] == "places"
    first = answer["results"][0]
    assert first["title"] == "Kingsbridge" and first["open"] == {"type": "gazetteer", "id": "cities:C1"}
    assert first["lat"] == 10.0 and first["quality"] >= 100
    event = next(row for row in answer["results"] if row["group"] == "chronicle")
    assert event["open"] == {"type": "chronicle", "event": "ev1", "branch": "canon"}
    snippet = event["snippet"]
    assert "Kingsbridge" in snippet["text"]
    start, end = snippet["marks"][0]
    assert snippet["text"][start:end] == "Kingsbridge"

    assert search(str(world), "salt coast")["results"][0]["open"] == {"type": "view", "id": "v1"}
    card = next(row for row in search(str(world), "ferrywoman")["results"] if row["group"] == "canvases")
    assert card["open"] == {"type": "canvas", "board": board["id"], "card": "card-a"}
    assert search(str(world), "sunless")["results"][0]["group"] == "underworld"
    assert search(str(world), "mira")["results"][0]["group"] == "characters"
    # A misspelt name is still found, and said to be a near match.
    near = search(str(world), "kingsbrige")["results"][0]
    assert near["title"] == "Kingsbridge" and near["near"]
    # Every word must be found somewhere.
    assert not search(str(world), "kingsbridge zebra")["results"]
    assert search(str(world), "")["results"] == []


def test_a_chapter_opens_at_the_passage_its_snippet_shows(tmp_path, monkeypatch):
    world = _world(tmp_path)
    _gazetteer(monkeypatch, [])
    from world.manuscript import create_book, create_chapter
    create_book(str(world), "The Weir")
    create_chapter(str(world), "The Weir", "Low Water", markdown=(
        "The **lantern** swung over the ford.\n\n"
        "<!-- atlas:scene id=s2 -->\n\nShe held the lantern higher, and saw the drowned bell."))
    answer = search(str(world), "drowned bell")
    row = answer["results"][0]
    assert row["group"] == "manuscript" and row["title"] == "Low Water"
    assert row["open"]["type"] == "chapter" and row["open"]["chapter"] == "Low Water"
    assert row["open"]["find"] == "drowned" and row["open"]["occurrence"] == 0
    assert "<!--" not in row["snippet"]["text"] and "**" not in row["snippet"]["text"]
    # The second lantern is the one shown when the passage holds it.
    second = search(str(world), "lantern higher")["results"][0]
    assert second["open"]["find"].lower() == "lantern" and second["open"]["occurrence"] == 1


def test_city_streets_shops_and_keepers_come_from_the_saved_gazetteer(tmp_path, monkeypatch):
    world = _world(tmp_path)
    _gazetteer(monkeypatch, [_place("C1", "Kingsbridge")])
    import world.city_document as documents
    monkeypatch.setattr(documents, "listing", lambda _world: [{"id": "C1", "name": "Kingsbridge"}])
    monkeypatch.setattr(documents, "read_gazetteer", lambda _folder: (
        "# Kingsbridge: gazetteer\n\n## Shops\n\n"
        "- **Baker** — Shop · 12 Mill Street · kept by Odo Farrant · square B3\n"
        "- **The Drowned Bell** — Inn · 3 Weir Lane · kept by Hesk \\*the Elder\\*\n"))
    shop = search(str(world), "farrant")["results"][0]
    assert shop["group"] == "city" and shop["title"] == "Baker"
    assert shop["open"] == {"type": "city", "place": "C1", "find": "Baker",
                            "near": "Shop · 12 Mill Street · kept by Odo Farrant · square B3"}
    assert shop["lat"] == 10.0
    inn = search(str(world), "drowned bell")["results"][0]
    assert inn["kind_label"] == "Inn" and "*the Elder*" in inn["subtitle"]


def test_answers_are_capped_per_group_and_a_source_rebuilds_only_when_it_changes(tmp_path, monkeypatch):
    world = _world(tmp_path)
    _gazetteer(monkeypatch, [_place(f"C{i}", f"Fen Town {i}") for i in range(30)])
    answer = search(str(world), "fen", per_group=4)
    assert len(answer["results"]) == 4 and answer["total"] == 30
    assert answer["groups"] == [{"id": "places", "count": 30, "shown": 4}]
    held = dict(omni_search._CACHE)
    search(str(world), "fen")
    assert all(omni_search._CACHE[key][1] is shard for key, (_stamp, shard) in held.items())
    (world / "map_views.json").write_text(json.dumps({"version": 1, "revision": 0, "views": []}))
    search(str(world), "fen")
    root = str(world.resolve())
    assert omni_search._CACHE[(root, "views")] is not held[(root, "views")]
    assert omni_search._CACHE[(root, "gazetteer")] is held[(root, "gazetteer")]


def test_the_route_answers_with_its_own_time(tmp_path, monkeypatch):
    world = _world(tmp_path)
    _gazetteer(monkeypatch, [_place("C1", "Kingsbridge")])
    from studio_routes.world_manuscript_reads import get_omni_search
    response = get_omni_search("world", str(world), {"q": ["kings"], "limit": ["5"]}, {})
    body = json.loads(response.body) if isinstance(response.body, (bytes, str)) else response.body
    assert body["results"][0]["title"] == "Kingsbridge"
    assert body["elapsed_ms"] >= 0
