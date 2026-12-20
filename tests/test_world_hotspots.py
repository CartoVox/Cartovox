"""Places on the World map that open a scene, an article or a chapter."""

from __future__ import annotations

import json

import pytest

from world import world_hotspots as wh
from world.lore_map import build_lore_overlay


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    folder = tmp_path / "worlds" / "w1"
    (folder / "codex").mkdir(parents=True)
    (folder / "codex" / "The Drowned Library.md").write_text("# The Drowned Library\n")
    (folder / "world_summary.json").write_text(json.dumps({"names": {"world": "Test"}}))
    from world.manuscript import create_book, create_chapter
    book = create_book(str(folder), "The Long Tide")
    create_chapter(str(folder), book["id"], "Landfall")
    return folder


def _article(title="The Drowned Library"):
    return {"kind": "article", "title": title, "path": f"codex/{title}.md"}


def _pins(*pins):
    return [dict({"id": f"h{i}", "label": f"Spot {i}", "lat": 10.0 + i, "lon": -20.0}, **pin)
            for i, pin in enumerate(pins, 1)]


def test_a_hotspot_is_saved_and_says_whether_its_destination_is_there(world):
    fresh = wh.read(str(world))
    assert fresh["pins"] == [] and fresh["revision"] == 0
    assert fresh["choices"]["article"] == [_article()]
    chapter = fresh["choices"]["chapter"][0]
    assert chapter["name"] == "The Long Tide — Landfall"
    saved = wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article(), "note": "Below the harbour"},
                                                              {"target": chapter})})
    assert saved["revision"] == 1 and [p["available"] for p in saved["pins"]] == [True, True]
    assert json.loads((world / wh.FILE).read_text())["pins"][0]["note"] == "Below the harbour"
    # The article goes; the hotspot stays and says so.
    (world / "codex" / "The Drowned Library.md").unlink()
    assert [p["available"] for p in wh.read(str(world))["pins"]] == [False, True]


def test_two_windows_cannot_overwrite_each_other(world):
    wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article()})})
    with pytest.raises(wh.HotspotConflict):
        wh.save(str(world), {"revision": 0, "pins": []})


def test_a_new_destination_must_exist_but_a_gone_one_may_stay(world):
    with pytest.raises(ValueError):
        wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article("Nowhere")})})
    wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article()})})
    (world / "codex" / "The Drowned Library.md").unlink()
    kept = wh.save(str(world), {"revision": 1, "pins": _pins({"target": _article(), "label": "Renamed"})})
    assert kept["pins"][0]["label"] == "Renamed" and not kept["pins"][0]["available"]


@pytest.mark.parametrize("pin", [
    {"target": {"kind": "map"}},
    {"target": _article(), "lat": 95},
    {"target": _article(), "label": ""},
    {"target": _article(), "id": "no spaces allowed"},
    {"target": {"kind": "scene", "id": "scene_x", "name": "A", "created_at": 1}},
    {"target": {"kind": "chapter", "book": "../x", "chapter": "c", "name": "A"}},
    {"target": {"kind": "article", "title": "A", "path": "codex/../world.json"}},
    {"target": _article(), "extra": True},
])
def test_hotspots_are_checked(world, pin):
    with pytest.raises(ValueError):
        wh.save(str(world), {"revision": 0, "pins": _pins(pin)})


def test_hotspots_are_a_category_on_the_world_map(world):
    wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article(), "label": "The stacks"})})
    overlay = build_lore_overlay(str(world))
    category = next(row for row in overlay["categories"] if row["id"] == "hotspots")
    assert category["count"] == 1 and category["default"]
    feature = next(row for row in overlay["features"] if row["category"] == "hotspots")
    assert feature["name"] == "The stacks" and feature["target"] == _article()
    assert feature["available"] and feature["hotspot_id"] == "h1"
    assert feature["summary"] == "Opens The Drowned Library."


