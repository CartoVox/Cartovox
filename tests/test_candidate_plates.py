"""Track SH1 ownership and velocities against both the seed and an import refit."""
import json

import numpy as np
import pytest

from world.candidate_plates import _fill, transport
from world.candidate_replay import replay
from world.candidate_selection import selection
from world.candidate_transforms import Conflict, Transform
from world.presets import get_preset_config
from world.sphere import Grid
from world.tectonics import Plate, Tectonics, count_four_way_junctions


def _world():
    cfg = get_preset_config("balanced")
    cfg.width, cfg.height, cfg.n_plates = 96, 48, 4
    g = Grid(96, 48, cfg.radius_km)
    t = Tectonics(g, cfg, np.random.default_rng(7))
    y, x = np.indices((48, 96))
    t.plate_id = np.digitize(x, [16, 32, 64]).astype(np.int32)
    t.plates = [Plate(i, g.xyz[23, col], i < 2, 900 - 50*i, g.xyz[10+i, 8*i], .4 + i)
                for i, col in enumerate((12, 20, 36, 80))]
    t.land = (x >= 8) & (x < 24) & (y >= 18) & (y < 30)
    t.elevation = np.where(t.land, 200., -400.)
    t.continental_mask = t.land.copy()
    t.craton_field = np.where(t.land, .25 + x / 64, 0.)
    t.foundation_crust_age_myr = np.where(t.land, 500. + x, 20.)
    t.igneous_province_intensity = np.where(t.land, y, 0.)
    t.primary_ridge_anchors = [dict(pair=(0, 1), xyz=g.xyz[20, 15])]
    t.hotspots = [dict(root=g.xyz[25, 14], chain=[(g.xyz[24, 15], .5)]),
                  dict(root=g.xyz[26, 15], intent_id="pin")]
    t._refresh_plate_velocities()
    t.classify_boundaries()
    return t


def _step(t, x=12, kind="move", **kw):
    part = selection(t.grid, t.land, "test").hit(x, 23)
    return dict(id="go", targets=[part["id"]], kind=kind,
                pivot=[-120000000, 0], destination=[15000000, 0]) | kw


def _edit(t, *steps):
    return replay(t.grid, t.elevation, selection(t.grid, t.land, "test"), "test", list(steps))


def _check(out, report):
    json.dumps(report, allow_nan=False)
    np.testing.assert_array_equal(np.unique(out.plate_id), np.arange(len(out.plates)))
    for plate in out.plates:
        assert out._seed_is_on(out.plate_id == plate.id, plate.seed_xyz)
    assert np.isfinite(out.vel_vec).all()
    assert out.plate_junctions_after == count_four_way_junctions(out.plate_id)


def test_two_plates_keep_contact_crust_motion_and_remote_boundaries():
    t = _world()
    step = _step(t)
    matrix = Transform.read(step).matrix
    result = _edit(t, step)
    out, report = transport(t, t.land, result)
    _check(out, report)
    assert {d["plate"] for d in report["decisions"] if d["action"] == "carry"} == {0, 1}
    assert sum(d["area_km2"] for d in report["decisions"]) == pytest.approx(
        t.grid.cell_area_km2[t.land].sum())
    assert t.plate_id[23, 48] == 2 and t.land[23, 12]
    for before, after in zip(t.plates[:2], out.plates[:2]):
        np.testing.assert_allclose(after.seed_xyz, matrix @ before.seed_xyz)
        np.testing.assert_allclose(after.euler, matrix @ before.euler)
        assert (after.omega, after.age_myr) == (before.omega, before.age_myr)
    np.testing.assert_allclose(out.primary_ridge_anchors[0]["xyz"], matrix @ t.primary_ridge_anchors[0]["xyz"])
    np.testing.assert_allclose(out.hotspots[0]["root"], matrix @ t.hotspots[0]["root"])
    np.testing.assert_array_equal(out.hotspots[1]["root"], t.hotspots[1]["root"])
    for name in ("craton_field", "foundation_crust_age_myr", "continental_mask",
                 "igneous_province_intensity", "plate_id"):
        np.testing.assert_array_equal(getattr(out, name)[result.land], getattr(t, name)[t.land])
    assert not out.continental_mask[t.land].any()
    assert (out.foundation_crust_age_myr[t.land] == 20).all()
    assert np.all(out.is_boundary[18:30, 51:53])
    error = np.abs(out.vel_vec[result.land] - t.vel_vec[t.land] @ matrix.T).max()
    assert error < 1e-14
    remote = np.ones(t.land.shape, bool)
    remote[12:36, 2:30] = remote[12:36, 38:66] = False
    blind = _world()
    assert blind.refit_plates_to_land(result.land)

    def metrics(candidate):
        return (int(np.sum(candidate.plate_id[result.land] == t.plate_id[t.land])),
                int(candidate.is_boundary[19:29, 51:53].sum()),
                int((candidate.plate_id < 0).sum()),
                int((candidate.is_boundary[remote] != t.is_boundary[remote]).sum()))

    assert metrics(out) == (192, 20, 0, 0)
    assert metrics(blind)[1] == 0 and metrics(blind)[3] > 0


