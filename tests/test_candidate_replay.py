"""SH1 globe transforms use exact components and the original relief samples."""
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

from world.candidate_replay import replay
from world.candidate_selection import selection
from world.candidate_transforms import Conflict, Transform, operations
from world.island_moves import unit
from world.sphere import Grid

M = 1_000_000
SOURCE = "case"


def _fixture():
    grid = Grid(144, 72, 6371)
    z = np.full((grid.h, grid.w), -2200., np.float32)
    z[31:42, 27:39] = -120.
    z[33:40, 29:37] = np.arange(56).reshape(7, 8) * 10 + 4
    z[36, 33] = -20.  # below the datum but surrounded by land
    z[37, 38] = 700.  # one sea cell away, outside the moving island
    z[34:39, 88:97] = 1200.
    land = z > 0
    land[36, 33] = True
    return grid, z, selection(grid, land, SOURCE)


def _op(name, *ids, delta=90, kind="move", **changes):
    op = dict(id=name, kind=kind, targets=list(ids))
    if kind != "delete":
        op.update(pivot=[-90*M, 0], destination=[int((delta-90)*M), 0])
    return {**op, **changes}


def _run(base, *steps, **kwargs):
    return replay(*base, SOURCE, list(steps), **kwargs)


def test_empty_is_a_bypass_and_delete_only_lifts_its_own_mask():
    base = _fixture()
    grid, field, index = base
    empty = _run(base)
    assert empty.index is index and empty.elevation is field and empty.origin is None
    target = index.hit(33, 36)["id"]
    result = _run(base, _op("erase", target, kind="delete"))
    assert len(result.index.parts) == 2 and result.index.hit(33, 36) is None
    assert result.index.hit(38, 37) == {**index.hit(38, 37), "label": 2}
    assert result.elevation[37, 38] == 700
    assert result.elevation[36, 33] < 0 and result.origin[36, 33] == -1
    assert field[36, 33] == -20
    np.testing.assert_array_equal(result.elevation[:, 40:], field[:, 40:])


def test_move_transfers_relief_and_tapered_shelf_without_taking_neighbours():
    base = _fixture()
    grid, z, index = base
    island = index.hit(33, 36)["id"]
    result = _run(base, _op("east", island))
    assert result.index.hit(69, 36)["id"] == island
    assert result.index.hit(33, 36) is None
    np.testing.assert_array_equal(result.elevation[33:40, 65:73], z[33:40, 29:37])
    np.testing.assert_array_equal(result.origin[33:40, 65:73],
                                  np.arange(z.size).reshape(z.shape)[33:40, 29:37])
    assert result.elevation[36, 69] == -20 and result.land[36, 69]
    assert -2200 < result.elevation[32, 65] < -120
    assert -2200 < result.elevation[32, 29] < -120
    assert result.elevation[31, 65] < result.elevation[32, 65]
    assert result.index.hit(38, 37)["id"] == index.hit(38, 37)["id"]
    assert result.elevation[37, 38] == 700
    assert result.elevation[37, 74] < 0
    np.testing.assert_array_equal(z[:, 78:], result.elevation[:, 78:])


def test_duplicate_is_fresh_can_move_and_delete_and_keeps_original():
    base = _fixture()
    island = base[2].hit(33, 36)["id"]
    copy = _op("copy", island, kind="duplicate")
    result = _run(base, copy)
    clone = result.index.hit(69, 36)["id"]
    assert clone != island and result.reports[0]["parents"][clone] == [island]
    np.testing.assert_array_equal(result.elevation[:, :52], base[1][:, :52])
    again = _run(base, copy, _op("turn", clone, delta=0, pivot=[0, 0],
                                destination=[0, 0], turn_udeg=90*M))
    assert clone in {part["id"] for part in again.index.parts}
    gone = _run(base, copy, _op("remove", clone, kind="delete"))
    assert gone.index.hit(69, 36) is None
    assert gone.index.hit(33, 36)["id"] == island
    with pytest.raises(Conflict, match="target"):
        _run(base, copy, _op("remove", clone, kind="delete"), _op("lost", clone))


