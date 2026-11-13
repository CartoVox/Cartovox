"""Peoples on a region map: settlements, roads, divisions, names and lore on
the region's fine ground (docs/region-worlds.md, phase R4)."""

import json
import os
import time

import numpy as np
import pytest

from tests.test_region_maps import EXTENT, _hashes, _room, _world, small_levels  # noqa: F401
from world import region_gazetteer as rgz
from world import region_generation as rg
from world import region_maps as rm
from world import region_peoples as rp


def _settled_world(root):
    """The R1 test world with a realm, its tongue and a town of its own
    inside the region, built at Standard."""
    world = _world(root)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["towns"] = [{"row": 35, "col": 0, "lat": 2.25, "lon": 179.5, "port": False,
                         "suitability": 0.8, "kind": "rain-fed agrarian heartland"}]
    summary["names"].update({"cities": {"t1": "Oldbridge"}, "realms": {"C1": "Kerrowmark"},
                             "languages": {"C1": "vahlen"}})
    (world / "world_summary.json").write_text(json.dumps(summary))
    made = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())
    rg.generate(str(world), made["id"], "standard", workers=1, room=_room())
    return world, made["id"]


@pytest.fixture
def settled(tmp_path, small_levels):  # noqa: F811
    world, rid = _settled_world(tmp_path)
    before = _hashes(world)
    record = rp.build(str(world), rid, "standard")
    return world, rid, record, before


def _without_timings(record):
    return {k: v for k, v in record.items() if k != "timings"}


def test_the_same_region_settles_the_same_way(settled):
    world, rid, record, before = settled
    path = rp.peoples_path(str(world), rid, "standard")
    again = rp.build(str(world), rid, "standard")
    assert json.dumps(_without_timings(again), sort_keys=True) == json.dumps(
        _without_timings(record), sort_keys=True)
    assert rp.status(str(world), rid, "standard") == "fresh"
    # The world is only read; the record is a derived cache under regions/.
    assert _hashes(world) == before
    from world.storage import classify_path
    assert classify_path(os.path.relpath(path, world)) == "derived_cache"


def test_settlements_stand_on_dry_ground_inside_the_region(settled):
    world, rid, record, _before = settled
    ground = rp.Ground(str(world), rid, "standard")
    places = record["places"]
    classes = {p["class"] for p in places}
    assert {"town", "village", "hamlet"} <= classes and "castle" in classes
    for p in places:
        r, c = p["work_cell"]
        assert ground.dry[r, c] and ground.inside[r, c], p["id"]
    # The world's town inside the region is its major place, at its site.
    kept = rp.place_of(record, "t1")
    assert kept and kept["name"] == "Oldbridge" and kept["from_world"]
    assert kept["moved_km"] <= rp.WORLD_SITE_SIDE_SHARE * ground.side_km + ground.cell_km
    assert kept["realm"]["name"] == "Kerrowmark"
    # A hierarchy: few towns, more villages, more hamlets; and more people
    # in a town than a village, in a village than a hamlet.
    count = record["measured"]["places_by_class"]
    assert count["town"] < count["village"] < count["hamlet"]
    sizes = record["measured"]["population_by_class"]
    assert sizes["town"]["median"] > sizes["village"]["median"] > sizes["hamlet"]["median"]
    # Names are unique within their kind and none is one the world uses.
    names = [p["name"].casefold() for p in places if p["class"] != "castle"]
    assert len(names) == len(set(names))
    assert all(p["lore"].startswith(p["name"]) and p["lives_by"] for p in places)


def test_roads_join_every_place_their_ground_reaches(settled):
    import cv2
    world, rid, record, _before = settled
    ground = rp.Ground(str(world), rid, "standard")
    passable = (ground.dry & ground.inside).astype(np.uint8)
    _count, pieces = cv2.connectedComponents(passable, connectivity=4)
    reached = {int(pieces[tuple(p["work_cell"])]) for p in record["places"]}
    assert record["measured"]["connected"]["groups"] == len(reached)
    ranks = {road["rank"] for road in record["roads"]}
    assert ranks <= {"main_road", "road", "track"} and "track" in ranks and "road" in ranks
    towns = [p["id"] for p in record["places"] if p["class"] in ("town", "capital", "city")]
    if len(towns) > 1:
        assert "main_road" in ranks
    for road in record["roads"]:
        assert len(road["path"]) >= 2 and road["length_km"] > 0
        assert all(0.0 <= v <= 1.0 for point in road["path"] for v in point)
    for crossing in record["crossings"]:
        assert crossing["kind"] in ("bridge", "ford", "ferry")
        expected = ("ferry" if crossing["river_width_m"] >= rp.FERRY_MIN_M else None)
        if expected:
            assert crossing["kind"] == expected


