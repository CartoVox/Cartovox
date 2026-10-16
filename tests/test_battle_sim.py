"""The battle simulator: a seeded, explainable model whose every modifier
pushes the way it says, and a campaign battle log whose applied losses are
undone exactly and whose stale changes are refused."""
import json
import statistics

import pytest

from world import battle_sim, campaign as campaigns, campaign_battles, regiments
from world.manifest import atomic_write_json

FORD = (18.75, -71.25)    # the fixture's river (column 14), on open grassland
LAND = (18.75, -63.75)    # the same row one cell east: no river
SEA = (78.75, 0.0)        # open ocean


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from tests.professionalization_world import build_professionalization_world
    folder = build_professionalization_world(tmp_path_factory.mktemp("battle"))
    lore = json.loads((folder / "world_lore.json").read_text())
    summary = json.loads((folder / "world_summary.json").read_text())
    lore["regiments"] = regiments.generated(lore, summary, {"realm_0": ["C1"], "realm_1": ["s1"]})
    atomic_write_json(str(folder / "world_lore.json"), lore)
    return str(folder)


@pytest.fixture
def table(world, tmp_path):
    """A fresh campaign in a copy of the world's campaign file."""
    import shutil
    folder = tmp_path / "world"
    shutil.copytree(world, folder)
    (folder / "campaigns.json").unlink(missing_ok=True)
    campaigns.update_campaigns(str(folder), {"action": "create", "name": "War of the Ford"})
    return str(folder)


def active(world):
    data = campaigns.load_campaigns(world)
    return next(row for row in data["campaigns"] if row["id"] == data["active_id"]), data


def army(name, role="attack", quality="regular", side_id=None, **units):
    return {"id": side_id or name.lower(), "name": name, "role": role,
            "contingents": [{"id": f"{name}-k", "quality": quality,
                             "units": {key: units.get(key, 0) for key in battle_sim.ARMY_UNITS}}]}


def fleet(name, role="attack", **units):
    return {"id": name.lower(), "name": name, "role": role,
            "contingents": [{"id": f"{name}-k", "quality": "regular",
                             "units": {key: units.get(key, 0) for key in battle_sim.FLEET_UNITS}}]}


OPEN = {"at_sea": False, "ground": "flat", "cover": "open", "river": None, "label": "open ground"}


def lost(result, side):
    return next(row for row in result["sides"] if row["side"] == side)["lost_share"]


def mean_lost(sides, place, weather, options, side, seeds=range(1, 31)):
    return statistics.mean(lost(battle_sim.resolve(sides, place, weather, options, seed), side) for seed in seeds)


EVEN = [army("Red", infantry=1000, archers=300, cavalry=200),
        army("Blue", role="defend", infantry=1000, archers=300, cavalry=200)]


def test_the_same_inputs_and_seed_give_the_same_battle_and_a_new_seed_another():
    first = battle_sim.resolve(EVEN, OPEN, {"condition": "clear"}, {}, 7)
    again = battle_sim.resolve(EVEN, OPEN, {"condition": "clear"}, {}, 7)
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)
    others = [battle_sim.resolve(EVEN, OPEN, {"condition": "clear"}, {}, seed) for seed in range(8, 14)]
    assert any(json.dumps(row["rounds"]) != json.dumps(first["rounds"]) for row in others)