def test_repeated_fractional_moves_sample_once_and_leave_no_seabed_trail():
    grid, z, index = _fixture()
    z[37, 38] = -120  # Clear the neighbour on the path of the first move.
    land = index.labels > 0
    land[37, 38] = False
    base = grid, z, selection(grid, land, SOURCE)
    island = base[2].hit(33, 36)["id"]
    steps = [_op(f"n{i}", island, delta=6) for i in range(15)]
    one = _run(base, _op("one", island))
    many = _run(base, *steps)
    np.testing.assert_array_equal(one.elevation, many.elevation)
    np.testing.assert_array_equal(one.origin, many.origin)
    assert one.index.parts == many.index.parts


def test_join_requires_consent_even_for_contact_and_keeps_stationary_heights():
    base = _fixture()
    index = base[2]
    a, b = index.hit(33, 36)["id"], index.hit(90, 36)["id"]
    contact = _op("contact", a, delta=127.5)
    overlap = _op("collide", a, delta=140)
    for step in (contact, overlap):
        with pytest.raises(Conflict, match="join"):
            _run(base, step)
    result = _run(base, dict(overlap, join=True))
    new = result.index.hit(90, 36)["id"]
    assert result.reports[0]["parents"][new] == sorted((a, b))
    assert result.reports[0]["clipped_shelf"]
    assert result.elevation[36, 90] == 1200
    assert result.origin[36, 90] == 36 * 144 + 90
    assert result.index.hit(85, 36)["id"] == new
    assert result.index.parts == _run(base, dict(overlap, join=True)).index.parts
    with pytest.raises(Conflict, match="target"):
        _run(base, dict(overlap, join=True), _op("old", b))


def test_whole_group_lifts_before_deposit_and_orders_ties_by_id():
    base = _fixture()
    a, b = (base[2].hit(x, 36)["id"] for x in (33, 90))
    left = _run(base, _op("pair", a, b, delta=150))
    right = _run(base, _op("pair", b, a, delta=150))
    assert left.index.hit(93, 36)["id"] == a
    assert left.index.hit(6, 36)["id"] == b
    assert left.index.parts == right.index.parts
    np.testing.assert_array_equal(left.elevation, right.elevation)
    np.testing.assert_array_equal(left.origin, right.origin)


def test_held_source_destination_antipode_and_one_cell_survivor():
    base = _fixture()
    target = base[2].hit(33, 36)["id"]
    for x in (33, 69):
        held = np.zeros_like(base[1], bool)
        held[36, x] = True
        with pytest.raises(Conflict, match="held"):
            _run(base, _op("pinned", target), held=held)
    with pytest.raises(Conflict, match="antipode"):
        _run(base, _op("huge", target, scale_ppm=20*M))
    tiny = base[2].hit(38, 37)["id"]
    result = _run(base, _op("tiny", tiny, scale_ppm=1000))
    assert result.reports[0]["subcell"] == [tiny]
    part = next(p for p in result.index.parts if p["id"] == tiny)
    assert part["cells"] == 1
    x, y = part["anchor"]
    assert result.elevation[y, x] == 700
    assert result.origin[y, x] == 37 * 144 + 38


def test_javascript_and_python_spherical_vectors_and_inverse():
    cases = [
        ([-20, 40], [_op("a", delta=170, turn_udeg=-17*M, scale_ppm=800000)]),
        ([6, 15], [_op("b", pivot=[0, 0], destination=[-180*M, 0])]),
        ([100, 75], [_op("pole", pivot=[0, 90*M], destination=[0, -90*M], turn_udeg=61*M)]),
        ([-91, 1], [_op(str(i), delta=2.5, turn_udeg=10000, scale_ppm=1010000) for i in range(25)]),
        ([-90, 0], [_op("centre", scale_ppm=1500000)]),
        ([179, 12], [_op("seam", pivot=[179*M, 10*M], destination=[-174*M, -12*M], scale_ppm=2*M)]),
    ]
    script = """
    const t = require('./web/candidate-transforms.js');
    console.log(JSON.stringify(JSON.parse(process.argv[1]).map(([lonlat, ops]) => {
      const chain = ops.map(t.compile);
      const out = chain.reduce((v,f) => f(v), t.unit(lonlat));
      return [out, chain.reverse().reduce((v,f) => f(v,true), out)];
    })));
    """
    browser = json.loads(subprocess.check_output(["node", "-e", script, json.dumps(cases)],
                                                cwd=Path(__file__).parents[1]))
    for (point, rows), (out, back) in zip(cases, browser):
        xyz = unit(*point[::-1])
        start = xyz.copy()
        for op in rows:
            xyz = Transform.read(op).apply(xyz)
        np.testing.assert_allclose(xyz, out, atol=1e-11, rtol=0)
        for op in reversed(rows):
            xyz = Transform.read(op).apply(xyz, inverse=True)
        np.testing.assert_allclose(xyz, start, atol=1e-11, rtol=0)
        np.testing.assert_allclose(back, start, atol=1e-11, rtol=0)


