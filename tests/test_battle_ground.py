"""A battle map laid out from the world place its scene is linked to."""
import pytest

from world import battle_ground, map_objects, scene_projects as scenes


def cell(biome="Temperate broadleaf forest", canopy=.8, slope=.004, rockiness=.1, river=False,
         width=0.0, lake=False, water=False, tier=None):
    return {
        "surface": {"kind": "water" if water else "land", "terrain_slope_m_m": slope},
        "ecology": {"biome": biome, "canopy_fraction": canopy, "wetland": None, "dunes": None},
        "hydrology": {"river": river, "bankfull_width_m": width, "lake": lake},
        "surface_geology": {"rockiness": rockiness, "rock": "Granite"},
        "climate": {"temperature_coldest_c": 2.0},
        "civilization": {"settlement": {"tier": tier} if tier else None},
    }


def objects_of(result):
    rows = [{**map_objects.DEFAULT, "id": f"o{i}", **row} for i, row in enumerate(result["objects"])]
    map_objects.clean_objects(rows)  # every object is one the editor accepts
    return result["objects"]


def test_a_river_town_in_the_forest_has_its_river_bridge_road_houses_and_trees():
    ground = battle_ground.summary(cell(river=True, width=40, tier="Town"), {"name": "Ahihara", "category": "settlements"})
    result = battle_ground.layout(ground, "seed")
    rows = objects_of(result)
    names = [row["name"] for row in rows if "name" in row]
    assert "River" in names and "Bridge" in names and "Road" in names and "Ford stone" not in names
    assert sum(row["kind"] == "house_roof" for row in rows) >= 4
    assert sum(row["kind"] == "tree_canopy" for row in rows) >= 18
    assert result["background"] == battle_ground.GROUND["forest"]
    keys = [row["key"] for row in result["reading"]]
    assert "a river about {width} m wide" in keys and "houses along the road" in keys
    # The middle of the sheet stays open for the fight.
    assert not any(row["kind"] == "tree_canopy" and abs(row["x"] - 50) < 9 and abs(row["y"] - 50) < 9 for row in rows)
    assert battle_ground.layout(ground, "seed") == result  # the same place always gives the same map


def test_wild_ground_reads_as_its_biome():
    desert = battle_ground.layout(battle_ground.summary(cell("Hot desert", canopy=.01, rockiness=.6, slope=.06),
                                                        {"category": "caves"}), "a")
    kinds = {row.get("name") for row in objects_of(desert)}
    assert {"Dune", "Boulder", "Cave mouth", "Ridge edge"} <= kinds and "Road" not in kinds
    assert desert["background"] == battle_ground.GROUND["sand"]
    taiga = objects_of(battle_ground.layout(battle_ground.summary(cell("Boreal forest (taiga)", canopy=.6), {}), "b"))
    assert any(row["kind"] == "pine_canopy" for row in taiga)
    river = objects_of(battle_ground.layout(battle_ground.summary(cell(canopy=.2, river=True, width=5), {}), "c"))
    assert sum(row.get("name") == "Ford stone" for row in river) == 3
    sea = battle_ground.layout(battle_ground.summary(cell(water=True, canopy=0), {"category": "sea_vents"}), "d")
    assert sea["objects"] == [] and sea["background"] == battle_ground.GROUND["sea"]
    shore = objects_of(battle_ground.layout(battle_ground.summary(cell(water=True, canopy=0), {"category": "ports"}), "e"))
    assert {"Shore", "Beach", "Road"} <= {row.get("name") for row in shore}


def test_an_unlinked_scene_is_told_to_link_a_place(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, "data_root", lambda: str(tmp_path))
    identifier = scenes.create("Ford")["id"]
    with pytest.raises(ValueError, match="Link this scene to a place"):
        battle_ground.read(identifier)