def test_division_borders_follow_crests_and_rivers(settled):
    world, rid, record, _before = settled
    borders = record["measured"]["borders"]
    assert record["divisions"] and borders["border_cells"] > 0
    # Borders lie on crests and rivers more than the ground at large does.
    assert borders["on_crest_or_river"] > borders["ground_on_crest_or_river"]
    assert record["term"] == "barony"
    seats = {d["seat"] for d in record["divisions"]}
    for division in record["divisions"]:
        assert division["name"] == f"Barony of {division['seat_name']}"
        assert division["lord"]["title"] == "Baron" and division["outline"]
        # The world's realm rules the region: it lies in one.
        assert division["realm"]["name"] == "Kerrowmark"
    assert record["ruler"]["name"] == "Kerrowmark"
    assert all(p.get("division") for p in record["places"])
    assert seats <= {p["id"] for p in record["places"]}


def test_spacing_thins_the_smallest_tier_first_on_a_large_region():
    relative = np.ones((400, 400))
    usable = np.ones((400, 400), dtype=bool)
    county = rp.plan_spacing(relative, usable, 0.1)
    assert county == rp.TIER_SPACING_KM
    kingdom = rp.plan_spacing(relative, usable, 1.2)
    assert kingdom["hamlet"] == float("inf")
    assert kingdom["village"] >= rp.TIER_SPACING_KM["village"]
    area = 400 * 400 * 1.2 ** 2
    total = sum(rp.PACKING * area / s ** 2 for s in kingdom.values() if np.isfinite(s))
    assert total <= rp.MAX_PLACES * 1.01
    assert rp.division_terms(80)[0] == "barony" and rp.division_terms(480)[0] == "shire"
    assert rp.division_terms(1600)[0] == "province"
    assert rp.division_count(80) < rp.division_count(480) < rp.division_count(1600)