@pytest.mark.parametrize("change", [
    {"kind": "unknown"}, {"pivot": [180*M, 0]}, {"destination": [0, 91*M]},
    {"scale_ppm": 0}, {"turn_udeg": True}, {"pivot": [1.2, 3]},
    {"targets": []}, {"targets": ["a"*32]*2}, {"cells": []}, {"id": "../bad"},
])
def test_malformed_operations_are_rejected_before_replay(change):
    with pytest.raises(ValueError):
        operations([dict(_op("test", "a"*32), **change)])


def test_zero_move_and_inverse_restore_original_shelf_and_addresses_exactly():
    base = _fixture()
    island = base[2].hit(33, 36)["id"]
    back = _op("back", island, pivot=[0, 0], destination=[-90*M, 0])
    for steps in ([_op("zero", island, delta=0)], [_op("east", island), back],
                  [_op("twice", island, scale_ppm=2*M), dict(back, scale_ppm=M//2)]):
        result = _run(base, *steps)
        assert result.index.parts == base[2].parts
        assert result.elevation.tobytes() == base[1].tobytes()
        np.testing.assert_array_equal(result.origin.ravel(), np.arange(base[1].size))


@pytest.mark.parametrize("lon,lat", [(-180, 0), (0, 90), (0, -90)])
def test_raster_seam_and_poles_keep_the_continent_and_its_provenance(lon, lat):
    base = _fixture()
    original = base[2].hit(33, 36)
    moved = _run(base, _op("travel", original["id"], destination=[lon*M, lat*M]))
    after = next(row for row in moved.index.parts if row["id"] == original["id"])
    assert after["area_km2"] == pytest.approx(original["area_km2"], rel=0.05)
    if lat == 0:
        assert after["extent"][0] > after["extent"][2]
    cells = moved.origin[moved.index.labels == after["label"]]
    assert np.all(base[2].labels.flat[cells] == original["label"])


def test_scale_grows_land_without_resampling_neighbour_heights():
    base = _fixture()
    before = base[2].hit(33, 36)
    enlarged = _run(base, _op("size", before["id"], scale_ppm=1500000))
    after = enlarged.index.hit(69, 36)
    assert after["id"] == before["id"]
    assert after["area_km2"] == pytest.approx(2.25 * before["area_km2"], rel=.05)
    mask = enlarged.index.labels == after["label"]
    assert np.all(base[2].labels.flat[enlarged.origin[mask]] == before["label"])
    assert enlarged.elevation[mask].max() <= base[1][base[2].labels == before["label"]].max()


def test_repeated_transforms_keep_sampling_relief_across_other_edits():
    base = _fixture()
    island = base[2].hit(33, 36)["id"]
    other = base[2].hit(90, 36)["id"]
    first = _op("part", island, delta=36)
    second = _op("rest", island, delta=54)
    remove = _op("remove", other, kind="delete")
    one = _run(base, _op("once", island), remove)
    two = _run(base, first, remove, second)
    np.testing.assert_array_equal(two.land, one.land)
    np.testing.assert_array_equal(two.elevation[two.land], one.elevation[one.land])
    np.testing.assert_array_equal(two.origin[two.land], one.origin[one.land])


def test_rotated_one_cell_bridge_reports_split_and_children_remain_addressable():
    grid = Grid(144, 72, 6371)
    z = np.full((72, 144), -3400., np.float32)
    z[32:40, 21:29] = 30
    z[32:39, 44:51] = 200
    z[35, 29:44] = 220
    base = grid, z, selection(grid, z > 0, SOURCE)
    original = base[2].parts[0]["id"]
    turn = _op("turn", original, turn_udeg=30*M)
    result = _run(base, turn)
    assert result.reports[0]["split"] == [original]
    assert result.index.parts[0]["id"] == original
    children = result.reports[0]["parents"]
    assert all(children[row["id"]] == [original] for row in result.index.parts[1:])
    child = result.index.parts[1]["id"]
    removed = _run(base, turn, _op("erase", child, kind="delete"))
    assert {p["id"] for p in removed.index.parts} == {p["id"] for p in result.index.parts} - {child}
