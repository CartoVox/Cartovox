"""Embedded maps kept current with the world (world/manuscript/figure_refresh.py)."""
import json
from pathlib import Path

import pytest
from PIL import Image

from world.manuscript import list_manuscript, save_chapter, update_manuscript
from world.manuscript.base import ManuscriptConflict, ManuscriptError
from world.manuscript.scene_map import scene_map


@pytest.fixture
def world(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    return build_professionalization_world(tmp_path)


def chapter_with(world, text):
    book = update_manuscript(str(world), {"action": "create_book", "title": "The Salt Road"})["book"]["id"]
    update_manuscript(str(world), {"action": "create_chapter", "book": book, "title": "Arrival"})
    chapter = list_manuscript(str(world))["books"][0]["chapters"][0]["file"]
    save_chapter(str(world), book, chapter, text)
    return book, chapter


def restyle(world, colour):
    Image.new("RGB", (720, 360), colour).save(world / "01_relief.png")


def figures(world):
    return update_manuscript(str(world), {"action": "figures_review"})["figures"]


def test_a_scene_map_keeps_its_recipe_and_reads_outdated_after_a_restyle(world):
    restyle(world, (40, 80, 120))
    made = scene_map(str(world), "cities:C1", km=300)
    recipes = json.loads((world / "renders/manuscript/figure_recipes.json").read_text())["figures"]
    assert recipes[Path(made["path"]).name]["recipe"] == {"kind": "scene", "location": "cities:C1",
                                                           "km": 300, "sheet": ""}
    chapter_with(world, f"Arrival.\n\n![[{made['path']}|Westhaven and around]]\n\n![[01_relief.png]]\n")
    assert figures(world)["outdated"] == 0 and figures(world)["embedded"] == 2
    restyle(world, (200, 30, 30))
    review = figures(world)
    assert [(row["path"], row["reasons"], row["refreshable"]) for row in review["figures"]] == [
        (made["path"], ["look"], True)]
    assert review["figures"][0]["chapters"][0]["chapter_title"] == "Arrival"


def test_refresh_redraws_into_the_same_file_and_one_undo_puts_it_back(world):
    restyle(world, (40, 80, 120))
    made = scene_map(str(world), "cities:C1", km=300)
    target = world / made["path"]
    chapter_with(world, f"![[{made['path']}]]\n")
    before = target.read_bytes()
    restyle(world, (200, 30, 30))
    done = update_manuscript(str(world), {"action": "figures_refresh"})["refreshed"]
    assert [row["path"] for row in done["refreshed"]] == [made["path"]] and not done["failed"]
    assert target.read_bytes() != before and figures(world)["outdated"] == 0
    with Image.open(target) as image:
        assert image.convert("RGB").getpixel((5, 5)) == (200, 30, 30)
    update_manuscript(str(world), {"action": "figures_undo"})
    assert target.read_bytes() == before
    assert figures(world)["outdated"] == 1
    with pytest.raises(ManuscriptError):
        update_manuscript(str(world), {"action": "figures_undo"})


def test_undo_refuses_a_picture_drawn_again_since(world):
    restyle(world, (40, 80, 120))
    made = scene_map(str(world), "cities:C1", km=300)
    chapter_with(world, f"![[{made['path']}]]\n")
    restyle(world, (200, 30, 30))
    update_manuscript(str(world), {"action": "figures_refresh"})
    restyle(world, (10, 200, 10))
    scene_map(str(world), "cities:C1", km=300)
    with pytest.raises(ManuscriptConflict):
        update_manuscript(str(world), {"action": "figures_undo"})


def test_a_map_made_without_a_recipe_is_named_but_not_redrawn(world):
    folder = world / "renders/manuscript/figures"
    folder.mkdir(parents=True)
    Image.new("RGB", (40, 40)).save(folder / "old-place-400km.png")
    Image.new("RGB", (40, 40)).save(folder / "say-elvish-0000abcd.png")
    chapter_with(world, "![[renders/manuscript/figures/old-place-400km.png]]\n"
                        "![[renders/manuscript/figures/say-elvish-0000abcd.png]]\n")
    rows = figures(world)["figures"]
    assert [(row["status"], row["refreshable"]) for row in rows] == [("unknown", False)]
    with pytest.raises(ManuscriptError):
        update_manuscript(str(world), {"action": "figures_refresh"})


def test_a_renamed_place_keeps_the_file_its_chapters_embed(world):
    restyle(world, (40, 80, 120))
    made = scene_map(str(world), "cities:C1", km=300)
    name = Path(made["path"]).name
    again = scene_map(str(world), "cities:C1", km=300, file_name=name)
    assert again["path"] == made["path"]
