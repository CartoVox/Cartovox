"""RV1: rivers that wander on flat ground (gradient, discharge, valley width,
braiding, oxbows, downhill/acyclic guarantees, steep-terrain neutrality, and
flat-valley regression on ring/flat and spherical grids)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from world import (
    build_stamp,
    channel_wander as cw,
    flat_atlas,
    flat_climate as fc,
    flat_hydrology as fh,
    flat_relief_tiles,
    river_course as rc,
)
from world.config import PlanetConfig
from world.depression_hierarchy import native_drainage
from world.planar_grid import PlanarGrid
from world.sphere import Grid
from world.surface_topology import neighbours, step_lengths_m


def _path_metrics(down, starts, width, *, wraps_x=True):
    """Mean sinuosity and ruled-window share across traced paths."""
    sins = []
    ruled = total = 0
    for s in starts:
        pts = []
        c = int(s)
        seen = set()
        while c >= 0 and c not in seen and len(pts) < 500:
            seen.add(c)
            r, col = divmod(c, width)
            pts.append((float(col) + 0.5, float(r) + 0.5))
            c = int(down[c])
        if len(pts) < 10:
            continue
        arr = np.asarray(pts, dtype=float)
        if wraps_x:
            for i in range(1, len(arr)):
                dx = arr[i, 0] - arr[i - 1, 0]
                if dx > width * 0.5:
                    arr[i:, 0] -= width
                elif dx < -width * 0.5:
                    arr[i:, 0] += width
        chord = float(np.linalg.norm(arr[-1] - arr[0]))
        length = float(np.sum(np.linalg.norm(np.diff(arr, axis=0), axis=1)))
        if chord > 2.0:
            sins.append(length / chord)
        win = 8
        for i in range(0, len(arr) - win, win // 2):
            part = arr[i:i + win + 1]
            vec = part[-1] - part[0]
            cl = float(np.linalg.norm(vec))
            if cl < 1e-6:
                continue
            unit = vec / cl
            rel = part - part[0]
            perp = np.abs(rel[:, 0] * (-unit[1]) + rel[:, 1] * unit[0])
            total += 1
            ruled += int(float(perp.max()) < 0.75)
    return (float(np.mean(sins)) if sins else 1.0), (ruled / max(total, 1))


# ---------------------------------------------------------------------------
# 1. Meander rule physics: gradient, discharge, valley width, braids, oxbows
# ---------------------------------------------------------------------------

def test_sinuosity_depends_on_gradient_discharge_and_valley_width():
    # Gradient: steep stays straight (~1.05), gentle lowland meanders strongly.
    steep = rc.meander_sinuosity_target(0.015, 500.0, 40.0, confinement=0.3)
    moderate = rc.meander_sinuosity_target(0.002, 500.0, 60.0, confinement=0.25)
    flat = rc.meander_sinuosity_target(0.0001, 500.0, 60.0, confinement=0.25)
    assert steep == pytest.approx(1.05)
    assert flat > moderate > steep + 0.15

    # Discharge: bigger river on the same gentle wide plain meanders more.
    brook = rc.meander_sinuosity_target(0.0002, 20.0, 70.0, confinement=0.2)
    big_river = rc.meander_sinuosity_target(0.0002, 1800.0, 70.0, confinement=0.2)
    assert big_river > brook + 0.15

    # Valley width: wide floodplain meanders more than a narrow gorge at the same slope.
    narrow = rc.meander_sinuosity_target(0.0002, 600.0, 4.0, confinement=0.2)
    wide = rc.meander_sinuosity_target(0.0002, 600.0, 80.0, confinement=0.2)
    assert wide > narrow + 0.15


def test_meander_intensity_is_zero_on_steep_or_narrow_and_high_on_wide_flats():
    steep = cw.meander_intensity(0.012, 10.0)
    narrow = cw.meander_intensity(0.0002, 1.0)
    wide_low = cw.meander_intensity(0.0002, 10.0, discharge_m3s=800.0)
    flat_wide = cw.meander_intensity(0.0, 10.0, discharge_m3s=800.0, flat_mask=True)
    assert float(steep) == 0.0
    assert float(narrow) == 0.0
    assert float(wide_low) > 0.65
    assert float(flat_wide) > 0.85


def test_classify_reach_morphology_distinguishes_confined_meandering_and_braided():
    confined = rc.classify_reach_morphology(0.015, 80.0, 140.0, 30.0, 10.0)
    meandering = rc.classify_reach_morphology(0.0005, 450.0, 600.0, 180.0, 75.0)
    anastomosing = rc.classify_reach_morphology(0.0002, 450.0, 600.0, 320.0, 75.0)
    braided = rc.classify_reach_morphology(0.0012, 600.0, 1400.0, 120.0, 60.0, sediment_scale=1.4)
    assert confined["morphology"] == "confined"
    assert confined["sinuosity_target"] == pytest.approx(1.05)
    assert meandering["morphology"] == "meandering"
    assert meandering["sinuosity_target"] > 1.30
    flat_big = rc.classify_reach_morphology(0.0001, 1500.0, 2000.0, 400.0, 90.0)
    assert flat_big["morphology"] == "meandering"
    assert flat_big["sinuosity_target"] > 1.55
    assert anastomosing["morphology"] == "anastomosing"
    assert anastomosing["sinuosity_target"] >= 1.30
    assert braided["morphology"] == "braided"


def test_braid_threads_and_oxbow_arcs_are_deterministic_and_terrain_safe():
    width, height = 60, 40
    land = np.ones((height, width), dtype=bool)
    lake = np.zeros((height, width), dtype=bool)
    # Flat valley floor in the middle, walls along north and south edges.
    elev = np.full((height, width), 100.0)
    elev[:5, :] = 600.0
    elev[-5:, :] = 600.0
    path = [20 * width + c for c in range(8, 48)]
    braided_reach = {
        "id": 1, "path": path, "morphology": "braided",
        "sinuosity_target": 1.12, "confinement": 0.2,
        "bankfull_width_m": 280.0, "mean_discharge_m3s": 600.0, "stream_order": 4,
    }
    meander_reach = {
        "id": 2, "path": path, "morphology": "meandering",
        "sinuosity_target": 1.72, "confinement": 0.15,
        "bankfull_width_m": 240.0, "mean_discharge_m3s": 900.0, "stream_order": 4,
    }
    confined_reach = {
        "id": 3, "path": path, "morphology": "confined",
        "sinuosity_target": 1.05, "confinement": 0.85,
        "bankfull_width_m": 40.0, "mean_discharge_m3s": 60.0, "stream_order": 2,
    }
    r1 = [dict(braided_reach), dict(meander_reach), dict(confined_reach)]
    r2 = [dict(braided_reach), dict(meander_reach), dict(confined_reach)]
    rc.courses_for_reaches(r1, width, height, land=land, lake=lake, elevation=elev,
                           dlat_km=10.0, seed=42, planar=(True, False))
    rc.courses_for_reaches(r2, width, height, land=land, lake=lake, elevation=elev,
                           dlat_km=10.0, seed=42, planar=(True, False))

    # Braided reach produces deterministic secondary threads that never climb.
    assert len(r1[0].get("braid_xy", [])) >= 1
    assert len(r1[0]["braid_xy"]) == len(r2[0]["braid_xy"])
    for a, b in zip(r1[0]["braid_xy"], r2[0]["braid_xy"]):
        assert np.array_equal(a, b)
        assert not rc.course_climbs_terrain(a, elev, land=land, lake=lake)

    # Meandering reach on wide flat floor swings noticeably and may leave oxbows.
    m_pts = np.asarray(r1[1]["geometry_xy"], dtype=float)
    assert np.array_equal(m_pts, np.asarray(r2[1]["geometry_xy"], dtype=float))
    assert not rc.course_climbs_terrain(m_pts, elev, land=land, lake=lake)
    # Sinuosity of meandering course clearly exceeds confined reach.
    c_pts = np.asarray(r1[2]["geometry_xy"], dtype=float)
    m_len = float(np.sum(np.linalg.norm(np.diff(m_pts, axis=0), axis=1)))
    c_len = float(np.sum(np.linalg.norm(np.diff(c_pts, axis=0), axis=1)))
    assert m_len > c_len * 1.08
    # Confined reach has neither braids nor oxbows.
    assert not r1[2].get("braid_xy")
    assert not r1[2].get("oxbow_xy")
    for ox in r1[1].get("oxbow_xy", []):
        assert not rc.course_climbs_terrain(ox, elev, land=land, lake=lake)


# ---------------------------------------------------------------------------
# 2. Flat-valley regression: Pandora-style rim-to-rim valley on a ringworld
# ---------------------------------------------------------------------------

def test_ringworld_flat_valley_wanders_instead_of_parallel_ruled_lines():
    grid = PlanarGrid(80, 50, 10.0, edge="ring")
    z = np.full((50, 80), 50.0)
    z[:, :4] = -200.0
    z[:4, :] = 1200.0
    z[-4:, :] = 1200.0
    land = z > 0

    down_raw, _ = fh.flood(grid, z, land)
    cfg1 = PlanetConfig(seed=17, width=80, height=50, world_shape="flat", flat_edge="ring")
    cfg2 = PlanetConfig(seed=99, width=80, height=50, world_shape="flat", flat_edge="ring")
    monthly = np.full((12, 50, 80), 15.0)
    rain = np.full((12, 50, 80), 140.0)
    pet = np.full((12, 50, 80), 35.0)
    month_s = fc.year_seconds(cfg1) / 12.0

    w1 = fh.water(grid, cfg1, z, land, np.zeros_like(land), monthly, rain, pet, month_s)
    w1_repeat = fh.water(grid, cfg1, z, land, np.zeros_like(land), monthly, rain, pet, month_s)
    w2 = fh.water(grid, cfg2, z, land, np.zeros_like(land), monthly, rain, pet, month_s)

    # Determinism & seed sensitivity.
    assert np.array_equal(w1.downstream, w1_repeat.downstream)
    assert not np.array_equal(w1.downstream, w2.downstream)

    # Strictly downhill (never climbs saved elevation) and acyclic.
    d1 = w1.downstream.ravel()
    zf = z.ravel()
    moved = np.flatnonzero(land.ravel() & (d1 >= 0))
    assert (zf[d1[moved]] <= zf[moved] + 1e-6).all()
    assert fh.levels(w1.downstream).max() < z.size

    # Water conservation holds strictly.
    outlets = land & (w1.downstream < 0)
    runoff_m3s = w1.runoff_monthly_mm.mean(axis=0)[land].sum() * grid.cell_km ** 2 * 1e3 / month_s
    assert w1.discharge_mean_m3s[outlets].sum() == pytest.approx(runoff_m3s, rel=1e-6)

    # Raw flood ran dead straight (ruled ~100%); RV1 wanders across the valley floor.
    starts = [r * 80 + 46 for r in range(8, 42, 3)]
    sin_raw, ruled_raw = _path_metrics(down_raw.ravel(), starts, 80, wraps_x=True)
    sin_new, ruled_new = _path_metrics(d1, starts, 80, wraps_x=True)
    assert ruled_raw > 0.80
    assert ruled_new < 0.45
    assert sin_new > sin_raw + 0.06

    # Enriched reaches carry morphology, sinuosity_target and confluence links.
    reaches = flat_atlas.river_reaches(
        w1.river & land, w1.downstream, w1.drainage_km2, w1.discharge_mean_m3s,
        elevation=z, land=land, discharge_min_m3s=w1.discharge_min_m3s,
        discharge_peak_m3s=w1.discharge_peak_m3s, cell_km=grid.cell_km,
        wraps=(True, False), cfg=cfg1,
    )
    assert reaches
    assert all("morphology" in r and "sinuosity_target" in r for r in reaches)
    assert any(r["sinuosity_target"] > 1.25 for r in reaches)
    courses = flat_relief_tiles.drawn_courses(
        reaches, grid.w, grid.h, land=land, lake=w1.lake, elevation=z,
        receiver=w1.downstream, wraps=(True, False),
        cell_km=(grid.cell_km, grid.cell_km), seed=17,
    )
    assert len(courses) >= len(reaches)


# ---------------------------------------------------------------------------
# 3. Spherical exact-flat wandering and strict neutrality outside flats
# ---------------------------------------------------------------------------

def test_spherical_flat_valley_wanders_and_respects_fixed_lines():
    grid = Grid(180, 90, 6371.0)
    z = np.full((90, 180), -100.0)
    z[25:65, 40:140] = 200.0
    z[25:27, 40:140] = 900.0
    z[63:65, 40:140] = 900.0
    land = z > 0
    heads = np.where(land, z, 0.0)
    nat = native_drainage(grid, z, land)
    adj = neighbours(grid)
    dist = step_lengths_m(grid, adj)
    raw = nat.receiver.ravel()
    flat_mask = nat.flat_distance.ravel() > 0

    wand = cw.wander_flats(grid, heads, land, adj, dist, 17, raw, flat_mask,
                           waters=np.where(~land.ravel(), 0, -1))
    wand_repeat = cw.wander_flats(grid, heads, land, adj, dist, 17, raw, flat_mask,
                                  waters=np.where(~land.ravel(), 0, -1))
    wand_other = cw.wander_flats(grid, heads, land, adj, dist, 99, raw, flat_mask,
                                 waters=np.where(~land.ravel(), 0, -1))
    assert np.array_equal(wand, wand_repeat)
    assert not np.array_equal(wand, wand_other)

    # Zero climbs, acyclic, and cells outside flat_mask are byte-identical.
    moved = np.flatnonzero(land.ravel() & (wand >= 0))
    assert (heads.ravel()[wand[moved]] <= heads.ravel()[moved] + 1e-6).all()
    assert np.array_equal(wand[~flat_mask], raw[~flat_mask])

    # Fixed author river lines keep their exact receivers.
    fixed = np.zeros(raw.size, dtype=bool)
    fixed[45 * 180 + 50:45 * 180 + 110] = True
    held = cw.wander_flats(grid, heads, land, adj, dist, 17, raw, flat_mask,
                           waters=np.where(~land.ravel(), 0, -1), fixed=fixed)
    assert np.array_equal(held[fixed], raw[fixed])

    # Ruled-window share drops sharply compared to native BFS flat rays.
    starts = [r * 180 + 90 for r in range(30, 60, 3)]
    _sin_raw, ruled_raw = _path_metrics(raw, starts, 180, wraps_x=True)
    _sin_new, ruled_new = _path_metrics(wand, starts, 180, wraps_x=True)
    assert ruled_raw > 0.70
    assert ruled_new < 0.40


def test_neutrality_outside_flats_on_steep_terrain():
    # Spherical steep mountain ridge with zero flats: wander_flats is a no-op.
    sgrid = Grid(120, 60, 6371.0)
    rows, cols = np.indices((60, 120))
    sz = np.where((rows >= 10) & (rows < 50) & (cols >= 20) & (cols < 100),
                  4000.0 - 120.0 * np.abs(cols - 60) - 40.0 * np.abs(rows - 30),
                  -100.0)
    sland = sz > 0
    nat = native_drainage(sgrid, sz, sland)
    assert not (nat.flat_distance > 0).any()
    adj = neighbours(sgrid)
    dist = step_lengths_m(sgrid, adj)
    after_s = cw.wander_flats(sgrid, np.where(sland, sz, 0.0), sland, adj, dist,
                              23, nat.receiver.ravel(), nat.flat_distance.ravel() > 0)
    assert np.array_equal(after_s, nat.receiver.ravel())
    # lowland_wander=True in swing_channels also leaves steep terrain byte-identical.
    heads_s = np.where(sland, sz, 0.0)
    sw_base = cw.swing_channels(sgrid, heads_s, sland, adj, 23, nat.receiver.ravel(),
                                lowland_wander=False)
    sw_rv1 = cw.swing_channels(sgrid, heads_s, sland, adj, 23, nat.receiver.ravel(),
                               lowland_wander=True)
    assert np.array_equal(sw_rv1, sw_base)

    # Planar steep ridge with zero flats: flat_hydrology.water keeps steep receivers identical.
    pgrid = PlanarGrid(60, 40, 10.0, edge="ring")
    pr, pc = np.indices((40, 60))
    pz = 4000.0 - 150.0 * np.abs(pc - 30) - 30.0 * np.abs(pr - 20)
    pz[:, :3] = -200.0
    pz[:, -3:] = -200.0
    pland = pz > 0
    down_flood, _ = fh.flood(pgrid, pz, pland)
    cfg = PlanetConfig(seed=23, width=60, height=40, world_shape="flat", flat_edge="ring")
    monthly = np.full((12, 40, 60), 12.0)
    rain = np.full((12, 40, 60), 100.0)
    pet = np.full((12, 40, 60), 30.0)
    w_steep = fh.water(pgrid, cfg, pz, pland, np.zeros_like(pland),
                       monthly, rain, pet, fc.year_seconds(cfg) / 12.0)
    assert np.array_equal(w_steep.downstream, down_flood)


# ---------------------------------------------------------------------------
# 4. Epoch 243 metadata & ground-epoch honesty
# ---------------------------------------------------------------------------

def test_valley_width_scales_bank_relief_with_cell_size():
    # A gentle 0.0005 lowland slope on a 55 km Quick globe rises ~27 m/cell:
    # cell-scaled bank_m recognises it as a wide valley rather than a 1-cell gorge.
    rows, cols = np.indices((40, 60))
    z = 200.0 + 25.0 * np.abs(rows - 20)
    land = np.ones((40, 60), dtype=bool)
    vw_globe = cw.valley_width_field(z, land, cell_km=55.6, wraps_x=True, wraps_y=False)
    vw_steep = cw.valley_width_field(200.0 + 400.0 * np.abs(rows - 20), land,
                                     cell_km=55.6, wraps_x=True, wraps_y=False)
    assert float(vw_globe[20, 30]) >= 5.0
    assert float(vw_steep[20, 30]) <= 2.0


def test_erosion_routing_is_byte_identical_on_steep_terrain():
    from world import erosion_flow
    from world.surface_flow import split_drainage
    sg = Grid(360, 180, 6371.0)
    r, c = np.indices((180, 360))
    sz = np.where((r >= 40) & (r < 140) & (c >= 80) & (c < 280),
                  4000.0 - 400.0 * np.abs(c - 180) - 120.0 * np.abs(r - 90), -100.0)
    sl = sz > 0
    area_rv, _recv = erosion_flow.erosion_routing(sg, sz, sl, seed=23)
    base_flow = split_drainage(sg, sz, sl, turn=cw.SWING_SECTORS * cw.wander_field(sg, 23, 0))
    area_base = base_flow.accumulate(np.where(sl, sg.cell_area_km2, 0.0))
    assert np.array_equal(area_rv, area_base)


def test_epoch_243_and_244_record_meandering_rivers_and_are_not_ground_keeping():
    assert build_stamp.GENERATOR_EPOCH >= 244
    assert 243 not in build_stamp.GROUND_KEEPING_EPOCHS
    assert 244 not in build_stamp.GROUND_KEEPING_EPOCHS
    notes = {epoch: (release, text) for epoch, release, text in build_stamp.GENERATOR_CHANGES}
    for ep in (243, 244):
        assert ep in notes
        release, text = notes[ep]
        assert release == "CartoVox 1.2.1"
        assert "meander" in text.lower()
