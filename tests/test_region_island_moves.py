"""Move island on a region map (world/region_island_moves.py).

An island the world holds is picked up as the World map's Move island
picks it (the same outline as web/sculpt-engine.js traces) and moved as the
world's own record; an island only the region holds is moved on the
region's fine ground: its old site sinks to the sea floor round it, it
stands at the new place even over the step above's open sea, every step
keeps each cell above's mean, and taking the edit away gives the region its
bytes back."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from tests.test_region_maps import _room, _world, small_levels  # noqa: F401
from tests.test_region_sculpt import _apply_to_world, _digests, _ground, _nesting_error, _steps
from world import continent_sculpt as cs
from world import island_moves
from world import region_generation as rg
from world import region_island_moves as rim
from world import region_maps as rm
from world import region_sculpt as rsc
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
RADIUS = 6100.0
# Round the fixture world's one-cell island (tests/test_continent_generation.py).
EXTENT = {"kind": "centre", "lat": -28.75, "lon": -163.75, "width": 600, "height": 600}


def _built(root):
    world = _world(root)
    made = rm.create_region(str(world), EXTENT, "Skerries", room=_room())
    rg.generate(str(world), made["id"], "standard", workers=1, room=_room())
    return world, made["id"]


def _islets(world, rid):
    """The painted step and its small islands, smallest first."""
    steps = _steps(world, rid)
    sf = steps[rsc.paint_step(steps)]
    z, known = _ground(world, rid, sf)
    count, labels = cv2.connectedComponents((known & (z > 0)).astype(np.uint8), connectivity=4)
    sizes = np.bincount(labels.ravel())
    small = sorted((k for k in range(1, count) if sizes[k] < 50), key=lambda k: sizes[k])
    return steps, sf, z, [labels == k for k in small]


@pytest.mark.skipif(not NODE, reason="node traces the landmass as the Sculptor does")
def test_the_world_landmass_is_traced_as_the_sculptor_traces_it():
    grid = Grid(96, 48, RADIUS)
    rows, cols = np.indices((grid.h, grid.w))
    z = np.full((grid.h, grid.w), -1500.0)
    z[(rows - 20) ** 2 + ((cols - 40) * 0.7) ** 2 < 40] = 400.0
    z[18:22, 47:52] = 250.0
    z[30, 10] = 90.0
    python = rim.trace_landmass(grid, z, 90 - 20.5 * 180 / 48, -180 + 40.5 * 360 / 96)
    source = textwrap.dedent(f"""
        const engine = require({json.dumps((ROOT / 'web' / 'sculpt-engine.js').as_posix())});
        const preview = require({json.dumps((ROOT / 'web' / 'sculpt-preview.js').as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const trace = engine.traceLandmass(grid, Float64Array.from(data.z), data.lat, data.lon);
          process.stdout.write(JSON.stringify(preview.islandMoveRecord(trace)));
        }});
    """)
    payload = json.dumps({"w": grid.w, "h": grid.h, "radius": RADIUS, "z": z.ravel().tolist(),
                          "lat": 90 - 20.5 * 180 / 48, "lon": -180 + 40.5 * 360 / 96})
    done = subprocess.run([NODE, "-e", source], input=payload, capture_output=True, text=True,
                          timeout=60, check=True)
    browser = json.loads(done.stdout)
    assert python["outline"] == browser["polygon"]
    assert rim._js_round(python["centre"]["lat"]) == browser["source"]["lat"]
    assert rim._js_round(python["centre"]["lon"]) == browser["source"]["lon"]
    assert round(python["area_km2"]) == browser["area_km2"]
    assert rim.trace_landmass(grid, z, 90 - 30.5 * 180 / 48, -180 + 20.5 * 360 / 96) == {"error": "sea"}


def test_a_world_landmass_is_picked_up_as_the_worlds_own_move(tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    picked = rim.pick(str(world), rid, "standard", -28.75, -163.75)
    assert picked["kind"] == "world"
    record = picked["record"]
    island_moves.validate(record)
    assert record["made_on"]["map"] == "region" and record["made_on"]["region"] == rid
    assert cs.made_on(record)["region"] == rid
    assert record["source"] == {"lat": -28.75, "lon": -163.75}
    assert len(picked["outline_cells"]) == len(record["polygon"]) >= 4
    with pytest.raises(ValueError, match="world's own landmass"):
        rim.move(str(world), rid, "standard", {"pick": {"lat": -28.75, "lon": -163.75},
                                               "target": {"lat": -30.0, "lon": -165.0}})
    with pytest.raises(ValueError, match="Click on land"):
        rim.pick(str(world), rid, "standard", -30.9, -166.5)


def test_a_region_island_moves_on_the_fine_ground_and_undo_gives_the_bytes_back(
        tmp_path, small_levels):  # noqa: F811
    world, rid = _built(tmp_path)
    steps, sf, z_before, islets = _islets(world, rid)
    islet = islets[-1]
    rows, cols = np.nonzero(islet)
    lat, lon = float(sf.frame.lat_deg[rows[0], cols[0]]), float(sf.frame.lon_deg[rows[0], cols[0]])
    digests_before = _digests(world, rid)
    # A finer step's means move where its own coast moved the step above's
    # (continent_terrain.moved_shore_means), so the gaps are those of the
    # region as built, and the move must open no new one.
    nesting_before = _nesting_error(world, rid, steps)
    # The islet is of a rock of its own, which no ground the region builds
    # is (as an island an author moved there before is).
    from world import continent_generation as cg
    for tile in rg._step_tiles(str(world), rid, "standard", sf):
        arrays = cg.read_tile(tile["path"])
        wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
        mine = np.zeros(arrays["owned"].shape, dtype=bool)
        hit = rows - wr0, cols - wc0
        inside = (hit[0] >= 0) & (hit[0] < mine.shape[0]) & (hit[1] >= 0) & (hit[1] < mine.shape[1])
        mine[hit[0][inside], hit[1][inside]] = True
        mine &= arrays["owned"]
        if mine.any():
            arrays["lithology_id"] = np.where(mine, 77, arrays["lithology_id"]).astype(
                arrays["lithology_id"].dtype)
            cg.write_archive(tile["path"], arrays)
    picked = rim.pick(str(world), rid, "standard", lat, lon)
    assert picked["kind"] == "region" and picked["area_km2"] == pytest.approx(
        islet.sum() * sf.frame.cell_km ** 2)
    with np.load(world / "world_data.npz") as data:
        world_before = data["elevation"].astype(float)

    # Out into the open sea, away from the world's island, and turned.
    x, y = sf.frame.forward_km(np.array([picked["source"]["lat"]]),
                               np.array([picked["source"]["lon"]]))
    bx, by = sf.frame.forward_km(np.array([-28.75]), np.array([-163.75]))
    away = np.hypot(x - bx, y - by)
    tlat, tlon = sf.frame.inverse_km(x + (x - bx) / away * 60.0, y + (y - by) / away * 60.0)
    target = {"lat": float(tlat[0]), "lon": float(tlon[0])}
    moved = rim.move(str(world), rid, "standard", {"mode": "island_move", "pick": picked["pick"],
                                                   "target": target, "rotation_deg": 30})
    record = moved["record"]
    assert record["mode"] == "fold" and record["tool"] == rim.TOOL
    assert cs.validate_fold(record)["tool"] == rim.TOOL
    assert record["made_on"] == picked["made_on"]
    # The fold is the change's mean over every world cell.
    params = cs.edit_params(record, RADIUS)
    lat_all, lon_all = np.nan_to_num(sf.frame.lat_deg), np.nan_to_num(sf.frame.lon_deg)
    known = np.isfinite(sf.frame.lat_deg)
    after, set_down = rim.lay(params, z_before, lat_all, lon_all, sf.frame.cell_km, known)
    counts = rsc.world_counts(str(world), rid, "standard", sf, Grid(144, 72, RADIUS))
    folded = sum(d * counts[c] for c, d in zip(record["fold"]["cells"], record["fold"]["delta_m"]))
    assert folded == pytest.approx((after - z_before).sum(), abs=1e-3 * counts.max() * 4)
    # Turned, its cells fall a little differently on the grid.
    assert abs(int(set_down.sum()) - int(islet.sum())) <= max(1, 0.2 * islet.sum())
    assert moved["summary"]["set_down_cells"] == set_down.sum()

    assert "rocks_i16" in record["move"]
    rocks_before = rg.level_fields(str(world), rid, "standard", rim.ROCK_FIELDS, step=sf.step)
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    z_after, _known = _ground(world, rid, sf)
    # It took its own rocks along: the land it set down holds the island's,
    # not the sea floor's it landed on.
    rocks_after = rg.level_fields(str(world), rid, "standard", rim.ROCK_FIELDS, step=sf.step)
    landed = set_down & (z_after > 0.0)
    assert landed.any()
    assert (rocks_before["lithology_id"][islet] == 77).all()
    assert (rocks_after["lithology_id"][landed] == 77).mean() > 0.9
    for name in rim.ROCK_FIELDS:
        assert set(np.unique(rocks_after[name][landed])) <= set(np.unique(
            rocks_before[name][islet])), name
    # The old site is sea; the island stands at the new place, over what
    # the step above holds as open sea.
    assert (z_after[islet] < 0.0).all()
    new = rim._cell_of(sf.frame, target["lat"], target["lon"])
    near = z_after[new[0] - 2:new[0] + 3, new[1] - 2:new[1] + 3]
    assert (near > 0.0).sum() >= 1
    parent = steps[rsc.paint_step(steps) - 1]
    above, _k = _ground(world, rid, parent)
    cell = rim._cell_of(parent.frame, target["lat"], target["lon"])
    assert above[cell] < 0.0
    # Every step keeps each cell above's mean as the region as built did.
    for before, after in zip(nesting_before, _nesting_error(world, rid, steps)):
        assert after <= before + 1.0

    # Undo: the list without it rebuilds the region as it was.
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    arrays["elevation"] = world_before.astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **arrays)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    assert _digests(world, rid) == digests_before


def test_the_island_keeps_its_cells_where_it_is_set_down():
    """On a plane of cells, a one-cell islet and a small island moved by a
    fraction of a cell keep every land cell (read between four cells, the
    islet would vanish), the old site takes the floor and the shelf
    fades."""
    from world.frames import LAEAFrame
    frame = LAEAFrame(10.0, 20.0, 1.0, 60, 60, RADIUS)
    z = np.full((60, 60), -300.0)
    z[30, 30] = 40.0
    z[10:13, 10:14] = 25.0
    known = np.ones(z.shape, dtype=bool)
    lat, lon = np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg)
    for island in (z == 40.0, z == 25.0):
        stamp = rim._stamp(frame, z, known, island)
        source = rim._plane_centre(frame, island)
        x, y = frame.forward_km(np.array([source["lat"]]), np.array([source["lon"]]))
        tlat, tlon = frame.inverse_km(x + 12.4, y - 9.7)
        params = rim.validate_move({"move": stamp, "source": source,
                                    "target": {"lat": float(tlat[0]), "lon": float(tlon[0])},
                                    "rotation_deg": 0})
        after, set_down = rim.lay(params, z, lat, lon, frame.cell_km, known)
        assert set_down.sum() == island.sum()
        assert (after[set_down] > 0.0).all() and after[set_down].max() == pytest.approx(z[island].max())
        assert (after[island] <= island_moves.FILL_CEILING_M).all()
        assert ((after > 0.0) & ~set_down & ~(z > 0.0)).sum() == 0
    # A coarser map's cell holds the island's mean share, not a point of it.
    big = LAEAFrame(10.0, 20.0, 6.0, 10, 10, RADIUS)
    after, set_down = rim.lay(params, np.full((10, 10), -300.0), np.nan_to_num(big.lat_deg),
                              np.nan_to_num(big.lon_deg), big.cell_km)
    assert not set_down.any() and -300.0 < after.max() < 0.0
    # Its old site takes the island's own change, a lowering, even where the
    # coarser ground is far below the finer sea floor round the island.
    deep, _down = rim.lay(params, np.full((10, 10), -2000.0), np.nan_to_num(big.lat_deg),
                          np.nan_to_num(big.lon_deg), big.cell_km)
    old = rim._cell_of(big, source["lat"], source["lon"])
    assert deep[old] < -2000.0


def test_strokes_lay_on_as_before_when_no_island_is_set_down(tmp_path, small_levels):  # noqa: F811
    """lay_on with the set-down mask the tiles now pass is the same
    arithmetic for strokes as without it."""
    from tests.test_region_sculpt import _built as built_stroke_region, _stroke
    world, rid = built_stroke_region(tmp_path)
    folded = rsc.fold(str(world), rid, "standard", _stroke())["record"]
    steps = _steps(world, rid)
    sf = steps[rsc.paint_step(steps)]
    from world.continent_tiles import TileWindow
    tile = sf.tiles[0]
    window = TileWindow(sf.frame, sf.factor, tile, sf.reach_km)
    z = np.zeros(window.shape)

    class Crop:
        shape = (4, 4)
        # Over land: a raise stroke has no sea to stand over.
        fields = {"land": np.ones((4, 4), dtype=bool)}

        @staticmethod
        def cell_of(lat, lon):
            return (np.zeros(np.shape(lat), dtype=int), np.zeros(np.shape(lat), dtype=int))

    mask = np.zeros(window.shape, dtype=bool)
    plain = cs.lay_on(z, window, Crop, [folded], RADIUS)
    marked = cs.lay_on(z, window, Crop, [folded], RADIUS, set_down=mask)
    assert np.array_equal(plain, marked) and not mask.any()


def test_a_raise_stroke_painted_out_at_sea_stands_on_the_region(tmp_path, small_levels):  # noqa: F811
    """A raise stroke out in the open sea leaves an islet on the region's
    ground where the step above (and the world) is sea: the coast checks,
    the settle and the world's coast hold it as land, as they hold a moved
    island, and every step still keeps each cell above's mean."""
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    # A finer step's means move where its own coast moved the step above's
    # (continent_terrain.moved_shore_means), so the gaps are those of the
    # region as built, and the stroke must open no new one.
    nesting_before = _nesting_error(world, rid, steps)
    k = rsc.paint_step(steps)
    sf = steps[k]
    z, known = _ground(world, rid, sf)
    # The sea cell furthest from any land and from the frame's edge.
    sea = (known & (z <= 0.0)).astype(np.uint8)
    sea[[0, -1], :] = 0
    sea[:, [0, -1]] = 0
    far = cv2.distanceTransform(sea, cv2.DIST_L2, 3)
    row, col = np.unravel_index(int(np.argmax(far)), far.shape)
    assert far[row, col] > 12
    lat, lon = float(sf.frame.lat_deg[row, col]), float(sf.frame.lon_deg[row, col])
    stroke = {"tool": "raise", "path": [{"lat": lat, "lon": lon}],
              "radius_km": 3.0 * sf.frame.cell_km, "hardness": 0.3, "strength": 1.0,
              "delta_m": round(-float(z[row, col]) + 400.0)}
    record = rsc.fold(str(world), rid, "standard", stroke)["record"]
    _apply_to_world(world, [record])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    # The step above holds the place as sea; the painted step and the
    # finest hold an islet there.
    above, _k = _ground(world, rid, steps[k - 1])
    assert above[rim._cell_of(steps[k - 1].frame, lat, lon)] < 0.0
    for fine in (sf, steps[-1]):
        ground, _known = _ground(world, rid, fine)
        r, c = rim._cell_of(fine.frame, lat, lon)
        reach = max(2, int(round(1.5 * sf.frame.cell_km / fine.frame.cell_km)))
        near = ground[r - reach:r + reach + 1, c - reach:c + reach + 1]
        # Land of some height, not a skin at the shore.
        assert (near > 0.0).sum() >= 1 and near.max() > 100.0
    for before, after in zip(nesting_before, _nesting_error(world, rid, steps)):
        assert after <= before + 1.0