@pytest.mark.parametrize("place, weather, options, arm, side, expect", [
    ({**OPEN, "cover": "open"}, {}, {}, "cavalry", "red", ">"),
    ({**OPEN, "cover": "forest"}, {}, {}, "cavalry", "red", "<"),
    ({**OPEN, "cover": "forest"}, {}, {}, "archers", "red", "<"),
    ({**OPEN, "cover": "marsh"}, {}, {}, "cavalry", "red", "<"),
    (OPEN, {"condition": "rain"}, {}, "archers", "red", "<"),
    (OPEN, {"condition": "storm"}, {}, "archers", "red", "<"),
    (OPEN, {"condition": "snow"}, {}, "cavalry", "red", "<"),
    (OPEN, {"condition": "fog"}, {}, "archers", "red", "<"),
    (OPEN, {"condition": "clear", "wind_ms": 15.0}, {}, "archers", "red", "<"),
    ({**OPEN, "ground": "steep"}, {}, {}, "cavalry", "red", "<"),
    (OPEN, {}, {"ford": True}, "cavalry", "red", "<"),
    (OPEN, {}, {"fortification": "town"}, "siege", "red", ">"),
    (OPEN, {}, {"fortification": "town"}, "cavalry", "red", "<"),
])
def test_each_arm_modifier_pushes_the_way_it_says(place, weather, options, arm, side, expect):
    sides = [battle_sim._Side(row, False) for row in
             [army("Red", infantry=500, archers=200, cavalry=200, siege=20), army("Blue", role="defend", infantry=500)]]
    notes, _rounds, _pursuit = battle_sim._modifiers(sides, place, weather, options)
    factor = next(row for row in sides if row.id == side).arm[arm]
    assert (factor > 1) if expect == ">" else (factor < 1), (arm, factor)
    assert notes and all(row["text"] and row["why"] for row in notes)


@pytest.mark.parametrize("place, weather, options, side, expect", [
    ({**OPEN, "ground": "hills"}, {}, {}, "blue", ">"),
    ({**OPEN, "ground": "steep"}, {}, {}, "blue", ">"),
    (OPEN, {}, {"ford": True}, "blue", ">"),
    ({**OPEN, "cover": "marsh"}, {}, {}, "red", "<"),
    (OPEN, {"condition": "storm"}, {}, "red", "<"),
    (OPEN, {"condition": "snow"}, {}, "red", "<"),
    (OPEN, {"condition": "heat"}, {}, "red", "<"),
    (OPEN, {}, {"night": True}, "red", "<"),
])
def test_each_side_modifier_pushes_the_way_it_says(place, weather, options, side, expect):
    sides = [battle_sim._Side(row, False) for row in EVEN]
    battle_sim._modifiers(sides, place, weather, options)
    power = next(row for row in sides if row.id == side).power
    assert (power > 1) if expect == ">" else (power < 1)


def test_the_result_explains_each_modifier_in_words():
    result = battle_sim.resolve(EVEN, {**OPEN, "river": {"drainage_km2": 18000}}, {"condition": "rain"},
                                {"ford": True}, 3)
    texts = [row["text"] for row in result["modifiers"]]
    assert "Defenders on a ford: ×1.5" in texts and "Rain: archers ×0.7" in texts
    assert all(row["why"] for row in result["modifiers"])
    ford = next(row for row in result["modifiers"] if row["text"] == "Defenders on a ford: ×1.5")
    assert ford["sides"] == ["blue"]


def test_a_ford_and_walls_cost_the_defenders_less_and_the_attackers_more():
    plain = mean_lost(EVEN, OPEN, {}, {}, "blue")
    ford = mean_lost(EVEN, OPEN, {}, {"ford": True}, "blue")
    walls = mean_lost(EVEN, OPEN, {}, {"fortification": "town"}, "blue")
    castle = mean_lost(EVEN, OPEN, {}, {"fortification": "castle"}, "blue")
    assert ford < plain and walls < plain and castle < walls
    wins = lambda options: sum(battle_sim.resolve(EVEN, OPEN, {}, options, seed)["winner"] == "blue"
                               for seed in range(1, 31))
    assert wins({"ford": True}) > wins({}) and wins({"fortification": "castle"}) >= wins({"ford": True})


def test_numbers_and_quality_win_by_more_than_their_share():
    big = [army("Red", infantry=2000), army("Blue", role="defend", infantry=1000)]
    assert mean_lost(big, OPEN, {}, {}, "red") < mean_lost(big, OPEN, {}, {}, "blue") / 2
    elite = [army("Red", infantry=1000, quality="elite"), army("Blue", role="defend", infantry=1000, quality="raw")]
    assert mean_lost(elite, OPEN, {}, {}, "red") < mean_lost(elite, OPEN, {}, {}, "blue")


