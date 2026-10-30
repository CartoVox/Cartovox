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

    before = {p["id"]: p for p in first["places"] if far(p, 25.0)}
    after = {p["id"]: p for p in second["places"]}
    assert before
    for place_id, place in before.items():
        assert place_id in after, f"{place['name']} was moved by an edit 25 km away"
        assert (after[place_id]["name"], after[place_id]["work_cell"]) == \
            (place["name"], place["work_cell"])
    # Taken back, the region is settled exactly as it was.
    (world / "world_data.npz").write_bytes(original)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    again = rp.build(str(world), rid, "standard")
    assert json.loads(json.dumps(again, sort_keys=True)) == \
        json.loads(json.dumps(first, sort_keys=True))
