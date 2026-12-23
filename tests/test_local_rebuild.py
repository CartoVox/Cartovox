"""A local rebuild against a full one, on a small real world (world/local_rebuild.py).

A ridge raised on a continent's interior reaches a few per cent of the land.
Rebuilt locally, the world outside the edit's footprint is the saved world
cell for cell; inside it the rain is nearer what a full rebuild makes than the
saved rain is; and the world publishes and passes every saved-world check.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG


def _ridge_site(world: Path):
    """A lowland cell deep inside the land, between 12 and 30 degrees."""
    with np.load(world / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        elevation = saved["elevation"].astype(float)
        ice = saved["ice_fraction"] > 0
    h, w = land.shape
    depth = np.zeros(land.shape)
    inner = land.copy()
    for step in range(1, 12):
        depth[inner] = step
        shrunk = inner.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inner, shift, axis=axis)
        inner = shrunk
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)[:, None]
    band = (np.abs(lat) > 12) & (np.abs(lat) < 30)
    score = np.where(band & land & ~ice & (elevation < 900), depth, -1)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    return 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w


def _rebuild(built: Path, target: Path, edits, local, *, courses=None, log=None, stats=None, preview=None):
    """``built`` copied to ``target`` and rebuilt with ``edits``: (world, log,
    the cells the local rebuild widened its footprint by: captured courses and
    the deltas it built).

    ``courses`` replaces the captured courses the rebuild finds, given the
    ones it found; ``stats``, a dict, takes what the rebuild returned."""
    from world import edit_influence
    from world.override import resimulate_with_overrides
    shutil.copytree(built, target)
    log = [] if log is None else log
    recorded = []
    widen, find = edit_influence.Influence.widen, edit_influence.captured_courses

    def record(self, world_dir, grid, land, cells, **kwargs):
        recorded.append(np.asarray(cells, dtype=bool).copy())
        return widen(self, world_dir, grid, land, cells, **kwargs)

    seed = int(json.loads((target / "world_config.json").read_text())["seed"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(edit_influence.Influence, "widen", record)
        if courses is not None:
            patch.setattr(edit_influence, "captured_courses",
                          lambda *args, **kwargs: courses(find(*args, **kwargs)))
        result = resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(target),
                                           register=False, name_continuity=True,
                                           log_callback=log.append, local=local, preview_callback=preview)
    if stats is not None:
        stats.update(result or {})
    return target, "\n".join(log), (np.logical_or.reduce(recorded) if recorded else None)


def _footprint(built: Path, edits, captured):
    from world.edit_influence import analyse
    from world.sphere import Grid
    influence = analyse(str(built), {}, edits, check_saved_ground=False)
    if captured is not None:
        land = _fields(built, "land")["land"].astype(bool)
        radius = float(json.loads((built / "world_config.json").read_text()).get("radius_km", 6371.0))
        influence.widen(str(built), Grid(land.shape[1], land.shape[0], radius), land, captured)
    return influence


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("local-rebuild")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        lat, lon = _ridge_site(built)
        edits = {"elevation_nudges": [{
            "id": "edit_local_ridge", "lat": lat, "lon": lon, "radius_km": 110.0,
            "mode": "delta", "delta_m": 1200.0, "strength": 1.0, "aspect": 2.0,
            "bearing_deg": 0.0}]}

        local, local_log, captured = _rebuild(built, root / "local", edits, True)
        full, full_log, _captured = _rebuild(built, root / "full", edits, False)
        # The footprint the local rebuild used: the analysis's, widened by
        # any river the edit turned into another channel.
        influence = _footprint(built, edits, captured)
        yield SimpleNamespace(root=root, built=built, local=local, local_log=local_log,
                              full=full, full_log=full_log, edits=edits, influence=influence,
                              captured=captured)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _fields(world: Path, *names):
    with np.load(world / "world_data.npz") as saved:
        return {name: np.asarray(saved[name]) for name in names}


def test_a_small_ridge_rebuilds_only_the_area_around_it(worlds):
    assert worlds.influence.local, worlds.influence.report["blockers"]
    assert "solves that area again" in worlds.local_log
    # The log words the area as the review does: "less than 1%" or
    # "about 3%" of the world, never "0.0% of the land".
    assert re.search(r"the edit reaches (less than 1%|about \d+%) of the world",
                     worlds.local_log), worlds.local_log[-2000:]
    assert "climate solved again in a window" in worlds.local_log
    assert "not possible" not in worlds.local_log
    assert "tectonics" not in worlds.local_log
    # RB1 can reuse the tectonic stage for this ridge. The whole-world
    # choice still solves climate globally, even when that stage was kept.
    assert "climate: insolation" in worlds.full_log
    assert "climate solved again in a window" not in worlds.full_log
    summary = json.loads((worlds.local / "world_summary.json").read_text())
    solve = summary["local_rebuild"]["solves"][-1]
    assert solve["decision"] == "local"
    assert 0 < solve["climate"]["window"]["share_of_planet"] < 0.5
    provenance = json.loads((worlds.local / "moisture_provenance.json").read_text())
    assert provenance["local_solves"][-1]["window"] == solve["climate"]["window"]
    # A full rebuild solves the whole planet again and says nothing of it.
    assert "local_rebuild" not in json.loads((worlds.full / "world_summary.json").read_text())


def test_outside_the_footprint_the_world_is_the_saved_world(worlds):
    outside = ~worlds.influence.masks["ground"]
    # Routed again from the climate and ground at the archive's precision,
    # the water and the ground read off it outside are the saved world's to
    # the last bit, not just the rivers' courses.
    names = ("elevation", "precip_annual", "temp_annual", "temp_coldest", "is_river", "lake",
             "drainage_km2", "channel_receiver", "biome_id", "discharge_mean_m3s",
             "runoff_annual_mm", "aridity", "soil_fertility",
             # The soil-water year runs again over the spliced climate's seasons.
             "soil_water_pet_mm", "soil_water_aet_mm", "soil_water_deficit_mm",
             "soil_water_surplus_mm")
    saved, local = _fields(worlds.built, *names), _fields(worlds.local, *names)
    for name in names:
        assert np.array_equal(saved[name][outside], local[name][outside]), name


def test_inside_the_footprint_the_rain_is_nearer_a_full_rebuild(worlds):
    inside = worlds.influence.masks["climate"] & _fields(worlds.built, "land")["land"]
    saved, local, full = (_fields(world, "precip_annual")["precip_annual"].astype(float)[inside]
                          for world in (worlds.built, worlds.local, worlds.full))

    def relative(a, b):
        return float(np.mean(np.abs(a - b) / np.maximum(b, 50.0)))

    assert relative(local, full) < relative(saved, full)
    # The edit's own rain shadow and lift are there: the local rain moved.
    assert relative(local, saved) > 0.002
    # And the soil's year with it: the bucket ran on the window's seasons.
    surplus = [_fields(world, "soil_water_surplus_mm")["soil_water_surplus_mm"][inside]
               for world in (worlds.built, worlds.local)]
    assert np.any(surplus[0] != surplus[1])
    # The ridge stands as the erosion passes leave it, and is cooler by the
    # lapse rate.
    height = worlds.influence.masks["height"]
    elev = {name: _fields(world, "elevation", "temp_annual")
            for name, world in (("saved", worlds.built), ("local", worlds.local))}
    raised = elev["local"]["elevation"][height] > elev["saved"]["elevation"][height]
    assert raised.mean() > 0.9
    assert (elev["local"]["temp_annual"][height] <= elev["saved"]["temp_annual"][height] + 1e-6).all()


def test_the_edit_is_worn_inside_the_footprint_as_a_full_rebuild_wears_it(worlds):
    """The erosion passes run on the saved and the edited ground and the
    edited ground takes the difference (world/local_rebuild.wear): the ridge
    is worn nearer to the full rebuild's ridge than the sculpt alone."""
    summary = json.loads((worlds.local / "world_summary.json").read_text())
    wear = summary["local_rebuild"]["solves"][-1]["erosion"]
    assert wear["passes"] == 1 and wear["cells_worn"] > 0 and wear["lowered_m"] > 0
    assert "the edited ground worn" in worlds.local_log
    land = _fields(worlds.built, "land")["land"].astype(bool)
    ridge = worlds.influence.masks["height"] & land
    saved, local, full = (_fields(world, "elevation")["elevation"].astype(float)[ridge]
                          for world in (worlds.built, worlds.local, worlds.full))
    sculpted = saved + np.asarray(worlds.influence.delta, dtype=float)[ridge]
    assert np.mean(np.abs(local - full)) < 0.25 * np.mean(np.abs(sculpted - full))
    assert np.abs(local - full).max() < 1.0


def test_a_stamped_volcano_rebuilds_locally_as_a_full_rebuild_does(worlds):
    """A heightmap stamp (world/sculpt_stamp.py) is a painted stroke of one
    centre: its square is the footprint, rebuilt locally the world outside
    it is the saved world, and inside its ground is the full rebuild's to
    the tolerance the ridge above is held to."""
    lat, lon = _ridge_site(worlds.built)
    stamp = {"id": "edit_local_stamp", "mode": "stroke", "tool": "stamp",
             "path": [{"lat": lat, "lon": lon}], "radius_km": 250.0, "delta_m": 1000.0,
             "bearing_deg": 30.0, "hardness": 0.8, "strength": 1.0,
             "stamp_shape": "volcano", "stamp_blend": "add"}
    edits = {"elevation_nudges": [stamp]}
    local, log, captured = _rebuild(worlds.built, worlds.root / "stamp-local", edits, True)
    full, _log, _captured = _rebuild(worlds.built, worlds.root / "stamp-full", edits, False)
    try:
        assert "solves that area again" in log and "not possible" not in log, log[-2000:]
        influence = _footprint(worlds.built, edits, captured)
        assert influence.local, influence.report["blockers"]
        outside = ~influence.masks["ground"]
        saved = _fields(worlds.built, "elevation", "precip_annual", "is_river")
        stamped = _fields(local, "elevation", "precip_annual", "is_river")
        for name in saved:
            assert np.array_equal(saved[name][outside], stamped[name][outside]), name
        land = _fields(worlds.built, "land")["land"].astype(bool)
        cone = influence.masks["height"] & land
        assert cone.sum() >= 3
        before, after, whole = (_fields(world, "elevation")["elevation"].astype(float)[cone]
                                for world in (worlds.built, local, full))
        sculpted = before + np.asarray(influence.delta, dtype=float)[cone]
        assert (after - before).max() > 300.0
        assert np.mean(np.abs(after - whole)) < 0.25 * np.mean(np.abs(sculpted - whole))
        assert np.abs(after - whole).max() < 1.0
    finally:
        shutil.rmtree(local)
        shutil.rmtree(full)


GROUND_READING = {
    "flatten": {"tool": "flatten", "radius_km": 200.0, "target_m": 600.0, "hardness": 0.5,
                "strength": 0.8},
    "replace": {"tool": "stamp", "radius_km": 250.0, "delta_m": 800.0, "bearing_deg": 30.0,
                "hardness": 0.8, "strength": 1.0, "stamp_shape": "mesa",
                "stamp_blend": "replace"},
    "raise_to": {"tool": "stamp", "radius_km": 250.0, "delta_m": 800.0, "bearing_deg": 30.0,
                 "hardness": 0.8, "strength": 1.0, "stamp_shape": "volcano",
                 "stamp_blend": "raise"},
}


@pytest.mark.parametrize("name", sorted(GROUND_READING))
def test_an_edit_that_reads_the_ground_rebuilds_locally_as_a_full_rebuild_does(worlds, name):
    """A Flatten pulls the ground towards its level by a share, and a stamp
    raised or replaced to its surface stands on the ground's own level: the
    heights they set depend on the ground under them. A full rebuild lays
    them on the ground the tectonics left, before the ice and the rivers
    wear it; the local rebuild measures them on that ground too
    (world/local_rebuild.sculpted_ground), not on the worn ground the
    Sculptor shows, which lay some tens of metres away. Inside the edit the
    two agree to the ridge's tolerance."""
    lat, lon = _ridge_site(worlds.built)
    path = ([{"lat": lat, "lon": lon - 1.0}, {"lat": lat, "lon": lon + 1.0}]
            if name == "flatten" else [{"lat": lat, "lon": lon}])
    edit = {"id": f"edit_local_{name}", "mode": "stroke", "path": path, **GROUND_READING[name]}
    edits = {"elevation_nudges": [edit]}
    local, log, captured = _rebuild(worlds.built, worlds.root / f"{name}-local", edits, True)
    full, _log, _captured = _rebuild(worlds.built, worlds.root / f"{name}-full", edits, False)
    try:
        assert "solves that area again" in log and "not possible" not in log, log[-2000:]
        influence = _footprint(worlds.built, edits, captured)
        land = _fields(worlds.built, "land")["land"].astype(bool)
        moved = influence.masks["height"] & land
        assert moved.sum() >= 3
        before, after, whole = (_fields(world, "elevation")["elevation"].astype(float)[moved]
                                for world in (worlds.built, local, full))
        assert np.abs(after - before).max() > 200.0
        assert np.abs(after - whole).max() < 1.0
    finally:
        shutil.rmtree(local)
        shutil.rmtree(full)


