"""Imported notes merged with the world's own entries (F-5h)."""
import pytest

from world import lore_import as li
from world import lore_merges
from test_lore_import import source
from test_typed_lore_import import choice, save


def world_with_notes(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path)
    files = [source("lore.csv", "title,kind,body,aliases\n"
                                "Westreach,faction,The harbour council's realm.,The Reach\n"
                                "Kingdom of Eastmark,note,An upland compact.,\n"
                                "Salt Stair,place,A stair cut in the cliff.,Westhaven\n")]
    result = save(world, files, {"1": choice("faction"), "2": choice("note"), "3": choice("place")})
    return world, result["id"]


def test_the_world_suggests_entries_by_name_and_only_of_a_fitting_kind(tmp_path):
    world, batch = world_with_notes(tmp_path)
    realm = lore_merges.suggestions(str(world), batch, "1")["suggestions"]
    assert [row["id"] for row in realm] == ["realms:C1"]
    # "Kingdom of Eastmark" names Eastmark within it; a note may be anything.
    assert "realms:C2" in [row["id"] for row in lore_merges.suggestions(str(world), batch, "2")["suggestions"]]
    # A place record is offered the port its alias names, never a realm.
    place = lore_merges.suggestions(str(world), batch, "3")["suggestions"]
    assert [row["id"] for row in place] == ["cities:C1"]
    with pytest.raises(ValueError):
        lore_merges.merge(str(world), batch, "3", "realms:C1")
    with pytest.raises(KeyError):
        lore_merges.merge(str(world), batch, "1", "realms:C9")


def test_a_merged_page_rides_the_dossier_and_the_map_and_undoing_it_leaves_both(tmp_path):
    from world.gazetteer import build_gazetteer_entry
    world, batch = world_with_notes(tmp_path)
    lore_merges.merge(str(world), batch, "1", "realms:C1")
    lore_merges.merge(str(world), batch, "3", "cities:C1")
    assert li.read(str(world), batch)["merges"]["1"]["name"] == "Westreach"
    dossier = build_gazetteer_entry(str(world), "realms:C1")
    section = next(row for row in dossier["sections"] if row["id"] == "imported")
    assert section["paragraphs"] == ["Westreach: The harbour council's realm."] and dossier["sections"][0] is section
    assert any(row["label"] == "Imported note" and row["title"] == "Westreach" for row in dossier["pages"])
    # The place record has no pin of its own, so it sits on its port.
    mapped, _warnings = li.mapped_pages(str(world))
    stair = next(row for row in mapped if row["name"] == "Salt Stair")
    port = build_gazetteer_entry(str(world), "cities:C1")["location"]
    assert (stair["lat"], stair["lon"]) == (pytest.approx(port["lat"], abs=0.01), pytest.approx(port["lon"], abs=0.01))
    assert not any(row["name"] == "Westreach" for row in mapped)
    saved = li.read(str(world), batch)
    li.change_location(str(world), batch, saved["revision"], page_id="1",
                       point={"lat": 12, "lon": 34})
    mapped, _warnings = li.mapped_pages(str(world))
    faction = next(row for row in mapped if row["name"] == "Westreach")
    assert (faction["lat"], faction["lon"]) == (12, 34)
    lore_merges.merge(str(world), batch, "1", None)
    assert "1" not in li.read(str(world), batch)["merges"]
    assert not any(row["id"] == "imported" for row in build_gazetteer_entry(str(world), "realms:C1")["sections"])
