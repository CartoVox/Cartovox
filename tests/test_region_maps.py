"""Region maps: any extent of a world framed like a continent and refined in
nested steps (docs/region-worlds.md, phase R1)."""

import hashlib
import math
import os
import time

import numpy as np
import pytest

from world import continent_tiles as ct
from world import continents as cn
from world import downscale as ds
from world import region_generation as rg
from world import region_maps as rm
from world import region_steps as rs

RADIUS = 6100.0
#: A Quick world's cell (720 x 360 on a 6,100 km planet).
QUICK_CELL_KM = math.pi * RADIUS / 360


def _great_circle_km(lat1, lon1, lat2, lon2):
    a, b = np.deg2rad(lat1), np.deg2rad(lat2)
    d = np.deg2rad(lon2 - lon1)
    cos = np.sin(a) * np.sin(b) + np.cos(a) * np.cos(b) * np.cos(d)
    return RADIUS * np.arccos(np.clip(cos, -1.0, 1.0))


def _frames(extent, level="standard", world_cell=QUICK_CELL_KM):
    shape = rm.region_shape(rm.clean_extent(extent), RADIUS)
    chain = rm.level_chain(world_cell, shape.side_km, level)
    return shape, chain, rm.frame_steps(shape, chain)


def _assert_seamless(frame):
    """Neighbouring cells are a cell apart on the sphere: no seam, no
    collapsed row, at the date line and the pole alike."""
    lat, lon = frame.lat_deg, frame.lon_deg
    assert np.isfinite(lat).all() and np.isfinite(lon).all()
    across = _great_circle_km(lat[:, :-1], lon[:, :-1], lat[:, 1:], lon[:, 1:]) / frame.cell_km
    down = _great_circle_km(lat[:-1], lon[:-1], lat[1:], lon[1:]) / frame.cell_km
    assert 0.9 < across.min() and across.max() < 1.12
    assert 0.9 < down.min() and down.max() < 1.12


def _assert_holds(shape, steps, lat, lon):
    """Every step's frame holds the extent's outline, and every step nests in
    the one above on the shared lattice."""
    for sf in steps:
        x, y = sf.frame.forward_km(lat, lon)
        f = sf.frame
        assert (x >= f.x_min_km - 1e-6).all() and (x <= f.x_min_km + f.w * f.cell_km + 1e-6).all()
        assert (y <= f.y_max_km + 1e-6).all() and (y >= f.y_max_km - f.h * f.cell_km - 1e-6).all()
        assert sf.tiles, "a step with no tiles"
    for above, sf in zip(steps, steps[1:]):
        assert above.units == sf.units * sf.factor
        assert (above.y_units - sf.y_units) % above.units == 0
        assert (sf.x_units - above.x_units) % above.units == 0
        # The finer frame lies inside the coarser one with room for its windows.
        assert above.x_units < sf.x_units and above.y_units > sf.y_units
        assert sf.x_units % sf.units == 0 and sf.y_units % sf.units == 0


def test_a_rectangle_frames_on_the_continents_plane():
    extent = {"kind": "rectangle", "west": 10, "east": 12, "south": 40, "north": 41.5}
    shape, chain, steps = _frames(extent)
    assert abs(shape.lat0 - 40.75) < 0.05 and abs(shape.lon0 - 11.0) < 0.05
    lat, lon = rm._outline(rm.clean_extent(extent))
    _assert_holds(shape, steps, lat, lon)
    _assert_seamless(steps[-1].frame)
    # A point inside counts, one outside does not.
    probe = steps[0].frame
    x, y = probe.forward_km(np.array([40.7, 45.0]), np.array([11.0, 11.0]))
    assert shape.contains(x, y).tolist() == [True, False]
    assert rm.region_id(rm.clean_extent(extent)) == rm.region_id(rm.clean_extent(dict(extent)))


def test_a_centre_and_size_in_km_or_miles():
    km = rm.region_shape(rm.clean_extent({"kind": "centre", "lat": -20, "lon": 30,
                                          "width": 80, "height": 40}), RADIUS)
    assert km.side_km == pytest.approx(80.0) and (km.lat0, km.lon0) == (-20.0, 30.0)
    miles = rm.region_shape(rm.clean_extent({"kind": "centre", "lat": -20, "lon": 30,
                                             "width": 50, "height": 50, "unit": "mi"}), RADIUS)
    assert miles.side_km == pytest.approx(80.4672)
    # The plan's table: a 50-mile region at 40, 20 and 5 m.
    cells = {level: rm.level_chain(QUICK_CELL_KM, 80.0, level)[-1]["cell_km"]
             for level in rm.LEVEL_ORDER}
    assert cells == pytest.approx({"standard": 0.04, "high": 0.02, "ultra": 0.005})
    continent = {level: rm.level_chain(QUICK_CELL_KM, 3000.0, level)[-1]["cell_km"]
                 for level in rm.LEVEL_ORDER}
    assert continent == pytest.approx({"standard": 1.5, "high": 0.75, "ultra": 0.1875})


def test_a_drawn_polygon_lists_only_the_tiles_it_touches(monkeypatch):
    monkeypatch.setattr(cn, "TILE_CELLS", 64)
    # An L-shaped region a few hundred km across.
    points = [[50, 0], [50, 6], [48, 6], [48, 2], [44, 2], [44, 0]]
    extent = {"kind": "polygon", "points": points}
    shape, chain, steps = _frames(extent)
    lat, lon = rm._outline(rm.clean_extent(extent))
    _assert_holds(shape, steps, lat, lon)
    finest = steps[-1]
    listed = {t["id"] for t in finest.tiles}
    ny, nx = finest.grid_tiles
    assert 0 < len(listed) < ny * nx, "the empty corner of the L lists no tile"
    # The empty corner (south-east) is not listed; the corners of the L are.
    x, y = finest.frame.forward_km(np.array([44.5, 49.5, 44.5]), np.array([5.5, 0.5, 0.5]))
    tile_km = 64 * finest.frame.cell_km
    ids = [f"{int((finest.frame.y_max_km - b) // tile_km)}-{int((a - finest.frame.x_min_km) // tile_km)}"
           for a, b in zip(x, y)]
    assert ids[0] not in listed and ids[1] in listed and ids[2] in listed


