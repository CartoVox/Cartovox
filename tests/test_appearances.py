"""The scene index (F-7): where a place or a person appears in the books."""
from world.gazetteer import build_gazetteer_entry
from world.manuscript import list_manuscript, save_chapter, set_scene_details, update_manuscript
from world.manuscript.characters import create_character


def test_a_dossier_says_which_chapters_name_it_and_which_scenes_are_set_there(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = str(build_professionalization_world(tmp_path))
    book = update_manuscript(world, {"action": "create_book", "title": "The Salt Road"})["book"]["id"]
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "Arrival"})
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "The Road"})
    first, second = [row["file"] for row in list_manuscript(world)["books"][0]["chapters"]][:2]
    save_chapter(world, book, first, "<!-- atlas:scene id=s1 -->\nMara came to Westhaven. Westhaven slept.\n")
    save_chapter(world, book, second, "<!-- atlas:scene id=s2 -->\nThe road east was empty. The Mare said nothing.\n")
    set_scene_details(world, book, first, "s1", {"title": "Landfall", "location_id": "cities:C1", "pov": "Mara"})
    set_scene_details(world, book, second, "s2", {"title": "Eastward", "location": "Eastmere", "pov": "The Mare"})
    create_character(world, "Mara Venn", {"aliases": "Mara, The Mare"})

    port = build_gazetteer_entry(world, "cities:C1")
    section = next(row for row in port["sections"] if row["id"] == "books")
    assert [row["label"] for row in section["facts"]] == ["The Salt Road: Arrival"]
    assert section["facts"][0]["value"] == "named 2 times; scene Landfall (set here)"
    east = build_gazetteer_entry(world, "cities:s1")
    assert next(row for row in east["sections"] if row["id"] == "books")["facts"][0]["value"] == "scene Eastward (set here)"
    mara = build_gazetteer_entry(world, "characters:Mara Venn")
    facts = {row["label"]: row["value"] for row in next(s for s in mara["sections"] if s["id"] == "books")["facts"]}
    assert facts == {"The Salt Road: Arrival": "named 1 time; scene Landfall (point of view)",
                     "The Salt Road: The Road": "named 1 time; scene Eastward (point of view)"}
    assert mara["appearances"]["mentions"] == 2 and mara["appearances"]["scenes"] == 2
    lonely = build_gazetteer_entry(world, "realms:C2")
    assert not any(row["id"] == "books" for row in lonely["sections"])
