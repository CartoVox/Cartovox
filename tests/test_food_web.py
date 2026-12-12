"""A biome's food web, the what-if check, and the cuisine sheet read from the world
(world/food_web.py, world/foodways.py)."""
import json

import numpy as np
import pytest

from world import bestiary, food_web, foodways
from world.ui_text import say


@pytest.fixture
def world(tmp_path):
    """Mild broadleaf forest over the east, open sea to the west; one realm
    with one market town on the forest's coast."""
    height, width = 45, 90
    lat = 90.0 - (np.arange(height) + 0.5) * 4.0
    lon = -180.0 + (np.arange(width) + 0.5) * 4.0
    lon2, lat2 = np.meshgrid(lon, lat)
    land = (lon2 > 0) & (np.abs(lat2) < 60)
    temp = np.where(land, 11.0, 14.0).astype(np.float32)
    biome = np.where(land, 12, 0)
    from world.lithology import INDEX
    rock = np.where(land, INDEX["granite"], 0).astype(np.int16)
    rock[:, 60:70] = np.where(land[:, 60:70], INDEX["slate"], 0)
    np.savez(tmp_path / "world_data.npz", elevation=np.where(land, 300.0, -3000.0), land=land,
             temp_annual=temp, temp_warmest=temp + 8, temp_coldest=temp - 9,
             precip_annual=np.where(land, 1000.0, 0.0), canopy=np.where(land, .7, 0.0),
             is_river=np.zeros_like(land), lake=np.zeros_like(land), biome_id=biome,
             realm=np.where(land, 0, -1).astype(np.int16), lithology_id=rock,
             rock_family_id=np.zeros_like(rock), surface_cover_id=np.zeros_like(rock),
             present_ice_cover=np.zeros_like(land), farming_origin=np.where(land, 0, -1).astype(np.int16))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    town = {"row": 20, "col": 50, "lat": float(lat[20]), "lon": float(lon[50]), "name": "Oakhold",
            "biome": "Temperate broadleaf forest", "port": True}
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": {"realms": {"C1": "Greenvale"}, "cities": {"C1": "Oakhold"}}, "cradles": [town]}))
    (tmp_path / "world_lore.json").write_text(json.dumps({
        "realms": [{"id": "realm_1", "name": "Greenvale", "provenance": {"realm_owner_id": 0}}],
        "markets": [{"id": "market_C1", "name": "Oakhold", "realm_id": "realm_1", "settlement": "C1", "towns": [],
                     "supply": {"grain": 3, "livestock": 3, "dairy": 2, "wool": 2, "beer": 2, "textiles": 2},
                     "goods_evidence": {
                         "grain": [{"settlement": "C1", "weight": 3, "basis": {"species": "wheat"}}],
                         "livestock": [{"settlement": "C1", "weight": 3, "basis": {"species": "pig"}}],
                         "dairy": [{"settlement": "C1", "weight": 2, "basis": {"species": "cattle"}}],
                         "wool": [{"settlement": "C1", "weight": 2, "basis": {"species": "sheep"}}],
                         "beer": [{"settlement": "C1", "weight": 2, "basis": {"species": "barley"}}]},
                     "buys": [{"good": "pepper", "label": "pepper", "word": "rare", "from_name": "Spice Port"},
                              {"good": "grain", "label": "grain", "word": "fair", "from_name": "Elsewhere"}]}]}))
    (tmp_path / "domestication.json").write_text(json.dumps({"centres": [
        {"id": "cradle_00", "founder_crops": ["winter_cereal", "pulse", "fibre"]}]}))
    return tmp_path