def test_the_date_line_and_the_pole_frame_without_a_seam():
    across = {"kind": "rectangle", "west": 175, "east": -176, "south": -10, "north": -4}
    shape, chain, steps = _frames(across)
    assert abs(abs(shape.lon0) - 179.5) < 0.1
    lat, lon = rm._outline(rm.clean_extent(across))
    _assert_holds(shape, steps, lat, lon)
    _assert_seamless(steps[1].frame)
    cap = {"kind": "rectangle", "west": 0, "east": 0, "south": 84, "north": 90}
    shape, chain, steps = _frames(cap)
    assert shape.lat0 == 90.0
    lat, lon = rm._outline(rm.clean_extent(cap))
    _assert_holds(shape, steps, lat, lon)
    _assert_seamless(steps[0].frame)
    _assert_seamless(steps[1].frame)
    # A centre on the pole itself.
    shape, chain, steps = _frames({"kind": "centre", "lat": -90, "lon": 0, "width": 300,
                                   "height": 300})
    _assert_seamless(steps[1].frame)


@pytest.mark.parametrize("extent, words", [
    ({"kind": "rectangle", "west": 0, "east": 5, "south": 10, "north": 5}, "north edge"),
    ({"kind": "rectangle", "west": 0, "east": 0, "south": 10, "north": 20}, "reach a pole"),
    ({"kind": "centre", "lat": 0, "lon": 0, "width": 9000, "height": 100}, "at most"),
    ({"kind": "centre", "lat": 0, "lon": 0, "width": 1, "height": 1}, "at least"),
    ({"kind": "centre", "lat": 0, "lon": 0, "width": 5, "height": 5, "unit": "ft"}, "km or mi"),
    ({"kind": "polygon", "points": [[0, 0], [1, 1]]}, "corners"),
    ({"kind": "hexagon"}, "A region is"),
])
def test_an_extent_that_is_not_a_region_is_refused_plainly(extent, words):
    with pytest.raises(rm.RegionError, match=words):
        rm.region_shape(rm.clean_extent(extent), RADIUS)


def test_steps_are_at_most_sixteen_times_and_physics_stops_near_a_kilometre():
    for side in (80.0, 160.0, 800.0, 3000.0):
        for level in rm.LEVEL_ORDER:
            chain = rm.level_chain(QUICK_CELL_KM, side, level)
            assert all(step["factor"] <= 16 for step in chain)
            assert chain[0]["kind"] == "simulated"
            # The first step's parent block is within a factor of two of a world cell.
            assert 0.5 < chain[0]["cell_km"] * chain[0]["factor"] / QUICK_CELL_KM < 2.0
            for step in chain:
                if step["kind"] == "simulated":
                    assert step["cell_km"] >= rm.PHYSICS_FLOOR_KM / math.sqrt(2) - 1e-9 \
                        or step["step"] == 0
                else:
                    assert step["cell_km"] < rm.PHYSICS_FLOOR_KM / math.sqrt(2)
            kinds = [step["kind"] for step in chain]
            assert kinds == sorted(kinds, key=lambda k: k != "simulated")
            total = 1
            for step in chain:
                total *= step["factor"]
            assert chain[-1]["cell_km"] * total == pytest.approx(chain[0]["cell_km"]
                                                                 * chain[0]["factor"])