def _line_points(world: Path, cells: int = 7):
    """Two points a straight run of ``cells`` land cells apart, away from ice
    and well inland, on the saved grid."""
    fields = _fields(world, "land", "ice_fraction")
    land = fields["land"].astype(bool) & (fields["ice_fraction"] <= 0)
    h, w = land.shape
    inland = land.copy()
    for shift in (-2, -1, 1, 2):
        inland &= np.roll(land, shift, axis=0) & np.roll(land, shift, axis=1)
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)
    for row in np.argsort(np.abs(np.abs(lat) - 30.0)):
        run = np.convolve(inland[row].astype(int), np.ones(cells, dtype=int), "valid")
        start = np.nonzero(run == cells)[0]
        if start.size:
            col = int(start[0])
            lon = lambda c: -180.0 + (c + 0.5) * 360.0 / w
            return [[lon(col), float(lat[row])], [lon(col + cells - 1), float(lat[row])]]
    raise AssertionError("no straight run of inland land")


@pytest.mark.parametrize("profile", [{}, {"valley_width_km": 250, "cut_depth_m": 80}],
                         ids=["drawn", "measured"])
def test_a_new_river_line_rebuilds_locally_and_cuts_its_valley(worlds, profile):
    """A river line on an eroding world used to need a full rebuild, because
    only a full rebuild ran the erosion passes that cut its valley."""
    line = {"id": "edit_line_local", "domain": "hydrology", "action": "draw",
            "feature_type": "river", "points": _line_points(worlds.built)}
    line.update(profile)
    edits = {"feature_removals": [line]}
    destination = "line-measured" if profile else "line"
    world, log, _captured = _rebuild(worlds.built, worlds.root / destination, edits, True)
    assert "solves that area again" in log and "not possible" not in log
    summary = json.loads((world / "world_summary.json").read_text())
    solve = summary["local_rebuild"]["solves"][-1]
    assert solve["decision"] == "local" and solve["erosion"]["cells_worn"] > 0
    row = next(item for item in summary["feature_edits"]["hydrology"]
               if item.get("id") == "edit_line_local")
    assert row["valley_cut_m"]["max"] > 10.0
    influence = _footprint(worlds.built, edits, None)
    saved, local = (_fields(w, "elevation")["elevation"] for w in (worlds.built, world))
    outside = ~influence.masks["ground"]
    assert np.array_equal(saved[outside], local[outside])
    from world.river_inclusion import inclusion_mask
    cells = inclusion_mask([line], saved.shape[1], saved.shape[0])
    assert float(np.mean((saved - local)[cells])) > 5.0


def _coast_edit(built: Path):
    """A coastal lowland sunk 250 m, moving the coast without making or
    closing a landmass or a sea, that the analysis rebuilds locally."""
    from world.edit_influence import analyse
    with np.load(built / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        elevation = saved["elevation"].astype(float)
        # Ground the ice age wore can rebuild whole for its fjords.
        ice = (saved["ice_fraction"] > 0) | (saved["glacial_intensity"] > 0.01)
    h, w = land.shape
    sea = ~land
    coast = land & (np.roll(sea, 1, 0) | np.roll(sea, -1, 0)
                    | np.roll(sea, 1, 1) | np.roll(sea, -1, 1))
    rows, cols = np.nonzero(coast & (elevation < 400) & ~ice)
    for row, col in zip(rows[::7], cols[::7]):
        lat = 90.0 - (row + 0.5) * 180.0 / h
        if abs(lat) > 62:
            continue
        edits = {"elevation_nudges": [{
            "id": "edit_local_coast", "lat": lat, "lon": -180.0 + (col + 0.5) * 360.0 / w,
            "radius_km": 160.0, "mode": "delta", "delta_m": -250.0, "strength": 1.0,
            "aspect": 1.0, "bearing_deg": 0.0}]}
        report = analyse(str(built), {}, edits, check_saved_ground=False).report
        moved = [int(found.group(1)) for reason in report["components"]["water"]["reasons"]
                 for found in [re.search(r"the coast moves on (\d+) cells", reason)] if found]
        if report["decision"] == "local" and moved and moved[0] >= 2:
            return edits
    pytest.skip("no coastal lowland on this world moves the coast locally")


def test_an_edit_that_moves_the_coast_rebuilds_locally_on_a_full_rebuilds_land(worlds):
    """Edits beside the sea used to rebuild the whole world because the coast
    moved; a coast moved without making or closing a landmass or a sea is
    rebuilt around the edit, on the land a full rebuild reads after it."""
    edits = _coast_edit(worlds.built)
    world, log, captured = _rebuild(worlds.built, worlds.root / "coast", edits, True)
    assert "solves that area again" in log and "not possible" not in log, log[-2000:]
    full, _full_log, _ = _rebuild(worlds.built, worlds.root / "coast-full", edits, False)
    names = ("land", "precip_annual", "elevation")
    saved, local, whole = (_fields(w, *names) for w in (worlds.built, world, full))
    assert not np.array_equal(saved["land"], whole["land"])
    assert np.array_equal(local["land"], whole["land"])
    outside = ~_footprint(worlds.built, edits, captured).masks["ground"]
    for name in names:
        assert np.array_equal(saved[name][outside], local[name][outside]), name
    from world.scientific_validation import validate_saved_world
    checked = validate_saved_world(world)
    assert checked["passed"] and checked["integrity_passed"]
    assert checked["counts"]["error"] == 0


def test_a_coast_moved_into_a_new_landmass_or_strait_rebuilds_the_whole_world():
    from world.edit_influence import COAST_LOCAL_MAX_KM2, coast_reason
    from world.sphere import Grid
    grid = Grid(360, 180, 6371.0)
    land = np.zeros((180, 360), dtype=bool)
    land[40:80, 50:100] = True
    land[40:80, 110:150] = True
    none = np.zeros_like(land)
    # A bay cut into a coast: no landmass or sea made or closed.
    bay = none.copy()
    bay[40, 60] = True
    assert coast_reason(grid, land, none, bay) is None
    # Ground raised between two landmasses joins them.
    isthmus = none.copy()
    isthmus[60, 100:110] = True
    assert "landmass" in coast_reason(grid, land, isthmus, none)
    # An island raised out of the open sea is a landmass of its own.
    island = none.copy()
    island[15, 200] = True
    assert "landmass" in coast_reason(grid, land, island, none)
    # A channel cut through the ring round an inland sea opens a strait.
    ringed = land.copy()
    ringed[100:130, 200:240] = True
    ringed[105:125, 205:235] = False
    strait = none.copy()
    strait[110, 200:205] = True
    assert "strait" in coast_reason(grid, ringed, none, strait)
    # A coast moved over more than the far field holds is solved whole.
    wide = none.copy()
    wide[40:80, 50] = True
    assert float(grid.cell_area_km2[wide].sum()) > COAST_LOCAL_MAX_KM2
    assert "ocean currents" in coast_reason(grid, land, none, wide)


STAMP_FOLD = {"tool": "stamp", "stamp_shape": "mesa", "stamp_blend": "replace",
              "base_m": 400.0, "bearing_deg": 15.0}


@pytest.mark.parametrize("painted", [{"tool": "raise"}, STAMP_FOLD], ids=["raise", "stamp"])
def test_a_stroke_from_a_finer_map_keeps_its_mean_where_it_was_painted(worlds, painted):
    """A stroke painted on a region map folds into the world as its mean over
    its world cell. The world's wear leaves it (the region erodes its
    shape): rebuilt in full or locally, that cell rises by exactly the fold,
    and the rest of the world's ground is the saved world's
    (docs/scientific-evidence/stroke-footprint-2026-10-30). A stamp painted
    there is held so too."""
    lat, lon = _ridge_site(worlds.built)
    h, w = _fields(worlds.built, "land")["land"].shape
    row, col = int((90.0 - lat) / (180.0 / h)), int((lon + 180.0) / (360.0 / w))
    path = ([{"lat": lat, "lon": lon}] if painted["tool"] == "stamp"
            else [{"lat": lat, "lon": lon - 0.1}, {"lat": lat, "lon": lon + 0.1}])
    fold = {"id": "edit_region_footprint", "mode": "fold", "domain": "terrain",
            "action": "reshape", **painted, "path": path,
            "radius_km": 2.5, "hardness": 0.3, "strength": 1.0, "delta_m": 300.0,
            "made_on": {"map": "region", "region": "r0123456789", "level": "standard",
                        "step": 1, "detail_km": 1.28},
            "fold": {"grid": [h, w], "cells": [row * w + col], "delta_m": [0.8]}}
    edits = {"elevation_nudges": [fold]}
    saved = _fields(worlds.built, "elevation")["elevation"].astype(np.float64)
    full, _log, _captured = _rebuild(worlds.built, worlds.root / "fold-full", edits, False)
    local, log, _captured = _rebuild(worlds.built, worlds.root / "fold-local", edits, True)
    assert "solves that area again" in log and "not possible" not in log
    for world in (full, local):
        rose = _fields(world, "elevation")["elevation"].astype(np.float64) - saved
        assert rose[row, col] == pytest.approx(0.8, abs=1e-3)
        rose[row, col] = 0.0
        assert np.abs(rose).max() < 1e-3, world.name
    for world in (worlds.root / "fold-full", worlds.root / "fold-local"):
        shutil.rmtree(world)


def _worn_into(cell):
    """The local rebuild's wear, with ``cell`` worn 0.1 m more."""
    from world import local_rebuild
    real_wear = local_rebuild.wear

    def worn(*args, **kwargs):
        before, record, cut = real_wear(*args, **kwargs)
        before = before.copy()
        before[cell] -= 0.1
        return before, record, cut
    return worn


def test_ground_worn_under_a_drowned_valley_in_the_edited_basins_drowns_it_again(
        worlds, tmp_path, monkeypatch):
    """Since Delta V12 an edit that moved ground within reach of a valley the
    sea drowned rebuilt the whole world. The valleys within reach of the
    moved ground, in the edited basins, are drowned again on it, as a full
    rebuild drowns them: the edit stays local, the saved world verifies, and
    every other drowned valley is the saved one to the byte."""
    from world import local_rebuild
    from world.scientific_validation import validate_saved_world
    form = _fields(worlds.built, "coastal_form_m")["coastal_form_m"]
    water = worlds.influence.masks["water"]
    inside = np.argwhere((form != 0) & water)
    assert inside.size, "no valley the sea drowned lies in the edit's basins"
    drowned = tuple(int(v) for v in inside[0])
    monkeypatch.setattr(local_rebuild, "wear", _worn_into(drowned))
    stats = {}
    world, log, captured = _rebuild(worlds.built, tmp_path / "drowned", worlds.edits, True,
                                    stats=stats)
    assert stats.get("rebuilt") == "local", log
    assert "within reach of the edit drowned again" in log, log
    checks = {row["id"]: row["status"] for row in validate_saved_world(world)["checks"]}
    assert checks["hydrology.terrain_repair"] == "pass"
    local = _fields(world, "coastal_form_m")["coastal_form_m"]
    outside = ~_footprint(worlds.built, worlds.edits, captured).masks["water"]
    assert local[outside].tobytes() == form[outside].tobytes()
    record = json.loads((world / "world_summary.json").read_text())
    assert record["local_rebuild"]["solves"][-1]["coastal_forms"]["cells_taken_out"] > 0


def test_ground_worn_under_a_drowned_valley_outside_the_edited_basins_rebuilds_the_whole_world(
        worlds, tmp_path, monkeypatch):
    """A valley held as the sea left it must stand on the ground it drowned.
    The saved heights of one outside the edited basins are kept, so ground
    moved under it (here, worn 0.1 m by hand) would fail the saved-world
    check on the drainage repair: the rebuild runs in full instead."""
    from world import local_rebuild, override

    class Full(Exception):
        pass

    def whole_world(ctx):
        raise Full()

    form = _fields(worlds.built, "coastal_form_m")["coastal_form_m"]
    away = np.argwhere((form != 0) & ~worlds.influence.masks["water"])
    assert away.size, "every valley the sea drowned lies in the edit's basins"
    drowned = tuple(int(v) for v in away[0])
    monkeypatch.setattr(override, "_simulate_world", whole_world)
    monkeypatch.setattr(local_rebuild, "wear", _worn_into(drowned))
    log = []
    with pytest.raises(Full):
        _rebuild(worlds.built, tmp_path / "drowned", worlds.edits, True, log=log)
    said = "\n".join(log)
    assert ("a local rebuild was not possible (the edit moves ground under a valley the sea "
            "drowned outside the edited basins); simulating the whole world") in said, said


def test_roundoff_below_the_read_height_does_not_reopen_a_distant_valley(
        worlds, tmp_path, monkeypatch):
    """A one-ulp wear difference vanishes before routing at archive precision.
    The same valley worn 0.1 m in the test above must still force a full solve.
    """
    from world import local_rebuild
    form = _fields(worlds.built, "coastal_form_m")["coastal_form_m"]
    away = np.argwhere((form != 0) & ~worlds.influence.masks["water"])
    assert away.size
    cell = tuple(away[0])
    wear = local_rebuild.wear

    def rounded(*args, **kwargs):
        before, record, cut = wear(*args, **kwargs)
        before = before.copy()
        changed = np.nextafter(before[cell], -np.inf)
        assert changed != before[cell] and np.float32(changed) == np.float32(before[cell])
        before[cell] = changed
        return before, record, cut

    monkeypatch.setattr(local_rebuild, "wear", rounded)
    stats = {}
    world, log, _ = _rebuild(worlds.built, tmp_path / "rounded", worlds.edits, True, stats=stats)
    assert stats["rebuilt"] == "local", log
    assert _fields(world, "coastal_form_m")["coastal_form_m"][cell] == form[cell]


def _delta_site(world: Path):
    """A land cell three cells in from the largest delta's river mouth."""
    summary = json.loads((world / "world_summary.json").read_text())
    fans = (summary.get("delta_building") or {}).get("deltas") or []
    assert fans, "the test world builds no delta"
    land = _fields(world, "land")["land"].astype(bool)
    h, w = land.shape
    inner = land.copy()
    for _step in range(2):
        shrunk = inner.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inner, shift, axis=axis)
        inner = shrunk
    apex = divmod(int(fans[0]["apex"]), w)
    rows, cols = np.nonzero(inner)
    near = np.maximum(np.abs(rows - apex[0]), np.minimum(np.abs(cols - apex[1]),
                                                         w - np.abs(cols - apex[1])))
    k = int(np.argmin(near))
    return 90.0 - (rows[k] + 0.5) * 180.0 / h, -180.0 + (cols[k] + 0.5) * 360.0 / w


