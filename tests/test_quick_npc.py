"""A quick NPC is named in the tongue spoken at the scene's linked place."""
import random

import pytest

from professionalization_world import build_professionalization_world
from world import quick_npc, scene_projects as scenes


@pytest.fixture
def linked_scene(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, "data_root", lambda: str(tmp_path))
    from world.manifest import read_json, record_revision
    import json
    world = build_professionalization_world(tmp_path / "worlds")
    summary = json.loads((world / "world_summary.json").read_text())
    # The fixture's town, named in one of the built-in tongues.
    summary["names"]["etymology"] = {"cities": {"C1": {"name": "Westhaven", "lang": "motu"}}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    record_revision(str(world), kind="generate", label="fixture",
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    return world, scenes.create("Market brawl", link={"world_id": world.name})["id"]


def test_each_press_gives_someone_new_from_the_worlds_own_peoples(linked_scene):
    world, identifier = linked_scene
    first = quick_npc.make(identifier, random.Random(1))
    second = quick_npc.make(identifier, random.Random(2))
    assert first["name"] and first["name"] != second["name"]
    assert first["role"] in quick_npc.ROLES["wild"]  # no place picked: wild country
    assert first["manner"] in quick_npc.MANNERS and first["want"] in quick_npc.WANTS
    assert first["home"]  # the settlement whose tongue named them


def test_a_quick_npc_keeps_one_of_the_faiths_of_the_realm_the_place_lies_in():
    lore = {"religions": [
        {"name": "The Tide Mother", "follower_realm_ids": ["realm_1", "realm_2"]},
        {"name": "The Ash Path", "realm": "Westmark"},
        {"name": "Faith question for Westmark"},
        {"name": "The Far Sun", "follower_realm_ids": ["realm_3"]}]}
    westmark = {"id": "realm_1", "name": "Westmark"}
    kept = {quick_npc._faith(lore, westmark, random.Random(seed)) for seed in range(20)}
    assert kept == {"The Tide Mother", "The Ash Path"}
    assert quick_npc._faith(lore, {"id": "realm_9", "name": "Nowhere"}, random.Random(1)) == ""
    assert quick_npc._faith(lore, None, random.Random(1)) == ""


def test_a_quick_npc_defaults_to_the_faith_of_their_home_town(linked_scene):
    import json

    world, identifier = linked_scene
    path = world / "world_lore.json"
    lore = json.loads(path.read_text())
    realm = lore["realms"][0]["id"]
    lore["realm_settlements"] = {realm: [{"id": "C1", "name": "Westhaven"}]}
    lore["religions"] = [{"name": "The Lantern Choir", "follower_realm_ids": [realm]}]
    path.write_text(json.dumps(lore))
    assert quick_npc.make(identifier, random.Random(3))["faith"] == "The Lantern Choir"

    lore["settlements"] = [{"id": "C1", "name": "Westhaven", "faith": "The Tide Mother"}]
    path.write_text(json.dumps(lore))
    assert quick_npc.make(identifier, random.Random(3))["faith"] == "The Tide Mother"


def test_an_unlinked_scene_has_no_people_to_draw_on(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, "data_root", lambda: str(tmp_path))
    identifier = scenes.create("Nowhere")["id"]
    with pytest.raises(ValueError, match="Link this scene"):
        quick_npc.make(identifier)


def test_a_quick_npc_is_kept_as_a_character_page_in_the_linked_world(linked_scene):
    from world.manuscript.characters import list_characters
    world, identifier = linked_scene
    npc = {**quick_npc.make(identifier, random.Random(3)), "role": "Ferry keeper", "notes": "Wants the strangers gone.",
           "faith": "The Tide Mother"}
    page = quick_npc.keep(identifier, npc)
    assert page["path"] == f"codex/characters/{npc['name']}.md"
    row, = [row for row in list_characters(str(world)) if row["id"] == page["id"]]
    assert (row["fields"]["home"], row["fields"]["role"]) == ("Westhaven", "Ferry keeper")
    assert row["fields"]["faith"] == "The Tide Mother"
    assert "Wants the strangers gone." in (world / row["path"]).read_text()
    with pytest.raises(ValueError, match="already exists"):
        quick_npc.keep(identifier, npc)  # never overwrites a page


def test_a_quick_npc_may_be_asked_for_in_a_form_and_kept_with_its_pronouns(linked_scene):
    from world.given_forms import classify, forms_of, set_cast
    from world.manuscript.characters import list_characters
    from world.names import family_specs
    world, identifier = linked_scene
    forms = forms_of("motu", family_specs()["motu"])
    # Any form is the quick NPC it always was, and has no form.
    assert quick_npc.make(identifier, random.Random(5))["form"] == ""
    npc = quick_npc.make(identifier, random.Random(5), gender="feminine")
    assert npc["form"] == "feminine" and classify(npc["name"], forms) == "feminine"
    page = quick_npc.keep(identifier, npc)
    row, = [row for row in list_characters(str(world)) if row["id"] == page["id"]]
    assert row["fields"]["pronouns"] == "she/her"
    # Once the world gives its people a form, everyone met has one.
    set_cast(str(world), True)
    drawn = {quick_npc.make(identifier, random.Random(seed))["form"] for seed in range(12)}
    assert drawn and "" not in drawn
