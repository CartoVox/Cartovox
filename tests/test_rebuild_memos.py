"""Work a rebuild repeats on unchanged inputs is done once, with the same answers.

Deposits placed over the same fields (world/deposits.py ``_placed``), the
alternatives of a whole name registry kept clear of every earlier name
(world/naming.py ``_Taken``), and a saved world's river courses rebuilt from
the same graph and fields (world/upsample.py ``saved_river_reaches``).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from world import deposits, naming, upsample
from world.sphere import Grid


def _deposit_fields():
    rows, cols = np.mgrid[:45, :90]
    land = (rows > 8) & (rows < 36) & (cols > 10) & (cols < 80)
    return {
        "land": land,
        "elevation": np.where(land, 300.0 + 20.0 * (cols % 7), -2000.0),
        "boundary_type": np.where(cols == 40, 1, 0).astype(np.int8),
        "bedrock_id": (cols // 15).astype(np.int8),
        "surface_crust_age_myr": (cols * 30.0).astype(np.float32),
        "aridity": (rows / 45.0).astype(np.float32),
        "precip_annual": np.full(land.shape, 700.0, np.float32),
        "temp_annual": np.full(land.shape, 14.0, np.float32),
    }


def test_placed_deposits_match_a_fresh_placement_and_are_private_copies():
    fields = _deposit_fields()
    settings = dict(seed=991, radius_km=6100.0, abundance=1.0, distributaries=[],
                    mountain_bias=0.0)
    fresh = deposits.place(fields, **settings)
    assert fresh
    first = deposits._placed(fields, **settings)
    assert first == fresh
    first[0]["name"] = "labelled by one caller"
    again = deposits._placed(fields, **settings)
    assert again == fresh
    assert "name" not in again[0]


def test_a_changed_field_or_setting_places_the_deposits_again(monkeypatch):
    fields = _deposit_fields()
    settings = dict(seed=991, radius_km=6100.0, abundance=1.0, distributaries=[],
                    mountain_bias=0.0)
    calls = []
    original = deposits.place
    monkeypatch.setattr(deposits, "place", lambda *a, **k: calls.append(1) or original(*a, **k))
    monkeypatch.setattr(deposits, "_PLACED", {})
    deposits._placed(fields, **settings)
    deposits._placed(fields, **settings)
    assert len(calls) == 1
    changed = dict(fields, aridity=fields["aridity"] + np.float32(0.01))
    deposits._placed(changed, **settings)
    deposits._placed(fields, **dict(settings, seed=992))
    assert len(calls) == 3


def test_taken_names_release_exactly_what_was_added_since_the_mark():
    taken = naming._Taken(["Aldora", "Brekka", "Aldora"])
    assert taken.used == {"Aldora", "Brekka"}
    mark = taken.mark()
    taken.add("Aldoran")
    taken.add("Brekka")  # already taken: not added twice, not released
    assert taken.screen.any_similar("Aldoran", 0.9)
    taken.release(mark)
    assert taken.used == {"Aldora", "Brekka"}
    assert taken.screen.names == ["Aldora", "Brekka"]


def test_registry_alternatives_match_fresh_sets_of_earlier_names():
    named = {"continents": {str(i): f"Kel{'a' * (i % 4)}thor{i}" for i in range(12)},
             "cities": {f"C{i}": f"Vor{'e' * (i % 3)}nhal{i}" for i in range(12)},
             "etymology": {}}
    registry = naming.build_name_registry(named, 4242)
    earlier = []
    for record in registry["records"]:
        bucket, key = record["id"].split(":", 1)
        expected = naming._alternative_records(
            record["id"], {}, 4242, earlier + [record["canonical"]],
            count=8 if record["scope"] == "major" else 2)
        assert record["alternatives"] == expected
        earlier.append(record["canonical"])


def _graph_world(root: Path) -> Path:
    root.mkdir()
    (root / "hydrology_graph.json").write_text(json.dumps({"river_reaches": [
        {"id": 1, "stream_order": 3, "mean_discharge_m3s": 40.0, "sinuosity_target": 1.4,
         "start": {"row": 10, "column": 20}, "end": {"row": 13, "column": 26}},
        {"id": 2, "stream_order": 2, "downstream_reach": 1,
         "start": {"row": 4, "column": 14}, "end": {"row": 10, "column": 20}},
    ]}), encoding="utf-8")
    return root


def _plain(rows):
    return [{key: (value.tolist() if isinstance(value, np.ndarray) else value)
             for key, value in row.items()} for row in rows]


def test_saved_courses_are_drawn_once_for_the_same_graph_and_fields(tmp_path, monkeypatch):
    world = str(_graph_world(tmp_path / "world"))
    grid = Grid(64, 32, 6100.0)
    import world.river_course as river_course
    calls = []
    original = river_course.courses_for_reaches
    monkeypatch.setattr(river_course, "courses_for_reaches",
                        lambda *a, **k: calls.append(1) or original(*a, **k))
    monkeypatch.setattr(upsample, "_COURSES", {})
    first = upsample.saved_river_reaches(world, grid)
    second = upsample.saved_river_reaches(world, grid)
    assert len(calls) == 1
    assert _plain(first) == _plain(second)
    arrays = upsample.saved_river_reaches(world, grid, as_lists=False)
    assert not arrays[0]["geometry_xy"].flags.writeable
    assert [course["geometry_xy"].tolist() for course in arrays] == [
        course["geometry_xy"] for course in first]
    # A course for a sheet four times the size is the same course, scaled.
    larger = upsample.saved_river_reaches(world, Grid(256, 128, 6100.0), scale=4)
    monkeypatch.setattr(upsample, "_COURSES", {})
    fresh = upsample.saved_river_reaches(world, Grid(256, 128, 6100.0), scale=4)
    assert _plain(larger) == _plain(fresh)
    # A changed reach draws the courses again.
    graph = json.loads(Path(world, "hydrology_graph.json").read_text())
    graph["river_reaches"][0]["sinuosity_target"] = 1.6
    Path(world, "hydrology_graph.json").write_text(json.dumps(graph))
    calls.clear()
    upsample.saved_river_reaches(world, grid)
    assert len(calls) == 1


def test_saved_courses_outlive_the_process_in_the_worlds_render_cache(tmp_path, monkeypatch):
    from world import render_cache
    world = str(_graph_world(tmp_path / "world"))
    grid = Grid(64, 32, 6100.0)
    import world.river_course as river_course
    calls = []
    original = river_course.courses_for_reaches
    monkeypatch.setattr(river_course, "courses_for_reaches",
                        lambda *a, **k: calls.append(1) or original(*a, **k))
    monkeypatch.setattr(upsample, "_COURSES", {})
    drawn = upsample.saved_river_reaches(world, grid, as_lists=False)
    assert len(calls) == 1 and list(Path(world, render_cache.DIRNAME).iterdir())
    # As a new process finds it: nothing in memory, the file on disk.
    monkeypatch.setattr(upsample, "_COURSES", {})
    render_cache.MEMORY.clear()
    kept = upsample.saved_river_reaches(world, grid, as_lists=False)
    assert len(calls) == 1
    assert len(kept) == len(drawn)
    for got, want in zip(kept, drawn):
        assert got.keys() == want.keys()
        for key in want:
            if isinstance(want[key], np.ndarray):
                assert got[key].dtype == want[key].dtype
                assert got[key].tobytes() == want[key].tobytes(), key
            else:
                assert got[key] == want[key], key
    # A damaged file is drawn again, never trusted.
    for path in Path(world, render_cache.DIRNAME).iterdir():
        path.write_bytes(b"not an archive")
    monkeypatch.setattr(upsample, "_COURSES", {})
    render_cache.MEMORY.clear()
    again = upsample.saved_river_reaches(world, grid, as_lists=False)
    assert len(calls) == 2 and _plain(again) == _plain(drawn)