def test_a_forest_web_holds_its_wild_species_and_who_eats_whom(world):
    web = food_web.web(str(world), 12)
    nodes = {row["id"]: row for row in web["nodes"]}
    assert {"ground_cover", "deer", "wolf", "oak"} <= nodes.keys()
    assert "wheat" not in nodes and "cattle" not in nodes  # farmed, not wild
    assert nodes["oak"]["level"] == "producer" and nodes["wolf"]["level"] == "predator"
    assert nodes["oak"]["layer"] == 0 and nodes["wolf"]["layer"] > nodes["deer"]["layer"]
    links = {(row["source"], row["target"]) for row in web["links"]}
    assert ("wolf", "deer") in links and ("deer", "ground_cover") in links
    assert all(row["origin"] == "assumed" for row in web["links"])
    assert web == food_web.web(str(world), 12)  # the same world reads the same web
    sea = food_web.web(str(world), 0)
    assert sea["sea"] and any(row["id"] == "plankton" for row in sea["nodes"])
    with pytest.raises(KeyError):
        food_web.web(str(world), 20)


def test_losing_the_hunter_releases_its_prey_and_their_food_pays(world):
    result = food_web.cascade(str(world), 12, "wolf", "remove")
    effects = {row["id"]: row for row in result["changes"]}
    assert effects["wolf"]["effect"] == "gone" and result["estimate"]
    assert effects["deer"]["score"] > 0.12
    assert any(row["score"] < 0 for key, row in effects.items() if key != "wolf")
    assert any("Wolves" in str(reason) for reason in effects["deer"]["why"])
    assert result == food_web.cascade(str(world), 12, "wolf", "remove")
    # A plant-eater whose only food goes falls with it.
    grass = {row["id"]: row for row in food_web.cascade(str(world), 12, "ground_cover")["changes"]}
    assert grass["rabbit"]["score"] < -0.35


def test_an_arrival_needs_something_to_eat(world):
    at_sea = food_web.cascade(str(world), 0, "snow_leopard", "introduce")
    assert at_sea["establishes"] is False and not at_sea["changes"]
    arrival = food_web.cascade(str(world), 12, "snow_leopard", "introduce")
    assert arrival["establishes"] and arrival["changes"][0]["effect"] == "arrives"
    hunted = {row["id"]: row["score"] for row in arrival["changes"]}
    assert min(hunted.get(key, 0) for key in ("deer", "rabbit", "elk")) < 0  # more hunters, fewer prey
    candidates = {row["id"] for row in food_web.candidates(str(world), 12)}
    assert "snow_leopard" in candidates and "deer" not in candidates
    assert "cod" not in candidates  # a sea species is no candidate for a forest


def test_the_authors_links_cuts_and_roles_change_the_web_and_are_kept(world):
    saved = food_web.update(str(world), {"revision": 0, "action": "link", "source": "bear",
                                         "target": "rabbit", "relation": "eats"})
    saved = food_web.update(str(world), {"revision": saved["revision"], "action": "cut",
                                         "source": "wolf", "target": "deer"})
    saved = food_web.update(str(world), {"revision": saved["revision"], "action": "role",
                                         "source": "rat", "level": "predator"})
    web = food_web.web(str(world), 12)
    links = {(row["source"], row["target"]): row["origin"] for row in web["links"]}
    assert links.get(("bear", "rabbit")) == "authored"
    assert ("wolf", "deer") not in links and {"source": "wolf", "target": "deer"} in web["cut"]
    assert next(row for row in web["nodes"] if row["id"] == "rat")["level"] == "predator"
    with pytest.raises(food_web.Conflict):
        food_web.update(str(world), {"revision": 0, "action": "restore", "source": "wolf", "target": "deer"})
    with pytest.raises(ValueError):
        food_web.update(str(world), {"revision": saved["revision"], "action": "link", "source": "wolf",
                                     "target": "nothing_at_all"})
    food_web.update(str(world), {"revision": saved["revision"], "action": "restore", "source": "wolf",
                                 "target": "deer"})
    assert ("wolf", "deer") in {(row["source"], row["target"]) for row in food_web.web(str(world), 12)["links"]}


