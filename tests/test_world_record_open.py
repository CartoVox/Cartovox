"""The world record carries what a world's opening reads, once.

GET /api/worlds/<id> sent a Quick world's whole summary and its lore twice
(the summary's copy and the record's own): 12.4 MB. The summary sections no
client reads stay on disk, the lore is sent once, and the markets and trade
wait for GET lore-detail, which the Compendium's trade pages and the market
editor ask for.
"""
from __future__ import annotations

import json

import pytest

from studio_routes.world_read import dispatch_world_read_route
from tests.test_divisions import _saved_world
from world import manager
from world.manifest import atomic_write_json


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "data" / "worlds"
    root.mkdir(parents=True)
    world = _saved_world(root)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    lore["markets"] = [{"id": "market_C1", "name": "Bellcast", "prices": {"grain": {"price": 0.7}}}]
    lore["trade"] = {"routes": [{"name": "The salt road", "origin": "Bellcast",
                                 "destination": "Ashford"}], "resources": []}
    summary["lore"] = lore
    summary["ridge_skeleton"] = {"ridges": [[0, 0]] * 50}
    summary["simulation_health"] = {"schema_version": 1, "checks": []}
    atomic_write_json(str(world / "world_summary.json"), summary)
    atomic_write_json(str(world / "world_lore.json"), lore)
    (world / "simulation_health.json").unlink(missing_ok=True)
    manager.rebuild_index()
    return world


def test_the_record_sends_the_lore_once_and_leaves_unread_sections_on_disk(library):
    world = manager.get_world(library.name)
    summary = world["summary"]
    for key in manager.RECORD_OMITS_SUMMARY:
        assert key not in summary, f"the record still sends summary.{key}"
    # What the client does read from the summary is still there.
    assert summary["names"]["cities"]
    # The summary's health report is the record's, when no file holds one.
    assert world["simulation_health"] == {"schema_version": 1, "checks": []}
    assert world["lore"]["realms"], "the record lost the lore it opens with"
    for key in manager.DEFERRED_LORE:
        assert key not in world["lore"]
    assert world["lore_deferred"] == ["markets", "trade"]


def test_lore_detail_answers_what_the_record_left_out(library):
    world = manager.get_world(library.name)
    response = dispatch_world_read_route(
        f"/api/worlds/{library.name}/lore-detail", query={},
        worlds_root=str(library.parent))
    assert response.status == 200
    detail = response.body["lore"]
    assert sorted(detail) == sorted(world["lore_deferred"])
    assert detail["markets"][0]["prices"] == {"grain": {"price": 0.7}}
    assert [route["name"] for route in detail["trade"]["routes"]] == ["The salt road"]
    assert response.body["lore_revision"] == world["lore_revision"]
    # Joined, the two are the lore the record used to send whole.
    from world.political_maps import held_lore
    whole = held_lore(str(library), json.loads((library / "world_lore.json").read_text()))
    assert json.dumps({**world["lore"], **detail}, sort_keys=True) == json.dumps(whole, sort_keys=True)


def test_a_world_without_markets_defers_nothing(library):
    lore = json.loads((library / "world_lore.json").read_text(encoding="utf-8"))
    lore.pop("markets")
    lore.pop("trade")
    atomic_write_json(str(library / "world_lore.json"), lore)
    world = manager.get_world(library.name)
    # The market editor's "No markets until the world has provinces" reads
    # the lore it has; nothing is left to ask for.
    assert world["lore_deferred"] == []
    assert "markets" not in world["lore"]


def test_the_name_registry_records_wait_for_the_names_route(library):
    summary = json.loads((library / "world_summary.json").read_text(encoding="utf-8"))
    summary["name_registry"] = {"schema_version": 1, "audit": {"locked": 1},
                                "records": [{"id": "cities:C1", "canonical": "Bellcast"}]}
    atomic_write_json(str(library / "world_summary.json"), summary)
    atomic_write_json(str(library / "name_registry.json"), summary["name_registry"])
    world = manager.get_world(library.name)
    # The overview's audit stays; the records are named as left out.
    assert world["summary"]["name_registry"] == {"schema_version": 1, "audit": {"locked": 1}}
    assert world["name_registry_deferred"] is True
    response = dispatch_world_read_route(
        f"/api/worlds/{library.name}/names", query={},
        worlds_root=str(library.parent))
    assert response.status == 200
    assert response.body["registry"]["records"] == [{"id": "cities:C1", "canonical": "Bellcast"}]


def _detail(world, query):
    from studio_routes.library import dispatch_library_route
    response = dispatch_library_route("GET", f"/api/worlds/{world.name}", query=query,
                                      worlds_root=str(world.parent),
                                      context={"reconcile": lambda *_args: None})
    assert response.status == 200, response.body
    return response.body