def test_the_routes_serve_places_roads_labels_cards_and_plans(tmp_path, small_levels,  # noqa: F811
                                                              monkeypatch):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_read import dispatch_world_read_route
    from world.jobs import JobRegistry, MemoryGate
    world, rid = _settled_world(tmp_path)
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: _room())
    root = str(tmp_path)

    def get(path, **query):
        return dispatch_world_read_route(path, query={k: [str(v)] for k, v in query.items()},
                                         worlds_root=root)

    base = f"/api/worlds/world_r1/region-maps/{rid}"
    assert get(f"{base}/places", level="high").status == 409
    assert get("/api/worlds/world_r1/region-maps/r0000000000/places").status == 404
    # The generate job settles the peoples after the water when asked.
    registry = JobRegistry("peoples-test", gate=MemoryGate())
    started = dispatch_job_route(f"{base}/generate", body={"level": "standard", "peoples": True},
                                 worlds_root=root, context={"launch": registry.launch})
    assert started.status == 200
    deadline = time.time() + 300
    while registry.jobs["world_r1"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    job = registry.jobs["world_r1"]
    assert job["status"] == "completed", job.get("error")
    assert job["outputs"]["peoples"]["places"]["town"] >= 1
    assert rp.status(str(world), rid, "standard") == "fresh"
    places = get(f"{base}/places")
    assert places.status == 200 and places.body["places"] and places.body["divisions"]
    roads = get(f"{base}/roads")
    assert roads.status == 200 and roads.body["roads"]
    assert "work_path" not in roads.body["roads"][0]
    labels = get(f"{base}/labels", z=0)
    assert labels.status == 200 and labels.body["zooms"][0] == 0
    deepest = get(f"{base}/labels", z=labels.body["zooms"][1])
    shown = {label.get("place") for label in deepest.body["labels"]}
    assert "t1" in shown and any(lbl["kind"] == "division" for lbl in deepest.body["labels"])
    assert get(f"{base}/labels", z=0, x=0).status == 400
    found = get(f"{base}/features", q="oldbridge")
    assert [p["id"] for p in found.body["places"]] == ["t1"]
    town = next(p for p in places.body["places"] if p["class"] == "town" and not p["from_world"])
    card = get(f"{base}/feature", id=town["id"])
    assert card.status == 200 and card.body["type"] == "place"
    assert card.body["population"] == town["population"] and card.body["lore"] == town["lore"]
    assert card.body["lord"]["title"] == "Baron" and card.body["nearest_places"]
    division = get(f"{base}/feature", id=places.body["divisions"][0]["id"])
    assert division.status == 200 and division.body["kind"] == "division"
    assert division.body["holds"]
    assert get(f"{base}/feature", id="nowhere").status == 404
    # Plan this settlement: Settlement Studio reads the region's fine ground.
    catalogue = get("/api/worlds/world_r1/settlement-catalog", region=rid)
    assert catalogue.status == 200
    assert town["id"] in {row["id"] for row in catalogue.body["settlements"]} or \
        catalogue.body["total"] > 50
    context = get("/api/worlds/world_r1/settlement-context", settlement=town["id"],
                  region=f"{rid}:standard")
    assert context.status == 200, context.body
    evidence = context.body["context"]["evidence"]
    assert evidence["refined_ground"]["child_map_id"] == rid
    assert evidence["grid_cell_km"]["north_south"] < 1.0
    # The region's figure, grown by its crossroads in the region's build
    # (world/settlement_population.py grow_region_places): the plan opens at it and
    # never grows it again.
    assert context.body["recipe"]["settlement"]["population"] == town["population"]
    assert context.body["context"]["crossroads"] == town["crossroads"]
    assert town["population"] >= town["ground_population"]
    assert "Region map ground" in context.body["context"]["scope"]
    assert get("/api/worlds/world_r1/settlement-context", settlement="rt999",
               region=rid).status == 400
    # The town's biome is the region's own, read at its cell, and decides
    # the Studio's landscape (a -2.6 °C region town once opened "temperate").
    site = rgz.settlement_ground(str(world), rid, "standard", town["id"])
    assert isinstance(site["biome_id"], int)
    from world.biomes import BIOME_NAMES
    assert evidence["biome"] == BIOME_NAMES[site["biome_id"]]
    if evidence["temp_annual"] < 0:
        assert context.body["recipe"]["settlement"]["biome"] in ("tundra", "desert")


def _unruled_region_world(root, brief, choices=None):
    """The R1 test world with no realm anywhere, made a region world of
    ``brief`` and Create's ``choices`` on its region."""
    from world.manifest import update_manifest
    from world.region_worlds import MANIFEST_KEY, clean_size, host_record, record_choice
    world, rid = _settled_world(root)
    _no_realms(world)
    size = clean_size({"width": EXTENT["width"], "height": EXTENT["height"], "unit": "km"})
    update_manifest(str(world), {MANIFEST_KEY: host_record(size, "standard", brief, "auto",
                                                           choices)})
    record_choice(str(world), rid, EXTENT["lat"], EXTENT["lon"], size, "standard")
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    return world, rid


def _no_realms(world):
    path = world / "world_data.npz"
    with np.load(path) as saved:
        arrays = {name: saved[name] for name in saved.files}
    arrays["realm"] = np.full(arrays["realm"].shape, -1, dtype=arrays["realm"].dtype)
    np.savez_compressed(path, **arrays)


def test_a_region_world_no_realm_covers_is_crowned(tmp_path, small_levels):  # noqa: F811
    """A tester's "cold coastal kingdom" had 14 earls' shires, no king and a
    largest town of 664: a region world no realm of its planet covers is
    made one realm, of the kind its brief names, its largest town ranked up
    as its capital, its divisions the realm's."""
    world, rid = _unruled_region_world(tmp_path, "a cold coastal kingdom of fjords")
    record = rp.build(str(world), rid, "standard")
    ruler = record["ruler"]
    assert ruler and ruler["crowned"] and ruler["kind"] == "kingdom" and ruler["from_brief"]
    assert ruler["name"].startswith("Kingdom of ") and ruler["ruler"]["title"] == "King"
    assert record["realms"] == [ruler]
    capitals = [p for p in record["places"] if p["class"] == "capital"]
    assert len(capitals) == 1 and capitals[0]["crowned"]
    capital = capitals[0]
    assert ruler["capital"] == capital["id"] and ruler["capital_name"] == capital["name"]
    towns = [p["population"] for p in record["places"] if p["class"] == "town"]
    assert capital["population"] >= rp.CROWN_CAPITAL_TIMES * max(towns, default=0)
    assert capital["population"] >= min(2500, rp.CROWN_CAPITAL_SHARE * record["measured"]["people"])
    # The divisions and places are the realm's; the map is named for it.
    assert record["divisions"] and all(d["realm"]["name"] == ruler["name"]
                                       for d in record["divisions"])
    assert all(p["realm"]["name"] == ruler["name"] for p in record["places"])
    named = [lbl.get("id") for lbl in record["labels"]["labels"]] + list(record["labels"]["dropped"])
    assert "realm-crown" in named
    card = rgz.dossier(str(world), rid, "realm-crown")
    assert card["data"]["capital"] == capital["name"] and card["data"]["kind"] == "kingdom"
    # Settled again from nothing: the same capital and the same realm.
    os.remove(rp.peoples_path(str(world), rid, "standard"))
    rp._CACHE.clear()
    again = rp.build(str(world), rid, "standard")
    assert again["ruler"]["name"] == ruler["name"]
    assert again["ruler"]["capital"] == capital["id"]


def test_the_brief_names_the_crowned_realms_kind(tmp_path, small_levels):  # noqa: F811
    assert rp.polity_of("the free cities of the salt coast", 80.0) == ("free_cities", True)
    assert rp.polity_of("a grand duchy under a duchy's law", 80.0) == ("grand_duchy", True)
    assert rp.polity_of("a quiet republic", 1000.0) == ("republic", True)
    assert rp.polity_of("pine forest and fjords", 80.0) == ("county", False)
    assert rp.polity_of("pine forest and fjords", 400.0) == ("kingdom", False)
    assert rp.polity_of("", 2000.0) == ("empire", False)
    world, rid = _unruled_region_world(tmp_path, "a windswept duchy of fells")
    record = rp.build(str(world), rid, "standard")
    assert record["ruler"]["kind"] == "duchy"
    assert record["ruler"]["name"].startswith("Duchy of ")
    assert record["ruler"]["ruler"]["title"] == "Duke"


def test_the_polity_choice_names_the_crowned_realm_or_leaves_it_wild(  # noqa: F811
        tmp_path, small_levels):
    """Create's Polity menu wins over the brief's words, and None/wild
    crowns no realm at all."""
    from world.manifest import load_manifest, update_manifest
    from world.region_worlds import MANIFEST_KEY
    assert rp.polity_of("a kingdom of fells", 80.0, "tribes") == ("tribes", True)
    assert rp.polity_of("", 80.0, "free_cities") == ("free_cities", True)
    world, rid = _unruled_region_world(tmp_path, "a kingdom of fells", {"polity": "tribes"})
    record = rp.build(str(world), rid, "standard")
    assert record["ruler"]["kind"] == "tribes" and record["ruler"]["from_brief"]
    assert record["ruler"]["name"].startswith("Tribes of ")
    assert record["ruler"]["ruler"]["title"] == "High Chief"
    kept = dict(load_manifest(str(world))[MANIFEST_KEY], choices={"polity": "wild"})
    update_manifest(str(world), {MANIFEST_KEY: kept})
    os.remove(rp.peoples_path(str(world), rid, "standard"))
    rp._CACHE.clear()
    wild = rp.build(str(world), rid, "standard")
    assert wild["ruler"] is None and wild["realms"] == []
    assert not any(p["class"] == "capital" for p in wild["places"])


def test_a_region_map_on_wild_land_of_an_ordinary_world_is_not_crowned(  # noqa: F811
        tmp_path, small_levels):
    world, rid = _settled_world(tmp_path)
    _no_realms(world)
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    record = rp.build(str(world), rid, "standard")
    assert record["ruler"] is None and record["realms"] == []
    assert not any(p["class"] == "capital" for p in record["places"])


def _wild_region_world(root):
    """The R1 test world, its realm and its town over the region kept, made
    a region world Create's Polity menu left None/wild."""
    from world.manifest import update_manifest
    from world.region_worlds import MANIFEST_KEY, clean_size, host_record, record_choice
    world, rid = _settled_world(root)
    size = clean_size({"width": EXTENT["width"], "height": EXTENT["height"], "unit": "km"})
    update_manifest(str(world), {MANIFEST_KEY: host_record(size, "standard", "", "auto",
                                                           {"polity": "wild"})})
    record_choice(str(world), rid, EXTENT["lat"], EXTENT["lon"], size, "standard")
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    return world, rid


def test_a_wild_region_is_wild_land_though_a_realm_of_its_planet_covers_it(  # noqa: F811
        tmp_path, small_levels):
    """None/wild once skipped only the region's own crown: the planet's
    realm still ruled it and the planet's town still stood in it. Now no
    realm rules it, nothing divides it, none of the planet's towns stand in
    it, and its few hamlets are joined by tracks alone."""
    from world.manifest import load_manifest, update_manifest
    from world.region_worlds import MANIFEST_KEY, region_facts
    world, rid = _wild_region_world(tmp_path / "wild")
    with np.load(world / "world_data.npz") as saved:
        assert (saved["realm"] >= 0).any()
    planet = {k: v for k, v in _hashes(world).items() if not k.startswith("regions")}
    record = rp.build(str(world), rid, "standard")
    assert record["wild"] is True
    assert record["ruler"] is None and record["realms"] == []
    assert record["divisions"] == [] and record["measured"]["divisions"] == 0
    assert record["places"] and {p["class"] for p in record["places"]} == {"hamlet"}
    assert not any(p["from_world"] for p in record["places"])
    assert all(p["realm"] is None and p["division"] is None and p["lord"] is None
               for p in record["places"])
    assert {road["rank"] for road in record["roads"]} <= {"track"}
    assert record["measured"]["people"] == sum(p["population"] for p in record["places"])
    titles = [lbl for lbl in record["labels"]["labels"] if lbl.get("kind") == "realm"]
    assert all(lbl.get("feature") == f"region-{rid}" for lbl in titles)
    facts = region_facts(str(world), rid, "standard")
    assert facts["wild"] is True and facts["realm"] is None and facts["capital"] is None
    assert facts["divisions"]["count"] == 0 and set(facts["places"]) == {"hamlet"}
    # Only the region's own peoples changed: the planet under it did not.
    assert {k: v for k, v in _hashes(world).items() if k in planet} == planet
    # Settled, not wild, the planet's realm rules it and its town stands.
    settled_world, _rid = _settled_world(tmp_path / "settled")
    settled = rp.build(str(settled_world), rid, "standard")
    assert settled["realms"] and "wild" not in settled
    assert any(p["from_world"] for p in settled["places"])
    assert len(record["places"]) < sum(1 for p in settled["places"] if p["class"] == "hamlet")
    # Chosen a kingdom again, it is a settled land once more.
    kept = dict(load_manifest(str(world))[MANIFEST_KEY], choices={"polity": "kingdom"})
    update_manifest(str(world), {MANIFEST_KEY: kept})
    rp._CACHE.clear()
    again = rp.build(str(world), rid, "standard")
    assert "wild" not in again and again["realms"] and again["divisions"]
    assert again["measured"]["places_by_class"].get("town", 0) >= 10
    assert any(p["from_world"] for p in again["places"])


def test_an_edits_reach_is_told_only_when_its_height_edits_alone_changed(tmp_path):
    """region_peoples.edit_reach: a stroke reaches its brush and a margin; a
    brush painted on the World map one world cell more; anything else that
    changed since the settling means the reach cannot be told."""
    world = tmp_path
    (world / "world_config.json").write_text(json.dumps({"seed": 3}))
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    previous = {"world_edits": rp._world_edits(str(world))}
    stroke = {"id": "edit_region_a", "mode": "fold", "radius_km": 4.0,
              "path": [{"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 0.5}]}
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [stroke]}))
    reach = rp.edit_reach(str(world), previous, 6371.0, coarse_km=50.0)
    km = 6371.0 * np.pi / 180.0
    lat = np.array([0.0, 4.0 / km + 0.01, 0.0, 20.0 / km])
    lon = np.array([0.25, 0.25, 0.5 + 8.0 / km, 0.25])
    assert reach(lat, lon).tolist() == [True, True, True, False]
    brush = {"id": "edit_world_b", "mode": "delta", "lat": 0.0, "lon": 0.0, "radius_km": 10.0}
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [brush]}))
    reach = rp.edit_reach(str(world), previous, 6371.0, coarse_km=50.0)
    assert reach(np.array([0.0, 0.0]), np.array([60.0 / km, 70.0 / km])).tolist() == [True, False]
    # Another kind of edit, an edit taken back, a setting: not told.
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [brush],
                                                      "feature_removals": [{"id": "x"}]}))
    assert rp.edit_reach(str(world), previous, 6371.0) is None
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [stroke, brush]}))
    taken_back = {"world_edits": rp._world_edits(str(world))}
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [brush]}))
    assert rp.edit_reach(str(world), taken_back, 6371.0) is None
    (world / "world_config.json").write_text(json.dumps({"seed": 4}))
    assert rp.edit_reach(str(world), previous, 6371.0) is None
    assert rp.edit_reach(str(world), {}, 6371.0) is None