def test_a_season_lays_snow_ice_mud_or_turning_leaves():
    cold = dict(cell(river=True, width=10), climate={"temperature_coldest_c": -12.0, "temperature_warmest_c": 18.0})
    ground = battle_ground.summary(cold, {})
    winter = battle_ground.layout(ground, "s", "winter")
    names = [row.get("name") for row in objects_of(winter)]
    assert "Frozen river" in names and "River" not in names and "Snow drift" in names and "Bare tree" in names
    assert winter["background"] != battle_ground.layout(ground, "s", "summer")["background"]
    autumn = objects_of(battle_ground.layout(ground, "s", "autumn"))
    assert {row["fill"] for row in autumn if row["kind"] == "tree_canopy"} == {"#b5763a"}
    spring = battle_ground.layout(ground, "s", "spring")
    assert "Mud" in {row.get("name") for row in objects_of(spring)}
    assert "spring mud" in [row["key"] for row in spring["reading"]]
    mild = battle_ground.layout(battle_ground.summary(cell(), {}), "s", "winter")
    assert "a mild winter: no snow lies here" in [row["key"] for row in mild["reading"]]
    with pytest.raises(ValueError):
        battle_ground.layout(ground, "s", "monsoon")


def test_a_region_maps_finer_cell_overrides_the_world_cell():
    ground = battle_ground.summary(cell("Temperate grassland", canopy=.05), {})
    fine = {"land": True, "cell_km": 0.42, "biome": "Boreal forest (taiga)", "canopy": .7, "rock": "Basalt",
            "coldest_c": -15.0, "warmest_c": 16.0, "precipitation_mm": 700.0}
    refined = battle_ground.refine(ground, fine)
    assert (refined["family"], refined["canopy"], refined["rock"], refined["coldest_c"]) == ("forest", .7, "Basalt", -15.0)
    result = battle_ground.layout(refined, "r")
    assert "read from the region map's {size} km cells" in [row["key"] for row in result["reading"]]
    assert any(row["kind"] == "pine_canopy" for row in objects_of(result))
    assert battle_ground.refine(ground, {"land": False}) is ground
    assert battle_ground.refine(ground, None) is ground


def test_the_finest_region_map_covering_the_place_is_read_whichever_region_it_is(monkeypatch, tmp_path):
    """Not only a region world's home region: any region map built in the
    world that covers the place, the finest first."""
    from world import region_views

    class Frame:
        def __init__(self, west, east):
            self.west, self.east = west, east

        def fractions(self, lat, lon):
            return (lon - self.west) / (self.east - self.west), 0.5

    frames = {"home": Frame(0, 10), "coast": Frame(20, 30), "valley": Frame(22, 24)}
    sizes = {("home", "standard"): 2.0, ("coast", "standard"): 1.0, ("valley", "high"): 0.25}
    monkeypatch.setattr(battle_ground, "_built_regions", lambda _folder: list(sizes))
    monkeypatch.setattr(region_views, "_plan", lambda _folder, rid, _level: (
        {"steps": [type("Step", (), {"frame": frames[rid]})()]}, {}))
    monkeypatch.setattr(region_views, "read_cell", lambda _folder, rid, level, fx, fy: {
        "region": rid, "land": True, "cell_km": sizes[(rid, level)]})
    assert battle_ground._finer(tmp_path, 0, 23)["region"] == "valley"
    assert battle_ground._finer(tmp_path, 0, 27)["region"] == "coast"
    assert battle_ground._finer(tmp_path, 0, 5)["region"] == "home"
    assert battle_ground._finer(tmp_path, 0, 15) is None
    monkeypatch.undo()
    assert battle_ground._built_regions(tmp_path) == []


def test_the_inside_of_a_cave_follows_its_rock():
    rocks = (("limestone", "Limestone"), ("basalt", "Basalt"), ("granite", "Granite"), ("", ""))
    kinds = [battle_ground.cave(key, name)["kind"] for key, name in rocks]
    assert kinds == ["karst", "lava-tube", "fissure", "fissure"]
    reading = battle_ground.cave("chalk", "Chalk")["reading"][0]
    assert reading["values"]["rock"] == "chalk" and "limestone cave" in reading["key"]