def test_a_step_a_little_over_one_tile_is_cut_into_even_tiles():
    """An 80 km region's 160 m step is about 530 cells a side: two even
    tiles a side, each whole cells of the step above, not one full tile and
    a sliver."""
    from world.continents import TILE_CELLS
    _shape, _chain, steps = _frames({"kind": "centre", "lat": 30, "lon": 10, "width": 80,
                                     "height": 80})
    for sf in steps:
        rows, cols = sf.tile_cells
        assert rows <= TILE_CELLS and cols <= TILE_CELLS
        assert rows % sf.factor == 0 and cols % sf.factor == 0
        ny, nx = sf.grid_tiles
        assert (ny, nx) == (-(-sf.frame.h // TILE_CELLS), -(-sf.frame.w // TILE_CELLS))
        assert (ny - 1) * rows < sf.frame.h <= ny * rows
        assert (nx - 1) * cols < sf.frame.w <= nx * cols
        sizes = [(t["core"][1] - t["core"][0]) * (t["core"][3] - t["core"][2])
                 for t in sf.tiles]
        if len(sizes) > 1:
            assert min(sizes) > 0.7 * max(sizes), (sf.step, sizes)
    assert any(len(sf.tiles) == 4 and sf.frame.w > TILE_CELLS for sf in steps)


def _room(disk_gb=500.0, memory_gb=32.0):
    return {"disk_free_bytes": int(disk_gb * 1024 ** 3), "disk_total_bytes": int(1024 ** 4),
            "memory_available_bytes": int(memory_gb * 1024 ** 3), "cpus": 12}


def test_disk_preflight_uses_the_job_size_and_distinguishes_full_from_unknown():
    steps = _frames({"kind": "centre", "lat": 30, "lon": 10, "width": 3000,
                     "height": 1950}, "ultra")[2]
    room = dict(_room(disk_gb=67.2, memory_gb=64), disk_total_bytes=2_000_000_000_000)
    estimate = rm.estimate(steps, room)
    assert rm._gb(estimate["disk_bytes"]) == "1.1 GB"
    assert estimate["fits"]
    needed = estimate["disk_bytes"] + rm.DISK_RESERVE_BYTES
    assert rm.estimate(steps, dict(room, disk_free_bytes=needed))["fits"]
    for free in (needed - 1, 0):
        refusal = rm.estimate(steps, dict(room, disk_free_bytes=free))["refusal"]
        assert refusal["reason"] == "disk" and refusal["needed_bytes"] == needed
    assert rm.estimate(steps, dict(room, disk_free_bytes=0, disk_total_bytes=0))["fits"]


def test_the_estimate_is_honest_and_a_level_that_does_not_fit_is_refused():
    shape, chain, steps = _frames({"kind": "centre", "lat": 30, "lon": 10, "width": 80,
                                   "height": 80}, "ultra")
    est = rm.estimate(steps, _room())
    assert est["fits"] and est["refusal"] is None
    assert est["cells"] == steps[-1].frame.w * steps[-1].frame.h >= 16000 ** 2
    assert est["seconds"] > rm.SECONDS_TO_READ_WORLD and est["seconds_one_worker"] > est["seconds"]
    assert est["disk_bytes"] > 0.5 * 1024 ** 3
    # A worker's peak follows its tile's cells: the 80 km region's coarse
    # simulated steps are a few small tiles, its procedural steps full ones.
    by_step = {row["step"]: row for row in est["steps"]}
    assert by_step[0]["peak_bytes_per_worker"] < rm.PEAK_BYTES_PER_WORKER["first"]
    finest = by_step[len(steps) - 1]
    assert finest["peak_bytes_per_worker"] == rm.worker_bytes(
        steps[-1], math.ceil(finest["tiles"] / finest["workers"]))
    assert sum(row["disk_bytes"] for row in est["steps"]) == est["disk_bytes"]
    tight = rm.estimate(steps, _room(disk_gb=1.0))
    assert not tight["fits"] and tight["refusal"]["reason"] == "disk"
    assert "disk" in tight["refusal"]["message"]
    small = rm.estimate(steps, _room(memory_gb=1.5))
    assert not small["fits"] and small["refusal"]["reason"] == "memory"
    # Fewer workers when memory is short: the build takes longer, not more memory.
    slow = rm.estimate(steps, _room(memory_gb=4.5))
    assert slow["fits"] and slow["workers"] < est["workers"] and slow["seconds"] > est["seconds"]
    standard = rm.estimate(_frames({"kind": "centre", "lat": 30, "lon": 10, "width": 80,
                                    "height": 80})[2], _room())
    assert standard["disk_bytes"] < est["disk_bytes"] / 20


def test_each_level_estimates_its_own_memory():
    """Standard, High and Ultra once all read 900 MB: the whole build's
    memory now follows each level's cells (its tile workers and its finest
    step's rivers), so a finer level never reads less, and Ultra more."""
    extent = {"kind": "centre", "lat": 30, "lon": 10, "width": 80, "height": 80}
    peaks = {level: rm.estimate(_frames(extent, level)[2], _room())["peak_bytes"]
             for level in rm.LEVEL_ORDER}
    assert peaks["standard"] <= peaks["high"] < peaks["ultra"]
    assert peaks["ultra"] - peaks["standard"] >= 0.5 * 1024 ** 3
    # A small machine runs fewer workers at once, so the build holds less.
    few = rm.estimate(_frames(extent, "ultra")[2], _room(memory_gb=4.5))["peak_bytes"]
    assert few < peaks["ultra"]
    # A coarse region of a few small tiles holds far less than a full tile's peak.
    small = _frames({"kind": "centre", "lat": 30, "lon": 10, "width": 20, "height": 20},
                    "standard")[2]
    assert rm.worker_peak(small[0]) < rm.PEAK_BYTES_PER_WORKER["first"]


#: Region builds measured on the reference Mac (18 cores, 17 tile workers)
#: on a Quick world: the whole process tree's peak resident memory, in GB
#: (docs/scientific-evidence/region-memory-2026-10-30): (side km, level,
#: workers given or None for every core, GB).
MEASURED_PEAKS = (
    (80, "standard", None, 5.96), (80, "high", None, 7.96), (80, "ultra", None, 9.47),
    (300, "standard", None, 6.26), (300, "high", None, 8.29), (300, "ultra", None, 9.03),
    (1000, "standard", None, 6.00), (80, "high", 11, 5.55), (80, "high", 4, 2.46),
    (80, "ultra", 4, 2.71),
)


def _machine(cpus, available_gb, total_gb):
    return {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1024 ** 4,
            "memory_available_bytes": int(available_gb * 1024 ** 3),
            "memory_total_bytes": int(total_gb * 1024 ** 3), "cpus": cpus}


def test_the_whole_build_memory_matches_what_builds_measured():
    """Create once read 7.8 to 8.6 GB for an 80 km region on 12 cores: every
    tile worker at a full tile's worst peak. The estimate now follows what
    the process tree held at its busiest, within a fifth."""
    for side, level, workers, measured in MEASURED_PEAKS:
        extent = {"kind": "centre", "lat": 30, "lon": 10, "width": side, "height": side}
        # The workers given: as many cores as that, plenty of memory.
        room = _machine(18 if workers is None else workers + 1, 120, 128)
        peak = rm.estimate(_frames(extent, level)[2], room)["peak_bytes"] / 1024 ** 3
        assert abs(peak - measured) <= 0.2 * measured, (side, level, workers, peak, measured)


def test_a_small_machine_builds_with_fewer_workers_and_says_so():
    """An 8 GB laptop runs as many tile workers as its memory holds, and the
    estimate is the build it will really run; a 32 GB one runs a worker on
    every core but one."""
    from world import continent_generation as cg
    extent = {"kind": "centre", "lat": 30, "lon": 10, "width": 80, "height": 80}
    steps = _frames(extent, "ultra")[2]
    small = rm.estimate(steps, _machine(12, 5, 8))
    large = rm.estimate(steps, _machine(12, 28, 32))
    assert large["workers"] == 11 and not large["memory_limited"]
    assert large["seconds_unlimited"] == large["seconds"]
    assert small["memory_limited"] and small["limited_workers"] < 11
    assert small["seconds_unlimited"] == large["seconds"]
    assert small["seconds"] > 1.25 * small["seconds_unlimited"]
    # The build holds no more than the reserve leaves and half the memory.
    assert small["peak_bytes"] <= 0.5 * 8 * 1024 ** 3 + rm.MAIN_BYTES
    assert small["peak_bytes"] < large["peak_bytes"] < 7.5 * 1024 ** 3
    # Each step's workers are those the build's pools start (step_workers).
    for sf, row in zip(steps, small["steps"]):
        assert (row["workers"], row["peak_bytes_per_worker"]) == rm.step_workers(
            sf, len(sf.tiles), _machine(12, 5, 8))
    # The pool sizing itself: the reserve, half the memory, the cores.
    half_gb = 512 * 1024 ** 2
    assert cg.tile_workers(64, half_gb, 5 * 1024 ** 3, 8 * 1024 ** 3, cpus=12) == 6
    assert cg.tile_workers(64, half_gb, 3 * 1024 ** 3, 8 * 1024 ** 3, cpus=12) == 2
    assert cg.tile_workers(64, half_gb, 28 * 1024 ** 3, 32 * 1024 ** 3, cpus=12) == 11
    assert cg.tile_workers(3, half_gb, 28 * 1024 ** 3, 32 * 1024 ** 3, cpus=12) == 3
    assert cg.tile_workers(64, half_gb, 0, 0, cpus=12) == 1


def test_worker_count_reads_this_machines_memory(monkeypatch):
    from world import continent_generation as cg
    from world import plate_memory
    monkeypatch.setattr(cg.os, "cpu_count", lambda: 12)
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (5 * 1024 ** 3, 8 * 1024 ** 3))
    assert cg.worker_count(64, worker_bytes=512 * 1024 ** 2) == 6
    assert cg.worker_count(64, worker_bytes=512 * 1024 ** 2, limit=4) == 4
    assert cg.worker_count(1) == 1
    monkeypatch.setattr(plate_memory, "machine_memory",
                        lambda: (28 * 1024 ** 3, 32 * 1024 ** 3))
    assert cg.worker_count(64, worker_bytes=512 * 1024 ** 2) == 11


# ---------------------------------------------------------------------------
# Generating on a small saved world
# ---------------------------------------------------------------------------

@pytest.fixture
def small_levels(monkeypatch):
    """200, 400 and 800 cells across and 48-cell tiles, so a region builds in
    seconds through every kind of step."""
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    cn._ANALYSES.clear()
    yield
    cn._ANALYSES.clear()


def _world(root):
    from tests.test_continent_generation import _saved_world
    return _saved_world(root, "world_r1")


EXTENT = {"kind": "centre", "lat": 2.0, "lon": 179.0, "width": 140, "height": 120}


def test_an_unnamed_region_goes_by_its_number_in_the_list(tmp_path, small_levels):
    """The region bar called every unnamed region "Region"; the list calls
    it "Region 2". Both read its place in the list (region_maps.region_number)."""
    world = _world(tmp_path)
    made = [rm.create_region(str(world), dict(EXTENT, lat=lat), room=_room())["id"]
            for lat in (2.0, 10.0)]
    listed = [row["id"] for row in rm.list_regions(str(world))["regions"]]
    assert [rm.region_number(str(world), rid) for rid in listed] == [1, 2]
    assert sorted(made) == listed
    assert rm.region_number(str(world), "r0123456789") is None


def _hashes(world):
    """Every saved file outside the regions, which a region build must leave
    alone. The world's caches are not saved data: the river courses a region
    reads are kept in the world's render cache like its pictures."""
    from world.storage import CACHE_DIRS
    out = {}
    for base, _dirs, files in os.walk(world):
        if os.path.relpath(base, world).split(os.sep)[0] in CACHE_DIRS | {rm.CACHE_DIR}:
            continue
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, world)] = hashlib.sha256(handle.read()).hexdigest()
    return out