def test_the_records_head_is_what_the_page_reads_before_the_map(library, monkeypatch):
    """GET /api/worlds/<id>?part=head: the Library's entry and the facts the
    map reads, without the summary, lore and checks (web/app-library.js asks
    for the whole record once the map picture is shown)."""
    whole = _detail(library, {})
    reads = []
    real = manager._summary_facts
    monkeypatch.setattr(manager, "_summary_facts",
                        lambda *a, **k: reads.append(1) or real(*a, **k))
    head = _detail(library, {"part": ["head"]})
    assert not reads, "the head parsed the summary"
    assert head["record_part"] == "head" and "record_part" not in whole
    for key in manager.RECORD_HEAD_OMITS:
        assert key not in head, f"the head still sends {key}"
    # Every part it does send is the whole record's own.
    for key in ("id", "name", "seed", "preset", "ready", "project_status", "active_revision",
                "folder", "export_stem", "has_numerical_archive", "flat_world",
                "region_world", "generator"):
        assert head.get(key) == whole.get(key), key
    assert set(head) - {"record_part"} <= set(whole)
    assert len(json.dumps(head)) < len(json.dumps(whole))



def test_ready_library_cards_and_world_heads_offer_a_saved_opening_picture(library):
    from world.manifest import update_manifest

    assert "opening_picture" not in _detail(library, {"part": ["head"]})
    update_manifest(str(library), {"active_revision": "r0001"})
    head = _detail(library, {"part": ["head"]})
    picture = head["opening_picture"]
    assert picture == f"/api/worlds/{library.name}/map-thumbnail?file=01_relief.png&opening=1"
    assert _detail(library, {})["opening_picture"] == picture
    assert manager.list_worlds()[0]["opening_picture"] == picture
    (library / "01_relief.png").unlink()
    assert "opening_picture" not in _detail(library, {"part": ["head"]})


def test_unrendered_sheets_do_not_block_the_opening_picture(library):
    from world.manifest import update_manifest

    update_manifest(str(library), {"active_revision": "r0001"})
    (library / "01_relief.png").unlink()
    cache = library / ".stage-cache"
    cache.mkdir(exist_ok=True)
    (cache / "data-maps.json").write_text("{}")
    picture = _detail(library, {"part": ["head"]})["opening_picture"]
    assert picture == f"/api/worlds/{library.name}/card-picture?size=720"
    assert not (library / "01_relief.png").exists()


def test_saved_landmass_area_agrees_between_library_planet_and_world_facts(library):
    from world.world_facts import _World, world_facts

    summary_path = library / "world_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    land_area = _World(str(library)).land_km2
    largest = land_area * 0.22
    summary.setdefault("planet", {})["land_area_km2"] = land_area
    # Imported or renumbered worlds may preserve a meaningful list order
    # independent of the geological components' area ranks.
    summary["landmasses"] = [
        {"rank": 1, "label": 8, "area_km2": 1_750_000},
        {"rank": 2, "label": 1, "area_km2": largest},
    ]
    summary["names"]["continents"] = {"L1": "Small Isle", "L2": "Wide Land"}
    atomic_write_json(str(summary_path), summary)
    manager.rebuild_index()

    record = manager.get_world(library.name)
    assert record["stats"]["total_land_mkm2"] == round(land_area / 1e6, 2)
    assert record["stats"]["largest_continent_mkm2"] == round(largest / 1e6, 2)
    assert record["stats"]["top_continents_mkm2"] == [round(largest / 1e6, 2)]
    facts = world_facts(str(library))
    land = next(section for section in facts["sections"] if section["key"] == "land")
    rows = next(table["rows"] for table in land["tables"] if table["key"] == "landmasses")
    assert rows[0]["name"] == "Wide Land"
    assert rows[0]["share"] == 22.0
    assert rows[0]["area_km2"] == round(largest)
    assert any(row["name"] == "Wide Land" and row["value"] == round(largest)
               for row in land["highlights"])
    assert [row["label"] for row in record["summary"]["landmasses"]] == [8, 1]


def test_opening_catalogue_hint_does_not_start_building_the_full_catalogue(library):
    from studio_routes.library import dispatch_library_route

    warmed = []
    context = {"reconcile": lambda *_: None, "warm_open": lambda *args: warmed.append(args)}
    address = f"/api/worlds/{library.name}"
    response = dispatch_library_route("GET", address, query={"part": ["head"], "maps": ["opening"]},
                                      worlds_root=str(library.parent), context=context)
    assert response.status == 200 and not warmed
    response = dispatch_library_route("GET", address, query={"part": ["head"]},
                                      worlds_root=str(library.parent), context=context)
    assert response.status == 200 and len(warmed) == 1