def test_an_edit_by_a_delta_builds_it_again_and_stays_local(worlds):
    """Since Delta V12 a local rebuild held every delta the world built out
    into the sea, and an edit that reshaped one rebuilt the whole world. The
    deltas whose rivers run through the edited basins are now taken out and
    built again, as a full rebuild builds them, with new ones at the mouths
    there: the edit stays local, the saved world verifies, every other delta
    stands as saved to the byte, and the deltas report lists the fans the
    world has."""
    from world.scientific_validation import validate_saved_world
    lat, lon = _delta_site(worlds.built)
    edits = {"elevation_nudges": [{
        "id": "edit_by_delta", "lat": lat, "lon": lon, "radius_km": 150.0,
        "mode": "delta", "delta_m": 1500.0, "strength": 1.0, "aspect": 1.0,
        "bearing_deg": 0.0}]}
    stats = {}
    world, log, captured = _rebuild(worlds.built, worlds.root / "delta", edits, True,
                                    stats=stats)
    assert stats.get("rebuilt") == "local", log
    assert "in the edited basins taken out" in log, log
    summary = json.loads((world / "world_summary.json").read_text())
    record = summary["local_rebuild"]["solves"][-1]["deltas"]
    assert record["taken_out"] >= 1, record
    checks = {row["id"]: row["status"] for row in validate_saved_world(world)["checks"]}
    assert checks["hydrology.terrain_repair"] == "pass"
    assert checks["hydrology.lake_flux"] == "pass"
    built = _fields(worlds.built, "delta_built_ground", "elevation")
    local = _fields(world, "delta_built_ground", "elevation", "land")
    footprint = _footprint(worlds.built, edits, captured).masks["water"]
    from world.edit_influence import _dilate
    outside = ~_dilate(footprint, 1)
    assert local["delta_built_ground"][outside].tobytes() == \
        built["delta_built_ground"][outside].tobytes()
    held = built["delta_built_ground"] & outside
    assert local["elevation"][held].tobytes() == built["elevation"][held].tobytes()
    # The fans are low land, and the report lists them.
    fans = local["delta_built_ground"]
    assert local["land"][fans].all() and (local["elevation"][fans] > 0).all()
    report = summary["delta_building"]
    assert report["fans"] == len(report["deltas"]) == record["held"] + record["built"]
    from world.sphere import Grid
    grid = Grid(fans.shape[1], fans.shape[0], float(json.loads(
        (world / "world_config.json").read_text()).get("radius_km", 6371.0)))
    assert report["area_km2"] == pytest.approx(float(grid.cell_area_km2[fans].sum()), abs=1.0)


def test_a_local_rebuild_holds_the_outlets_outside_the_edited_basins(worlds):
    """The outlets a full rebuild cut (world/basin_outlets.py) are read off
    whole basins' water: a local rebuild cuts again only those of the lakes
    the edited ground reaches, and every other stands as saved, to the byte."""
    built = _fields(worlds.built, "outlet_incision_m", "elevation")
    local = _fields(worlds.local, "outlet_incision_m", "elevation")
    cut = built["outlet_incision_m"] != 0
    assert cut.any(), "the test world cuts no lake outlet"
    outside = ~worlds.influence.masks["water"]
    np.testing.assert_array_equal(local["outlet_incision_m"][outside],
                                  built["outlet_incision_m"][outside])
    np.testing.assert_array_equal(local["elevation"][cut & outside],
                                  built["elevation"][cut & outside])


def test_deltas_and_barriers_past_a_valleys_reach_of_the_edit_stand_as_built(worlds):
    """The coast's own works are built again only within a drowned valley's
    reach (world/coastal_forms.MAX_REACH_KM) of the ground the edit moves:
    past it a delta and a barrier stand as the sea built them, their river's
    new load left to the next whole rebuild (a local rebuild may differ
    from a whole one)."""
    from world.coastal_forms import MAX_REACH_KM
    from world.edit_influence import _dilate
    names = ("delta_built_ground", "coastal_deposit_kind")
    built, local = _fields(worlds.built, *names), _fields(worlds.local, *names)
    h = built["delta_built_ground"].shape[0]
    radius = float(json.loads((worlds.built / "world_config.json").read_text()).get(
        "radius_km", 6371.0))
    reach = int(np.ceil(MAX_REACH_KM / (np.pi * radius / h)))
    far = ~_dilate(np.asarray(worlds.influence.delta) != 0, reach)
    assert far.any()
    for name in names:
        np.testing.assert_array_equal(local[name][far], built[name][far], err_msg=name)


def _outlet_site(world: Path):
    """A cut lake outlet inland, clear of ice, of the ground the ice age wore
    and of the ground the sea shaped."""
    with np.load(world / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        ice = saved["ice_fraction"] > 0
        cut = saved["outlet_incision_m"] != 0
        sea_made = np.zeros(land.shape, dtype=bool)
        for key in ("coastal_form_m", "coastal_deposit_m", "delta_built_ground"):
            if key in saved.files:
                sea_made |= np.asarray(saved[key]) != 0
    inland = land.copy()
    for _step in range(3):
        shrunk = inland.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inland, shift, axis=axis)
        inland = shrunk
    far = np.zeros(land.shape)
    reached = sea_made.copy()
    for step in range(1, 41):
        grown = reached.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            grown |= np.roll(reached, shift, axis=axis)
        far[~grown] = step
        reached = grown
    score = np.where(cut & inland & ~ice & ~_ice_age_ground(world), far, -1)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    assert score[row, col] > 0, "the test world cuts no lake outlet inland"
    h, w = land.shape
    return 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w


def _outlet_edits(world: Path):
    lat, lon = _outlet_site(world)
    return {"elevation_nudges": [{
        "id": "edit_on_outlet", "lat": lat, "lon": lon, "radius_km": 150.0,
        "mode": "delta", "delta_m": 1500.0, "strength": 1.0, "aspect": 1.0,
        "bearing_deg": 0.0}]}


@pytest.fixture(scope="module")
def outlet_edit(worlds):
    """The world rebuilt locally with an edit on a cut lake outlet."""
    edits = _outlet_edits(worlds.built)
    stats = {}
    world, log, captured = _rebuild(worlds.built, worlds.root / "outlet", edits, True,
                                    stats=stats)
    return SimpleNamespace(world=world, log=log, captured=captured, stats=stats, edits=edits)


def test_an_edit_on_a_cut_lake_outlet_cuts_it_again_and_stays_local(worlds, outlet_edit):
    """Since Delta V12 a local rebuild held every outlet as cut, so an edit
    that wore the ground under one could sink it below the sea into a dry
    pit (hydrology.lake_flux), and that edit rebuilt the whole world. The
    lakes the edited ground reaches now cut their outlets again, as a full
    rebuild cuts them: the edit stays local, the saved world verifies, and
    the outlets outside the edit's basins are the saved ones to the byte."""
    from world.scientific_validation import validate_saved_world
    world, log, captured = outlet_edit.world, outlet_edit.log, outlet_edit.captured
    edits, stats = outlet_edit.edits, outlet_edit.stats
    assert stats.get("rebuilt") == "local", log
    assert "lakes the edit reaches settled again" in log
    summary = json.loads((world / "world_summary.json").read_text())
    outlets = summary["local_rebuild"]["solves"][-1]["lake_outlets"]
    assert outlets["reopened_cells"] > 0 and outlets["cut_again"] > 0, outlets
    checks = {row["id"]: row["status"] for row in validate_saved_world(world)["checks"]}
    assert checks["hydrology.terrain_repair"] == "pass"
    assert checks["hydrology.lake_flux"] == "pass"
    built = _fields(worlds.built, "outlet_incision_m", "elevation")
    local = _fields(world, "outlet_incision_m", "elevation", "land")
    outside = ~_footprint(worlds.built, edits, captured).masks["water"]
    assert local["outlet_incision_m"][outside].tobytes() == \
        built["outlet_incision_m"][outside].tobytes()
    # Every cut in the edit's basins, cut again or held as saved, only into
    # land and never below the sea. Outside the edit the cuts are the full
    # build's, checked above; there the sea's own shaping can take a cut
    # coastal outlet into the sea afterwards (coastal_form_m).
    cut = (local["outlet_incision_m"] != 0) & ~outside
    assert ((local["outlet_incision_m"] != built["outlet_incision_m"]) & cut).any()
    assert local["land"][cut].all() and (local["elevation"][cut] > 0).all()
    record = json.loads((world / "climate_coupling.json").read_text())["terrain_repair"]
    # Cut on the first climate or on the final one, as a full build's two
    # outlet passes cut them.
    passes = record["outlet_incision_local"]
    assert sum(passes[name]["outcomes"].get("applied", 0)
               for name in ("first", "after_climate") if name in passes) > 0


def _saved_hydrology(world: Path):
    """The saved ground's hydrology, as a local rebuild reads it back."""
    from world.generation_policy import story_config
    from world.local_rebuild import saved_ground
    from world.manifest import read_json
    from world.override import _resolved_config_for_world, get_world_overrides
    from world.sphere import Grid
    from world.terrain_datum import generation_config
    seed = int(json.loads((world / "world_config.json").read_text())["seed"])
    cfg = generation_config(_resolved_config_for_world(str(world), seed, "balanced", {}),
                            saved_world=True)
    ctx = SimpleNamespace(out_dir=str(world), cfg=cfg,
                          grid=Grid(cfg.width, cfg.height, cfg.radius_km),
                          seed=seed, preset="balanced", names_before=None, name_continuity=False,
                          previous_summary=read_json(str(world / "world_summary.json"), {}))
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    return saved_ground(ctx, get_world_overrides(str(world))).hyd


def test_an_edit_by_a_second_pass_outlet_drowns_no_valley_a_full_rebuild_keeps(
        worlds, outlet_edit):
    """A full rebuild drowns its valleys before its second outlet pass cuts,
    on its final rain (world/override.py); a local rebuild drowned them on
    the ground that already held the saved second pass's cuts. Through such
    an outlet a lake's whole basin reached the sea at a valley the full
    rebuild's water hardly reaches, and the sea drowned it: land at 77 m
    went to -65 m where the saved and the full rebuild keep land (RD55,
    lake outlet incision -65/-112/-72 m on the epoch-228 fixture world). The
    saved world keeps the second pass's cuts apart, and the local rebuild
    drowns and reads its mouths on the ground before them."""
    full, full_log, _captured = _rebuild(worlds.built, worlds.root / "outlet-full",
                                         outlet_edit.edits, False)
    names = ("land", "coastal_form_m", "elevation")
    built, local, whole = (_fields(world, *names)
                           for world in (worlds.built, outlet_edit.world, full))
    drowned_here = ((local["coastal_form_m"] != built["coastal_form_m"])
                    & ~local["land"].astype(bool) & whole["land"].astype(bool))
    assert not drowned_here.any(), [
        (int(r), int(c), float(built["elevation"][r, c]), float(local["elevation"][r, c]),
         float(whole["elevation"][r, c])) for r, c in zip(*np.nonzero(drowned_here))]
    # The second pass's cuts are kept apart from the total, in the saved
    # world and in the one the local rebuild saves for the next.
    for world in (worlds.built, outlet_edit.world):
        hyd = _saved_hydrology(world)
        late = np.asarray(hyd.outlet_incision_late_m)
        total = np.asarray(hyd.outlet_incision_m)
        assert (late <= 0).all() and ((late != 0) <= (total != 0)).all()
    late = np.asarray(_saved_hydrology(worlds.built).outlet_incision_late_m)
    record = json.loads((worlds.built / "climate_coupling.json").read_text())
    assert int((late != 0).sum()) == record["outlet_cuts_after_climate"]["cells"]


def _ice_age_ground(world: Path):
    """The ground the ice age's glaciers wore, and the cells beside it."""
    from world.edit_influence import _dilate
    return _dilate(_fields(world, "glacial_intensity")["glacial_intensity"] > 0, 2)