def test_hotspots_are_author_data_kept_with_the_world():
    from world.manifest import AUTHORITATIVE_FILES
    from world.storage import AUTHORED_FILES
    from world.precommit_hold import NOT_RESTORED
    assert wh.FILE in AUTHORITATIVE_FILES and wh.FILE in AUTHORED_FILES and wh.FILE in NOT_RESTORED


SQUARE = [[-22.0, 8.0], [-18.0, 8.0], [-18.0, 12.0], [-22.0, 12.0]]


def _regional(world, title="The Salt Coast"):
    from world.regional_projects import load_regional_projects, save_regional_projects
    data = load_regional_projects(str(world), decorate=False)
    data["projects"].append({"id": "regional_salt", "title": title, "center": {"lat": 10, "lon": -20},
                             "radius_km": 800})
    save_regional_projects(str(world), data)
    return "regional_salt"


def test_an_area_is_an_outline_its_label_sits_at_the_pin(world):
    saved = wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article(), "area": SQUARE})})
    assert saved["pins"][0]["area"] == SQUARE
    assert wh.contains(SQUARE, -20.0, 10.0) and not wh.contains(SQUARE, -25.0, 10.0)
    feature = next(row for row in build_lore_overlay(str(world))["features"] if row["category"] == "hotspots")
    assert feature["area"] == SQUARE


@pytest.mark.parametrize("area", [
    SQUARE[:2],                                   # not a shape
    [[179.0, 0.0], [-179.0, 0.0], [-179.0, 5.0]],  # across the date line
    [[0.0, 0.0], [1.0, 95.0], [2.0, 0.0]],          # off the planet
    [[0.0, 0.0], [1.0, 1.0], ["x", 0.0]],
    [[0.0, 0.0]] * 121,
])
def test_an_area_is_checked(world, area):
    with pytest.raises(ValueError):
        wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article(), "area": area})})


def test_a_regional_maps_hotspots_stay_on_that_map_and_go_with_it(world):
    from world.regional_projects import update_regional_projects
    with pytest.raises(ValueError):
        wh.save(str(world), {"revision": 0, "pins": _pins({"target": _article(), "map": "regional_salt"})})
    region = _regional(world)
    saved = wh.save(str(world), {"revision": 0, "pins": _pins(
        {"target": _article(), "map": region, "area": SQUARE}, {"target": _article(), "label": "World spot"})})
    assert saved["pins"][0]["map"] == region
    # Only the World map's own are on the World map.
    names = [row["name"] for row in build_lore_overlay(str(world))["features"] if row["category"] == "hotspots"]
    assert names == ["World spot"]
    update_regional_projects(str(world), {"action": "delete", "project_id": region})
    left = wh.read(str(world))
    assert [pin["label"] for pin in left["pins"]] == ["World spot"] and left["revision"] == 2


def test_thousands_of_hotspots_save_and_read_in_linear_time(world):
    """The cap is 25,000 (the fork's culled pins); each destination is
    looked up in a set, not by a scan of every article for every pin."""
    import time
    assert wh.MAX_PINS == 25000
    for n in range(300):
        (world / "codex" / f"Entry {n}.md").write_text(f"# Entry {n}\n")
    pins = [{"id": f"h{i}", "label": f"Spot {i}", "lat": (i % 170) - 85.0, "lon": (i % 350) - 175.0,
             "target": _article(f"Entry {i % 300}")} for i in range(5000)]
    started = time.perf_counter()
    saved = wh.save(str(world), {"revision": 0, "pins": pins})
    read = wh.read(str(world))
    assert all(pin["available"] for pin in read["pins"]) and len(saved["pins"]) == 5000
    assert time.perf_counter() - started < 10.0
    with pytest.raises(ValueError, match="up to 25000"):
        wh.clean({"version": 1, "revision": 0, "pins": [pins[0]] * (wh.MAX_PINS + 1)})