@pytest.mark.parametrize("reason", ["shared", "copy", "pin"])
def test_stationary_anchors_retain_parent_and_derive_independent_core(reason):
    t = _world()
    if reason == "shared":
        t.land[5:9, 8:12] = True
        t.elevation[t.land] = 200
        t.plates[0].seed_xyz = t.grid.xyz[6, 9]
    elif reason == "pin":
        t.intent_report = dict(plates_pinned=1)
    step = _step(t, kind="duplicate" if reason == "copy" else "move")
    result = _edit(t, step)
    out, report = transport(t, t.land, result)
    _check(out, report)
    row = next(d for d in report["decisions"] if d.get("parent") == 0)
    assert (row["action"], row["reason"]) == ("derive", reason)
    assert out.plate_id[23, 48] == row["plate"] == 4
    assert out.plate_id[23, 12] == 0
    np.testing.assert_array_equal(out.plates[0].seed_xyz, t.plates[0].seed_xyz)
    np.testing.assert_array_equal(out.plates[0].euler, t.plates[0].euler)
    np.testing.assert_allclose(out.plates[4].euler, Transform.read(step).matrix @ t.plates[0].euler)
    if reason == "pin":
        assert dict(action="fixed", plate=0, reason="pin") in report["decisions"]
    again, decisions = transport(t, t.land, result)
    assert decisions == report
    np.testing.assert_array_equal(again.plate_id, out.plate_id)


def test_budget_and_small_island_ride_receiver_without_losing_crust():
    t = _world()
    result = _edit(t, _step(t, kind="duplicate"))
    out, report = transport(t, t.land, result, budget=4)
    assert all(d["fallback"] == "budget" for d in report["decisions"])
    np.testing.assert_array_equal(out.plate_id, t.plate_id)
    assert out.craton_field[23, 48] == t.craton_field[23, 12]
    t.land[23, 5] = True
    t.elevation[23, 5] = 300
    out, report = transport(t, t.land, _edit(t, _step(t, x=5)))
    assert any(d.get("fallback") == "small" for d in report["decisions"])
    assert out.plate_id[23, 41] == 2


def test_guide_is_fixed_and_empty_history_bypasses_transport():
    t = _world()
    t.plate_guide = {"plate_id": t.plate_id.copy()}
    assert transport(t, t.land, _edit(t)) == (t, None)
    out, report = transport(t, t.land, _edit(t, _step(t)))
    assert report["guide"] == "fixed"
    np.testing.assert_array_equal(out.plate_id, t.plate_id)
    np.testing.assert_array_equal(out.vel_vec, t.vel_vec)


def test_cut_after_copy_then_move_keeps_copy_provenance_and_composes_rotation():
    t = _world()
    copy = _step(t, kind="duplicate")
    cut = dict(kind="erase", id="cut", radius_m=5000, height_m=-100,
               points=[[15000000, -30000000], [15000000, 30000000]])
    piece = _edit(t, copy, cut).index.hit(45, 21)
    move = dict(id="turn", kind="move", targets=[piece["id"]], pivot=[0, 0],
                destination=[92000000, 0], turn_udeg=27000000, scale_ppm=860000)
    out, report = transport(t, t.land, _edit(t, copy, cut, move))
    _check(out, report)
    rotation = Transform.read(move).matrix @ Transform.read(copy).matrix
    assert any(d.get("copy") == "go" for d in report["decisions"])
    assert any(np.allclose(p.euler, rotation @ t.plates[0].euler) for p in out.plates[4:])


def test_local_flood_ties_wrap_and_no_anchor_is_explicit():
    owner = np.array([[-1, 3, -1, 1, -1, 2]])
    _fill(owner)
    np.testing.assert_array_equal(owner, [[2, 3, 1, 1, 1, 2]])
    with pytest.raises(Conflict, match="plate_refit_required"):
        _fill(np.full((2, 4), -1))


def test_new_bridge_preserves_interiors_and_reports_flood():
    t = _world()
    t.land[18:30, 40:52] = True
    t.elevation[t.land] = 200
    bridge = dict(id="join", kind="add", radius_m=5000, height_m=180,
                  points=[[-96000000, 1800000], [-24000000, 1800000]])
    result = _edit(t, bridge)
    assert len(result.index.parts) == 1
    out, report = transport(t, t.land, result)
    _check(out, report)
    np.testing.assert_array_equal(out.plate_id[t.land], t.plate_id[t.land])
    assert report["flooded"] == 16
    assert dict(action="flood", reason="new_land", cells=16) in report["decisions"]


def test_inverse_restores_exact_mosaic_and_pinned_conflict_fails_closed():
    t = _world()
    step = _step(t)
    back = dict(step, id="back", pivot=step["destination"], destination=step["pivot"])
    out, report = transport(t, t.land, _edit(t, step, back))
    assert report["changed"] == 0
    np.testing.assert_array_equal(out.plate_id, t.plate_id)
    np.testing.assert_array_equal(out.vel_vec, t.vel_vec)
    t.plates[0].seed_xyz = t.plates[2].seed_xyz.copy()
    t.intent_report = dict(plates_pinned=1)
    with pytest.raises(Conflict, match="plate_pin"):
        transport(t, t.land, _edit(t, step))


def test_move_and_copy_have_distinct_rotations_and_respect_pins():
    t = _world()
    t.plates[0].intent = {"id": "pinned"}
    step = _step(t, kind="duplicate")
    move = _step(t, id="other", destination=[98000000, 0], turn_udeg=12000000)
    out, report = transport(t, t.land, _edit(t, step, move))
    _check(out, report)
    assert out.plates[0].intent == t.plates[0].intent
    rows = [d for d in report["decisions"] if d.get("parent") == 0 and d["action"] == "derive"]
    assert {d["reason"] for d in rows} == {"pin", "copy"}
    for row in rows:
        plate = out.plates[row["plate"]]
        assert not hasattr(plate, "intent")
        rotation = Transform.read(step if row["copy"] else move).matrix
        np.testing.assert_allclose(plate.euler, rotation @ t.plates[0].euler)
