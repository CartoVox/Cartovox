"""Owner's globe example at native build detail, including the unedited control."""
import time
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_candidate_build import example, simulate
from world import candidate_build as build
from world.candidate_reading import estimate
from world.candidate_replay import replay
from world.candidate_selection import selection
from world.candidate_strait import _opposite_edges
from world.sphere import jump_flood_distance


def point(x, y):
    return [round((((x+180) % 360)-180)*1e6), round(y*1e6)]


def headline(seed, width, tmp_path):
    cfg, base, original = example(tmp_path / 'worlds', seed, width=width)
    grid = base.tec.grid
    source = original['source']
    land = selection(grid, base.land, source)
    target = max((part for part in land.parts if abs(grid.lat_deg[part['anchor'][1]]) < 45),
                 key=lambda p: p['area_km2'])
    x, y = target['anchor']
    lon, lat = grid.lon_deg[x], grid.lat_deg[y]
    poleward = lat + 22 * (1 if lat >= 0 else -1)
    move = dict(id='poleward', kind='move', pivot=point(lon, lat), destination=point(lon, poleward),
                targets=[target['id']], join=True)
    start = time.monotonic()
    moved = replay(grid, base.elev, land, source, [move])
    elapsed = time.monotonic()-start
    mobile = moved.land & (moved.motion > 0)
    tint = estimate(cfg, grid)
    colder = tint.ravel()[moved.origin[mobile]] - tint[mobile]
    cold = mobile & (abs(grid.lat2d_deg) < 64)
    cold[mobile] &= colder > 2
    depth = jump_flood_distance(grid, ~mobile)[0]
    row, col = np.unravel_index(np.argmax(np.where(cold, depth, -1)), mobile.shape)
    assert cold[row, col]
    east, north = grid.lon_deg[col], grid.lat_deg[row]
    path = [point(east, north+d) for d in (-20, 20)]
    arc = [point(east+180+d, 0) for d in (-35, 35)]
    events = [move, dict(id='strait', kind='erase', points=path, radius_m=180000, height_m=-240,
                         hardness_ppm=1000000),
              dict(id='bay', kind='erase', points=arc, radius_m=2100000, height_m=-2000,
                   hardness_ppm=1000000),
              dict(id='chain', kind='archipelago', points=arc, count=4, seed=19, look='volcanic',
                   min_size_km=520, max_size_km=700, follow='arc')]
    history = dict(source=source, version=1, frame=original['frame'], operations=events)
    record = build.accept(history, 4)
    start = time.monotonic()
    expected = replay(grid, base.elev, land, source, events)
    full = time.monotonic()-start
    retained = (expected.motion > 0) & expected.land & (expected.origin >= 0)
    assert retained.any()
    # Undo walks back through the placement, the bay, the cut and the
    # rotation. An empty draft hands the ordinary generator its own arrays.
    for n in range(len(events)-1, -1, -1):
        undone = events[:n]
        step = replay(grid, base.elev, land, source, undone)
        if n == 1:
            np.testing.assert_array_equal(step.elevation, moved.elevation)
    assert build.accept(dict(history, operations=undone), 8) is None
    assert step.index is land and step.elevation is base.elev
    assert step.family is None
    original_c = tint.ravel()[moved.origin[row, col]]
    assert tint[row, col] < original_c - 2
    area = grid.cell_area_km2[mobile].sum()
    # Rotation, raster sampling and stationary land winning a collision.
    assert .85 < area / target['area_km2'] < 1.15
    return SimpleNamespace(cfg=cfg, grid=grid, row=row, col=col, record=record,
                           base=base, expected=expected, retained=retained,
                           metrics=dict(seed=seed, width=width, area_before=round(target['area_km2']),
                                        area_after=round(area), from_lat=float(lat), to_lat=float(poleward),
                                        before_c=round(float(original_c), 1), after_c=round(float(tint[row, col]), 1),
                                        move_ms=round(elapsed*1000), replay_ms=round(full*1000)))


def check_ground(v, land, ids, decisions, members):
    assert len(members) == 4 and all(m['status'] == 'present' for m in members)
    # A water path crosses the strait from north to south, with distinct
    # banks in the centre. No wrapping around the inspection box.
    sample = np.ix_(np.arange(v.row-4, v.row+5), np.arange(v.col-3, v.col+4) % v.grid.w)
    water = _opposite_edges(~land[sample])
    assert water['north_south'] and not water['west_east']
    original_ids = v.base.tec.plate_id.ravel()[v.expected.origin[v.retained]]
    parents = {r['plate']: r['parent'] for r in decisions if r['action'] == 'derive'}
    kept = np.count_nonzero([parents.get(pid, pid) == old
                             for pid, old in zip(ids[v.retained], original_ids)])
    assert kept > .9*v.retained.sum()
    return dict(v.metrics, kept=int(kept), moved=int(v.retained.sum()), water=water)


@pytest.mark.parametrize('seed,width', [(636, 180), (1543, 210), (11, 240)])
def test_continent_cut_chain_and_undo(seed, width, tmp_path):
    v = headline(seed, width, tmp_path)
    build.install(v.cfg.out_dir, v.record)
    built = simulate(v.cfg)
    assert built.candidate_report['lost_cells'] == 0
    assert built.native['frame']['ground_hash'] == built.candidate_report['ground_hash']
    # Erosion follows placement. Compare elevations at the native handoff.
    np.testing.assert_array_equal(built.native['elevation'], v.expected.elevation)
    check_ground(v, built.land, built.tec.plate_id, built.candidate_report['plate_transport']['decisions'],
                 built.island_families)
