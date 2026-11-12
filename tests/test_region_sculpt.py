"""Sculpting a region map: a stroke painted on a region folds back into the
world as its mean over each world cell, every nested step lays its fine
shape on less its mean over the step above, edits apply in the order they
were made, only the tiles an edit reaches are built again, and taking an
edit away gives the region its bytes back."""

import base64
import json

import numpy as np
import pytest

from tests.test_region_maps import EXTENT, _room, _world, small_levels  # noqa: F401
from world import continent_sculpt as cs
from world import region_generation as rg
from world import region_maps as rm
from world import region_sculpt as rsc
from world import region_steps as rs
from world.sphere import Grid

RADIUS = 6100.0


def _stroke(tool="raise", **extra):
    # Across the middle of the region (2 N, 179 E, 140 x 120 km).
    return {"tool": tool, "path": [{"lat": 2.05, "lon": 178.95}, {"lat": 2.03, "lon": 179.02}],
            "radius_km": 2.5, "hardness": 0.3, "strength": 1.0, "delta_m": 300.0, **extra}


def _built(root):
    world = _world(root)
    made = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())
    rg.generate(str(world), made["id"], "standard", workers=1, room=_room())
    return world, made["id"]


def _apply_to_world(world, records):
    """What a world rebuild does with the edit list, for this saved world:
    its heights take each record's fold in turn, and the list is saved."""
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    z = arrays["elevation"].astype(np.float64)
    grid = Grid(144, 72, RADIUS)
    for record in records:
        cs.apply_fold(grid, z, record)
    arrays["elevation"] = z.astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **arrays)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": list(records)}))


def _steps(world, rid):
    return rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")["steps"]


def _ground(world, rid, sf):
    z, known = rsc.stored_ground(str(world), rid, "standard", sf, (0, sf.frame.h, 0, sf.frame.w))
    return z, known


def _nesting_error(world, rid, steps):
    """Per finer step, the largest gap between a parent cell's height and
    its stored children's mean, over parent cells whose children are all
    stored."""
    out = []
    for above, sf in zip(steps, steps[1:]):
        zc, kc = _ground(world, rid, above)
        zf, kf = _ground(world, rid, sf)
        f = sf.factor
        r0 = (above.y_units - sf.y_units) // sf.units
        c0 = (sf.x_units - above.x_units) // sf.units
        # Finest-to-parent block index of every child cell.
        rows = (np.arange(sf.frame.h) + r0) // f
        cols = (np.arange(sf.frame.w) + c0) // f
        block = rows[:, None] * above.frame.w + cols[None, :]
        n = above.frame.h * above.frame.w
        total = np.bincount(block[kf], weights=zf[kf], minlength=n)
        count = np.bincount(block[kf], minlength=n)
        full = (count == f * f) & kc.ravel()
        gap = np.abs(total[full] / f / f - zc.ravel()[full])
        out.append(float(gap.max()) if gap.size else 0.0)
    return out


def _digests(world, rid):
    record = json.loads((world / "regions" / rid / "standard" / "build.json").read_text())
    return [[(t["id"], t.get("digest"), t.get("water_digest"), t.get("surface_digest"))
             for t in s["tiles"]] for s in record["steps"]]


