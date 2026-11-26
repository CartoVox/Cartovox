"""Canals and dams survive rebuilds: each is laid, saved, drawn and exported
by the rebuild that applies it, a dam's drowned town moves away, and both are
gone with their edits, leaving the world as a rebuild without them makes it."""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from world.config import CONFIG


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


def _neck(world: Path):
    """A neck of land two to four cells wide with sea on both sides."""
    with np.load(world / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
        lake = np.asarray(saved["lake"], dtype=bool)
    sea = ~land & ~lake
    h, w = land.shape
    for row in range(h // 5, 4 * h // 5):
        for col in range(w):
            for k in (3, 4, 5):
                if sea[row, col] and sea[row, (col + k) % w] and all(
                        land[row, (col + j) % w] for j in range(1, k)):
                    return (row, col), (row, (col + k) % w), land.shape
    raise AssertionError("no neck of land in the test world")


def _dam_site(world: Path):
    """A line across a river whose reservoir fills, and a town under it if any."""
    from world.dams import MAX_LAND_SHARE, flood
    with np.load(world / "world_data.npz") as saved:
        elevation = np.asarray(saved["elevation"], dtype=float)
        land = np.asarray(saved["land"], dtype=bool)
        drainage = np.asarray(saved["drainage_km2"], dtype=float)
        river = np.asarray(saved["is_river"], dtype=bool)
    summary = json.loads((world / "world_summary.json").read_text())
    towns = [(row["row"], row["col"]) for key in ("cradles", "secondary_centres", "towns")
             for row in summary.get(key) or []]
    h, w = land.shape
    best = None
    for row, col in np.argwhere(river & land):
        for half in (2, 3):
            for line in ([(row, (col + k) % w) for k in range(-half, half + 1)],
                         [(row + k, col) for k in range(-half, half + 1) if 0 <= row + k < h]):
                found = flood(elevation, land, drainage, line, max_cells=int(MAX_LAND_SHARE * land.sum()))
                if found["status"] != "applied":
                    continue
                drowned = sum(1 for town in towns if found["mask"][town])
                score = (drowned > 0, -abs(int(found["mask"].sum()) - 6))
                if best is None or score > best[0]:
                    best = (score, line)
    assert best is not None, "no dam site in the test world"
    return best[1], land.shape


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("waterworks-rebuild")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=11, width=160, height=80, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=3, n_secondary=4, n_towns=24),
            atlas_enabled=False)
        # A rebuild settles the world on the grid every later rebuild uses;
        # the sites are found on it.
        plain = _rebuild(built, root / "plain", {})
        start, end, shape = _neck(plain)
        canal = {"id": "edit_canal_rebuild", "domain": "settlement", "action": "draw",
                 "feature_type": "canal", "points": [_lonlat(shape, *start), _lonlat(shape, *end)],
                 "lon": _lonlat(shape, *start)[0], "lat": _lonlat(shape, *start)[1]}
        line, shape = _dam_site(plain)
        dam = {"id": "edit_dam_rebuild", "domain": "settlement", "action": "draw",
               "feature_type": "dam", "points": [_lonlat(shape, *line[0]), _lonlat(shape, *line[-1])],
               "lon": _lonlat(shape, *line[0])[0], "lat": _lonlat(shape, *line[0])[1]}
        built_on = _rebuild(plain, root / "built-on", {"feature_removals": [canal, dam]})
        removed = _rebuild(built_on, root / "removed", {"feature_removals": []}, merge=False)
        again = _rebuild(plain, root / "again", {})
        yield dict(built=plain, built_on=built_on, removed=removed, plain=again)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_the_rebuild_cuts_the_canal_and_saves_it(worlds):
    world = worlds["built_on"]
    rows = json.loads((world / "canals.json").read_text())["canals"]
    assert len(rows) == 1 and rows[0]["edit_id"] == "edit_canal_rebuild"
    assert rows[0]["status"] == "applied" and rows[0]["name"]
    source = json.loads((world / "transport_source.json").read_text())
    assert source["settlement"]["canal_cells"]
    report = json.loads((world / "world_summary.json").read_text())["feature_edits"]["settlement"]
    assert any(item["id"] == "edit_canal_rebuild" and item["status"] == "applied" for item in report)


def test_the_rebuild_floods_the_reservoir_and_moves_the_drowned_towns(worlds):
    world = worlds["built_on"]
    row = json.loads((world / "dams.json").read_text())["dams"][0]
    assert row["status"] == "applied" and row["area_km2"] > 0 and row["volume_km3"] > 0
    assert len(row["flow"]["before_m3s"]) == len(row["flow"]["after_m3s"]) == 12
    reservoir = {tuple(cell) for cell in row["reservoir"]}
    summary = json.loads((world / "world_summary.json").read_text())
    standing = {(town["row"], town["col"]) for key in ("cradles", "secondary_centres", "towns")
                for town in summary.get(key) or []}
    assert not standing & reservoir
    # Every place the water covers is named, and stood there before.
    before = json.loads((worlds["built"] / "world_summary.json").read_text())
    names = before["names"]["cities"]
    was_there = sorted(names.get(f"{prefix}{index}") for prefix, key in
                       (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
                       for index, town in enumerate(before.get(key) or [], 1)
                       if (town["row"], town["col"]) in reservoir)
    assert row["submerged"] == was_there


def test_the_exports_and_the_overlay_carry_the_waterworks(worlds):
    from world.dams import waterworks
    from world.lore_map import build_lore_overlay
    world = worlds["built_on"]
    features = json.loads((world / "world_features.geojson").read_text())["features"]
    kinds = {row["properties"].get("type") for row in features}
    assert {"Canal", "Dam", "Reservoir"} <= kinds
    overlay = build_lore_overlay(str(world))
    assert {"canals", "dams"} <= {route["category"] for route in overlay["routes"]}
    assert any(area["category"] == "reservoirs" for area in overlay.get("areas") or [])
    reading = waterworks(str(world))
    assert [row["id"] for row in reading["canals"]] == ["edit_canal_rebuild"]
    assert [row["id"] for row in reading["dams"]] == ["edit_dam_rebuild"]


def test_withdrawing_them_takes_them_away_and_leaves_the_ground(worlds):
    """Withdrawn, the canal and the dam are gone and the ground is a plain
    rebuild's. A town the reservoir drowned keeps the site it moved to (a
    rebuild holds every settlement where it stands); restoring the revision
    from before the dam is what puts it back."""
    removed, plain = worlds["removed"], worlds["plain"]
    assert not (removed / "canals.json").exists() and not (removed / "dams.json").exists()
    source = json.loads((removed / "transport_source.json").read_text())["settlement"]
    assert "canal_cells" not in source
    assert source["sea_lanes"] == json.loads((plain / "transport_source.json").read_text())["settlement"]["sea_lanes"]
    peoples = {"realm", "realm_growth_km"}
    with np.load(removed / "world_data.npz") as a, np.load(plain / "world_data.npz") as b:
        assert sorted(a.files) == sorted(b.files)
        for name in set(a.files) - peoples:
            assert np.array_equal(a[name], b[name]), name
