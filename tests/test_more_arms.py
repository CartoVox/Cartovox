"""Arms for noble houses, towns and provinces, drawn from their realms' arms."""
import json


from world import heraldry
from world.manuscript.characters import create_character


def test_a_name_gives_its_charge_by_what_it_means():
    assert heraldry.charge_for_name("House Stonehelm") == "trimount"
    assert heraldry.charge_for_name("Shipwright") == "anchor"
    # A root of a built-in tongue: Vahlen "jarn" is iron.
    assert heraldry.charge_for_name("Jarnvald") == "axe"
    assert heraldry.charge_for_name("Qzx") == heraldry.charge_for_name("Qzx")
    assert heraldry.charge_for_name("Qzx") in heraldry.CHARGES


def test_houses_take_their_realms_colour_and_a_cadet_is_differenced(tmp_path, monkeypatch):
    folder = str(tmp_path)
    realm = {"id": "realm_1", "key": "C1", "name": "Westmark", "authored": False,
             "spec": heraldry.clean_spec({"shape": "french", "field": {"division": "plain", "tinctures": ["azure"]},
                                          "charge": {"kind": "mullet", "arrangement": "one", "tincture": "or"}})}
    monkeypatch.setattr(heraldry, "realm_arms", lambda *args, **kwargs: [realm])
    create_character(folder, "Aldric Vane", {"house": "Vane", "realm": "Westmark"})
    create_character(folder, "Odo", {"house": "Lesser Vane"})
    create_character(folder, "Mira Stonehelm", {"house": "Stonehelm"})
    rows = {row["name"]: row for row in heraldry.house_arms(folder, lore={}, summary={}, seed=3)}
    assert set(rows) == {"Vane", "Lesser Vane", "Stonehelm"}
    vane = rows["Vane"]
    assert vane["realm"] == "Westmark" and vane["spec"]["field"]["tinctures"] == ["azure"]
    assert vane["spec"]["shape"] == "french" and vane["blazon"].startswith("Azure")
    assert rows["Lesser Vane"]["cadet_of"] == "Vane"
    assert rows["Lesser Vane"]["spec"] != vane["spec"]
    assert rows["Stonehelm"]["spec"]["charge"]["kind"] == "trimount"
    for row in rows.values():
        heraldry.clean_spec(row["spec"])
    assert heraldry.house_arms(folder, lore={}, summary={}, seed=3) == list(rows.values())


def test_seats_and_provinces_bear_their_realms_colour_in_chief(tmp_path, monkeypatch):
    from tests.test_markets import marketed
    summary, lore = marketed()
    lore["realm_settlements"] = {"realm_a": [{"id": "C1", "name": "Aldhaven"}]}
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    realm = {"id": "realm_a", "key": "C1", "name": "Westmark", "authored": False,
             "spec": heraldry.clean_spec({"shape": "heater", "field": {"division": "plain", "tinctures": ["gules"]}})}
    monkeypatch.setattr(heraldry, "realm_arms", lambda *args, **kwargs: [realm])
    rows = heraldry.place_arms(str(tmp_path), lore=lore, summary=summary, seed=1)
    town = next(row for row in rows if row["id"] == "C1")
    assert town["kind"] == "town" and town["spec"]["field"]["division"] == "per fess"
    assert town["spec"]["field"]["tinctures"][0] == "gules"
    assert town["spec"]["charge"]["kind"] == "crown"
    provinces = [row for row in rows if row["kind"] == "province"]
    assert all(row["spec"]["field"]["division"] == "per pale" for row in provinces)
    assert all(row["realm"] == "Westmark" for row in rows)


def test_an_authors_arms_for_a_house_or_a_place_are_kept_and_drawn(tmp_path, monkeypatch):
    import pytest
    from tests.test_markets import marketed
    from world.lore_override import get_lore_overrides, save_lore_overrides
    folder = str(tmp_path)
    summary, lore = marketed()
    lore["realm_settlements"] = {"realm_a": [{"id": "C1", "name": "Aldhaven"}]}
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    realm = {"id": "realm_a", "key": "C1", "name": "Westmark", "authored": False,
             "spec": heraldry.clean_spec({"shape": "heater", "field": {"division": "plain", "tinctures": ["gules"]}})}
    monkeypatch.setattr(heraldry, "realm_arms", lambda *args, **kwargs: [realm])
    create_character(folder, "Aldric Vane", {"house": "Vane", "realm": "Westmark"})
    create_character(folder, "Odo", {"house": "Lesser Vane"})
    mine = {"shape": "french", "field": {"division": "plain", "tinctures": ["vert"]},
            "ordinary": {"kind": "chief", "line": "plain", "tincture": "or"}}
    overrides = get_lore_overrides(folder)
    overrides["arms"] = {"houses": {"vane": mine}, "places": {"C1": mine}}
    save_lore_overrides(folder, overrides)
    houses = {row["name"]: row for row in heraldry.house_arms(folder, lore={}, summary={}, seed=3)}
    vane = houses["Vane"]
    assert vane["authored"] and vane["spec"] == heraldry.clean_spec(mine)
    assert vane["generated"]["field"]["tinctures"] == ["gules"] and vane["blazon"].startswith("Vert")
    # A cadet differences the parent's arms as the author drew them.
    assert not houses["Lesser Vane"]["authored"]
    assert houses["Lesser Vane"]["spec"]["field"]["tinctures"] == ["vert"]
    town = next(row for row in heraldry.place_arms(folder, lore=lore, summary=summary, seed=1)
                if row["id"] == "C1")
    assert town["authored"] and town["spec"]["shape"] == "french"
    # Redrawn into the arms folder as the author's.
    drawn = heraldry.more_arms(folder)
    assert "Vert" in (tmp_path / "arms" / "places" / "C1.svg").read_text()
    assert next(row for row in drawn["places"] if row["id"] == "C1")["authored"]
    # Arms that cannot be drawn are refused when saved.
    overrides["arms"] = {"houses": {"vane": {"shape": "nonsense"}}, "places": {}}
    with pytest.raises(ValueError):
        save_lore_overrides(folder, overrides)