def test_a_region_stroke_folds_back_as_its_mean_and_every_step_keeps_its_shape(
        tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    k = rsc.paint_step(steps)
    assert steps[k].kind == "simulated" and (k == len(steps) - 1 or steps[k + 1].kind
                                             == "procedural")
    finest_before, _known = _ground(world, rid, steps[-1])
    nesting_before = _nesting_error(world, rid, steps)
    with np.load(world / "world_data.npz") as data:
        world_before = data["elevation"].astype(float)

    folded = rsc.fold(str(world), rid, "standard", _stroke())
    record = folded["record"]
    assert record["mode"] == "fold" and cs.validate_fold(record)["tool"] == "raise"
    assert record["made_on"] == {"map": "region", "region": rid, "level": "standard",
                                 "step": k, "detail_km": round(steps[k].frame.cell_km, 6)}
    # The fold is the step's change averaged over every world cell's cells
    # of the step: summed, the two agree to the fold's millimetres.
    preview = folded["preview"]
    change = np.frombuffer(base64.b64decode(preview["delta_f32"]), "<f4").astype(float)
    counts = rsc.world_counts(str(world), rid, "standard", steps[k], Grid(144, 72, RADIUS))
    world_sum = sum(d * counts[c] for c, d in zip(record["fold"]["cells"],
                                                  record["fold"]["delta_m"]))
    assert world_sum == pytest.approx(change.sum(), abs=1e-3 * counts.max() * 4)
    assert change.max() > 250.0 and 0 < max(record["fold"]["delta_m"]) < 100.0
    assert preview["cells"] == steps[k].units

    _apply_to_world(world, [record])
    with np.load(world / "world_data.npz") as data:
        risen = data["elevation"].astype(float) - world_before
    assert risen.ravel()[record["fold"]["cells"]] == pytest.approx(
        record["fold"]["delta_m"], abs=1e-3)
    assert rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")["status"] \
        == "out_of_date"
    again = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert again["measured"]["by_step"][0]["built"] == 1
    finest_after, _known = _ground(world, rid, steps[-1])
    rose = finest_after - finest_before
    assert rose.max() > 200.0, "the finest ground holds the stroke's full shape"
    # Every step still keeps its every cell's mean of the finer one.
    nesting_after = _nesting_error(world, rid, steps)
    for before, after in zip(nesting_before, nesting_after):
        assert after <= max(before, 0.05) + 0.05
    held = _digests(world, rid)

    # A world edit that reaches none of the region's world cells keeps every
    # tile: the region is out of date, and its update builds nothing.
    far = {**record, "id": "edit_far", "path": [{"lat": 64.0, "lon": -30.0}],
           "fold": {"grid": [72, 144], "cells": [10 * 144 + 60], "delta_m": [25.0]}}
    _apply_to_world(world, [far])
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [record, far]}))
    assert rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")["status"] \
        == "out_of_date"
    untouched = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert [row["built"] for row in untouched["measured"]["by_step"]] == [0] * len(steps)
    assert _digests(world, rid) == held


def _seams(out, factor):
    """The 95th percentile of the step between neighbouring cells across a
    cell edge of the step above, and inside one, where the ground moved."""
    dx, dy = np.abs(np.diff(out, axis=1)), np.abs(np.diff(out, axis=0))
    edge_x = (np.arange(1, out.shape[1]) % factor == 0)[None, :]
    edge_y = (np.arange(1, out.shape[0]) % factor == 0)[:, None]
    moved_x = (np.abs(out[:, 1:]) > 1.0) | (np.abs(out[:, :-1]) > 1.0)
    moved_y = (np.abs(out[1:]) > 1.0) | (np.abs(out[:-1]) > 1.0)
    across = np.concatenate([dx[moved_x & edge_x], dy[moved_y & edge_y]])
    inside = np.concatenate([dx[moved_x & ~edge_x], dy[moved_y & ~edge_y]])
    return float(np.percentile(across, 95)), float(np.percentile(inside, 95))


def test_a_stroke_leaves_no_seams_along_the_cells_of_the_step_above(
        tmp_path, small_levels):  # noqa: F811
    """A raise is a smooth hill on a finer step, not a quilt: what it takes
    back over each cell of the step above (that cell's mean, which the step
    above already holds) is spread smoothly across the cell, so the ground
    does not jump where those cells meet. A tester's raise drew a grid of
    1.3 km blocks. Each cell's mean is still exactly taken back."""
    from world.continent_tiles import TileWindow
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    finest = steps[-1]
    record = rsc.fold(str(world), rid, "standard", _stroke(radius_km=6.0))["record"]
    x, y = finest.frame.forward_km(np.array([2.04]), np.array([178.98]))
    row = int((finest.frame.y_max_km - y[0]) / finest.frame.cell_km)
    col = int((x[0] - finest.frame.x_min_km) / finest.frame.cell_km)
    tile = next(t for t in finest.tiles
                if t["core"][0] <= row < t["core"][1] and t["core"][2] <= col < t["core"][3])
    b = rs.window_bounds(tile, finest.factor)
    reached = cs.reaching([record], finest.frame, b[0], b[1], b[2], b[3], RADIUS)
    window = TileWindow(finest.frame, finest.factor, tile, finest.reach_km)
    crop = rs.LevelCrop(window, {"elevation": np.zeros(window.coarse_shape),
                                 "land": np.ones(window.coarse_shape, dtype=bool)})
    out = cs.lay_on(np.zeros(window.shape), window, crop, reached, RADIUS)
    f = window.factor
    across, inside = _seams(out, f)
    assert out.max() > 20.0
    assert across <= 1.5 * inside + 0.5, (across, inside)
    # Rule 1: over every cell of the step above, the change's mean is nil.
    rows, cols = window.coarse_shape
    blocks = out[:rows * f, :cols * f].reshape(rows, f, cols, f).mean(axis=(1, 3))
    assert np.abs(blocks).max() < 1e-6