def _stored(world, rid, level, sf, names):
    fields, known = rs.read_window(rg._step_tiles(str(world), rid, level, sf),
                                   (0, sf.frame.h, 0, sf.frame.w), names)
    return fields, known


def test_a_region_build_shows_its_tiles_as_they_land_and_builds_the_same(tmp_path,
                                                                         small_levels):
    """A region's or disc's build window showed nothing until the region
    was saved: the build now hands on pictures of its tiles (relief as they
    land, then natural colour), drawn from the tiles on disk, clear where
    no tile is built yet. Watching it changes nothing it builds."""
    from PIL import Image
    from world.live_preview import PREVIEW_DIRNAME
    watched, unwatched = _world(tmp_path / "a"), _world(tmp_path / "b")
    frames = []
    records = []
    for world, preview in ((watched, frames.append), (unwatched, None)):
        rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
        records.append(rg.generate(str(world), rid, "standard", workers=1, room=_room(),
                                   preview=preview))
    digests = [[[(t["id"], t.get("digest"), t.get("water_digest"), t.get("surface_digest"))
                 for t in step["tiles"]] for step in record["steps"]] for record in records]
    assert digests[0] == digests[1]
    stages = [frame["stage"] for frame in frames]
    assert stages[0] == "relief" and stages[-1] == "biomes", stages
    for frame in frames:
        assert frame["provisional"] and frame["file"].startswith(f"{PREVIEW_DIRNAME}/region-")
    # The last three pictures are kept: the newest, the one under it, and
    # the one before that while the window may still be asking for it.
    kept = sorted(os.listdir(watched / PREVIEW_DIRNAME))
    assert kept == sorted(os.path.basename(frame["file"]) for frame in frames[-3:])
    with Image.open(watched / frames[-1]["file"]) as image:
        assert image.mode == "RGBA" and min(image.size) >= 1