def test_a_campaign_makes_a_battle_map_where_its_party_stands(tmp_path, monkeypatch):
    from world import campaign as campaigns, cell_inspector, map_documents, scene_links
    world = tmp_path / "worlds" / "w1"
    world.mkdir(parents=True)
    monkeypatch.setattr(scenes, "data_root", lambda: str(tmp_path))
    monkeypatch.setattr(scene_links, "world", lambda _id: (world, {"id": "w1"}))
    monkeypatch.setattr(scene_links, "choose", lambda _command: None)
    monkeypatch.setattr(campaigns, "town_near", lambda *_: {"name": "Arn", "id": "cities:1", "km": 3.0})
    monkeypatch.setattr(battle_ground, "_finer", lambda *_: None)
    seen = []
    monkeypatch.setattr(cell_inspector, "inspect_world_cell",
                        lambda _dir, lat, lon: seen.append((lat, lon)) or cell(canopy=.7))
    campaigns.update_campaigns(str(world), {"action": "create", "name": "Road"})
    with pytest.raises(ValueError, match="Place a party token"):
        battle_ground.make_for_campaign("w1", None)
    campaigns.update_campaigns(str(world), {"action": "save_token", "token": {
        "name": "The party", "kind": "party", "lat": -20, "lon": 30}})
    # Midwinter in the north is midsummer where the party stands, south.
    campaigns.update_campaigns(str(world), {"action": "set_clock", "start_day_of_year": 280})
    made = battle_ground.make_for_campaign("w1", None)
    assert seen == [(-20.0, 30.0)] and made["place"] == "Arn"
    north = battle_ground.campaign_season(str(world), {"clock": {"start_day_of_year": 280, "day": 0}}, 20)
    assert made["season"] == battle_ground.SEASONS[(battle_ground.SEASONS.index(north) + 2) % 4]
    assert made["scene"]["name"] == "Battle map near Arn"
    saved = map_documents.read_document(scenes.resolve(made["scene"]["id"]), "composition")
    appearance = saved["settings"]["appearance"]
    assert appearance["scene"]["background"] == battle_ground.GROUND["forest"]
    assert any(item["name"] == "Oak" or "canopy" in item["kind"] for item in appearance["objects"])


def test_a_battle_map_opens_with_the_campaign_s_party_at_its_middle(tmp_path, monkeypatch):
    """"Make a battle map here" laid out the ground and left the table empty:
    the party now stands at the map's middle, the table linked to the
    campaign it was made for."""
    from world import campaign as campaigns, cell_inspector, scene_links, tabletop
    world = tmp_path / "worlds" / "w1"
    world.mkdir(parents=True)
    created = 1794480000.0
    link = scene_links.clean({"world_id": "w1", "world_created_at": created,
                              "world_revision": "r1", "world_name": "W"})
    monkeypatch.setattr(scenes, "data_root", lambda: str(tmp_path))
    monkeypatch.setattr(scene_links, "world", lambda _id: (world, {"id": "w1", "created_at": created}))
    monkeypatch.setattr(scene_links, "choose", lambda _command: dict(link))
    monkeypatch.setattr(scene_links, "describe",
                        lambda item: {"status": "linked", "link": item["link"], "message": ""})
    monkeypatch.setattr(campaigns, "town_near", lambda *_: None)
    monkeypatch.setattr(battle_ground, "_finer", lambda *_: None)
    monkeypatch.setattr(cell_inspector, "inspect_world_cell", lambda *_: cell())
    campaigns.update_campaigns(str(world), {"action": "create", "name": "Road"})
    for name, shown in (("Ana", True), ("Bo", False)):
        campaigns.update_campaigns(str(world), {"action": "save_token", "token": {
            "name": name, "kind": "party", "lat": 10, "lon": 20, "player_visible": shown}})
    made = battle_ground.make_for_campaign("w1", None)
    assert made["party_tokens"] == 2
    state = tabletop.read(made["scene"]["id"])["state"]
    party = [row for row in state["tokens"] if row["kind"] == "party"]
    assert sorted(row["name"] for row in party) == ["Ana", "Bo"]
    # The players see on the battle map whom they see on the campaign map.
    assert {row["name"]: row["visible"] for row in party} == {"Ana": True, "Bo": False}
    assert all(abs(row["x"] - 50) < 8 and abs(row["y"] - 50) < 8 for row in party)
    assert state["campaign"] == campaigns.load_campaigns(str(world))["active_id"]