def test_strokes_lay_on_in_the_order_they_were_made(tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    first = rsc.fold(str(world), rid, "standard", _stroke())["record"]
    flatten = _stroke("flatten", target_m=50.0, radius_km=8.0)
    second = rsc.fold(str(world), rid, "standard", flatten, pending=[first])["record"]
    alone = rsc.fold(str(world), rid, "standard", flatten)["record"]
    # Measured with the raise pending, the flatten takes it down again.
    assert sum(second["fold"]["delta_m"]) < sum(alone["fold"]["delta_m"])
    steps = _steps(world, rid)
    finest = steps[-1]
    radius = RADIUS
    x, y = finest.frame.forward_km(np.array([2.04]), np.array([178.98]))
    row = int((finest.frame.y_max_km - y[0]) / finest.frame.cell_km)
    col = int((x[0] - finest.frame.x_min_km) / finest.frame.cell_km)
    tile = next(t for t in finest.tiles
                if t["core"][0] <= row < t["core"][1] and t["core"][2] <= col < t["core"][3])
    b = rs.window_bounds(tile, finest.factor)
    reached = cs.reaching([first, second], finest.frame, b[0], b[1], b[2], b[3], radius)
    assert [op["id"] for op in reached] == [first["id"], second["id"]]
    assert all("fold" not in op for op in reached)
    # The other order flattens first and raises after: another ground.
    from world.continent_tiles import TileWindow
    window = TileWindow(finest.frame, finest.factor, tile, finest.reach_km)

    class _Crop:
        shape = (1, 1)

        @staticmethod
        def cell_of(lat, lon):
            zero = np.zeros(np.shape(lat), dtype=np.int64)
            return zero, zero

    flat = np.full(window.shape, 120.0)
    ab = cs.lay_on(flat, window, _Crop, reached, radius)
    ba = cs.lay_on(flat, window, _Crop, reached[::-1], radius)
    assert np.abs(ab - ba).max() > 10.0


def test_undo_gives_the_region_its_bytes_back(tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    original = (world / "world_data.npz").read_bytes()
    before = _digests(world, rid)
    record = rsc.fold(str(world), rid, "standard", _stroke())["record"]
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert _digests(world, rid) != before
    # The world rebuilt from the shorter list is the world it was.
    (world / "world_data.npz").write_bytes(original)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert _digests(world, rid) == before


def test_the_ground_painted_under_the_brush_is_the_step_the_fold_measures(
        tmp_path, small_levels):  # noqa: F811
    """The browser paints a region stroke on the painting step's ground, as
    ground_window answers it over the viewer's (finest step's) cells, placed
    where fold's preview places the change; painted there by the same
    arithmetic, it is the change fold measures. Reading it writes nothing."""
    world, rid = _built(tmp_path)
    folded = rsc.fold(str(world), rid, "standard", _stroke())
    preview = folded["preview"]
    before = (world / "world_data.npz").read_bytes()
    finest = _steps(world, rid)[-1].frame
    window = rsc.ground_window(str(world), rid, "standard", (0, finest.h, 0, finest.w))
    assert (world / "world_data.npz").read_bytes() == before
    assert window["step"] == folded["summary"]["step"] and window["cells"] == preview["cells"]
    rows, cols = window["rows"], window["cols"]

    def unpack(key):
        return np.frombuffer(base64.b64decode(window[key]), "<f4").astype(float).reshape(rows, cols)

    z, lat, lon = unpack("elevation_f32"), unpack("lat_f32"), unpack("lon_f32")
    reached = np.isfinite(z)
    params = cs.stroke_params({**_stroke(), "mode": "stroke", "made_on": {"map": "region"}},
                              window["planet_radius_km"])
    ground = np.where(reached, z, 0.0)
    painted = cs.stroke_ground(params, ground, lat, lon, window["cell_km"], reached=reached) - ground
    span = window["cells"]
    r0 = (preview["row0"] - window["row0"]) // span
    c0 = (preview["col0"] - window["col0"]) // span
    measured = np.frombuffer(base64.b64decode(preview["delta_f32"]), "<f4") \
        .reshape(preview["rows"], preview["cols"])
    assert measured.max() > 100.0
    here = painted[r0:r0 + preview["rows"], c0:c0 + preview["cols"]]
    # Places travel in float32 (about a metre), which on a 2.5 km brush
    # moves its rim by a few centimetres of height: a thousandth of it.
    assert np.abs(here - measured).max() < 0.3
    # Nothing is painted outside the box the fold reported.
    outside = painted.copy()
    outside[r0:r0 + preview["rows"], c0:c0 + preview["cols"]] = 0.0
    assert np.abs(outside).max() < 0.3


def test_the_review_names_the_region_and_the_maps_it_updates(tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    record = rsc.fold(str(world), rid, "standard", _stroke())["record"]
    updated = cs.maps_updated(str(world), [{"change": "added", "after": record}], None)
    assert updated["made_on"][0]["map"] == "region"
    assert updated["made_on"][0]["name"] == "Kerrow Fells"
    assert {"map": "region", "region": rid, "level": "standard",
            "name": "Kerrow Fells"} in updated["maps"]
    assert "Kerrow Fells" in cs.describe(record, {rid: "Kerrow Fells"})
    # A world edit far from the region does not update it.
    far = np.zeros((72, 144), dtype=bool)
    far[10, 60] = True
    assert not any(row["map"] == "region"
                   for row in cs.maps_updated(str(world), [], far)["maps"])


def test_places_outside_the_edit_stay_and_undo_settles_the_region_as_it_was(
        tmp_path, small_levels):  # noqa: F811
    from tests.test_region_peoples import _settled_world
    from world import region_peoples as rp
    world, rid = _settled_world(tmp_path)
    original = (world / "world_data.npz").read_bytes()
    first = rp.build(str(world), rid, "standard")
    record = rsc.fold(str(world), rid, "standard", _stroke(delta_m=600.0, radius_km=4.0))["record"]
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert rp.status(str(world), rid, "standard") == "stale"
    second = rp.build(str(world), rid, "standard")
    assert second["settle"]["held"] > 0

    def far(place, km):
        lat = np.deg2rad([place["lat"], 2.04])
        lon = np.deg2rad([place["lon"], 178.98])
        cos = (np.sin(lat[0]) * np.sin(lat[1])
               + np.cos(lat[0]) * np.cos(lat[1]) * np.cos(lon[0] - lon[1]))
        return RADIUS * np.arccos(min(1.0, cos)) > km

    # Past the stroke's reach (its 4 km brush and region_peoples.REACH_MARGIN_KM)
    # every place stands where it stood, with its name, though the finer
    # steps are eroded and routed again whole and a fine river may move.
    before = {p["id"]: p for p in first["places"] if far(p, 4.0 + rp.REACH_MARGIN_KM + 1.0)}
    after = {p["id"]: p for p in second["places"]}
    assert before
    moved = [place["name"] for place_id, place in before.items() if place_id not in after]
    assert moved == [], f"{moved} were moved by an edit out of their reach"
    for place_id, place in before.items():
        assert after[place_id]["name"] == place["name"]
        # Where a moved lake took its cell, it stepped onto dry ground beside it.
        assert max(abs(a - b) for a, b in zip(after[place_id]["work_cell"], place["work_cell"])) \
            <= rp.DRY_STEP_CELLS
    # Taken back, the region is settled exactly as it was.
    (world / "world_data.npz").write_bytes(original)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    again = rp.build(str(world), rid, "standard")
    assert json.loads(json.dumps(again, sort_keys=True)) == \
        json.loads(json.dumps(first, sort_keys=True))


def _level_bytes(world, rid):
    """Every archive of the region's level (its tiles, water, surface, reach
    graph), by path: the region's bytes."""
    import hashlib
    import os
    root = world / "regions" / rid / "standard"
    out = {}
    for base, _dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        if rg.INPUTS_DIR in rel.split(os.sep):
            continue
        for name in files:
            if name.endswith(".npz"):
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    out[os.path.join(rel, name)] = hashlib.sha256(handle.read()).hexdigest()
    return out


def _drift_like_a_rebuild(world, far_cell=None):
    """What a whole-world rebuild after an edit far away does to the cells
    under a region: every measure moves by a few parts in a hundred
    thousand, heights by under a millimetre, and the basins are numbered
    again in the same order (docs/scientific-evidence/region-local-2026-10-30)."""
    rng = np.random.default_rng(11)
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    for name, value in arrays.items():
        if value.dtype.kind != "f":
            continue
        if name == "elevation":
            moved = value + rng.uniform(-8e-4, 8e-4, value.shape)
        else:
            moved = value * (1.0 + rng.uniform(-3e-5, 3e-5, value.shape))
        arrays[name] = moved.astype(value.dtype)
    if "drainage_basin_id" in arrays:
        arrays["drainage_basin_id"] = np.where(arrays["drainage_basin_id"] > 0,
                                               arrays["drainage_basin_id"] * 3 + 11, 0)
    if far_cell is not None:
        arrays["elevation"].flat[far_cell] += 400.0
    np.savez_compressed(world / "world_data.npz", **arrays)


def _with_basins(world):
    # Two drainage basins on the continent, numbered as a world numbers them.
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    cols = np.indices(arrays["land"].shape)[1]
    arrays["drainage_basin_id"] = np.where(arrays["land"], np.where(cols < 7, 5, 9),
                                           0).astype(np.int32)
    np.savez_compressed(world / "world_data.npz", **arrays)


def test_a_far_edit_rebuilds_no_tile_and_leaves_the_region_its_bytes(
        tmp_path, small_levels):  # noqa: F811
    world = _world(tmp_path)
    _with_basins(world)
    rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    held = _level_bytes(world, rid)
    # The world rebuilt after an edit on the far side of the planet: every
    # cell moved a little, its basins numbered again, the far cell raised.
    far = {"id": "edit_far", "mode": "delta", "lat": -40.0, "lon": 0.0, "radius_km": 300.0,
           "delta_m": 400.0}
    _drift_like_a_rebuild(world, far_cell=60 * 144 + 72)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [far]}))
    assert rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")["status"] \
        == "out_of_date"
    record = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    by_step = record["measured"]["by_step"]
    assert [(row["built"], row["water"], row["surface"]) for row in by_step] \
        == [(0, 0, 0)] * len(by_step)
    assert _level_bytes(world, rid) == held
    assert rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")["status"] \
        == "generated"