def test_a_hopeless_side_breaks_routs_and_pays_for_the_rout():
    sides = [army("Red", infantry=3000, cavalry=1500, quality="elite"),
             army("Blue", role="defend", infantry=300, quality="raw")]
    result = battle_sim.resolve(sides, OPEN, {}, {}, 11)
    blue = next(row for row in result["sides"] if row["side"] == "blue")
    assert result["outcome"] == "victory" and result["winner"] == "red"
    assert blue["broken"] and blue["routed"] and blue["rout_loss"] > battle_sim.ROUT_BASE
    test = next(row["test"] for entry in result["rounds"] for row in entry["sides"]
                if row["side"] == "blue" and "test" in row and not row["test"]["held"])
    assert sum(test["dice"]) > test["target"] and len(test["dice"]) == 2
    assert "broke" in result["narrative"] and "Red held the field" in result["narrative"]
    # Horse in pursuit makes a rout costlier than foot alone does.
    foot = [army("Red", infantry=4500, quality="elite"), army("Blue", role="defend", infantry=300, quality="raw")]
    assert battle_sim.resolve(foot, OPEN, {}, {}, 11)["sides"][1]["rout_loss"] < blue["rout_loss"]


def test_an_even_fight_that_nobody_breaks_is_a_stalemate():
    sides = [army("Red", infantry=1000, quality="elite"), army("Blue", role="defend", infantry=1000, quality="elite")]
    result = battle_sim.resolve(sides, OPEN, {}, {"night": True, "fortification": "castle"}, 5)
    assert result["rounds_fought"] <= battle_sim.NIGHT_ROUNDS
    if result["outcome"] == "stalemate":
        assert result["winner"] is None and "drew apart" in result["narrative"]


def test_sea_battles_read_the_sea_state():
    sides = [fleet("Red", warships=10, crew=1000, marines=400), fleet("Blue", role="defend", warships=10, crew=1000, marines=400)]
    sea = {"at_sea": True, "water": "sea"}
    gale = battle_sim.resolve(sides, sea, {"sea_state": "gale"}, {}, 4)
    assert gale["naval"] and gale["max_rounds"] == battle_sim.GALE_ROUNDS
    assert any(row["text"].startswith("Gale") for row in gale["modifiers"])
    calm = battle_sim.resolve(sides, sea, {"sea_state": "calm"}, {}, 4)
    assert any("marines" in row["text"] and row["value"] > 1 for row in calm["modifiers"])
    assert all("lost_ships" in row for row in calm["sides"])
    with pytest.raises(ValueError, match="frozen"):
        battle_sim.resolve(sides, sea, {"sea_state": "calm", "ice": True}, {}, 4)


def test_the_place_is_read_from_the_saved_world(world):
    ford = battle_sim.read_place(world, *FORD)
    assert ford["river"] and ford["suggested"]["ford"] and ford["cover"] == "open"
    dry = battle_sim.read_place(world, *LAND)
    assert dry["river"] is None and not dry["suggested"]["ford"]
    town = battle_sim.read_place(world, -3.75, -116.25)
    assert town["settlement"]["name"] == "Westhaven" and town["suggested"]["fortification"] == "town"
    assert battle_sim.read_place(world, *SEA)["at_sea"]
    weather = battle_sim.read_weather(world, *FORD, 40)
    assert weather["source"] == "none" and weather["condition"] == "clear" and "weather year" in weather["note"]