def _hollow_site(world: Path):
    """A cut lake outlet inland, standing high enough for a hollow, off the
    ground the ice age wore."""
    with np.load(world / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        elevation = saved["elevation"].astype(float)
        ice = saved["ice_fraction"] > 0
        cut = saved["outlet_incision_m"] != 0
    inland = land.copy()
    for _step in range(2):
        shrunk = inland.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inland, shift, axis=axis)
        inland = shrunk
    score = np.where(cut & inland & ~ice & ~_ice_age_ground(world), elevation, -1.0)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    assert score[row, col] > 350.0, "the test world has no cut outlet for a hollow"
    h, w = land.shape
    return 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w


def test_a_hollow_by_a_cut_outlet_rebuilds_locally_as_a_full_rebuild_does(worlds):
    """A lowered patch, worn by the erosion passes and reopening the outlet
    cut beside it, stands where a full rebuild leaves it, as a raised ridge
    does; outside the edit's basins the world is the saved one to the byte.
    (Settled on the final climate rather than the first, a Sketch world's
    hollow came out 73 m above a full rebuild's: see the test below.)"""
    lat, lon = _hollow_site(worlds.built)
    edits = {"elevation_nudges": [{
        "id": "edit_hollow", "lat": lat, "lon": lon, "radius_km": 200.0,
        "mode": "delta", "delta_m": -250.0, "strength": 1.0, "aspect": 1.0,
        "bearing_deg": 0.0}]}
    stats = {}
    local, log, captured = _rebuild(worlds.built, worlds.root / "hollow-local", edits, True,
                                    stats=stats)
    full, _log, _captured = _rebuild(worlds.built, worlds.root / "hollow-full", edits, False)
    assert stats.get("rebuilt") == "local", log
    summary = json.loads((local / "world_summary.json").read_text())
    assert summary["local_rebuild"]["solves"][-1]["lake_outlets"]["reopened_cells"] > 0
    footprint = _footprint(worlds.built, edits, captured)
    land = _fields(worlds.built, "land")["land"].astype(bool)
    hollow = footprint.masks["height"] & land
    assert (np.asarray(footprint.delta)[hollow] < 0).all()
    saved, here, there = (_fields(world, "elevation")["elevation"].astype(float)
                          for world in (worlds.built, local, full))
    sculpted = saved + np.asarray(footprint.delta, dtype=float)
    # The erosion and the outlet cut moved it far off the sculpt alone.
    assert np.abs(sculpted - there)[hollow].max() > 10.0
    assert np.abs(here - there)[hollow].max() < 1.0
    outside = ~footprint.masks["water"]
    for name in ("elevation", "outlet_incision_m", "lake", "channel_receiver"):
        before, after = _fields(worlds.built, name)[name], _fields(local, name)[name]
        assert before[outside].tobytes() == after[outside].tobytes(), name
    shutil.rmtree(local)
    shutil.rmtree(full)


def _saved_ground(built: Path):
    """The ground ``built`` was last rebuilt on, with the context it was read in."""
    from world.generation_policy import story_config
    from world.local_rebuild import saved_ground
    from world.manifest import read_json
    from world.override import _resolved_config_for_world, get_world_overrides
    from world.sphere import Grid
    from world.terrain_datum import generation_config
    world = str(built)
    cfg = generation_config(_resolved_config_for_world(world, 7, "balanced", {}),
                            saved_world=True)
    ctx = SimpleNamespace(out_dir=world, cfg=cfg, grid=Grid(cfg.width, cfg.height, cfg.radius_km),
                          seed=7, preset="balanced", names_before=None, name_continuity=False,
                          previous_summary=read_json(os.path.join(world, "world_summary.json"), {}))
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    return ctx, saved_ground(ctx, get_world_overrides(world))


def test_a_full_rebuild_keeps_the_climate_its_first_outlet_pass_read(worlds):
    """The lakes the first outlet pass settled, settled again on the saved
    ground before its outlets and the kept first climate, overflow as that
    pass recorded them."""
    from world.hydrology import Hydrology
    from world.local_rebuild import on_first_climate
    ctx, ground = _saved_ground(worlds.built)
    cfg = ctx.cfg
    hyd = ground.hyd
    assert hyd.first_climate["seasons"], "the full rebuild kept no first climate"
    repaired = (np.asarray(hyd.terrain_repair_before_m, dtype=np.float64)
                + np.asarray(hyd.terrain_repair_delta_m, dtype=np.float64))
    fans = np.zeros(ground.land.size, dtype=bool)
    for fan in hyd.built_deltas or []:
        fans[np.asarray(fan["cells"], dtype=np.int64)] = True
    form = getattr(hyd, "coastal_form_m", None)
    deposit = getattr(hyd, "coastal_deposit_m", None)
    read_land = ground.land & ~fans.reshape(ground.land.shape)
    if deposit is not None:
        read_land &= ~(np.asarray(deposit) != 0)
    if form is not None:
        read_land |= np.asarray(form) != 0

    def outflows(climate):
        water = Hydrology(ctx.grid, cfg, repaired, read_land, climate.precip_annual,
                          climate.temp_annual, climate=climate, glaciation=ground.glacial,
                          tectonics=ground.tec).settle_lakes()
        year = float(water.lake_routing.get("seconds_per_year") or 365.25 * 86400.0)
        return {int(node.pit): float(node.outflow_m3yr) / year for node in water.lake_nodes}

    recorded = json.loads((worlds.built / "climate_coupling.json").read_text())
    lakes = [row for row in recorded["terrain_repair"]["outlet_incision"]["lakes"]
             if row["status"] == "applied"]
    assert lakes, "the test world's first outlet pass cut no outlet"
    first = outflows(on_first_climate(ground.clim, hyd.first_climate))
    for row in lakes:
        assert first[row["pit"]] == pytest.approx(row["outflow_m3s"], rel=1e-3, abs=0.01), row
    # Settled on the final climate, they overflow otherwise.
    final = outflows(ground.clim)
    assert any(abs(final.get(row["pit"], 0.0) - row["outflow_m3s"]) > 0.05 * row["outflow_m3s"]
               for row in lakes)


def test_the_first_climate_carries_the_edits_own_rain(worlds):
    """The first outlet pass and the mouths' rivers read the first climate. A
    full rebuild solves it on the edited ground; the local rebuild lays the
    window's change on the saved one, and keeps it for the next edit."""
    saved, local, full = (_saved_ground(world)[1].hyd.first_climate
                          for world in (worlds.built, worlds.local, worlds.full))
    window = worlds.influence.masks["climate"]
    land = window & _fields(worlds.built, "land")["land"].astype(bool)
    ridge = worlds.influence.masks["height"] & land

    def off(first, name, where):
        return float(np.abs(np.asarray(first[name], dtype=float)
                            - np.asarray(full[name], dtype=float))[where].mean())

    assert off(local, "precip_annual", land) < 0.6 * off(saved, "precip_annual", land)
    assert off(local, "temp_annual", ridge) < 0.2 * off(saved, "temp_annual", ridge)
    for name in ("precip_annual", "temp_annual"):
        assert saved[name][~window].tobytes() == local[name][~window].tobytes(), name
    for name, season in saved["seasons"].items():
        assert set(local["seasons"][name]) == set(season)
        for key, values in season.items():
            there = local["seasons"][name][key]
            assert there.dtype == values.dtype
            assert values[~window].tobytes() == there[~window].tobytes(), (name, key)


def _ice_edit(world: Path, near_fjords: bool, ring=None):
    """A hollow on ground the ice age wore (and no ice stands on now), far
    from the troughs it cut below the sea, or beside one, or ``ring`` (from,
    to) cells from the nearest; None when the world has no such ground."""
    from world.edit_influence import _dilate
    saved = _fields(world, "glacial_intensity", "land", "ice_fraction", "fjord_density")
    land = saved["land"].astype(bool)
    worn = (saved["glacial_intensity"] > 0.2) & land & (saved["ice_fraction"] <= 0)
    h, w = land.shape
    troughs = (saved["fjord_density"] >= 0.5) & ~land
    if ring is not None:
        cells = np.argwhere(worn & _dilate(troughs, ring[1]) & ~_dilate(troughs, ring[0]))
    elif near_fjords:
        cells = np.argwhere(worn & _dilate(troughs, 1))
    else:
        cells = np.argwhere(worn & ~_dilate(troughs, 12))
    if not len(cells):
        return None
    row, col = cells[0]
    return {"elevation_nudges": [{
        "id": "edit_glacial_hollow", "lat": 90.0 - (row + 0.5) * 180.0 / h,
        "lon": -180.0 + (col + 0.5) * 360.0 / w, "radius_km": 150.0, "mode": "delta",
        "delta_m": -100.0, "strength": 1.0, "aspect": 1.0, "bearing_deg": 0.0}]}


def test_a_hollow_on_ground_the_ice_age_wore_rebuilds_locally_away_from_fjords(worlds):
    """The glaciers wear an edit again inside its footprint
    (local_rebuild.glaciate_again), so ground they wore no longer rebuilds
    the whole world; where it changes the climate over a trough the ice cut
    below the sea it still does (docs/scientific-evidence/local-ice-2026-11-10)."""
    from world.edit_influence import analyse
    away = _ice_edit(worlds.built, near_fjords=False)
    near = _ice_edit(worlds.built, near_fjords=True)
    if away is None and near is None:
        pytest.skip("the test world has no ground the ice age wore")
    if away is not None:
        report = analyse(str(worlds.built), {}, away, check_saved_ground=False).report
        codes = {row["code"] for row in report["blockers"]}
        assert "glacial_history" not in codes and "ice" not in codes
    if near is not None:
        report = analyse(str(worlds.built), {}, near, check_saved_ground=False).report
        assert "glacial_history" in {row["code"] for row in report["blockers"]}


def test_ice_worn_ground_a_few_hundred_km_from_a_fjord_rebuilds_locally(worlds):
    """A trough decides an edit only beside it (edit_influence
    ``FJORD_TROUGH_REACH_KM``): ice-worn ground three or four cells past
    that reach from the nearest, where the edit's rain downwind may still
    reach it, no longer rebuilds the whole world (docs/scientific-evidence/
    local-ice-troughs-2026-11-11)."""
    from world.edit_influence import FJORD_TROUGH_REACH_KM, analyse
    with np.load(worlds.built / "world_data.npz") as saved:
        cell_km = np.pi * 6371.0 / saved["land"].shape[0]
    reach = int(round(FJORD_TROUGH_REACH_KM / cell_km))
    edit = _ice_edit(worlds.built, near_fjords=False, ring=(reach + 3, reach + 4))
    if edit is None:
        pytest.skip("the test world has no ice-worn ground a few hundred km from a trough")
    report = analyse(str(worlds.built), {}, edit, check_saved_ground=False).report
    assert "glacial_history" not in {row["code"] for row in report["blockers"]}


def test_a_climate_window_holds_the_saved_ice_calibration():
    """A window solve (climate_window.ClimateBoundary.ice_offset_c) keeps the
    saved world's ice-cover offset instead of calibrating the cover again
    over the whole planet; without it the offset is found again."""
    from world.climate import Climate
    from world.climate_window import ClimateBoundary
    from world.sphere import Grid
    assert "ice_offset_c" in ClimateBoundary.__dataclass_fields__
    grid = Grid(48, 24, 6371.0)
    elevation = 2500.0 * np.cos(grid.lat2d) * np.sin(3.0 * grid.lon2d) - 300.0
    land = elevation > 0.0
    cfg = dataclasses.replace(CONFIG, width=48, height=24)
    solved = Climate(grid, cfg, elevation, land)
    solved._held_ice_offset_c = None
    solved._precompute_annual()
    held = Climate(grid, cfg, elevation, land)
    held._held_ice_offset_c = solved.ice_target_temperature_offset_c + 3.0
    held._precompute_annual()
    assert held.ice_target_temperature_offset_c == solved.ice_target_temperature_offset_c + 3.0
    assert float(held.ice_fraction.sum()) <= float(solved.ice_fraction.sum())


def test_a_local_rebuild_publishes_and_passes_every_check(worlds):
    from world.scientific_validation import validate_saved_world
    saved = validate_saved_world(worlds.built)
    local = validate_saved_world(worlds.local)
    assert local["passed"] and local["integrity_passed"]
    assert local["counts"]["error"] == 0
    assert local["counts"]["pass"] >= saved["counts"]["pass"]
    health = json.loads((worlds.local / "simulation_health.json").read_text())
    assert health["counts"]["errors"] == 0


def test_a_local_rebuild_saves_the_landmass_labels_of_the_land_it_saves(worlds):
    from world.continents import landmass_labels
    from world.species_ranges import saved_radius_km
    from world.sphere import Grid
    for world in (worlds.built, worlds.local):
        saved = _fields(world, "land", "landmass_id")
        land = saved["land"].astype(bool)
        grid = Grid(land.shape[1], land.shape[0], saved_radius_km(str(world)))
        assert np.array_equal(saved["landmass_id"], landmass_labels(grid, land))
        summary = json.loads((world / "world_summary.json").read_text())
        rows = summary["landmasses"]
        assert summary["continent_bounds"]
        for row in summary["continent_bounds"]:
            assert rows[row["number"] - 1]["label"] == row["label"]
            cells = saved["landmass_id"] == row["label"]
            assert int(cells.sum()) == row["cells"]
            assert float(grid.cell_area_km2[cells].sum()) == pytest.approx(row["area_km2"], abs=0.1)