def test_town_and_character_dossiers_carry_their_arms(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    world = build_professionalization_world(tmp_path / "library", world_id="w1")
    create_character(str(world), "Aldric Vane", {"house": "Vane", "realm": "Westreach"})

    def arms(entry):
        facts = [fact for section in entry["sections"] for fact in section.get("facts") or []]
        return (next((str(fact["value"]) for fact in facts if fact["label"] == "Arms"), None),
                [row for row in entry.get("figures") or [] if row["kind"] == "arms"])

    # The blazon is there from the start; a dossier draws nothing.
    blazon, figures = arms(build_gazetteer_entry(str(world), "cities:C1"))
    assert blazon.startswith("Per fess") and figures == []
    assert not (world / "arms" / "places").exists()
    # Once drawn (the arms gallery), the drawing stands beside the name.
    heraldry.more_arms(str(world))
    blazon, figures = arms(build_gazetteer_entry(str(world), "cities:C1"))
    assert figures[0]["path"] == "arms/places/C1.svg" and figures[0]["insert_path"] == "arms/places/C1.png"
    blazon, figures = arms(build_gazetteer_entry(str(world), "characters:Aldric Vane"))
    assert blazon and figures[0]["path"] == "arms/houses/vane.svg"
    # And beside each name of the house in the family tree.
    create_character(str(world), "Maren", {"parents": "Aldric Vane"})
    create_character(str(world), "Orsa Lind", {"spouses": "Maren"})
    heraldry.more_arms(str(world))
    tree = build_gazetteer_entry(str(world), "characters:Maren")["family_tree"]
    nodes = {node["name"]: node for node in tree["nodes"]}
    assert nodes["Aldric Vane"]["arms"] == nodes["Maren"]["arms"] == "arms/houses/vane.svg"
    assert nodes["Maren"]["arms_house"] == "Vane"
    assert "arms" not in nodes["Orsa Lind"]


def test_an_authors_town_arms_follow_the_town_through_a_rebuild(tmp_path):
    """Arms keyed by a settlement id go with the town when the rebuild
    renumbers it; a town the rebuild did not find gives its arms to the
    released review, and a key that is no town's is left as it is."""
    from tests.test_name_continuity import _sites
    from world.name_continuity import carry_author_data, write_released
    from world.name_reconciliation import released_entries
    one = {"shape": "heater", "field": {"division": "plain", "tinctures": ["azure"]}}
    two = {"shape": "heater", "field": {"division": "plain", "tinctures": ["gules"]}}
    lost = {"shape": "heater", "field": {"division": "plain", "tinctures": ["vert"]}}
    province = {"shape": "heater", "field": {"division": "plain", "tinctures": ["or"]}}
    path = tmp_path / "lore_overrides.json"
    path.write_text(json.dumps({"arms": {"houses": {"vane": one},
                                         "places": {"t1": one, "t2": two, "t3": lost, "prov_4": province}}}))
    before = _sites(cities=["C1", "t1", "t2", "t3"])
    # t1 is now what t2 was, and t2 what t1 was; t3 is gone.
    report = carry_author_data(str(tmp_path), {"cities": {"C1": "C1", "t1": "t2", "t2": "t1"}}, before)
    arms = json.loads(path.read_text())["arms"]
    assert arms["places"] == {"t1": two, "t2": one, "prov_4": province}
    assert arms["houses"] == {"vane": one}
    released = [row for row in report["released_entries"] if row["section"] == "arms.places"]
    assert [(row["feature_id"], row["entry"]) for row in released] == [("t3", lost)]
    write_released(str(tmp_path), report, {"cities": {"t1": "New One", "t2": "New Two"}})
    assert released_entries(str(tmp_path))[0]["held_by"] is None
    # Given to another town, the review reads them as given back.
    arms["places"]["t5"] = lost
    path.write_text(json.dumps({"arms": arms}))
    assert released_entries(str(tmp_path))[0]["held_by"] == "t5"


def test_a_provinces_arms_follow_its_seat_through_a_resolution_upgrade(tmp_path):
    """A province is keyed by its seat (``province_t1``). An upgrade's finer
    grid renumbers the towns, and the province's arms go with the seat, or
    to the released review with the town the upgrade did not find."""
    from tests.test_name_continuity import _sites
    from world.name_continuity import carry_author_data
    crown = {"shape": "heater", "field": {"division": "plain", "tinctures": ["purpure"]}}
    province = {"shape": "heater", "field": {"division": "plain", "tinctures": ["or"]}}
    lost = {"shape": "heater", "field": {"division": "plain", "tinctures": ["vert"]}}
    path = tmp_path / "lore_overrides.json"
    path.write_text(json.dumps({"arms": {"places": {
        "province_C1": crown, "province_t1": province, "province_t3": lost, "t1": province}}}))
    # Counted on a grid half as fine: what a resolution upgrade hands over.
    before = {**_sites(cities=["C1", "t1", "t2", "t3"]), "grid_rows": 180}
    report = carry_author_data(str(tmp_path), {"cities": {"C1": "C1", "t4": "t1", "t2": "t2"}}, before)
    places = json.loads(path.read_text())["arms"]["places"]
    assert places == {"province_C1": crown, "province_t4": province, "t4": province}
    released = [row for row in report["released_entries"] if row["section"] == "arms.places"]
    assert [(row["feature_id"], row["entry"]) for row in released] == [("t3", lost)]
