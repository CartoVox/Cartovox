"""Deltas on the everyday maps, in the summary, the dossier and the inspector.

The hydrology decides which mouths build a delta; these tests pin what every
reader does with that decision (world/deltas.py) and that nothing is drawn
where no delta was recorded.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import deltas
from world.config import CONFIG
from world.sphere import Grid

W, H = 720, 360
MOUTH_ROW, MOUTH_COL = 200, 300
COAST_ROW = 200          # rows >= this are sea
REACH_KM = 400.0


def _world():
    grid = Grid(W, H, 6371.0)
    rows = np.arange(H)[:, None] + np.zeros((1, W), dtype=int)
    cols = np.zeros((H, 1), dtype=int) + np.arange(W)[None, :]
    land = rows < COAST_ROW
    elev = np.where(land, 200.0, -50.0)
    # The delta plain: low ground at the coast either side of the mouth.
    plain = land & (rows >= 192) & (np.abs(cols - MOUTH_COL) <= 8)
    elev = np.where(plain, 5.0, elev)
    # Low ground far inland, cut off from the mouth: never a delta plain.
    pocket = (rows >= 150) & (rows <= 152) & (cols >= 350) & (cols <= 352)
    elev = np.where(pocket, 4.0, elev)
    path = np.array([r * W + MOUTH_COL for r in range(140, MOUTH_ROW + 1)], dtype=np.int64)
    other = np.array([r * W + 600 for r in range(150, MOUTH_ROW + 1)], dtype=np.int64)
    hydro = SimpleNamespace(
        deltas=[{"row": MOUTH_ROW, "col": MOUTH_COL, "dy": 1.0, "dx": 0.0,
                 "drainage_km2": 2.0e6, "reach_km": REACH_KM}],
        rivers=[{"path": path, "drainage_km2": 2.0e6, "mouth": int(path[-1])},
                {"path": other, "drainage_km2": 9.0e5, "mouth": int(other[-1])}],
        lake=np.zeros((H, W), bool), salt_pan=np.zeros((H, W), bool),
        land=land, river_reaches=[], river_branches=None)
    return grid, hydro, elev, land, pocket


def _names(**extra):
    return {"rivers": {"R1": "The Kurashima", "R2": "Ebbwater"}, **extra}


def test_summary_records_each_delta_with_its_river_plain_and_bearing():
    grid, hydro, elev, land, pocket = _world()
    rows = deltas.records(grid, hydro, elev, land, names=_names())
    assert len(rows) == 1
    row = rows[0]
    assert (row["row"], row["col"]) == (MOUTH_ROW, MOUTH_COL)
    assert row["river_id"] == "R1" and row["river"] == "The Kurashima"
    assert row["bearing_deg"] == pytest.approx(180.0)          # it faces south
    assert row["reach_km"] == pytest.approx(REACH_KM)
    assert row["lat"] == pytest.approx(float(grid.lat_deg[MOUTH_ROW]), abs=1e-4)
    # The apex sits on the river's own channel, APEX_SHARE of a reach upstream.
    assert row["apex_col"] == MOUTH_COL
    upstream_km = (MOUTH_ROW - row["apex_row"]) * grid.dlat_km
    target = REACH_KM * deltas.APEX_SHARE
    assert target <= upstream_km < target + grid.dlat_km + 1e-6
    # The plain: low land joined to the mouth, within reach; never the
    # cut-off pocket inland, never the sea.
    cells = np.asarray(row["plain_cells"])
    assert cells.size > 0
    flat_land, flat_elev = land.reshape(-1), elev.reshape(-1)
    assert flat_land[cells].all() and (flat_elev[cells] < deltas.PLAIN_MAX_ELEVATION_M).all()
    assert not np.intersect1d(cells, np.flatnonzero(pocket.reshape(-1))).size
    area = float(np.asarray(grid.cell_area_km2).reshape(-1)[cells].sum())
    assert row["plain_area_km2"] == pytest.approx(area, rel=1e-6)
    json.dumps(rows)   # the summary is JSON


def test_records_are_deterministic_and_follow_kept_feature_numbers():
    grid, hydro, elev, land, _ = _world()
    first = deltas.records(grid, hydro, elev, land, names=_names())
    assert first == deltas.records(grid, hydro, elev, land, names=_names())
    # A rebuild that kept numbers: number 1 now names rank 1, number 2 rank 0.
    kept = deltas.records(grid, hydro, elev, land,
                          names=_names(feature_order={"rivers": [1, 0]}))
    assert kept[0]["river_id"] == "R2" and kept[0]["river"] == "Ebbwater"


def test_no_recorded_delta_means_no_record_and_no_plain():
    grid, hydro, elev, land, _ = _world()
    hydro.deltas = []
    assert deltas.records(grid, hydro, elev, land) == []
    assert not deltas.plain_mask(grid, hydro, land, elev).any()


def test_distributaries_run_over_land_from_the_apex_and_end_at_the_coast():
    grid, hydro, elev, land, _ = _world()
    site = deltas.sites(grid, hydro)[0]
    arms = deltas.distributaries(grid, land, site)
    assert len(arms) == 4          # a river of 2 million km² splits four ways
    apex = (site["apex_col"] + 0.5, site["apex_row"] + 0.5)
    ends = []
    for arm in arms:
        assert arm[0] == pytest.approx(apex)
        *over, end = arm
        for x, y in over[1:]:
            assert land[int(math.floor(y)), int(math.floor(x)) % W]
        assert not land[int(math.floor(end[1])), int(math.floor(end[0])) % W]
        ends.append(end[0])
    # They fan: two to each side of the main channel.
    assert sum(x < MOUTH_COL + 0.5 for x in ends) == 2
    assert sum(x > MOUTH_COL + 0.5 for x in ends) == 2


def _overlay(grid, hydro, land):
    from world.render import _river_overlay
    return np.asarray(_river_overlay(grid, hydro, CONFIG, target=(W, H), land=land))


def test_the_river_overlay_draws_distributaries_only_at_recorded_deltas():
    grid, hydro, elev, land, _ = _world()
    with_delta = _overlay(grid, hydro, land)
    without = _overlay(grid, SimpleNamespace(**{**vars(hydro), "deltas": []}), land)
    changed = np.argwhere(np.any(with_delta != without, axis=-1))
    assert changed.size, "a recorded delta draws its distributaries"
    # Every changed pixel is within the fan's reach of the recorded mouth...
    reach_rows = REACH_KM / grid.dlat_km * 1.8
    assert (np.abs(changed[:, 0] - MOUTH_ROW) <= reach_rows).all()
    reach_cols = REACH_KM / float(grid.dlon_km[MOUTH_ROW, 0]) * 1.8
    assert (np.abs(changed[:, 1] - MOUTH_COL) <= reach_cols).all()
    # ...and none is near the other river's mouth, which built no delta.
    assert not (np.abs(changed[:, 1] - 600) < 20).any()
    # The fan widens the network: new water pixels appear beside the trunk.
    alpha_new = with_delta[..., 3] > 0
    alpha_old = without[..., 3] > 0
    beside = alpha_new & ~alpha_old
    assert beside[MOUTH_ROW - 4:MOUTH_ROW, MOUTH_COL - 12:MOUTH_COL - 1].any()
    assert beside[MOUTH_ROW - 4:MOUTH_ROW, MOUTH_COL + 2:MOUTH_COL + 13].any()


def test_fan_coverage_tints_land_between_the_arms_only():
    grid, hydro, elev, land, _ = _world()
    cover = deltas.fan_coverage(grid, hydro, land)
    assert cover.max() > 0.9
    assert not cover[~land].any()
    ys, xs = np.nonzero(cover > 0)
    assert ys.min() >= deltas.sites(grid, hydro)[0]["apex_row"] - 1
    hydro.deltas = []
    assert not deltas.fan_coverage(grid, hydro, land).any()


def test_a_redrawn_sheet_draws_the_saved_deltas_at_its_own_scale():
    grid, hydro, elev, land, _ = _world()
    summary = {"deltas": deltas.records(grid, hydro, elev, land, names=_names())}
    scaled = SimpleNamespace()
    deltas.attach_saved(scaled, summary, 2, (H, W))
    site = scaled.delta_sites[0]
    # Cell centres stay put: (row + 0.5) * 2 is the scaled centre.
    assert site["row"] + 0.5 == pytest.approx((MOUTH_ROW + 0.5) * 2)
    assert site["apex_col"] + 0.5 == pytest.approx((MOUTH_COL + 0.5) * 2)
    assert scaled.delta_plain.shape == (H * 2, W * 2) and scaled.delta_plain.any()
    assert scaled.delta_detail_scale == 2
    big = Grid(W * 2, H * 2, 6371.0)
    big_land = np.repeat(np.repeat(land, 2, axis=0), 2, axis=1)
    assert deltas.distributaries(big, big_land, site)
    # A world with no deltas still hands a scaled sheet a mask of its size.
    none = SimpleNamespace()
    deltas.attach_saved(none, {}, 3, (H, W))
    assert none.delta_sites == [] and none.delta_plain.shape == (H * 3, W * 3)
    assert not none.delta_plain.any()
    # At scale 1 the saved plain is exactly the recorded cells.
    same = SimpleNamespace()
    deltas.attach_saved(same, summary, 1, (H, W))
    assert np.array_equal(np.flatnonzero(same.delta_plain.reshape(-1)),
                          np.asarray(summary["deltas"][0]["plain_cells"]))


def test_calibration_counts_the_recorded_deltas(tmp_path: Path):
    from world.calibration_world import collect_world_metrics
    (tmp_path / "world_summary.json").write_text(json.dumps(
        {"deltas": [{"row": 1, "col": 2}, {"row": 3, "col": 4}]}), encoding="utf-8")
    assert collect_world_metrics(tmp_path)["metrics"]["delta_count"] == 2.0
    (tmp_path / "world_summary.json").write_text(json.dumps({}), encoding="utf-8")
    assert collect_world_metrics(tmp_path)["metrics"]["delta_count"] is None


def _gazetteer_world(tmp_path: Path) -> Path:
    from test_gazetteer import H as GH, W as GW, build_world
    world = build_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    land = np.load(world / "world_data.npz")["land"].astype(bool)
    # A land cell beside the sea in the fixture world, for the plain.
    coast = [(r, c) for r in range(1, GH - 1) for c in range(GW)
             if land[r, c] and not land[r + 1, c]]
    row, col = coast[0]
    summary["deltas"] = [{
        "row": row + 1, "col": col, "lat": 90.0 - (row + 1.5) * 180.0 / GH,
        "lon": -180.0 + (col + 0.5) * 360.0 / GW, "river_id": "R1",
        "river": "The Long Water", "drainage_km2": 600000.0, "reach_km": 120.0,
        "bearing_deg": 180.0, "dy": 1.0, "dx": 0.0, "apex_row": row, "apex_col": col,
        "plain_area_km2": 18000.0, "plain_cells": [row * GW + col]}]
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return world, row, col, GH, GW


def test_the_river_dossier_says_where_its_delta_fans(tmp_path: Path):
    from world.gazetteer import build_gazetteer_entry
    world, *_ = _gazetteer_world(tmp_path)
    dossier = build_gazetteer_entry(str(world), "rivers:R1")
    facts = {row["label"]: row for section in dossier["sections"]
             if section["id"] == "river" for row in section["facts"]}
    fact = facts["Delta"]
    assert fact["value"].startswith("The river ends in a delta of about 18k km²")
    assert "fanning south into" in fact["value"]
    assert fact["status"] == "derived"
    # A river with no recorded delta says nothing about one.
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["deltas"] = []
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    plain = build_gazetteer_entry(str(world), "rivers:R1")
    assert not any(row["label"] == "Delta" for section in plain["sections"]
                   for row in section.get("facts") or [])


def test_the_inspector_names_the_delta_a_plain_cell_is_on(tmp_path: Path):
    from world.cell_inspector import inspect_world_cell
    world, row, col, gh, gw = _gazetteer_world(tmp_path)
    lat = 90.0 - (row + 0.5) * 180.0 / gh
    lon = -180.0 + (col + 0.5) * 360.0 / gw
    reading = inspect_world_cell(str(world), lat, lon)["hydrology"]["delta"]
    assert reading["text"] == "On the Long Water delta."
    assert reading["river_id"] == "R1" and reading["entity_id"] == "rivers:R1"
    # One cell inland is off the plain.
    inland = inspect_world_cell(str(world), lat + 180.0 / gh, lon)
    assert inland["hydrology"]["delta"] is None


def test_describe_reads_naturally():
    assert deltas.describe({"river": "The Kurashima"}) == "On the Kurashima delta"
    assert deltas.describe({"river": "Gundulhu Black Water"}) == "On the Gundulhu Black Water delta"
    assert deltas.describe({}) == "On a river delta"