def _level_files(world, rid):
    """Every file of the region's level but its build record (which names
    the world it was checked against), by path."""
    import hashlib
    import os
    root = world / "regions" / rid / "standard"
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(base, name)
            if os.path.relpath(path, root) != rg.BUILD_NAME:
                with open(path, "rb") as handle:
                    out[os.path.relpath(path, root)] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_a_far_edit_keeps_the_regions_peoples_without_settling_them_again(
        tmp_path, small_levels, monkeypatch):  # noqa: F811
    from tests.test_region_peoples import _settled_world
    from world import region_peoples as rp
    world, rid = _settled_world(tmp_path)
    # A procedural step keeps only the water of the simulated step above it
    # that it reads: its rivers and lakes, not its groundwater.
    steps = _steps(world, rid)
    under = [sf for above, sf in zip(steps, steps[1:])
             if above.kind == "simulated" and sf.kind == "procedural"]
    assert under
    for sf in under:
        for tile in sf.tiles:
            with np.load(rg.inputs_path(str(world), rid, "standard", sf.step, "build",
                                        tile["id"])) as reads:
                assert "above/discharge_mean_m3s" in reads.files
                assert "above/depth_to_water_m" not in reads.files
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["suitability_scale"] = {"raw": [0.0, 1.0]}
    summary_path.write_text(json.dumps(summary))
    first = rp.build(str(world), rid, "standard")
    held = _level_files(world, rid)
    # The world rebuilt after an edit on the far side of the planet: every
    # cell moved a little, the far cell raised, a town founded and things
    # named far away, its scale nudged and its timings new.
    far = {"id": "edit_far", "mode": "delta", "lat": -40.0, "lon": 0.0, "radius_km": 300.0,
           "delta_m": 400.0}
    _drift_like_a_rebuild(world, far_cell=60 * 144 + 72)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [far]}))
    summary["towns"].append({"row": 60, "col": 72, "lat": -40.2, "lon": 0.3, "port": False})
    summary["names"]["cities"]["t2"] = "Farhaven"
    summary["names"]["rivers"] = {"R9": "Long Water"}
    summary["suitability_scale"] = {"raw": [0.0, 1.003]}
    summary["timings"] = {"total_seconds": 12.5}
    summary_path.write_text(json.dumps(summary))
    record = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert all(row["built"] == 0 for row in record["measured"]["by_step"])
    assert rp.status(str(world), rid, "standard") == "fresh"

    def settled_again(*_args, **_kwargs):
        raise AssertionError("the region's peoples were settled again")

    monkeypatch.setattr(rp, "place_settlements", settled_again)
    again = rp.build(str(world), rid, "standard")
    assert json.loads(json.dumps(again, sort_keys=True)) == \
        json.loads(json.dumps(first, sort_keys=True))
    assert _level_files(world, rid) == held
    monkeypatch.undo()
    # A town of the world's own founded inside the region settles it again.
    summary["towns"].append({"row": 35, "col": 143, "lat": 2.1, "lon": 179.2,
                              "port": False})
    summary_path.write_text(json.dumps(summary))
    assert rp.status(str(world), rid, "standard") == "stale"