def setup_for(world, *, place=FORD, ford=True, weather="rain"):
    current, data = active(world)
    armies = [row for row in data["military_sources"] if row["kind"] == "army"]
    return {"place": {"lat": place[0], "lon": place[1]}, "day": 4,
            "options": {"ford": ford, "weather": weather},
            "sides": [{"id": "side_1", "name": "West", "role": "attack",
                       "contingents": [{"source": "saved", "source_id": armies[0]["id"]}]},
                      {"id": "side_2", "name": "East", "role": "defend",
                       "contingents": [{"source": "saved", "source_id": armies[1]["id"], "quality": "veteran"},
                                       {"source": "custom", "name": "Ferrymen", "units": {"infantry": 80}}]}]}, armies


def test_a_battle_is_kept_applied_and_undone_exactly(table):
    setup, armies = setup_for(table)
    current, _ = active(table)
    preview = campaign_battles.fight(table, current, setup, 99)
    result = campaigns.update_campaigns(table, {"action": "record_battle", "setup": setup, "seed": 99,
                                                "revision": current["battles_revision"]})
    battle_id = result["battle_id"]
    current, data = active(table)
    kept = current["battles"][0]
    # Kept by its seed: the battle in the log is the battle that was fought.
    assert kept["result"] == preview["result"] and kept["player_visible"] is False and not kept["applied"]
    assert kept["date_label"].startswith("Day 5")
    assert current["force_states"] == {}

    campaigns.update_campaigns(table, {"action": "apply_battle", "battle_id": battle_id,
                                       "revision": current["battles_revision"]})
    current, data = active(table)
    states = current["force_states"]
    west = next(row for row in kept["result"]["sides"] if row["side"] == "side_1")
    saved = armies[0]["source"]["snapshot"]["units"]
    lost = west["contingents"][0]["lost"]
    assert states[armies[0]["id"]]["left"] == {key: saved[key] - lost.get(key, 0) for key in saved}
    east = next(row for row in kept["result"]["sides"] if row["side"] == "side_2")
    assert states[armies[1]["id"]]["routed"] is east["routed"]
    # The next battle fights with what is left.
    after = campaign_battles.fight(table, current, setup, 99)
    assert after["setup"]["sides"][0]["contingents"][0]["units"] == states[armies[0]["id"]]["left"]
    # The world's military lore is never touched.
    lore = json.loads(open(f"{table}/world_lore.json").read())
    assert next(row for row in lore["regiments"] if row["id"] == armies[0]["id"])["units"] == saved

    with pytest.raises(ValueError, match="Undo"):
        campaigns.update_campaigns(table, {"action": "delete_battle", "battle_id": battle_id,
                                           "revision": current["battles_revision"]})
    campaigns.update_campaigns(table, {"action": "undo_battle", "battle_id": battle_id,
                                       "revision": current["battles_revision"]})
    current, _ = active(table)
    assert current["force_states"] == {} and not current["battles"][0]["applied"]


def test_a_stale_change_to_the_log_is_refused_with_409(table):
    from studio_routes.world_mutations import patch_campaigns
    setup, _ = setup_for(table)
    current, _ = active(table)
    stale = current["battles_revision"]
    campaigns.update_campaigns(table, {"action": "record_battle", "setup": setup, "seed": 5, "revision": stale})
    before = open(f"{table}/campaigns.json").read()
    answer = patch_campaigns("w", table, {"action": "record_battle", "setup": setup, "seed": 6, "revision": stale}, {})
    assert answer.status == 409
    assert answer.body["conflict"]["revision"] != stale and len(answer.body["conflict"]["battles"]) == 1
    assert answer.body["i18n"]["error"]["key"].startswith("The battle log changed in another window")
    assert open(f"{table}/campaigns.json").read() == before
    answer = patch_campaigns("w", table, {"action": "apply_battle", "battle_id": "x"}, {})
    assert answer.status == 400 and "which saved battle log" in answer.body["error"]
    # The profile's generic update cannot write the log.
    campaigns.update_campaigns(table, {"action": "update", "updates": {"battles": []}})
    assert len(active(table)[0]["battles"]) == 1