def test_a_local_rebuild_keeps_the_ground_for_the_next_one(worlds):
    from world.override import get_world_overrides
    from world.stage_checkpoint import would_resume_terrain
    ready, reason = would_resume_terrain(str(worlds.local), get_world_overrides(str(worlds.local)))
    assert ready, reason


def test_the_bar_moves_while_the_saved_ground_is_read_back_and_worn(worlds, tmp_path):
    """A local rebuild's first phase is its ground read back and worn again
    ("sculpt"), with the bar moving through it, not 0% until the climate."""
    from world.override import resimulate_with_overrides
    target = tmp_path / "progress"
    shutil.copytree(worlds.built, target)
    seed = int(json.loads((target / "world_config.json").read_text())["seed"])
    events = []
    result = resimulate_with_overrides(
        "probe", seed, "balanced", worlds.edits, output_dir=str(target), register=False,
        name_continuity=True, local=True,
        progress_callback=lambda fraction, label, **_: events.append((fraction, label)))
    assert (result or {}).get("rebuilt") == "local"
    before_climate = [row for row in events[:next(
        index for index, (_f, label) in enumerate(events) if label.startswith("Climate"))]]
    assert before_climate[0][1].startswith("Applying your terrain sculpt edits")
    assert len({label for _f, label in before_climate}) >= 3
    assert before_climate[-1][0] > before_climate[0][0]


