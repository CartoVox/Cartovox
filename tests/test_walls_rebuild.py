"""Walls survive rebuilds (Delta V12): a wall the author drew over sea and
land is laid, named, saved, drawn and exported by the rebuild that applies
it, kept by every rebuild after it, and gone with its edit."""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from world.config import CONFIG


def _coast(world: Path):
    """A row where open sea meets land: (row, first land column)."""
    with np.load(world / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
    h, w = land.shape
    for row in range(h // 4, 3 * h // 4):
        for col in range(8, w - 8):
            if not land[row, col - 6:col].any() and land[row, col:col + 6].all():
                return row, col, land.shape
    raise AssertionError("no straight coast in the test world")


def _lonlat(shape, row, col):
    h, w = shape
    return [round(-180.0 + (col + 0.5) * 360.0 / w, 4), round(90.0 - (row + 0.5) * 180.0 / h, 4)]


def _rebuild(source: Path, target: Path, edits, *, merge: bool = True) -> Path:
    from world.override import resimulate_with_overrides
    if source != target:
        shutil.copytree(source, target)
    seed = int(json.loads((target / "world_config.json").read_text())["seed"])
    resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(target),
                              register=False, name_continuity=True, merge_existing=merge,
                              log_callback=lambda *_: None)
    return target


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("walls-rebuild")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=11, width=160, height=80, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=3, n_secondary=4, n_towns=20),
            atlas_enabled=False)
        row, col, shape = _coast(built)
        wall = {"id": "edit_wall_rebuild", "domain": "settlement", "action": "draw",
                "feature_type": "wall", "road_class": "sea_wall",
                "points": [_lonlat(shape, row - 1, col - 6), _lonlat(shape, row, col + 5)],
                "lat": _lonlat(shape, row, col)[1], "lon": _lonlat(shape, row, col)[0]}
        walled = _rebuild(built, root / "walled", {"feature_removals": [wall]})
        named = json.loads((walled / "walls.json").read_text())["walls"][0]["name"]
        # A later rebuild with nothing new, as Update to this version runs
        # one, replays the saved edits and keeps the wall.
        again = _rebuild(walled, root / "again", {})
        # Withdrawn as the Sculptor withdraws an applied edit: the edits
        # are submitted whole, without it.
        removed = _rebuild(walled, root / "removed", {"feature_removals": []}, merge=False)
        yield dict(built=built, walled=walled, again=again, removed=removed, wall=wall,
                   named=named, cell=(row, col), shape=shape)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_the_rebuild_lays_names_and_saves_the_wall(worlds):
    rows = json.loads((worlds["walled"] / "walls.json").read_text())["walls"]
    assert len(rows) == 1
    row = rows[0]
    assert row["edit_id"] == "edit_wall_rebuild" and row["kind"] == "sea_wall"
    assert row["crosses_coast"] and 0.0 < row["land_share"] < 1.0
    # Named in a tongue of the world, not left "Wall 1".
    assert row["name"] and row["name"] != "Wall 1" and row.get("name_language")
    report = json.loads((worlds["walled"] / "world_summary.json").read_text())["feature_edits"]
    assert any(item["id"] == "edit_wall_rebuild" and item["status"] == "applied"
               for item in report["settlement"])


def test_the_rebuilt_exports_carry_the_wall(worlds):
    world = worlds["walled"]
    features = json.loads((world / "world_features.geojson").read_text())["features"]
    names = [row["properties"]["name"] for row in features if row["properties"].get("type") == "Wall"]
    assert names == [worlds["named"]]
    assert 'id="layer-walls"' in (world / "vectors" / "world_map.svg").read_text()


def test_a_later_rebuild_keeps_the_wall_and_its_name(worlds):
    rows = json.loads((worlds["again"] / "walls.json").read_text())["walls"]
    assert [row["name"] for row in rows] == [worlds["named"]]


def test_withdrawing_the_edit_takes_the_wall_away(worlds):
    assert not (worlds["removed"] / "walls.json").exists()
    features = json.loads((worlds["removed"] / "world_features.geojson").read_text())["features"]
    assert not any(row["properties"].get("type") == "Wall" for row in features)


def test_the_wall_leaves_the_ground_and_the_routes_as_they_were(worlds):
    """A wall is not terrain and not a route: the rebuilt fields and the
    transport record are the ones a rebuild of the same world without it
    writes."""
    with np.load(worlds["walled"] / "world_data.npz") as walled, \
            np.load(worlds["removed"] / "world_data.npz") as removed:
        assert sorted(walled.files) == sorted(removed.files)
        for name in walled.files:
            assert np.array_equal(walled[name], removed[name]), name
    assert ((worlds["walled"] / "transport_source.json").read_bytes()
            == (worlds["removed"] / "transport_source.json").read_bytes())