def test_players_see_only_shared_battles_and_never_the_numbers(table):
    import os
    from PIL import Image
    from world import player_handout
    os.makedirs(f"{table}/projection_sources", exist_ok=True)
    Image.new("RGB", (360, 180), "tan").save(f"{table}/projection_sources/01_relief.png")
    setup, _ = setup_for(table)
    current, _ = active(table)
    result = campaigns.update_campaigns(table, {"action": "record_battle", "setup": setup, "seed": 8,
                                                "revision": current["battles_revision"]})
    current, _ = active(table)
    assert campaign_battles.player_battles(current) == []
    campaigns.update_campaigns(table, {"action": "share_battle", "battle_id": result["battle_id"], "shown": True,
                                       "revision": current["battles_revision"]})
    current, _ = active(table)
    shown = campaign_battles.player_battles(current)
    assert len(shown) == 1 and set(shown[0]) == {"title", "summary"}
    assert not any(ch.isdigit() for ch in shown[0]["summary"].split(":", 1)[1])
    assert "×" not in shown[0]["summary"] and "rolled" not in shown[0]["summary"]
    built = player_handout.build(table)
    import re
    data = json.loads(re.search(r'<script id="places" type="application/json">(.*?)</script>',
                                built["html"], re.S).group(1).replace("<\\/", "</"))
    assert built["battles"] == 1 and data["battles"] == shown
    campaigns.update_campaigns(table, {"action": "share_battle", "battle_id": result["battle_id"], "shown": False,
                                       "revision": active(table)[0]["battles_revision"]})
    assert player_handout.build(table)["battles"] == 0


def test_the_setup_is_checked_before_anything_is_fought(table):
    current, _ = active(table)
    setup, armies = setup_for(table)
    with pytest.raises(ValueError, match="only fleets"):
        campaign_battles.fight(table, current, {**setup, "place": {"lat": SEA[0], "lon": SEA[1]}}, 1)
    with pytest.raises(ValueError, match="defends"):
        campaign_battles.fight(table, current, {**setup, "sides": [{**side, "role": "attack"} for side in setup["sides"]]}, 1)
    with pytest.raises(ValueError, match="one side only"):
        twice = [setup["sides"][0], {**setup["sides"][1], "contingents": setup["sides"][0]["contingents"]}]
        campaign_battles.fight(table, current, {**setup, "sides": twice}, 1)
    with pytest.raises(ValueError, match="two sides"):
        campaign_battles.fight(table, current, {**setup, "sides": setup["sides"][:1]}, 1)
    fleets = {**setup, "place": {"lat": SEA[0], "lon": SEA[1]}, "options": {},
              "sides": [{"name": "Red", "contingents": [{"kind": "fleet", "units": {"warships": 4}}]},
                        {"name": "Blue", "contingents": [{"kind": "fleet", "units": {"warships": 3, "marines": 90}}]}]}
    battle = campaign_battles.fight(table, current, fleets, 3)
    assert battle["result"]["naval"] and battle["title"] == "Battle at sea"
    # A quick fleet is crewed as the military model crews a ship.
    assert battle["setup"]["sides"][0]["contingents"][0]["units"]["crew"] == 4 * regiments.WARSHIP_CREW


def test_the_route_reads_a_place_and_fights_without_keeping(table):
    from studio_routes.world_actions import post_campaign_battle
    setup, _ = setup_for(table)
    read = post_campaign_battle("w", table, {"read": "place", "place": setup["place"]}, {})
    assert read.status == 200 and read.body["place"]["river"] and "result" not in read.body
    fought = post_campaign_battle("w", table, {"setup": setup, "seed": 12}, {})
    assert fought.status == 200 and fought.body["seed"] == 12 and fought.body["result"]["modifiers"]
    assert active(table)[0]["battles"] == []
    bad = post_campaign_battle("w", table, {"setup": {**setup, "place": {}}}, {})
    assert bad.status == 400
    # The error carries its message, so the setup says it in the reader's language.
    assert bad.body == {"error": "Choose where the battle is fought.",
                        "i18n": {"error": {"key": "Choose where the battle is fought.", "values": {}}}}