#: A heightmap stamp (world/sculpt_stamp.py) at the same corner, standing on
#: the level it was placed on.
CORNER_STAMP = {"tool": "stamp", "path": [{"lat": 2.41, "lon": 178.44}], "radius_km": 1.5,
                "stamp_shape": "volcano", "stamp_blend": "raise", "bearing_deg": 20.0,
                "hardness": 0.8}


@pytest.mark.parametrize("edit", [{}, CORNER_STAMP], ids=["raise", "stamp"])
def test_a_near_edit_rebuilds_the_tiles_it_reaches_and_matches_a_fresh_build(
        tmp_path, small_levels, edit):  # noqa: F811
    import shutil
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    finest = steps[-1]
    before = _digests(world, rid)
    # A small raise at the region's north-west corner. Its volume is spread
    # over its world cell, which lifts the rest of the region by under a
    # centimetre: less than the step above's heights are read to.
    corner = _stroke(**{"path": [{"lat": 2.42, "lon": 178.42}, {"lat": 2.40, "lon": 178.46}],
                        "radius_km": 1.5, "delta_m": 10.0, **edit})
    record = rsc.fold(str(world), rid, "standard", corner)["record"]
    assert record["tool"] == corner["tool"]
    assert ("base_m" in record) == (corner["tool"] == "stamp")
    _apply_to_world(world, [record])
    session = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    done = session["measured"]["by_step"][-1]
    # The simulated steps are built again (the stroke reaches every tile of
    # them); the finest step builds the tiles the stroke or the changed
    # ground and rivers above reach, and keeps the rest as they were.
    assert 0 < done["built"] < len(finest.tiles)
    assert done["kept"] == len(finest.tiles) - done["built"]
    after = _digests(world, rid)
    unchanged = {t[0] for t, b in zip(after[-1], before[-1]) if t == b}
    assert unchanged and len(unchanged) <= done["kept"]

    # Built again from nothing on the same world and edit list. The simulated
    # steps keep the stroke's change to a window round it and are the bytes
    # they were built from past it (world/region_confine.py); inside it they
    # are the solve, which a fresh build matches but for the spread of each
    # cell's mean the windows above left out.
    fresh = tmp_path / "fresh"
    shutil.copytree(world, fresh)
    shutil.rmtree(fresh / "regions" / rid / "standard")
    rg.generate(str(fresh), rid, "standard", workers=1, room=_room())
    for sf in steps:
        z, known = _ground(world, rid, sf)
        z_fresh, known_fresh = _ground(fresh, rid, sf)
        assert (known == known_fresh).all()
        gap = np.abs(z - z_fresh)[known]
        if sf.kind == "simulated":
            assert gap.max() < 0.05 * corner["delta_m"], sf.step
        assert np.percentile(gap, 99) < 0.1, sf.step