def test_a_region_picture_is_clear_where_no_tile_is_built_and_a_disc_is_round(
        tmp_path, small_levels, monkeypatch):
    from world import region_views as rv
    world = _world(tmp_path)
    rid = rm.create_region(str(world), EXTENT, room=_room())["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    plan = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")
    whole = np.asarray(rv.live_picture(str(world), rid, "standard", plan, 0))
    assert whole[..., 3].min() == 255, "every tile built: all of it drawn"
    # A disc is drawn round: clear past its Edge, the Edge drawn round it.
    frame = plan["steps"][-1].frame
    rim = 0.4 * min(frame.w, frame.h) * frame.cell_km
    with monkeypatch.context() as patched:
        patched.setattr(rv, "_disc", lambda *_args: {"rim_km": rim, "edge": "falls"})
        patched.setattr(frame, "x_min_km", -frame.w * frame.cell_km / 2)
        patched.setattr(frame, "y_max_km", frame.h * frame.cell_km / 2)
        disc = np.asarray(rv.live_picture(str(world), rid, "standard", plan, 0))
    h, w = disc.shape[:2]
    assert disc[0, 0, 3] == 0 and disc[h // 2, w // 2, 3] == 255
    first = plan["steps"][0]
    os.remove(rg.tile_path(str(world), rid, "standard", 0, first.listed[0]["id"]))
    part = np.asarray(rv.live_picture(str(world), rid, "standard", plan, 0))
    clear = (part[..., 3] == 0).mean()
    assert clear > 0.0, "a tile not built yet is left clear"
    assert clear == 1.0 or len(first.listed) > 1


def test_each_nested_step_keeps_the_step_above_and_says_what_it_simulated(
        tmp_path, small_levels):
    world = _world(tmp_path)
    before = _hashes(world)
    made = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())
    rid = made["id"]
    record = rg.generate(str(world), rid, "high", workers=1, room=_room())
    assert record["status"] == "generated"
    plan = rm.plan_level(str(world), rm.read_spec(str(world), rid), "high")
    steps = plan["steps"]
    kinds = [sf.kind for sf in steps]
    assert len(steps) >= 3 and kinds[0] == "simulated" and kinds[-1] == "procedural"
    assert "simulated" in kinds[1:], "a finer simulated step"
    # Each step keeps every cell of the step above: its mean over the cell,
    # its land by majority.
    for above, sf in zip(steps, steps[1:]):
        f = sf.factor
        names = ["elevation", "land", "temp_annual", "precip_annual"]
        a, a_known = _stored(world, rid, "high", above, names)
        b, b_known = _stored(world, rid, "high", sf, names)
        off_r = (above.y_units - sf.y_units) // above.units
        off_c = (sf.x_units - above.x_units) // above.units
        h, w = (sf.frame.h // f) * f, (sf.frame.w // f) * f
        whole = (ds._block_mean(b_known[:h, :w].astype(float), f) == 1.0) \
            & a_known[off_r:off_r + h // f, off_c:off_c + w // f]
        assert whole.sum() > 20
        target = a["elevation"][off_r:off_r + h // f, off_c:off_c + w // f].astype(float)
        mean = ds._block_mean(b["elevation"][:h, :w].astype(float), f)
        assert np.abs(mean - target)[whole].max() < 0.01, f"step {sf.step} heights"
        share = ds._block_mean(b["land"][:h, :w].astype(float), f)
        land = a["land"][off_r:off_r + h // f, off_c:off_c + w // f]
        assert np.array_equal((share > 0.5)[whole], land[whole])
        if sf.kind == "simulated":
            for name in ("temp_annual", "precip_annual"):
                above_value = a[name][off_r:off_r + h // f, off_c:off_c + w // f].astype(float)
                value = ds._block_mean(b[name][:h, :w].astype(float), f)
                tolerance = 0.05 if name == "temp_annual" else 0.01 * np.abs(above_value) + 1e-3
                assert np.all(np.abs(value - above_value)[whole] <= np.broadcast_to(
                    tolerance, whole.shape)[whole]), f"step {sf.step} {name}"
        # Finer ground carries detail the step above does not.
        fine = b["elevation"][:h, :w].astype(float) - ds._bilinear(target, f)
        assert np.std(fine[ds._expand(whole, f) & b["land"][:h, :w]]) > 0.5
    # Every tile says which of its detail is simulated and which procedural.
    first = rg.read_detail(rg.tile_path(str(world), rid, "high", 0, steps[0].tiles[0]["id"]))
    assert first["from"] == "world" and "temp_annual" in first["simulated"]
    assert "elevation" in first["procedural"]
    last = rg.read_detail(rg.tile_path(str(world), rid, "high", steps[-1].step,
                                       steps[-1].tiles[0]["id"]))
    assert last["kind"] == "procedural" and "temp_annual" in last["on_demand"]
    assert "simulated" not in last
    # A procedural step's climate is read on demand, keeping the simulated
    # cell's mean, colder on its higher ground.
    finest = steps[-1]
    simulated = [sf for sf in steps if sf.kind == "simulated"][-1]
    ratio = simulated.units // finest.units
    off_r = (simulated.y_units - finest.y_units) // finest.units
    off_c = (finest.x_units - simulated.x_units) // finest.units
    r0, c0 = (-off_r) % ratio + ratio, (-off_c) % ratio + ratio
    window = (r0, r0 + 4 * ratio, c0, c0 + 4 * ratio)
    read = rg.level_fields(str(world), rid, "high", ["temp_annual", "elevation", "plate_id"],
                           window=window, plan=plan)
    sim = rg.level_fields(str(world), rid, "high", ["temp_annual"], step=simulated.step,
                          window=((r0 + off_r) // ratio, (r0 + off_r) // ratio + 4,
                                  (c0 + off_c) // ratio, (c0 + off_c) // ratio + 4), plan=plan)
    mean = ds._block_mean(read["temp_annual"].astype(float), ratio)
    assert np.abs(mean - sim["temp_annual"]).max() < 0.01
    assert read["plate_id"].shape == read["elevation"].shape
    # A region read through its field source is the same fields.
    from world.field_source import RegionFieldSource, WorldFieldSource
    source = RegionFieldSource(WorldFieldSource(str(world)), rid, "high")
    assert "elevation" in source.available() and "temp_annual" in source.available()
    part = source.fields(["elevation"], window=(slice(window[0], window[1]),
                                                slice(window[2], window[3])))
    assert np.array_equal(part["elevation"], read["elevation"])
    assert part.frame.shape == read["elevation"].shape
    # Building again touches nothing.
    stamps = {sf.step: [os.stat(rg.tile_path(str(world), rid, "high", sf.step, t["id"])).st_mtime_ns
                        for t in sf.tiles] for sf in steps}
    again = rg.generate(str(world), rid, "high", workers=1, room=_room())
    assert [[t["digest"] for t in s["tiles"]] for s in again["steps"]] \
        == [[t["digest"] for t in s["tiles"]] for s in record["steps"]]
    assert stamps == {sf.step: [os.stat(rg.tile_path(str(world), rid, "high", sf.step,
                                                     t["id"])).st_mtime_ns for t in sf.tiles]
                      for sf in steps}
    assert _hashes(world) == before


def test_tiles_are_the_same_bytes_on_two_workers_and_a_stopped_build_carries_on(
        tmp_path, small_levels):
    world = _world(tmp_path)
    rid = rm.create_region(str(world), EXTENT, room=_room())["id"]
    built = []

    def stop():
        return len(built) >= 3

    def progress(_fraction, label):
        if label.startswith("Building"):
            built.append(label)

    from world.continent_generation import GenerationStopped
    with pytest.raises(GenerationStopped):
        rg.generate(str(world), rid, "standard", workers=1, stop=stop, progress=progress,
                    room=_room())
    status = rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")
    assert status["status"] == "partial"
    serial = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    digests = [[(t["digest"], t.get("water_digest")) for t in s["tiles"]]
               for s in serial["steps"]]
    assert all(all(d) for d in digests)
    # A simulated step's tiles each have their water.
    assert all(all(w for _d, w in d) for d, s in zip(digests, serial["steps"])
               if s["kind"] == "simulated")
    import shutil
    shutil.rmtree(rg.level_dir(str(world), rid, "standard"))
    pooled = rg.generate(str(world), rid, "standard", workers=2, room=_room())
    assert [[(t["digest"], t.get("water_digest")) for t in s["tiles"]]
            for s in pooled["steps"]] == digests


def test_high_is_built_where_the_author_looks_and_drawn_over_standard(tmp_path, small_levels,
                                                                     monkeypatch):
    from studio_routes.jobs import dispatch_job_route
    from world import region_views as rv
    from world.jobs import JobRegistry, MemoryGate
    from world.manifest import read_json
    world = _world(tmp_path)
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: _room())
    rid = rm.create_region(str(world), EXTENT, room=_room())["id"]
    spec = rm.read_spec(str(world), rid)
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    standard = rm.plan_level(str(world), spec, "standard")["steps"][-1]
    h, w = standard.frame.h, standard.frame.w

    def window(r, c):
        return rm.cells_to_km(standard, [h * r, h * (r + 0.1), w * c, w * (c + 0.1)])

    # Under a window, High's finest tiles there and on every step above the
    # tiles they read; nothing else.
    asked = rg.plan_window(str(world), rid, "high", window(0.4, 0.4))
    assert asked["chosen"] == asked["wanted"] > 0 and not asked["left_out"]
    steps = asked["steps"]
    assert len(steps[-1].tiles) == asked["chosen"] < len(steps[-1].listed)
    record = rg.generate(str(world), rid, "high", workers=1, room=_room(),
                         window=window(0.4, 0.4))
    assert record["status"] == "generated" and record["whole"] is False
    status = rg.level_status(str(world), spec, "high")
    assert status["status"] == "partial" and status["current"]
    assert status["coverage"]["tiles"] == asked["chosen"]
    for sf in steps:
        taken = {t["id"] for t in sf.tiles}
        on_disk = {t["id"] for t in sf.listed
                   if os.path.isfile(rg.tile_path(str(world), rid, "high", sf.step, t["id"]))}
        assert on_disk == taken, f"step {sf.step}"

    def as_built():
        # Each finest tile as it was built, before its rivers were joined
        # across its seams with its neighbours'.
        stored = read_json(rg.build_path(str(world), rid, "high"), None)
        return {t["id"]: t.get("unjoined_digest") for t in stored["steps"][-1]["tiles"]}

    first = {t["id"]: as_built()[t["id"]] for t in steps[-1].tiles}

    # Standard draws High where it is built, once zoomed past its own cells,
    # on its own key.
    view = rv.describe(str(world), rid, "standard")
    assert view["max_level"] == view["standard_max_level"] + 1
    assert view["detail"]["status"] == "current"
    assert view["detail"]["levels"]["high"]["per_standard"] == 2.0
    # The cells High simulates, and the world's cell (for the Sculpt panel).
    assert view["detail"]["levels"]["high"]["simulated_km"]
    assert view["world_cell_km"] == pytest.approx(rm.world_cell_km(rm.world_grid(str(world))), abs=1e-3)
    core = view["detail"]["coverage"]["high"][0]
    scale = rv.pyramid(w, h, 1)["base_pixels_per_cell"] * 2 ** view["max_level"]
    x = int((core[2] + core[3]) / 2 * scale // rv.TILE_SIZE)
    y = int((core[0] + core[1]) / 2 * scale // rv.TILE_SIZE)
    over = rv.render_tile(str(world), rid, "standard", "relief", view["max_level"], x, y)
    with monkeypatch.context() as patch:
        patch.setattr(rv, "finer", lambda *_args: None)
        rv._TILES.clear()
        plain = rv.render_tile(str(world), rid, "standard", "relief", view["max_level"] - 1,
                               x // 2, y // 2)
    assert over != plain

    # A reading and an export read High where it is built, as the screen
    # draws it, and Standard elsewhere.
    middle = ((core[2] + core[3]) / 2 / w, (core[0] + core[1]) / 2 / h)
    here = rv.read_cell(str(world), rid, "standard", *middle)
    assert here["level"] == "standard" and here["read_level"] == "high"
    assert here["cell_km"] < standard.frame.cell_km
    far = rv.read_cell(str(world), rid, "standard", 0.02, 0.02)
    assert far["read_level"] == "standard"
    assert round(far["cell_km"], 5) == round(standard.frame.cell_km, 5)
    rows = np.linspace(core[0] + 1, core[1] - 2, 24)
    cols = np.linspace(core[2] + 1, core[3] - 2, 24)
    from world.large_maps import RegionSubject
    subject = RegionSubject(str(world), rid, "standard")
    names = rv._view_names("relief", None)
    fine = subject.finer_pixels("relief", None, names, rows, cols, 4.0)
    assert fine is not None and fine["_signed"].shape == (24, 24)
    assert subject.finer_pixels("relief", None, names, rows, cols, 1.0) is None
    assert subject.finer_signed(rows, cols, 4.0).shape == (24, 24)
    plain_sampled = rv._sampled(str(world), rid, "standard", rv._plan(str(world), rid, "standard")[0],
                                rows, cols, 4.0, names, ["elevation"])
    assert not np.array_equal(fine["elevation"], plain_sampled["elevation"])

    # Another place, through the job: the first place's tiles stay as built.
    registry = JobRegistry("regions-window-test", gate=MemoryGate())
    route = f"/api/worlds/world_r1/region-maps/{rid}/generate"

    def post(body):
        return dispatch_job_route(route, body=body, worlds_root=str(tmp_path),
                                  context={"launch": registry.launch})

    box = [h * 0.6, h * 0.7, w * 0.6, w * 0.7]
    assert post({"level": "high", "window": [5, 1, 0, 1]}).status == 400
    assert post({"level": "standard", "window": box}).status == 400
    started = post({"level": "high", "window": box})
    assert started.status == 200 and started.body["window"]["new"] > 0
    deadline = time.time() + 300
    while registry.jobs["world_r1"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    job = registry.jobs["world_r1"]
    assert job["status"] == "completed", job.get("error")
    assert job["outputs"]["window"]["chosen"] > 0
    assert post({"level": "high", "window": box}).body["status"] == "ready"
    assert first == {t: as_built()[t] for t in first}

    # The budget leaves out what does not fit.
    tight = rg.plan_window(str(world), rid, "high", window(0.1, 0.1), budget=1)
    assert tight["chosen"] == 0 and tight["left_out"] == tight["wanted"] > 0
    from world.continent_detail import BUDGET_CHOICES_MB
    chosen = BUDGET_CHOICES_MB[0]
    kept = post({"level": "high", "budget_mb": chosen, "build": False})
    assert kept.body["budget_bytes"] == chosen * 1024 ** 2

    # Generate finishes the level whole and keeps what was built.
    whole = rg.generate(str(world), rid, "high", workers=1, room=_room())
    assert whole["whole"] is True
    assert rg.level_status(str(world), spec, "high")["status"] == "generated"
    assert whole["measured"]["by_step"][-1]["kept"] >= len(first)

    # Free finer detail: Standard stops drawing it.
    rg.delete(str(world), rid, "high")
    assert rv.describe(str(world), rid, "standard")["detail"]["status"] == "none"


def test_a_region_picture_is_each_pixels_mean_of_its_cells(tmp_path, small_levels,
                                                           monkeypatch):
    """The Library card's picture was the first map tile, a point sampled a
    pixel, and read blocky. It is now every cell coloured as the map draws
    it and each pixel their mean, drawn a strip of rows at a time."""
    from PIL import Image
    import io
    from world import continent_views as cv
    from world import region_views as rv
    world = _world(tmp_path)
    rid = rm.create_region(str(world), EXTENT, room=_room())["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    steps = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")["steps"]
    finest = steps[-1]
    h, w = finest.frame.h, finest.frame.w
    k = next(k for k in (4, 3, 2, 5) if h % k == 0 and w % k == 0)
    # Two cells or more to a pixel: drawn from the finest step.
    assert rv.picture_step(steps, w // k, h // k) is finest
    assert rv.picture_step(steps, w // 64, h // 64).units > 1
    assert rv.picture_size(400, 200, 600, 1200) == (1200, 600)
    assert rv.picture_size(200, 200, 600, 1200) == (600, 600)
    assert rv.picture_size(100, 400, 600, 1200) == (300, 1200)
    # Every cell coloured, then each k x k block's mean.
    names = rv._view_names("natural_colour", None)
    fields = rg.level_fields(str(world), rid, "standard",
                             [n for n in names if not n.startswith("_")])
    rv._derived(fields, names, finest.frame.cell_km, str(world), finest.frame.radius_km)
    rgb = cv.colour("natural_colour", fields, fields["_signed"] > 0, fields["_shade"], None)
    cells = np.clip(np.round(rgb), 0, 255).astype(np.uint8).astype(float)
    expected = cells.reshape(h // k, k, w // k, k, 3).mean(axis=(1, 3))
    # Strips of a few rows: the same picture as one strip.
    monkeypatch.setattr(rv, "PICTURE_STRIP_CELLS", 7 * w)
    body = rv.render_picture(str(world), rid, "standard", w // k, h // k)
    picture = np.asarray(Image.open(io.BytesIO(body)).convert("RGB"), dtype=float)
    assert picture.shape == expected.shape
    assert np.abs(picture - expected).max() <= 1.0


def test_every_step_holds_the_rivers_of_the_step_above(tmp_path, small_levels):
    """The water through the steps, on the river of the test world: each
    simulated step routes its own (continent phase C4's pass, the step above
    at every tile edge), each procedural step carries the step above's down,
    and every river cell above has a river under it, its catchment kept."""
    from world.continent_hydrology import OFFSETS
    world = _world(tmp_path)
    extent = {"kind": "centre", "lat": 3.75, "lon": -165.0, "width": 300, "height": 160}
    rid = rm.create_region(str(world), extent, room=_room())["id"]
    rg.generate(str(world), rid, "high", workers=1, room=_room())
    steps = rm.plan_level(str(world), rm.read_spec(str(world), rid), "high")["steps"]
    assert [sf.kind for sf in steps] == ["simulated", "simulated", "procedural"]
    names = ["is_river", "lake", "land", "drainage_km2", "flow_direction"]
    for above, sf in zip(steps, steps[1:]):
        detail = rg.read_detail(rg.tile_path(str(world), rid, "high", sf.step,
                                             sf.tiles[0]["id"]))
        if sf.kind == "simulated":
            assert "is_river" in detail["simulated"] and "discharge_mean_m3s" in detail["simulated"]
        else:
            assert "is_river" in detail["derived"] and "stream_order" in detail["on_demand"]
        a, a_known = _stored(world, rid, "high", above, names)
        b, b_known = _stored(world, rid, "high", sf, names)
        f = sf.factor
        off_r = (above.y_units - sf.y_units) // above.units
        off_c = (sf.x_units - above.x_units) // above.units
        h, w = (sf.frame.h // f) * f, (sf.frame.w // f) * f
        whole = (ds._block_mean(b_known[:h, :w].astype(float), f) == 1.0) \
            & a_known[off_r:off_r + h // f, off_c:off_c + w // f]
        above_river = a["is_river"][off_r:off_r + h // f, off_c:off_c + w // f] & whole
        assert above_river.sum() > 20
        fine = np.where(b["is_river"], b["drainage_km2"], 0.0)[:h, :w]
        held = fine.reshape(h // f, f, w // f, f).max(axis=(1, 3))
        assert (held[above_river] > 0).all(), f"step {sf.step} lost a river"
        # The largest river's catchment, by the fine cells round its own.
        from world.regional_refinement_geometry import _neighbourhood
        area = a["drainage_km2"][off_r:off_r + h // f, off_c:off_c + w // f]
        largest = np.argmax(np.where(above_river, area, -1.0))
        ratio = _neighbourhood(held, np.max).ravel()[largest] / area.ravel()[largest]
        assert 0.9 < ratio < 1.1, f"step {sf.step} catchment {ratio:.3f}"
        # A river runs on to the sea, a lake, the frame's edge or another
        # river, but at a few seams between procedural tiles.
        river = b["is_river"] & b_known
        rows, cols = np.nonzero(river)
        code = b["flow_direction"][rows, cols].astype(int)
        assert (code >= 0).all()
        r2 = rows + np.array([o[0] for o in OFFSETS])[code]
        c2 = cols + np.array([o[1] for o in OFFSETS])[code]
        on = (r2 >= 0) & (r2 < river.shape[0]) & (c2 >= 0) & (c2 < river.shape[1])
        r2, c2 = np.clip(r2, 0, river.shape[0] - 1), np.clip(c2, 0, river.shape[1] - 1)
        dry = on & b_known[r2, c2] & b["land"][r2, c2] & ~b["lake"][r2, c2] & ~river[r2, c2]
        assert dry.sum() <= 0.005 * river.sum(), f"step {sf.step}: {dry.sum()} ends on land"


def test_the_routes_create_generate_refuse_and_delete_a_region(tmp_path, small_levels,
                                                              monkeypatch):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.library import dispatch_library_route
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_read import dispatch_world_read_route
    from world.jobs import JobRegistry, MemoryGate
    from world.storage import classify_path
    world = _world(tmp_path)
    before = _hashes(world)
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: _room())
    root = str(tmp_path)

    def act(path, body):
        return dispatch_world_action_route(path, body=body, worlds_root=root)

    def get(path):
        return dispatch_world_read_route(path, query={}, worlds_root=root)

    assert act("/api/worlds/world_r1/region-maps", {"extent": {"kind": "oval"}}).status == 400
    dry = act("/api/worlds/world_r1/region-maps", {"extent": EXTENT, "dry_run": True})
    assert dry.status == 200 and not dry.body["saved"]
    assert not os.path.exists(world / rm.CACHE_DIR)
    made = act("/api/worlds/world_r1/region-maps", {"extent": EXTENT, "name": "Kerrow"})
    assert made.status == 200 and made.body["created"]
    rid = made.body["id"]
    assert act("/api/worlds/world_r1/region-maps", {"extent": EXTENT}).body["created"] is False
    for level in rm.LEVEL_ORDER:
        chosen = made.body["levels"][level]
        assert chosen["status"] == "not_generated" and chosen["estimate"]["fits"]
    listed = get("/api/worlds/world_r1/region-maps")
    assert listed.status == 200 and [r["id"] for r in listed.body["regions"]] == [rid]
    assert listed.body["regions"][0]["name"] == "Kerrow"
    assert get(f"/api/worlds/world_r1/region-maps/{rid}").status == 200
    assert get("/api/worlds/world_r1/region-maps/r0000000000").status == 404
    assert get("/api/worlds/world_r1/region-maps/..").status == 404

    registry = JobRegistry("regions-test", gate=MemoryGate())
    context = {"launch": registry.launch}

    def post(path, body=None):
        return dispatch_job_route(path, body=body or {}, worlds_root=root, context=context)

    assert post(f"/api/worlds/world_r1/region-maps/{rid}/generate",
                {"level": "huge"}).status == 400
    assert post("/api/worlds/world_r1/region-maps/r0000000000/generate").status == 404
    # A level that will not fit is refused with its estimate, and starts nothing.
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: _room(disk_gb=0.5))
    refused = post(f"/api/worlds/world_r1/region-maps/{rid}/generate", {"level": "ultra"})
    assert refused.status == 409 and refused.body["refused"]
    assert refused.body["estimate"]["refusal"]["reason"] == "disk"
    assert "world_r1" not in registry.jobs
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: _room())
    started = post(f"/api/worlds/world_r1/region-maps/{rid}/generate", {"level": "standard"})
    assert started.status == 200 and started.body["region"] == rid
    deadline = time.time() + 300
    while registry.jobs["world_r1"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    job = registry.jobs["world_r1"]
    assert job["status"] == "completed", job.get("error")
    assert job["kind"] == "region_map" and job["outputs"]["status"] == "generated"
    again = post(f"/api/worlds/world_r1/region-maps/{rid}/generate", {"level": "standard"})
    assert again.body["status"] == "ready"
    record = get(f"/api/worlds/world_r1/region-maps/{rid}").body
    assert record["levels"]["standard"]["status"] == "generated"
    assert record["levels"]["standard"]["measured"]["tiles_built"] > 0
    # The author's extent is theirs; what was built from it is a cache.
    assert classify_path(f"regions/{rid}/region.json") == "authored"
    assert classify_path(f"regions/{rid}/standard/step-0/0-0.npz") == "derived_cache"
    assert classify_path(f"regions/.trash/{rid}-1/region.json") == "derived_cache"

    def delete(path):
        return dispatch_library_route("DELETE", path, query={}, worlds_root=root)

    assert delete("/api/worlds/world_r1/region-maps/r0000000000").status == 404
    gone = delete(f"/api/worlds/world_r1/region-maps/{rid}")
    assert gone.status == 200 and gone.body["moved_to"].startswith(
        os.path.join(rm.CACHE_DIR, rg.TRASH_DIR))
    assert get(f"/api/worlds/world_r1/region-maps/{rid}").status == 404
    assert get("/api/worlds/world_r1/region-maps").body["regions"] == []
    assert _hashes(world) == before


def test_procedural_region_rebuild_removes_rivers_from_newly_sealed_ground(tmp_path, small_levels):
    world = _world(tmp_path)
    extent = {"kind": "centre", "lat": 3.75, "lon": -165., "width": 300, "height": 160}
    rid = rm.create_region(str(world), extent, room=_room())["id"]
    level = "high"
    rg.generate(str(world), rid, level, workers=1, room=_room())
    step = rm.plan_level(str(world), rm.read_spec(str(world), rid), level)["steps"][-1]
    assert step.kind == "procedural"
    names = ("land", "is_river", "lake")
    before, known = _stored(world, rid, level, step, names)
    assert (before["is_river"] & known).any()

    # The world cells under this small map have all been paved. Open the
    # regenerated procedural tiles and check both land and surface water.
    path = world / "world_data.npz"
    with np.load(path) as saved:
        fields = dict(saved)
    fields["sealed_runoff_mask"] = fields["land"].copy()
    np.savez_compressed(path, **fields)
    rg.generate(str(world), rid, level, workers=1, room=_room())
    after, known = _stored(world, rid, level, step, names)
    assert (after["land"] & known).any()
    assert not ((after["is_river"] | after["lake"]) & known).any()