def test_author_species_and_creatures_join_the_web(world):
    config = json.loads((world / "world_config.json").read_text())
    config["custom_species"] = [{"id": "author_moss_hare", "name": "Moss hare", "kind": "animal", "domain": "land",
                                 "envelope": {}, "links": [{"relation": "eats", "target": "oak"}]}]
    (world / "world_config.json").write_text(json.dumps(config))
    bestiary.update(str(world), {"revision": 0, "action": "save",
                                 "creature": {"id": "aaaaaaaa", "name": "Wood wyrm", "danger": 4}})
    web = food_web.web(str(world), 12)
    nodes = {row["id"]: row for row in web["nodes"]}
    assert nodes["author_moss_hare"]["level"] == "herbivore" and nodes["author_moss_hare"]["origin"] == "author"
    assert nodes["creature:aaaaaaaa"]["level"] == "predator"
    links = {(row["source"], row["target"]): row["origin"] for row in web["links"]}
    assert links[("author_moss_hare", "oak")] == "species"
    assert any(source == "creature:aaaaaaaa" for source, _target in links)


def test_a_realms_cuisine_sheet_reads_only_the_world(world):
    sheet = foodways.sheet(str(world), "realms:C1")
    groups = {group["id"]: group for group in sheet["groups"]}
    staples = groups["staples"]["rows"]
    assert staples[0]["label"] == "grain" and "Wheat" in staples[0]["detail"]
    fats = {str(row["label"]) for row in groups["fats"]["rows"]}
    assert {"butter", "lard", "tallow"} <= fats
    stone = [row for row in groups["building"]["rows"] if row["source"] == "rock"]
    assert [str(row["label"]) for row in stone] == ["Granite", "Slate"]
    trade = [str(row["label"]) for row in groups["trade"]["rows"]]
    assert trade == ["pepper"]  # grain is made at home, so it is not an import
    assert "winter grains" in str(groups["farming"]["rows"][0]["label"])
    assert any("wild" == row["source"] for row in groups["protein"]["rows"])  # deer, hunted
    assert any(str(line).startswith("A meal is built on grain") for line in sheet["table"])
    text = foodways.markdown(sheet)
    assert text.startswith("# Cuisine and material culture: Greenvale") and "pepper — from Spice Port, rare" in text
    german = foodways.markdown(sheet, "de")
    assert "Küche und Sachkultur" in german
    assert foodways.pdf(sheet)[:4] == b"%PDF"
    town = foodways.sheet(str(world), "cities:C1")
    assert town["kind"] == "settlement" and town["groups"]
    with pytest.raises(KeyError):
        foodways.sheet(str(world), "realms:C9")


def test_the_dossiers_carry_the_sheet_and_the_bible_binds_it(world):
    from world.gazetteer import build_gazetteer_entry
    dossier = build_gazetteer_entry(str(world), "realms:C1")
    section = next(row for row in dossier["sections"] if row and row["id"] == "foodways")
    labels = [fact["label"] for fact in section["facts"]]
    assert "Staple foods" in labels and section["paragraphs"]
    rows = foodways.bible_rows(str(world))
    assert rows and rows[0][0] == "Greenvale" and "*" not in rows[0][1]
    assert say(rows[0][1], "en") == rows[0][1]


def test_dossier_reads_only_food_species_and_keeps_the_same_ranges(world, monkeypatch):
    from world import species_ranges
    from world.gazetteer import _World

    seen = []
    original = species_ranges._range_field

    def measure(habitat, study, row, **kw):
        seen.append(row["id"])
        return original(habitat, study, row, **kw)

    monkeypatch.setattr(species_ranges, "_range_field", measure)
    realm = foodways.realm_ground(_World(str(world)), "C1")
    town = foodways.town_ground(_World(str(world)), "C1")
    wanted = {key for group in foodways.WILD.values() for key in group}
    assert seen and set(seen) <= wanted and len(seen) == len(set(seen))
    full = food_web.presence(str(world))
    assert set(full.ids) - wanted
    assert realm.wild == {k: full.in_realm(k, 0) for k in wanted if full.in_realm(k, 0) >= foodways.WILD_SHARE}
    assert town.wild == {k: 1.0 for k in wanted if full.at_town(k, "C1")}