def test_a_stroke_is_laid_where_it_was_painted_and_the_ground_away_from_it_stays(
        tmp_path, small_levels):  # noqa: F811
    """A stroke's fold lifts its world cell by the stroke's mean; the region
    reads the world without it and lays the stroke whole where it was
    painted, so the first step's ground away from the stroke is as it was
    and under it holds the stroke's mean over each cell
    (docs/scientific-evidence/stroke-footprint-2026-10-30)."""
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    first = steps[0]
    before, known = _ground(world, rid, first)
    record = rsc.fold(str(world), rid, "standard", _stroke(radius_km=1.5))["record"]
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    after, known_after = _ground(world, rid, first)
    assert (known == known_after).all()
    change = np.where(known, after - before, 0.0)
    # Away from the stroke (past its reach on the first step's cells) the
    # first step's ground is as it was.
    lat, lon = np.nan_to_num(first.frame.lat_deg), np.nan_to_num(first.frame.lon_deg)
    a, b = np.radians(lat), np.radians(lon)
    c0, c1 = np.radians(2.04), np.radians(178.985)
    cosine = np.sin(a) * np.sin(c0) + np.cos(a) * np.cos(c0) * np.cos(b - c1)
    km = RADIUS * np.arccos(np.clip(cosine, -1.0, 1.0))
    far = known & (km > 4.0 * 1.5 + 2.0 * first.frame.cell_km + 4.0)
    assert far.any() and np.abs(change[far]).max() < rg.HEIGHT_TOLERANCE_M
    # Near it, the first step holds the stroke's mean, its whole share of
    # the fold: the cells it reaches rose by far more than the fold.
    assert change.max() > 5.0 * max(record["fold"]["delta_m"])
    total = sum(d * c for d, c in zip(record["fold"]["delta_m"], [
        rsc.world_counts(str(world), rid, "standard", first, Grid(144, 72, RADIUS))[cell]
        for cell in record["fold"]["cells"]]))
    assert change[known].sum() == pytest.approx(total, rel=0.25)


