"""Paths through the book: each character's places in story order."""

from __future__ import annotations

import pytest
from PIL import Image

from test_gazetteer import build_world
from test_scene_context import _scenes
from world.manuscript import ManuscriptError, create_book, create_chapter, update_manuscript
from world.manuscript.book_paths import book_paths, draw_figure


def _book(tmp_path):
    world_path = build_world(tmp_path)
    world = str(world_path)
    Image.new("RGB", (720, 360), (40, 80, 120)).save(world_path / "01_relief.png")
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=_scenes("Ada leaves.", "Ada on the road.", "Brann waits."))
    create_chapter(world, "Book", "Two", markdown=_scenes("Ada arrives.", "Years before, Ada as a girl."))
    for chapter, scene, details in (
            ("One", "open", {"location_id": "cities:C1", "pov": "Ada", "day": 40}),
            ("One", "s1", {"location_id": "cities:C1", "pov": "Ada", "characters": ["Brann"]}),
            ("One", "s2", {"location_id": "cities:t1", "pov": "Brann"}),
            ("Two", "open", {"location_id": "cities:s1", "pov": "Ada", "day": 60}),
            ("Two", "s1", {"location_id": "cities:t1", "pov": "Ada", "chronology": "flashback"})):
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": chapter, "scene": scene,
                                  "details": details})
    return world_path


def test_each_character_follows_the_scenes_in_story_order(tmp_path):
    world = str(_book(tmp_path))
    result = book_paths(world, "Book")
    assert result["located_scenes"] == 5
    assert [row["name"] for row in result["characters"]] == ["Ada", "Brann"]
    ada = next(path for path in result["paths"] if path["name"] == "Ada")
    assert [stop["name"] for stop in ada["stops"]] == ["Highport", "Eastwatch", "Vale's End"]
    assert ada["stops"][0]["scenes"] == 2 and ada["stops"][0]["chapters"] == [1]
    assert [stop["flashback"] for stop in ada["stops"]] == [False, False, True]
    assert ada["stops"][1]["chapters"] == [2]
    brann = next(path for path in result["paths"] if path["name"] == "Brann")
    assert [stop["name"] for stop in brann["stops"]] == ["Highport", "Vale's End"]
    assert ada["colour"] != brann["colour"]
    heat = {place["name"]: place["scenes"] for place in result["places"]}
    assert heat == {"Highport": 2, "Vale's End": 2, "Eastwatch": 1}
    only = book_paths(world, "Book", ["Brann", "Nobody"])
    assert [path["name"] for path in only["paths"]] == ["Brann"]


def test_the_paths_become_a_figure(tmp_path):
    world_path = _book(tmp_path)
    figure = draw_figure(str(world_path), "Book")
    assert figure["path"] == "renders/manuscript/figures/paths-book.png" and figure["characters"] == 2
    assert figure["caption"].startswith("Paths through the book: Ada, Brann.")
    with Image.open(world_path / figure["path"]) as image:
        assert max(image.size) >= 1000
    create_book(str(world_path), "Empty")
    with pytest.raises(ManuscriptError, match="Place"):
        draw_figure(str(world_path), "Empty")