def test_a_rebuild_that_fails_its_saved_world_checks_leaves_the_world_as_it_was(
        worlds, monkeypatch):
    """The checks run once every file is written. A failure used to leave the
    failed build's archive, maps, lore and edit list in the folder: the cell
    inspector and the river lines answered from them, and the Library called
    the world incomplete, offering only a rebuild of the same failing edits."""
    import hashlib
    from studio_routes.world_reference_reads import get_cell, get_river_lines
    from world import publication, scientific_validation
    from world.manager import _entry_from_dir
    from world.manifest import ensure_manifest, load_manifest, record_revision, read_json
    from world.world_update_job_runners import ResimulateSpec, run_resimulate

    world = Path(os.environ["CARTOVOX_DATA_DIR"]) / "worlds" / "checks-fail"
    shutil.copytree(worlds.built, world)
    ensure_manifest(str(world), world_id=world.name, seed=7, project_status="completed")
    record_revision(str(world), kind="generation", label="Generated",
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    # History and the manifest's clock are not the world: the failed run's
    # continuity snapshot of the world as it was may stay.
    elsewhere = ("world.json", publication.FILENAME, "revisions/", "snapshots/")

    # Derived caches a read or a build may write (world/storage.py, e.g. the
    # constellation search index, or river courses kept under the digest of
    # what they are drawn from) are not the world.
    from world.storage import CACHE_DIRS, CACHE_FILES

    def files():
        return {path.relative_to(world).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(world.rglob("*")) if path.is_file()
                and not path.relative_to(world).as_posix().startswith(elsewhere)
                and path.relative_to(world).parts[0] not in CACHE_DIRS
                and path.relative_to(world).as_posix() not in CACHE_FILES}

    lat, lon = _ridge_site(worlds.built)
    line = {"id": "edit_line_fails", "domain": "hydrology", "action": "draw",
            "feature_type": "river", "points": _line_points(worlds.built)}
    edits = {**worlds.edits, "feature_removals": [line]}

    def reads():
        cell = get_cell(world.name, str(world), {"lat": [str(lat)], "lon": [str(lon)]}, {})
        river = get_river_lines(world.name, str(world), {}, {})
        return (cell.status, cell.body), (river.status, river.body)

    before, read_before = files(), reads()
    real = scientific_validation.validate_saved_world

    def failing(root):
        report = dict(real(root))
        report["checks"] = [*report["checks"], {
            "id": "hydrology.terrain_repair", "status": "error", "location": None,
            "message": "delta differs from its saved before/after heights", "evidence": {}}]
        report["passed"] = report["integrity_passed"] = False
        return report

    monkeypatch.setattr(scientific_validation, "validate_saved_world", failing)
    failed = []
    handle = SimpleNamespace(
        log=lambda line: None, progress=lambda *args, **kwargs: None, cancel=lambda: None,
        protect=lambda note: None, append_logs=lambda lines: None,
        complete=lambda *args, **kwargs: pytest.fail("the forced failure must fail the job"),
        fail=lambda error, step=None, **kwargs: failed.append((str(error), step, kwargs)))
    run_resimulate(handle, ResimulateSpec(world.name, str(world), 7, "balanced", edits,
                                          "append", local=True))
    monkeypatch.setattr(scientific_validation, "validate_saved_world", real)
    (message, step, flags), = failed
    assert message.startswith("World publication validation failed: hydrology.terrain_repair")
    assert flags == {"world_unchanged": True} and "as it was" in step
    after = files()
    assert sorted(set(after) ^ set(before)) == []
    assert [name for name in before if before[name] != after[name]] == []
    assert reads() == read_before
    assert publication.verify(world)["verified"]
    assert publication.rolled_back(world)["validation_failure"]["failed_checks"][-1]["id"] == \
        "hydrology.terrain_repair"
    assert load_manifest(str(world))["project_status"] == "completed"
    assert _entry_from_dir(world.name)["ready"]
    # A restart finds nothing to recover: the world is its last finished build.
    import studio
    assert studio._reconcile_interrupted_generations(world.name) == []
    assert files() == before


def test_a_window_solved_on_unchanged_ground_is_the_saved_climate(worlds):
    from world.generation_policy import story_config
    from world.local_climate import solve
    from world.local_rebuild import saved_ground
    from world.manifest import read_json
    from world.override import _resolved_config_for_world, get_world_overrides
    from world.sphere import Grid
    from world.terrain_datum import generation_config
    world = str(worlds.built)
    cfg = generation_config(_resolved_config_for_world(world, 7, "balanced", {}),
                            saved_world=True)
    ctx = SimpleNamespace(out_dir=world, cfg=cfg, grid=Grid(cfg.width, cfg.height, cfg.radius_km),
                          seed=7, preset="balanced", names_before=None, name_continuity=False,
                          previous_summary=read_json(os.path.join(world, "world_summary.json"), {}))
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    ground = saved_ground(ctx, get_world_overrides(world))
    climate, record = solve(ctx.grid, cfg, ground.clim, ground.elev, ground.elev, ground.land,
                            worlds.influence.masks["climate"])
    assert record["changed_cells"] == 0
    for name in ("precip_annual", "temp_annual", "precip_warm_half_share"):
        assert np.array_equal(getattr(climate, name), getattr(ground.clim, name)), name


def _region(worlds):
    from world.edit_influence import SETTLEMENT_MARGIN_CELLS, _dilate
    return _dilate(worlds.influence.masks["ground"], SETTLEMENT_MARGIN_CELLS)


def _places(world: Path):
    summary = json.loads((world / "world_summary.json").read_text())
    return {f"{prefix}{index}": (int(rec["row"]), int(rec["col"]))
            for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
            for index, rec in enumerate(summary.get(key) or [], 1)}


def test_towns_roads_and_realms_outside_the_edit_stay_where_they_stand(worlds):
    region = _region(worlds)
    saved, local = _places(worlds.built), _places(worlds.local)
    outside = {key: cell for key, cell in saved.items() if not region[cell]}
    assert outside
    # Every town outside the area keeps its cell and its number.
    assert {key: local.get(key) for key in outside} == outside
    assert "stand as they were" in worlds.local_log

    def roads(world):
        data = json.loads((world / "transport_source.json").read_text())["settlement"]
        return {tuple(sorted(ends)): [tuple(cell) for cell in path]
                for ends, path in zip(data["road_ends"], data["roads"])}

    before, after = roads(worlds.built), roads(worlds.local)
    kept = {key: path for key, path in before.items()
            if not any(region[cell] for cell in path)}
    assert kept and all(after.get(key) == path for key, path in kept.items())

    # A realm none of whose towns moved keeps its ground, cell for cell.
    realm = {name: _fields(world, "realm")["realm"]
             for name, world in (("saved", worlds.built), ("local", worlds.local))}
    before, now = set(saved.values()), set(local.values())
    touched = ({int(realm["saved"][cell]) for cell in before - now}
               | {int(realm["local"][cell]) for cell in now - before}) - {-1}
    untouched = (~np.isin(realm["saved"], list(touched))
                 & ~np.isin(realm["local"], list(touched)))
    assert untouched.any()
    assert np.array_equal(realm["saved"][untouched], realm["local"][untouched])
    summary = json.loads((worlds.local / "world_summary.json").read_text())
    peoples = summary["local_rebuild"]["solves"][-1]["peoples"]
    assert peoples["settlements_kept"] == len(outside)
    assert peoples["realms_redrawn"] == len(touched)


def test_names_outside_the_edit_stay_as_they_were(worlds):
    region = _region(worlds)
    saved = json.loads((worlds.built / "world_names.generated.json").read_text())
    local = json.loads((worlds.local / "world_names.generated.json").read_text())
    outside = [key for key, cell in _places(worlds.built).items() if not region[cell]]
    assert all(saved["cities"].get(key) == local["cities"].get(key) for key in outside)
    for bucket in ("realms", "continents", "oceans"):
        assert saved.get(bucket) == local.get(bucket), bucket


def test_summits_away_from_the_edit_keep_their_names(worlds):
    # Summits are named last, from whatever draws the pass has left; on this
    # world the ridge renamed a summit 8,000 km away until they were carried.
    region = _region(worlds)
    saved = json.loads((worlds.built / "world_names.generated.json").read_text())
    local = json.loads((worlds.local / "world_names.generated.json").read_text())
    away = [site["id"] for site in saved.get("peak_sites") or []
            if not region[int(site["row"]), int(site["col"])]]
    assert away
    assert {key: local["peaks"].get(key) for key in away} == {key: saved["peaks"][key] for key in away}
    sites = {site["id"]: site["name"] for site in local["peak_sites"]}
    assert all(sites[key] == local["peaks"][key] for key in away)
    assert "summits kept their names with their ranges" in worlds.local_log


def test_compendium_pages_of_realms_away_from_the_edit_are_as_they_were(worlds):
    region = _region(worlds)
    lore = json.loads((worlds.built / "world_lore.generated.json").read_text())["realms"]
    realm = {name: _fields(world, "realm")["realm"]
             for name, world in (("saved", worlds.built), ("local", worlds.local))}
    saved_pages = worlds.built / "codex" / "_generated" / "realms"
    kept = []
    for index, row in enumerate(lore):
        page = saved_pages / f"{row['name']}.md"
        if not page.exists():
            continue
        reached = (realm["saved"][region] == index).any() or (realm["local"][region] == index).any()
        if not reached and np.array_equal(realm["saved"] == index, realm["local"] == index):
            kept.append(page.name)
    assert kept
    # A realm's share of the world's land is a whole-world figure: an edit
    # that adds a lake anywhere can move it across a rounding edge (3.7% to
    # 3.8%) though the realm's own cells are untouched. Everything else on
    # the page is as it was.
    share = re.compile(r"(\d+(?:\.\d+)?)%")
    for name in kept:
        after = (worlds.local / "codex" / "_generated" / "realms" / name).read_text().splitlines()
        before = (saved_pages / name).read_text().splitlines()
        assert len(after) == len(before), name
        for old_line, new_line in zip(before, after):
            if old_line == new_line:
                continue
            assert share.sub("%", old_line) == share.sub("%", new_line), (name, old_line, new_line)
            olds = [float(v) for v in share.findall(old_line)]
            news = [float(v) for v in share.findall(new_line)]
            assert all(abs(a - b) <= 0.1 + 1e-9 for a, b in zip(olds, news)), (name, old_line, new_line)


def test_city_plans_are_drawn_again_only_where_their_town_changed(worlds):
    region = _region(worlds)
    places = _places(worlds.built)
    said = re.findall(r"\b(drawing|kept) ([Cst][0-9]+):", worlds.local_log)
    drawn = {key for verb, key in said if verb == "drawing" and key in places}
    kept = {key for verb, key in said if verb == "kept" and key in places}
    assert kept, "no city plan was kept"
    assert all(region[places[key]] for key in drawn), drawn
    plans = json.loads((worlds.local / "city_plans" / "city_plans.json").read_text())["plans"]
    assert {row["key"] for row in plans} >= kept


def test_rounding_to_the_archive_leaves_the_grid_alone():
    from world.sphere import Grid
    from world.stage_checkpoint import round_ground
    grid = Grid(64, 32, 6371.0)
    lat = grid.lat2d.copy()
    stage = SimpleNamespace(field=np.full((32, 64), 0.1), lat=grid.lat2d, small=np.full(4, 0.1),
                            seasons={"spring": {"temperature": np.full((32, 64), 1.0 / 3.0)}})
    round_ground(grid, stage)
    assert stage.field[0, 0] == float(np.float32(0.1))
    assert stage.seasons["spring"]["temperature"][0, 0] == float(np.float32(1.0 / 3.0))
    assert stage.small[0] == 0.1
    assert np.array_equal(grid.lat2d, lat)


def test_slots_keep_each_key_at_its_saved_number():
    from world.local_peoples import slots
    saved = ["a", "b", "c", "d"]
    # "c" is gone and "x" is new: "x" takes the number "c" left.
    keys = ["b", "x", "a", "d"]
    assert [keys[index] for index in slots(saved, keys)] == ["a", "b", "x", "d"]
    keys = ["d", "c", "b", "a", "y"]
    assert [keys[index] for index in slots(saved, keys)] == ["a", "b", "c", "d", "y"]
    # Shorter: a key whose number falls past the end takes a free one.
    keys = ["d", "a"]
    assert [keys[index] for index in slots(saved, keys)] == ["a", "d"]


def _transport(world: Path):
    return json.loads((world / "transport_source.json").read_text())["settlement"]


def test_roads_and_sea_lanes_away_from_the_edit_keep_their_courses_and_numbers(worlds):
    region = _region(worlds)
    saved, local = _transport(worlds.built), _transport(worlds.local)
    places_saved, places_local = saved["route_places"], local["route_places"]

    def stood(role):
        return (role in places_saved and not region[tuple(places_saved[role])]
                and places_local.get(role) == places_saved[role])

    for paths, ends in (("roads", "road_ends"), ("sea_lanes", "sea_lane_roles")):
        away = [(index, sorted(pair), path) for index, (path, pair)
                in enumerate(zip(saved[paths], saved[ends]))
                if not any(region[tuple(cell)] for cell in path) and all(map(stood, pair))]
        assert away or paths == "sea_lanes"
        for index, pair, path in away:
            assert sorted(local[ends][index]) == pair, (paths, index)
            assert local[paths][index] == path, (paths, index)
    # The lore's routes are numbered as the map's are, so they read as before.
    lore = {name: {row["id"]: row for row in json.loads(
        (world / "world_lore.generated.json").read_text())["trade"]["routes"]}
        for name, world in (("saved", worlds.built), ("local", worlds.local))}
    kept = [key for key, row in lore["saved"].items()
            if key.startswith("trade_road_") and all(map(stood, row["endpoint_ids"]))
            and not any(region[tuple(cell)] for cell in
                        saved["roads"][int(key.rsplit("_", 1)[1]) - 1])]
    assert kept and all(lore["local"].get(key) == lore["saved"][key] for key in kept)


def test_places_of_power_away_from_the_edit_stand_as_they_were(worlds):
    region = _region(worlds)
    summary = json.loads((worlds.local / "world_summary.json").read_text())
    assert json.loads((worlds.built / "world_summary.json").read_text())["impossible_layer"]["places"]
    resited = summary["local_rebuild"]["solves"][-1]["peoples"]["places_of_power_sited_again"]
    assert resited is not None
    saved = _fields(worlds.built, "fantasy_id", "fantasy_intensity")
    local = _fields(worlds.local, "fantasy_id", "fantasy_intensity")
    # A place sited inside the area is sited again whole (world/fantasy.py),
    # though its old shape may reach past the area's edge; every other place
    # stands cell for cell.
    from world.fantasy import FANTASY_INDEX
    kinds = [FANTASY_INDEX[key] for key in resited]
    held = ~region & ~np.isin(saved["fantasy_id"], kinds) & ~np.isin(local["fantasy_id"], kinds)
    for name in saved:
        assert np.array_equal(saved[name][held], local[name][held]), name
    assert "places of power outside the area" in worlds.local_log


def test_aquifers_away_from_the_edit_are_as_thick_as_they_were(worlds):
    outside = ~worlds.influence.masks["ground"]
    saved = _fields(worlds.built, "aquifer_thickness_m")["aquifer_thickness_m"]
    local = _fields(worlds.local, "aquifer_thickness_m")["aquifer_thickness_m"]
    assert np.array_equal(saved[outside], local[outside])
    scale = {name: json.loads((world / "world_summary.json").read_text())["aquifers"]["storage_scale_mm"]
             for name, world in (("saved", worlds.built), ("local", worlds.local))}
    assert scale["saved"] is not None and scale["saved"] == scale["local"]


def test_lore_of_realms_away_from_the_edit_reads_as_it_did(worlds):
    region = _region(worlds)
    saved = json.loads((worlds.built / "world_lore.generated.json").read_text())["realms"]
    local = json.loads((worlds.local / "world_lore.generated.json").read_text())["realms"]
    realm = {name: _fields(world, "realm")["realm"]
             for name, world in (("saved", worlds.built), ("local", worlds.local))}
    touched = set(np.unique(realm["saved"][realm["saved"] != realm["local"]]).tolist()) - {-1}
    renamed = {row["name"] for row, now in zip(saved, local) if row["name"] != now["name"]}
    h, w = region.shape

    def away(index, row):
        seat = row["provenance"]["seat"]
        cell = (min(h - 1, int((90.0 - seat["lat"]) * h / 180.0)),
                int((seat["lon"] + 180.0) * w / 360.0) % w)
        return (index not in touched and not region[cell]
                and not (realm["saved"][worlds.influence.masks["ground"]] == index).any()
                and not renamed & set(row.get("neighbours") or []))

    kept = [index for index, row in enumerate(saved) if away(index, row)]
    assert kept

    def words(row):
        # A realm's share is of the world's land outside lakes: a lake the
        # edit fills or drains elsewhere moves its last decimal, and only that.
        return {key: value for key, value in row.items()
                if key not in ("territory_share_pct", "strategic_strength")}

    # Ruler, government, borders, rivals: every word of an untouched realm.
    for index in kept:
        assert words(local[index]) == words(saved[index]), saved[index]["name"]
        assert abs(local[index]["territory_share_pct"]
                   - saved[index]["territory_share_pct"]) <= 0.1 + 1e-9


def _near(worlds, length_km):
    """The footprint grown by a reading's reach on the ground, in cells."""
    from world.edit_influence import _dilate
    footprint = worlds.influence.masks["ground"]
    cell_km = np.pi * 6371.0 / footprint.shape[0]
    return _dilate(footprint, max(1, int(round(length_km / cell_km))))


def test_natural_regions_away_from_the_edit_keep_their_ground_numbers_and_names(worlds):
    saved, local = (_fields(world, "physiographic_region")["physiographic_region"]
                    for world in (worlds.built, worlds.local))
    # Relief, which the regions are classed by, reads 120 km round each cell.
    near = _near(worlds, 2 * 120.0)
    away = sorted(set(np.unique(saved).tolist()) - set(np.unique(saved[near]).tolist()) - {-1})
    assert away
    assert np.array_equal(np.isin(saved, away), np.isin(local, away))
    assert np.array_equal(saved[np.isin(saved, away)], local[np.isin(saved, away)])
    regions = {name: {row["id"]: row for row in json.loads(
        (world / "physiography.json").read_text())["regions"]}
        for name, world in (("saved", worlds.built), ("local", worlds.local))}
    # A dune's drift reads the winds of the country around it, out to the
    # outermost ring of the weather's wander (world/dune_fields.py).
    from world.dune_fields import WANDER_KM, WANDER_RINGS
    from world.edit_influence import _dilate
    cell_km = np.pi * 6371.0 / saved.shape[0]
    winds = _dilate(worlds.influence.masks["climate"], max(1, int(round(
        max(ring[0] for ring in WANDER_RINGS) * WANDER_KM / cell_km))))
    for index in away:
        ident = f"phys_{index:04d}"
        before, after = regions["saved"][ident], regions["local"][ident]
        # Every measure of the region, and its name; only a neighbour divided
        # again beside it can change its list of neighbours, and a sand sea
        # that reads the winds the edit solved again drifts with them.
        skip = {"neighbours"} | ({"erg"} if winds[saved == index].any() else set())
        assert ({key: value for key, value in before.items() if key not in skip}
                == {key: value for key, value in after.items() if key not in skip}), ident
    record = json.loads((worlds.local / "world_summary.json").read_text())["physiography"]
    assert record["local_rebuild"]["regions_kept"] > 0
    assert record["local_rebuild"]["regions_divided_again"] > 0
    assert "natural regions divided again around the edit" in worlds.local_log


def test_ridges_crop_cradles_and_aquifers_away_from_the_edit_keep_their_numbers(worlds):
    names = ("ridge_evidence", "ridge_skeleton_id", "aquifer_id")
    saved, local = _fields(worlds.built, *names), _fields(worlds.local, *names)
    # Ridge evidence is scaled on the saved world's percentiles: away from
    # the crest smoothing (2 x 180 km) and the relief window it is the saved.
    near = _near(worlds, 2 * 180.0 + 120.0)
    assert np.array_equal(saved["ridge_evidence"][~near], local["ridge_evidence"][~near])
    ridges = saved["ridge_skeleton_id"]
    away = set(np.unique(ridges).tolist()) - set(np.unique(ridges[near]).tolist()) - {0}
    for number in away:
        assert np.array_equal(ridges == number, local["ridge_skeleton_id"] == number), number
    # Aquifer bodies: the same ground under the same number outside the footprint.
    outside = ~worlds.influence.masks["ground"]
    assert np.array_equal(saved["aquifer_id"][outside], local["aquifer_id"][outside])
    # The first farmers' centres away from the edit keep their cells and numbers.
    region = _region(worlds)
    centres = {name: json.loads((world / "domestication.json").read_text())["centres"]
               for name, world in (("saved", worlds.built), ("local", worlds.local))}
    kept = [row for row in centres["saved"] if not region[row["row"], row["column"]]]
    assert kept
    after = {row["id"]: row for row in centres["local"]}
    keys = ("row", "column", "package_strength", "habitat_mosaic")
    for row in kept:
        assert {key: after[row["id"]][key] for key in keys} == {key: row[key] for key in keys}


def test_the_world_counts_of_makers_and_markets_hold_the_saved_text(worlds):
    from world.markets import held_counts
    fresh = {"rum": 41, "pearls": 3, "salt": 110, "silk": 10, "tea": 4, "jade": 1}
    saved = {"rum": 40, "pearls": 1, "salt": 131, "silk": 7, "tea": 2, "amber": 3}
    # Within a tenth of the saved count, or two places, the text reads the
    # saved count; past it, the world's. A good the saved text never counted
    # is counted afresh, and none is held without a saved count.
    assert held_counts(fresh, saved) == {"rum": 40, "pearls": 1, "salt": 110, "silk": 10,
                                         "tea": 2, "jade": 1}
    assert held_counts(fresh, None) == fresh
    # The rebuilt world keeps the counts it was written with, and the
    # economic check reads its markets by them.
    lore = json.loads((worlds.local / "world_lore.json").read_text())
    assert set(lore["market_counts"]) == {"makers", "markets"}
    from world.economic_validation import check_saved_economy
    assert check_saved_economy(worlds.local).status == "pass"


def test_a_crop_cradle_lost_near_the_edit_is_replaced_in_its_own_number():
    from world.domestication import _held_centres
    grid = SimpleNamespace(radius_km=6371.0, h=90, w=180)
    score = np.zeros((90, 180))
    land = np.ones((90, 180), dtype=bool)
    for row, column, value in ((10, 10, 0.9), (40, 60, 0.8), (70, 150, 0.7), (45, 100, 0.95)):
        score[row, column] = value
    region = np.zeros((90, 180), dtype=bool)
    region[35:46, 55:66] = True
    # The saved second centre stood in the region; the edit made it poorer
    # than a cell far away (45, 100), which a greedy choice over the world
    # would now rank first. The others keep their cells and numbers, and the
    # region's best cell takes the lost one's number.
    score[40, 60] = 0.0
    score[42, 62] = 0.5
    held = {"centres": [(10, 10), (40, 60), (70, 150)], "region": region}
    assert _held_centres(grid, score, land, held) == [(10, 10), (42, 62), (70, 150)]
    # With nothing left in the region, the best cell anywhere, apart from
    # the standing centres, takes the number.
    score[42, 62] = 0.0
    assert _held_centres(grid, score, land, held) == [(10, 10), (45, 100), (70, 150)]


def test_a_captured_river_widens_the_area_its_towns_and_ground_are_read_again(worlds):
    """A river the edit turns into another channel runs where the analysis did
    not reach (local-rebuilds-4: 2024 ridge B carried a 20,600 m3/s river over 500 km
    outside it). Its course joins the footprint once the ground is routed, and
    the peoples and the ground's held readings beside it are read again.
    Made here by adding a course through a far town to whatever the rebuild
    found."""
    from world.edit_influence import SETTLEMENT_MARGIN_CELLS, _dilate
    land = _fields(worlds.built, "land")["land"].astype(bool)
    region = _region(worlds)
    places = _places(worlds.built)
    far = next(key for key, (row, col) in places.items()
               if not _dilate(region, 3)[row, col])
    row, col = places[far]
    course = np.zeros(land.shape, dtype=bool)
    course[row, [(col + step) % land.shape[1] for step in range(-2, 3)]] = True
    course &= land
    stats = {}
    world, log, captured = _rebuild(worlds.built, worlds.root / "captured", worlds.edits, True,
                                    courses=lambda found: found | course, stats=stats)
    assert "not possible" not in log
    assert re.search(r"a river the edit turns runs through \d+ more cells", log)
    footprint = _footprint(worlds.built, worlds.edits, captured)
    assert footprint.masks["ground"][course].all()
    reach = _dilate(footprint.masks["ground"], SETTLEMENT_MARGIN_CELLS)
    solve = json.loads((world / "world_summary.json").read_text())["local_rebuild"]["solves"][-1]
    # The rebuild records the widened area, and places again the towns beside
    # the course: the far town is no longer one of those it holds.
    analysed = _footprint(worlds.built, worlds.edits, None).masks["ground"]
    assert solve["components"]["water"]["captured"]["cells"] == int((captured & ~analysed).sum())
    assert solve["share_of_land"] == footprint.report["share_of_land"]
    # The review's estimate cannot see the river; the finish gives both.
    estimate = _footprint(worlds.built, worlds.edits, None).report["share_of_world"]
    assert solve["share_of_world"] == footprint.report["share_of_world"] > estimate
    assert stats["rebuilt"] == "local" and stats["rebuilt_area"] == {
        "share_of_world": solve["share_of_world"], "estimated_share_of_world": estimate}
    peoples = solve["peoples"]
    assert peoples["region_cells"] == int(reach.sum())
    outside = {key for key, cell in places.items() if not reach[cell]}
    assert far not in outside
    assert peoples["settlements_kept"] == len(outside)
    # Outside the widened area the world is still the saved world.
    names = ("elevation", "discharge_mean_m3s", "channel_receiver", "biome_id")
    saved, local = _fields(worlds.built, *names), _fields(world, *names)
    for name in names:
        assert np.array_equal(saved[name][~footprint.masks["ground"]],
                              local[name][~footprint.masks["ground"]]), name


def test_a_capture_past_the_local_share_rebuilds_the_whole_world(worlds, tmp_path, monkeypatch):
    from world import override

    class Full(Exception):
        pass

    def whole_world(ctx):
        raise Full()

    monkeypatch.setattr(override, "_simulate_world", whole_world)
    log = []
    with pytest.raises(Full):
        _rebuild(worlds.built, tmp_path / "wide", worlds.edits, True, log=log,
                 courses=lambda found: np.ones_like(found))
    said = "\n".join(log)
    assert re.search(r"a local rebuild was not possible \(a river the edit turns takes its "
                     r"reach to \d+% of the land\); simulating the whole world", said), said


def _open_sea_square(world: Path, half: float = 8.0):
    """Corners of a square of open sea, ``half`` degrees each way from its
    middle, with sea all round it."""
    with np.load(world / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
    h, w = land.shape
    lat_deg = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    lon_deg = -180.0 + (np.arange(w) + 0.5) * 360.0 / w
    for lat in np.arange(0.0, 31.0, 3.0):
        for lon in np.arange(-150.0, 151.0, 6.0):
            rows = np.abs(lat_deg - lat) < half + 8.0
            cols = np.abs(lon_deg - lon) < half + 8.0
            if not land[np.ix_(rows, cols)].any():
                return float(lat), float(lon), [
                    {"lat": lat + half, "lon": lon - half}, {"lat": lat + half, "lon": lon + half},
                    {"lat": lat - half, "lon": lon + half}, {"lat": lat - half, "lon": lon - half}]
    pytest.skip("no open sea wide enough for the square")


def test_a_crisp_island_keeps_its_drawn_edge_through_the_rebuild(worlds, tmp_path):
    """A crisp square island (world/crisp_coasts.py) asked for a local
    rebuild: whichever way the world is rebuilt, its land is exactly the
    square's cells, the edge held through the passes after the sculpt."""
    from world.terrain_protection import polygon_mask
    lat, lon, corners = _open_sea_square(worlds.built)
    island = {"id": "edit_local_crisp", "mode": "island", "shape": "polygon", "crisp": True,
              "polygon": corners, "lat": lat, "lon": lon, "radius_km": 1300.0,
              "delta_m": 1200.0}
    world, log, _captured = _rebuild(worlds.built, tmp_path / "crisp",
                                     {"elevation_nudges": [island]}, True)
    land = _fields(world, "land")["land"].astype(bool)
    h, w = land.shape
    grid = SimpleNamespace(h=h, w=w, lat_deg=90.0 - (np.arange(h) + 0.5) * 180.0 / h,
                           lon_deg=-180.0 + (np.arange(w) + 0.5) * 360.0 / w)
    inside = polygon_mask(grid, [(p["lat"], p["lon"]) for p in corners])
    near = np.zeros_like(inside)
    for dy in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            near |= np.roll(np.roll(inside, dy, 0), dx, 1)
    assert inside.sum() > 20
    # A new coast reaches the currents and the air: the whole world.
    assert "simulating the whole world" in log
    assert "ocean currents" in log
    assert "local_rebuild" not in json.loads((world / "world_summary.json").read_text())
    # A restart after tectonics must still solve both fields far from the island.
    far_sea = ~land & np.roll(inside, w // 2, axis=1)
    before, after = (_fields(path, "current_u", "wind_u") for path in (worlds.built, world))
    for field in before:
        assert np.any(before[field][far_sea] != after[field][far_sea]), field
    assert np.array_equal(land[near], inside[near]), log[-2000:]
    saved = json.loads((world / "overrides.json").read_text())
    assert saved["elevation_nudges"][-1]["crisp"] is True

    # A hill raised on it afterwards is solved locally, and the local
    # rebuild holds the same edge (the saved and the edited ground both).
    hill = {"id": "edit_local_crisp_hill", "lat": lat, "lon": lon, "radius_km": 110.0,
            "mode": "delta", "delta_m": 600.0, "strength": 1.0}
    again, log, _captured = _rebuild(world, tmp_path / "crisp-hill",
                                     {"elevation_nudges": [hill]}, True)
    assert "solves that area again" in log, log[-2000:]
    land = _fields(again, "land")["land"].astype(bool)
    assert np.array_equal(land[near], inside[near])


def test_a_raise_that_closes_a_bay_off_the_sea_rebuilds_the_whole_world():
    """A raise across a bay's mouth leaves the bay below the datum but cut
    off from the sea: a hollow, land to the rebuild, however far it reaches
    from the stroke. Rebuilt locally only within a cell of the edit, the
    rest of the hollow lay open to the sea and the erosion passes refused
    it (OceanBoundaryError, Delta V16's coastal sweep, stroke 8); the
    analysis now sends it whole, and so does the local rebuild itself."""
    from world.edit_influence import coast_moved, coast_reason
    from world.sea_basins import land_mask
    from world.sphere import Grid
    grid = Grid(360, 180, 6371.0)
    ground = np.full((180, 360), -50.0)
    ground[40:80, 50:100] = 100.0
    # A bay smaller than an inland sea (sea_basins.INLAND_SEA_MIN_AREA_KM2).
    ground[55:57, 96:100] = -40.0
    delta = np.zeros_like(ground)
    delta[54:58, 99] = 300.0
    gained, lost = coast_moved(grid, ground, delta)
    assert (gained & (ground + delta <= 0)).sum() == 6
    before = land_mask(grid, ground)
    assert "closes water off" in coast_reason(grid, before, gained, lost, ground, ground + delta)
    # Without the ground the old reading let it through as a coast moved.
    assert coast_reason(grid, before, gained, lost) is None


def test_a_road_kept_on_its_path_keeps_its_saved_class():
    """A road's class is its rank by traffic over the whole network, so the
    roads routed again round an edit moved the line between trunk and spur
    elsewhere: a road on another continent became a spur and every atlas
    plate it crossed was drawn again. A road laid on its saved path keeps
    the class it was saved with; a road routed again takes its new rank."""
    from world.local_peoples import HeldPeoples
    held = HeldPeoples.__new__(HeldPeoples)
    held.roads = {("C1", "t4"): (["C1", "t4"], np.array([[1, 1], [1, 2]]), "trunk"),
                  ("t2", "t3"): (["t2", "t3"], np.array([[5, 5], [5, 6]]), "spur")}
    held.places = {"C1": (1, 1), "t4": (1, 2), "t2": (5, 5), "t3": (5, 6)}
    held.kept_roads = 0
    held.kept_road_keys = set()
    assert held.road("t4", (1, 2), "C1", (1, 1)) == [(1, 2), (1, 1)]
    # t3 was placed again, so its road is routed again.
    assert held.road("t2", (5, 5), "t3", (6, 6)) is None
    settle = SimpleNamespace(road_ends=[["t4", "C1"], ["t2", "t3"], ["t5", "t6"]],
                             road_class=["spur", "trunk", "track"])
    held.hold_classes(settle)
    assert settle.road_class == ["trunk", "trunk", "track"]


def test_a_coast_moved_here_leaves_the_rock_elsewhere_as_it_was():
    """The shields' share of the rock's permeability was scaled by a
    percentile over the land, which moved with every coast an edit flooded
    or raised; each local rebuild held the last one's land, so the water of
    the whole planet drifted with every sculpt. It is scaled over the
    continental crust now, which no edit moves."""
    from world.hydrology import Hydrology
    rng = np.random.default_rng(3)
    shape = (40, 80)
    continental = np.zeros(shape, bool)
    continental[5:35, 5:75] = True
    land = continental.copy()
    tectonics = SimpleNamespace(continental_mask=continental,
                                craton_field=rng.uniform(-0.2, 1.0, shape),
                                btype=np.zeros(shape, np.int8))

    def permeability(land):
        water = SimpleNamespace(land=land, max_slope=np.full(shape, 0.01), tectonics=tectonics,
                                glaciation=None, cfg=CONFIG)
        return Hydrology._substrate_permeability(water)

    before = permeability(land)
    flooded = land.copy()
    flooded[5:20, 5:25] = False
    after = permeability(flooded)
    assert np.array_equal(before[:, 40:], after[:, 40:])


def test_warped_regions_keep_the_whole_noise_field_inside_their_reach(monkeypatch):
    from world.fantasy import Fantasy
    from world.sphere import Grid, Noise3D, smoothstep

    grid = Grid(144, 72, 6371.)
    fantasy = Fantasy.__new__(Fantasy)
    fantasy.g = grid
    fantasy.noise = Noise3D(43)
    noise = fantasy.noise.fbm
    counts = []

    def count(xyz, *args, **kw):
        counts.append(xyz.size // 3)
        return noise(xyz, *args, **kw)

    monkeypatch.setattr(fantasy.noise, "fbm", count)
    # A polar site crossing the date line, and a narrow warped halo.
    radius, warp = 900., 480.
    dist = np.linalg.norm(grid.xyz - grid.xyz[3, -1], axis=-1) * grid.radius_km
    full = dist + noise(grid.xyz, 4, 3., 2., .55, offset=42.) * warp
    shaped = fantasy._warped_blob(dist.copy(), radius, warp, 4, 3., 42.)
    assert 0 < counts[0] < dist.size // 4
    np.testing.assert_array_equal(shaped, smoothstep(radius, radius * .35, full))


def test_a_place_of_power_has_no_ghost_at_its_antipode():
    """A place's blob was measured in the tangent plane at its centre, which
    reads the far side of the planet as near it too: every place of power
    drew a second blob at its antipode, and a local rebuild that re-sited
    one moved a Fungal forest on the other side of the world."""
    from world.fantasy import Fantasy
    from world.sphere import Grid
    grid = Grid(144, 72, 6371.0)
    fantasy = Fantasy.__new__(Fantasy)
    fantasy.g = grid
    fantasy.noise = SimpleNamespace(fbm=lambda xyz, *args, **kwargs: np.zeros(xyz.shape[:2]))
    row, col = 36, 30
    blob = fantasy._blob(grid.xyz[row, col], 800.0, noise_offset=0.0)
    assert blob[row, col] > 0.9
    assert blob[71 - row, (col + 72) % 144] == 0.0
    assert not (blob > 0.3)[:, 60:120].any()


#: Numbered in the order the whole world's basins, hollows and lakes are
#: found, so an edit anywhere renumbers them; the shapes they number are
#: compared through every other field.
WORLD_NUMBERED = frozenset({"depression_id", "drainage_basin_id", "lake_id"})
#: The ice the rock's permeability reads (Hydrology._substrate_permeability).
GLACIAL_READ = ("deposition_m", "erosion_m")


def test_a_second_edit_elsewhere_leaves_the_first_edits_area_as_it_saved_it(worlds, monkeypatch):
    """A local rebuild's ice was float64 when its water ran on it and float32
    when the next local rebuild read it back, so the rock's permeability,
    runoff and rivers of the first edit's area moved in the seventh figure
    on the second edit, and every atlas plate the first edit reached was
    drawn again. The ice is rounded to the archive before the water, as a
    full rebuild rounds it, and an edit elsewhere leaves the first one's
    area byte for byte."""
    from world.edit_influence import _dilate
    from world.hydrology import Hydrology
    first = _ice_edit(worlds.built, near_fjords=False)
    if first is None:
        pytest.skip("the test world has no ground the ice age wore")
    read = []
    permeability = Hydrology._substrate_permeability

    def recorded(water):
        read.append([np.array(getattr(water.glaciation, name)) for name in GLACIAL_READ])
        return permeability(water)

    monkeypatch.setattr(Hydrology, "_substrate_permeability", recorded)
    after_first, _log, _captured = _rebuild(worlds.built, worlds.root / "first", first, True)
    monkeypatch.undo()
    with np.load(after_first / "world_data.npz") as a, np.load(worlds.built / "world_data.npz") as b:
        if all(np.array_equal(a[name], b[name]) for name in a.files if name.startswith("glacial_")):
            pytest.skip("the first edit does not change the ice the next rebuild reads")
    # The water the rebuild saved ran on the ice the next one reads back.
    assert all(np.array_equal(field, field.astype(np.float32)) for field in read[-1])
    after_both, log, captured = _rebuild(after_first, worlds.root / "both", worlds.edits, True)
    area = _footprint(worlds.built, first, None).masks["ground"]
    elsewhere = _footprint(after_first, worlds.edits, captured).masks["ground"]
    area &= ~_dilate(elsewhere, 2)
    assert area.any()
    differ = []
    with np.load(after_first / "world_data.npz") as a, np.load(after_both / "world_data.npz") as b:
        for name in sorted(set(a.files) - WORLD_NUMBERED):
            x, y = a[name], b[name]
            if x.shape[-2:] != area.shape:
                continue
            if not np.array_equal(x[..., area], y[..., area], equal_nan=x.dtype.kind == "f"):
                differ.append(name)
    assert differ == []


def test_live_local_rebuild_prices_goods_once_before_validation(worlds, monkeypatch):
    """Studio must validate a real market reading before it can release the map."""
    from world import override, publication_readers, publication_work, scientific_validation

    target = worlds.root / "live-local"
    reckon = override._reckon_goods
    calls, frames, checks = [], [], []
    validate = scientific_validation.publication_checks

    def recorded_checks(root):
        checks.append(str(root))
        return validate(root)

    monkeypatch.setattr(scientific_validation, "publication_checks", recorded_checks)

    def recorded(*args, **kwargs):
        assert frames and frames[0]["stage"] == "relief" and frames[0]["provisional"]
        calls.append(str(args[0]))
        return reckon(*args, **kwargs)

    monkeypatch.setattr(override, "_reckon_goods", recorded)
    # In this process, as where no reader can be had.
    monkeypatch.setattr(publication_readers, "start", lambda *_room: None)
    stats = {}
    with publication_work.map_first(str(target)):
        _rebuild(worlds.built, target, worlds.edits, True, stats=stats, preview=frames.append)
        assert calls == [str(target)]
    assert publication_work.wait(str(target))
    assert checks == [str(target)]
    assert calls == [str(target)]
    assert stats["rebuilt"] == "local"


def _three_readers(monkeypatch, opened=None):
    """The three lanes, however few cores or little memory there is here."""
    from world import publication_readers
    from world.render_cache import app_revision

    def start(_cells, _build_bytes=0):
        readers = publication_readers.Readers(3, app_revision())
        publication_readers._scope.get().append(readers)
        if opened is not None:
            opened.append(readers)
        return readers
    monkeypatch.setattr(publication_readers, "start", start)


#: What tells one build of a world from another of the same world.
OF_THE_BUILD = {"build_timings", "local_rebuild", "moisture_provenance"}


def test_readers_beside_a_live_rebuild_save_the_world_it_saves_alone(worlds, monkeypatch):
    """The products of the ground, the air, the markets, the checks and the
    library worked out in other processes are the ones worked out here."""
    from world import override, publication_readers, publication_work, scientific_validation
    alone, beside = worlds.root / "live-alone", worlds.root / "live-beside"
    with monkeypatch.context() as patch:
        patch.setattr(publication_readers, "start", lambda *_room: None)
        with publication_work.map_first(str(alone)):
            _rebuild(worlds.built, alone, worlds.edits, True)
        assert publication_work.wait(str(alone))
    with monkeypatch.context() as patch:
        _three_readers(patch)

        def here(*_args, **_kwargs):
            raise AssertionError("worked out in the build's own process")
        patch.setattr(override, "_reckon_goods", here)
        # The early answer about the ground stands: no second whole reading.
        patch.setattr(scientific_validation, "publication_checks", here)
        with publication_work.map_first(str(beside)):
            _rebuild(worlds.built, beside, worlds.edits, True)
        assert publication_work.wait(str(beside))
    with np.load(alone / "world_data.npz") as one, np.load(beside / "world_data.npz") as other:
        assert one.files == other.files
        for name in one.files:
            assert one[name].dtype == other[name].dtype, name
            assert one[name].tobytes() == other[name].tobytes(), name
    for name in ("world_lore.json", "physiography.json", "aquifers.json", "domestication.json",
                 "biogeographic_realms.json", "world_features.geojson", "provinces.json"):
        assert json.loads((alone / name).read_text()) == json.loads((beside / name).read_text()), name
    one, other = (json.loads((world / "world_summary.json").read_text()) for world in (alone, beside))
    assert one.keys() == other.keys()
    # The seconds each solve took are in the last two.
    assert {key for key in one if one[key] != other[key]} <= OF_THE_BUILD
    pages = [{path.relative_to(world): path.read_bytes() for path in (world / "codex").rglob("*.md")}
             for world in (alone, beside)]
    assert pages[0] and pages[0] == pages[1]


def test_the_grounds_early_checks_read_nothing_the_story_writes_later(worlds, monkeypatch):
    """They run while the last build's summary and lore are still on disk: an
    edit that moved a town failed the new roads against the old towns."""
    from world import scientific_validation as checks
    from world.markets import world_goods
    world = worlds.root / "early-ground"
    shutil.copytree(worlds.local, world)
    with world_goods(str(world)):
        whole = checks.publication_checks(world)
        kept = {name: (world / name).read_bytes() for name in ("world_summary.json", "world_lore.json")}
        summary = json.loads(kept["world_summary.json"])
        for row in summary["towns"]:
            row["row"] = 0
        (world / "world_summary.json").write_text(json.dumps(summary))
        (world / "world_lore.json").unlink()
        early = checks.publication_ground_checks(world)
        for name, text in kept.items():
            (world / name).write_bytes(text)
        with monkeypatch.context() as patch:
            patch.setattr(checks, "publication_checks", lambda _root: pytest.fail("read again"))
            assert checks.publication_story_checks(world, early) == whole
        assert whole["passed"]
        # A changed file of the ground, or a half that found an error, sends
        # the finished world back through all of them.
        calls = []
        monkeypatch.setattr(checks, "publication_checks", lambda root: calls.append(root) or whole)
        os.utime(world / "hydrology_graph.json", (1, 1))
        assert checks.publication_story_checks(world, early) is whole
        early = checks.publication_ground_checks(world)
        early["ground"]["checks"].append(checks.InvariantResult("test.row", "error", "wrong", {}))
        assert checks.publication_story_checks(world, early) is whole
        assert calls == [world, world]


@pytest.mark.parametrize("fails_at", ["checks", "map"])
def test_a_failed_live_rebuild_ends_its_readers_and_checkpoint_before_the_folder_is_put_back(
        worlds, monkeypatch, fails_at):
    import threading
    import time as clock
    from world import publication, publication_work, stage_checkpoint
    target = worlds.root / f"live-failed-{fails_at}"
    opened, order = [], []
    _three_readers(monkeypatch, opened)
    save_both, abandon = stage_checkpoint.save_both, publication.abandon

    def slow(*args, **kwargs):
        # Still writing when the build fails.
        clock.sleep(0.5)
        try:
            return save_both(*args, **kwargs)
        finally:
            order.append("checkpoint written")

    def abandoned(*args, **kwargs):
        order.append("folder put back")
        assert not opened[0]._lanes
        assert not [thread.name for thread in threading.enumerate()
                    if thread.name.startswith(("local-checkpoint", "checkpoint-save", "cartovox-archive",
                                               "local-rebuild-beside"))]
        return abandon(*args, **kwargs)

    def fail(*_args, **_kwargs):
        raise RuntimeError("stopped here")
    monkeypatch.setattr(stage_checkpoint, "save_both", slow)
    monkeypatch.setattr(publication, "abandon", abandoned)
    if fails_at == "checks":
        monkeypatch.setattr(publication_work.LocalChecks, "begin", classmethod(lambda cls, *_args: fail))
    else:
        monkeypatch.setattr(publication_work, "open_map", fail)
    with pytest.raises(RuntimeError, match="stopped here"):
        with publication_work.map_first(str(target)):
            _rebuild(worlds.built, target, worlds.edits, True)
    assert order == ["checkpoint written", "folder put back"]
    assert not list(target.glob(".tmp-*"))
    for name in ("world_data.npz", "world_summary.json", "world_lore.json", "hydrology_graph.json",
                 "world_features.geojson"):
        assert (target / name).read_bytes() == (worlds.built / name).read_bytes(), name


def test_stroke_updates_match_whole_field_solvers_on_both_sides_of_the_brush(
        worlds, tmp_path, monkeypatch):
    """Use a real signed point. Exercise a painted segment rather than a ridge."""
    from world import local_rebuild, terrain_updates
    from world.terrain_metrics import maximum_descent
    from world.surface_flow import forest_accumulate

    lat, lon = _ridge_site(worlds.built)
    edits = {"elevation_nudges": [
        {"id": "stroke_test", "mode": "stroke", "tool": "raise", "radius_km": 180.,
         "delta_m": 120., "strength": 1., "path": [
             {"lat": lat, "lon": lon}, {"lat": lat, "lon": lon + 1.875}]}]}
    slope, drainage = terrain_updates.descent, terrain_updates.SavedDrainage.accumulate
    checked = []

    def descent(grid, elevation, old, prior):
        updated = slope(grid, elevation, old, prior)
        moved = elevation != old
        halo = moved | grid.neighbors8(moved).any(axis=0)
        np.testing.assert_array_equal(updated[~halo], prior[~halo])
        np.testing.assert_array_equal(updated, maximum_descent(grid, elevation))
        if moved.any():
            checked.append("slope")
        return updated

    def area(self, down, sources):
        updated = drainage(self, down, sources)
        np.testing.assert_array_equal(updated, forest_accumulate(down, sources))
        checked.append("area")
        return updated

    with monkeypatch.context() as patch:
        patch.setattr(terrain_updates, "descent", descent)
        patch.setattr(terrain_updates.SavedDrainage, "accumulate", area)
        updated, log, _ = _rebuild(worlds.built, tmp_path / "updated", edits, True)
    assert set(checked) == {"slope", "area"}, log
    assert "simulating the whole world" not in log
    original = local_rebuild.saved_ground

    def without_readings(*args):
        saved = original(*args)
        saved.water_readings = None
        return saved

    monkeypatch.setattr(local_rebuild, "saved_ground", without_readings)
    reference, _, _ = _rebuild(worlds.built, tmp_path / "reference", edits, True)
    with np.load(updated / "world_data.npz") as a, np.load(reference / "world_data.npz") as b:
        assert set(a.files) == set(b.files)
        for key in a.files:
            np.testing.assert_array_equal(a[key], b[key], err_msg=key)


@pytest.mark.parametrize("coast", [False, True])
def test_sources_drawn_ahead_give_the_world_a_whole_solve_gives(
        worlds, monkeypatch, tmp_path, coast):
    """The saved world's runoff sources, drawn while the build waits for the
    edit's air (world/local_sources.py), and the last solve without them; at
    the coast, also those of the saved world's mouths, routed in that wait."""
    from concurrent.futures import Future
    from world import local_rebuild
    from world.local_sources import SavedSources
    edits = _coast_edit(worlds.built) if coast else worlds.edits
    laid = []
    original, beside = SavedSources.laid_on, local_rebuild._beside

    def lay(self, water):
        answer = original(self, water)
        laid.append(answer is not None)
        return answer

    def unhurried(call, *args, **kwargs):
        # However fast this small world's air is solved, the build finds it
        # still under way once, as on a world of the usual size.
        job = beside(call, *args, **kwargs)
        waiting = Future()
        waiting.result = job.result
        return waiting

    monkeypatch.setattr(SavedSources, "laid_on", lay)
    monkeypatch.setattr(local_rebuild, "_beside", unhurried)
    ahead, log, _ = _rebuild(worlds.built, tmp_path / "ahead", edits, True)
    assert "not possible" not in log and laid and all(laid), (laid, log[-2000:])
    monkeypatch.setattr(SavedSources, "refuses", staticmethod(lambda water: True))
    laid.clear()
    alone, _, _ = _rebuild(worlds.built, tmp_path / "alone", edits, True)
    assert not laid
    with np.load(ahead / "world_data.npz") as a, np.load(alone / "world_data.npz") as b:
        assert set(a.files) == set(b.files)
        for key in a.files:
            np.testing.assert_array_equal(a[key], b[key], err_msg=key)


def test_a_broad_barrier_chooses_global_before_either_warm_solve(worlds, monkeypatch):
    from world import edit_influence, local_climate
    from world.climate import Climate

    # Isolate the barrier rule even on this small fixture where the
    # separate share-of-land guard could disqualify the same ridge.
    monkeypatch.setattr(edit_influence, "LOCAL_LAND_SHARE", 1.)
    ridge = dict(worlds.edits["elevation_nudges"][0], radius_km=300., delta_m=3000.)
    edits = {"elevation_nudges": [ridge]}
    check = edit_influence.analyse(str(worlds.built), {}, edits)
    assert [row["code"] for row in check.report["blockers"]] == ["climate_barrier"]

    class GlobalSelected(Exception):
        pass

    def global_solve(self, *args, **kwargs):
        raise GlobalSelected

    def unexpected(*args, **kwargs):
        pytest.fail("the rebuild started a local job before taking the global path")

    # A global solve can start from tectonic save points or from scratch.
    monkeypatch.setattr(Climate, "run", global_solve)
    monkeypatch.setattr(local_climate, "solve_saved_ahead", unexpected)
    monkeypatch.setattr(local_climate, "solve", unexpected)
    with pytest.raises(GlobalSelected):
        _rebuild(worlds.built, worlds.root / "barrier", edits, True)