def test_a_yardstick_within_a_step_of_the_one_built_with_is_held():
    held = 0.648
    assert rg.held_yardstick(0.648 * 2 ** (1 / 16), held) == held
    assert rg.held_yardstick(0.648 * 2 ** (-1 / 16), held) == held
    assert rg.held_yardstick(0.648 * 2 ** (2 / 16), held) == pytest.approx(0.648 * 2 ** (2 / 16))
    assert rg.held_yardstick(0.7, None) == 0.7 and rg.held_yardstick(0.0, held) == 0.0


def test_a_yardstick_moved_a_step_by_an_edit_beside_the_tiles_builds_none_of_them_again(
        tmp_path, small_levels, monkeypatch):  # noqa: F811
    from world import continent_generation as cg
    world = _world(tmp_path)
    _with_basins(world)
    rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    held = _level_bytes(world, rid)
    # A world rebuild after an edit beside the region: everything under it
    # moved a little, and every step's stream power by one yardstick step.
    _drift_like_a_rebuild(world, far_cell=60 * 144 + 72)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [
        {"id": "edit_far", "mode": "delta", "lat": -40.0, "lon": 0.0, "radius_km": 300.0,
         "delta_m": 400.0}]}))
    percentile = cg._percentile
    monkeypatch.setattr(cg, "_percentile",
                        lambda *args: percentile(*args) * 2 ** (1 / 16))
    record = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert all(row["built"] == 0 for row in record["measured"]["by_step"])
    assert _level_bytes(world, rid) == held


def test_a_stroke_keeps_each_simulated_steps_change_to_a_window_round_it(
        tmp_path, small_levels):  # noqa: F811
    """A stroke inside a small region: each simulated tile is solved again
    whole and keeps only its change round the stroke; past the window's
    border every stored field is the tile as it was built, to the byte, and
    a second update builds nothing (world/region_confine.py)."""
    import os
    from world import continent_generation as cg
    from world import region_confine as rcf
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    simulated = [sf for sf in steps if sf.kind == "simulated"]

    def archives():
        out = {}
        for sf in simulated:
            here = rg.step_dir(str(world), rid, "standard", sf.step)
            for tile in sf.tiles:
                for kind, sub in (("ground", ""), ("water", "water"), ("surface", "surface")):
                    path = os.path.join(here, sub, f"{tile['id']}{cg.TILE_SUFFIX}")
                    out[(sf.step, tile["id"], kind)] = cg.read_tile(path)
        return out

    before = archives()
    corner = _stroke(path=[{"lat": 2.42, "lon": 178.42}, {"lat": 2.40, "lon": 178.46}],
                     radius_km=1.5, delta_m=60.0)
    record = rsc.fold(str(world), rid, "standard", corner)["record"]
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    after = archives()
    windows = 0
    for (step, tile_id, kind), now in after.items():
        here = rg.step_dir(str(world), rid, "standard", step)
        w = rcf.window_weights(here, tile_id, rcf.PASSES[:rcf.PASSES.index(kind) + 1])
        if w is None:
            continue
        windows += 1
        outside = (w == 0.0) & now["owned"]
        assert outside.any() and (w > 0.0).any()
        for name, value in now.items():
            if np.shape(value) != outside.shape:
                continue
            assert np.array_equal(value[outside], before[(step, tile_id, kind)][name][outside]), \
                (step, tile_id, kind, name)
    assert windows >= 3, "the first step's ground, water and surface are kept to a window"
    held = _digests(world, rid)
    again = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert _digests(world, rid) == held
    assert again["status"] == "generated"


def test_a_window_takes_every_cell_whose_cell_above_moved_however_little(tmp_path):
    """A cell above that the step above's solve moved by a few metres, beside
    a change of hundreds, keeps its finer cells' mean only if the window
    takes every one of them (region_confine.confine's ``follow``), not only
    those that moved by a hundredth of the most any did."""
    from world import continent_generation as cg
    from world import region_confine as rcf
    n, f = 32, 4
    rows, cols = np.indices((n, n))
    blocks = ((rows // f) * 100 + cols // f).astype(np.int64)
    placing = {"owned": np.ones((n, n), dtype=bool),
               "window": np.array([0, n, 0, n, f], dtype=np.int64)}
    anchor = np.zeros((n, n), dtype=np.float32)
    solve = anchor.copy()
    solve[2:4, 2:4] = 500.0
    # The far cell above moved 3 m; the solve keeps its mean.
    far = (slice(24, 28), slice(24, 28))
    solve[far] = 3.0
    step_dir = str(tmp_path)
    cg.write_archive(rcf.anchor_path(step_dir, "ground", "0-0"),
                     {**placing, "elevation": anchor})
    look = np.ones((n, n), dtype=bool)
    follow = np.zeros((n, n), dtype=bool)
    follow[far] = True
    means = {}
    for name, held in (("alone", None), ("followed", follow)):
        path = str(tmp_path / f"{name}.npz")
        cg.write_archive(path, {**placing, "elevation": solve})
        rcf.confine(step_dir, "0-0", "ground", path, look, 1.0, blocks, follow=held)
        means[name] = float(cg.read_tile(path)["elevation"][far].mean())
    assert means["alone"] < 1.0
    assert means["followed"] == pytest.approx(3.0, abs=1e-4)
