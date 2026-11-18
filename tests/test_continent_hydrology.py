"""Water on a continent's tiles: rivers cross tile edges whole, end only in
water, and the world's lakes keep their level and size
(docs/continent-maps.md, phase C4)."""

import json

import numpy as np
import pytest

from world import continent_generation as gen
from world import continent_tiles as ct
from world import continents as cn
from world.continent_hydrology import OFFSETS, REACH_ENDS
from world.sphere import Grid

RADIUS = 6100.0
LAKE_LEVEL = 250.0


@pytest.fixture
def small_tiles(monkeypatch):
    """48-cell tiles, so a small world's continent spans several of them."""
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    cn._ANALYSES.clear()
    yield
    cn._ANALYSES.clear()


def _saved_world(root):
    """A 144 x 72 world (266 km cells, 33 km fine cells at 8x): a hilly
    continent across the date line. A river runs east along row 34 through
    a two-cell lake to the sea; its catchment and discharge add up along
    the world's channel cell by cell, and the lake lets its water out at
    its outlet, as a settled world's does."""
    grid = Grid(144, 72, RADIUS)
    rng = np.random.default_rng(11)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[24:44, 132:] = True
    land[24:44, :14] = True
    rows, cols = np.indices(land.shape)
    # The ground rises inland, as the channels below run to the sea.
    receiver = _towards_the_sea(land)
    inland = _steps_to_sea(receiver)
    hills = 120.0 * inland + 60.0 * np.sin(rows / 3.0) * np.cos(cols / 4.0) ** 2
    elevation = np.where(land, hills + rng.normal(0, 10, land.shape), -2500.0)
    # The river's valley falls east to the coast; the lake sits in it.
    valley = np.r_[np.linspace(600.0, 330.0, 4), 200.0, 200.0, np.linspace(251.0, 20.0, 7)]
    for k, c in enumerate(range(1, 14)):
        elevation[33:36, c] = np.maximum(elevation[33:36, c], valley[k] + 150.0)
        elevation[34, c] = valley[k]
    lake = np.zeros(land.shape, dtype=bool)
    lake[34, 5:7] = True
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), land.shape)
    receiver = _downhill(elevation, land, receiver)
    for c in range(1, 13):
        receiver[34, c] = 34 * grid.w + c + 1
    receiver[34, 13] = 34 * grid.w + 14          # into the sea
    drainage = _gathered(np.where(land, area, 0.0), receiver)
    receiver[34, 5:7] = -1                       # the lake's own cells are sinks
    yield_m3s = 0.004                            # m3/s per km2
    discharge = drainage * yield_m3s
    river = np.zeros(land.shape, dtype=bool)
    river[34, 1:14] = True
    river &= ~lake
    labels = cn.landmass_labels(grid, land)
    seasons = {"midwinter": 0.6, "spring": 1.5, "midsummer": 1.2, "autumn": 0.7}
    runoff = np.where(land, 180.0, 0.0)
    arrays = {
        "elevation": elevation.astype(np.float32), "land": land, "landmass_id": labels,
        "continental_crust": land, "plate_id": np.where(cols < 70, 1, 2).astype(np.int16),
        "boundary_type": np.zeros(land.shape, dtype=np.int8),
        "realm": np.where(land, 0, -1).astype(np.int16),
        "drainage_km2": drainage.astype(np.float32), "is_river": river,
        "channel_receiver": receiver, "discharge_mean_m3s": discharge.astype(np.float32),
        "discharge_peak_m3s": (2.0 * discharge).astype(np.float32),
        "discharge_min_m3s": (0.3 * discharge).astype(np.float32),
        **{f"discharge_{s}_m3s": (f * discharge).astype(np.float32) for s, f in seasons.items()},
        "lake": lake, "lake_id": np.where(lake, 0, -1).astype(np.int32),
        "lake_depth_m": np.where(lake, LAKE_LEVEL - elevation, 0.0).astype(np.float32),
        "lake_regime_id": np.where(lake, 1, 0).astype(np.int8),
        "lake_outlet": np.zeros(land.shape, dtype=bool),
        "drainage_basin_id": np.where(land, 1, 0).astype(np.int32),
        "stream_order": np.where(river, 1 + (cols > 6), 0).astype(np.int16),
        "terrain_slope_m_m": np.full(land.shape, 0.01, dtype=np.float32),
        "surface_crust_age_myr": np.full(land.shape, 600.0, dtype=np.float32),
        "bedrock_id": np.where(land, 3, 0).astype(np.int16),
        "physiographic_region": np.where(land, 0, -1).astype(np.int16),
        "temp_annual": (14.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_warmest": (24.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_coldest": (2.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "precip_annual": np.full(land.shape, 900.0, dtype=np.float32),
        "wind_u": np.full(land.shape, 6.0, dtype=np.float32),
        "wind_v": np.zeros(land.shape, dtype=np.float32),
        "runoff_annual_mm": runoff.astype(np.float32),
        **{f"runoff_{s}_mm": (runoff * f / 4.0).astype(np.float32) for s, f in seasons.items()},
        "depth_to_water_m": np.where(land, 12.0, 0.0).astype(np.float32),
    }
    arrays["lake_outlet"][34, 7] = True
    world = root / "world_c4"
    world.mkdir(parents=True)
    np.savez_compressed(world / "world_data.npz", **arrays)
    from world.analysis import LANDMASS_LIST_MIN_AREA_KM2, label_components
    _lab, comps = label_components(grid, land, min_area_km2=LANDMASS_LIST_MIN_AREA_KM2)
    rows_summary = [{"rank": k + 1, "label": k + 1, "area_km2": c["area_km2"]}
                    for k, c in enumerate(comps)]
    summary = {"landmasses": rows_summary,
               "continent_bounds": cn.continent_bounds(grid, labels, rows_summary),
               "names": {"continents": {"L1": "Ostmark"}}}
    (world / "world_summary.json").write_text(json.dumps(summary))
    (world / "world_config.json").write_text(json.dumps({"radius_km": RADIUS, "seed": 3}))
    (world / "world.json").write_text(json.dumps({"id": "world_c4", "active_revision": "r0001"}))
    return world, grid, arrays


def _towards_the_sea(land):
    """Each land cell's channel: to a neighbour one step nearer the sea
    (8-connected, longitude wrapping), so every cell's water reaches it."""
    height, width = land.shape
    distance = np.where(land, -1, 0)
    frontier = list(zip(*np.nonzero(~land)))
    step = 0
    while frontier:
        step += 1
        nxt = []
        for r, c in frontier:
            for dy, dx in OFFSETS:
                rr, cc = r + dy, (c + dx) % width
                if 0 <= rr < height and distance[rr, cc] == -1:
                    distance[rr, cc] = step
                    nxt.append((rr, cc))
        frontier = nxt
    receiver = np.full(land.shape, -1, dtype=np.int32)
    for r, c in zip(*np.nonzero(land)):
        for dy, dx in OFFSETS:
            rr, cc = r + dy, (c + dx) % width
            if 0 <= rr < height and distance[rr, cc] == distance[r, c] - 1:
                receiver[r, c] = rr * width + cc
                break
    return receiver


def _downhill(elevation, land, fallback):
    """Each land cell's channel to its lowest neighbour, where one is lower
    (the sea counts as lower), else ``fallback``'s: the world routes its
    water down its own ground."""
    height, width = land.shape
    out = fallback.copy()
    for r, c in zip(*np.nonzero(land)):
        best, at = elevation[r, c], -1
        for dy, dx in OFFSETS:
            rr, cc = r + dy, (c + dx) % width
            if 0 <= rr < height:
                value = elevation[rr, cc] if land[rr, cc] else -1e9
                if value < best:
                    best, at = value, rr * width + cc
        if at >= 0:
            out[r, c] = at
    return out


def _steps_to_sea(receiver):
    """How many channel steps each cell is from the sea."""
    flat = receiver.ravel()
    steps = np.zeros(flat.size)
    for start in np.flatnonzero(flat >= 0):
        cursor, count = start, 0
        while flat[cursor] >= 0 and count < flat.size:
            cursor, count = flat[cursor], count + 1
        steps[start] = count
    return steps.reshape(receiver.shape)


def _gathered(area, receiver):
    """Catchment: every cell's area passed down its channel."""
    flat = receiver.ravel()
    total = area.ravel().copy()
    depth = np.zeros(flat.size, dtype=np.int64)
    for start in np.flatnonzero(flat >= 0):
        cursor, steps = start, 0
        while flat[cursor] >= 0 and steps < flat.size:
            cursor, steps = flat[cursor], steps + 1
        depth[start] = steps
    for cell in np.argsort(-depth, kind="stable"):
        if flat[cell] >= 0:
            total[flat[cell]] += total[cell]
    return total.reshape(area.shape)


def _receivers(fields, shape):
    code = np.asarray(fields["flow_direction"], dtype=np.int64)
    rows, cols = np.indices(shape)
    dy = np.array([o[0] for o in OFFSETS] + [0])[code]
    dx = np.array([o[1] for o in OFFSETS] + [0])[code]
    tr, tc = rows + dy, cols + dx
    ok = (code >= 0) & (tr >= 0) & (tr < shape[0]) & (tc >= 0) & (tc < shape[1])
    return np.where(ok, tr * shape[1] + tc, -1)


def test_rivers_cross_tile_edges_whole_and_lakes_keep_their_level(tmp_path, small_tiles):
    world, grid, saved = _saved_world(tmp_path)
    record = gen.generate(str(world), 1, workers=1)
    assert record["status"] == "generated"
    tiles = record["levels"]["standard"]["tiles"]
    assert len(tiles) > 3 and all(t.get("water_digest") for t in tiles)
    cf = cn.frame_continent(str(world), 1)
    frame = cf.frame
    names = ["is_river", "lake", "land", "flow_direction", "drainage_km2", "discharge_mean_m3s",
             "discharge_midsummer_m3s", "lake_id", "lake_depth_m", "elevation", "stream_order"]
    fields = gen.generated_fields(str(world), 1, names)
    owner = gen.tile_owner(str(world), 1)
    stored = owner >= 0
    receiver = _receivers(fields, frame.shape).ravel()
    river = (fields["is_river"] & stored).ravel()
    land = fields["land"].ravel()
    lake = fields["lake"].ravel()
    drainage = fields["drainage_km2"].ravel()

    # No river ends on dry land, at a tile's edge or anywhere else, and the
    # reach graph has no cycle and leaves no river cell out.
    reaches = record["generation"]["reaches"]
    assert reaches["ends"]["land"] == 0 and reaches["ends_on_land_at_tile_edge"] == 0
    assert reaches["cycles"] == 0 and reaches["river_cells_off_the_graph"] == 0
    cells = np.flatnonzero(river)
    down = receiver[cells]
    assert (down >= 0).all()
    assert np.all(river[down] | lake[down] | ~land[down])

    # Where a river crosses from one tile into another, its catchment carries
    # on: the next tile's cell holds what this one's sent, within a tenth.
    owners = owner.ravel()
    crossing = cells[(owners[down] >= 0) & (owners[down] != owners[cells]) & land[down] & ~lake[down]]
    assert crossing.size > 0
    assert np.all(drainage[receiver[crossing]] >= 0.9 * drainage[crossing])

    # The world's river reaches the sea with the world's water: its fine
    # catchment is the world's within a fifth (this coarse test world's
    # divides are low hills a fine valley can cross) and carries the world's
    # discharge for it within 10%, its seasons in proportion.
    mouths = cells[~land[receiver[cells]] & ~lake[receiver[cells]]]
    q = fields["discharge_mean_m3s"].ravel()
    x, y = frame.forward_km(90.0 - 34.5 * 180.0 / grid.h, -180.0 + 13.5 * 360.0 / grid.w)
    mouth_rows, mouth_cols = np.divmod(mouths, frame.w)
    near = np.hypot(frame.x_min_km + (mouth_cols + 0.5) * frame.cell_km - x,
                    frame.y_max_km - (mouth_rows + 0.5) * frame.cell_km - y) \
        <= 1.5 * cf.factor * frame.cell_km
    assert near.any()
    world_q = float(saved["discharge_mean_m3s"][34, 13])
    world_a = float(saved["drainage_km2"][34, 13])
    candidates = mouths[near]
    best = candidates[np.argmin(np.abs(np.log(drainage[candidates] / world_a)))]
    assert abs(drainage[best] / world_a - 1.0) <= 0.20
    assert abs((q[best] / drainage[best]) / (world_q / world_a) - 1.0) <= 0.10
    summer = fields["discharge_midsummer_m3s"].ravel()[best]
    assert abs(summer / q[best] - 1.2) <= 0.12
    assert fields["stream_order"].ravel()[best] >= 1

    # The world's lake keeps its level within 2 m and its size within a
    # quarter, on the fine ground below its level.
    held = stored & (fields["lake_id"] == 0)
    assert held.any()
    surface = fields["elevation"][held] + fields["lake_depth_m"][held]
    assert np.abs(surface - LAKE_LEVEL).max() <= 2.0
    world_area = float(np.broadcast_to(np.asarray(grid.cell_area_km2), (grid.h, grid.w))[34, 5]) * 2
    assert abs(held.sum() * frame.cell_km ** 2 / world_area - 1.0) <= 0.25
    assert np.all(fields["elevation"][held] < LAKE_LEVEL)

    # The reach graph is in the frame's plane: every reach's points lie on
    # the frame, and reaches ending at a junction flow on into another.
    archive = gen.read_tile(gen.reaches_path(str(world), 1))
    points = archive["points_km"]
    assert points[:, 0].min() >= frame.x_min_km and points[:, 1].max() <= frame.y_max_km
    junction = archive["reach_end"] == REACH_ENDS["junction"]
    assert np.all(archive["reach_downstream"][junction] >= 0)


def test_water_tiles_are_the_same_bytes_in_any_order(tmp_path, small_tiles):
    world, _grid, _saved = _saved_world(tmp_path)
    record = gen.generate(str(world), 1, workers=1)
    digests = [t["water_digest"] for t in record["levels"]["standard"]["tiles"]]
    analysis = cn.analyse(str(world))
    continent = cn._find(analysis, 1)
    inputs = gen._world_inputs(str(world), analysis, continent)
    inputs["seed"] = record["generation"]["seed"]
    cf = continent["frames"]["standard"]
    tasks = gen._tasks(str(world), 1, cf, inputs, record["generation"]["scales"], "water",
                       cf.tiles)
    backwards = {}
    for task in reversed(tasks):
        task["path"] = str(tmp_path / "reversed" / f"{task['tile']['id']}.npz")
        backwards[task["tile"]["id"]] = gen.run_tile(task)["digest"]
    assert [backwards[t["id"]] for t in cf.tiles] == digests
    # A change to the water's rules routes the water again on the same ground.
    stored = cn.continent_record(str(world), 1)
    for tile in stored["levels"]["standard"]["tiles"]:
        tile["water_algorithm"] = "older"
    gen._save(str(world), 1, stored)
    again = gen.generate(str(world), 1, workers=1)
    assert [t["digest"] for t in again["levels"]["standard"]["tiles"]] == \
        [t["digest"] for t in record["levels"]["standard"]["tiles"]]
    assert [t["water_digest"] for t in again["levels"]["standard"]["tiles"]] == digests


def test_a_world_lake_reaches_no_further_than_the_ring_round_its_cells():
    """A lake high above a lowland the fine relief joins it to floods no
    more than its own world cells and the ring round them (on globe and
    disc worlds alike: a mountain lake once flooded a tile's lowland)."""
    from types import SimpleNamespace

    from world.continent_hydrology import world_lakes
    from world.continent_tiles import WorldCrop
    height, width = 18, 36                       # 10 degree world cells
    level = np.full((height, width), np.nan)
    level[9, 18] = 1000.0
    lake_id = np.where(np.isfinite(level), 0, -1).astype(np.int32)
    crop = WorldCrop(height, width, RADIUS, 0, height, 0, width,
                     {"_lake_level_m": level, "lake_id": lake_id,
                      "land": np.ones((height, width), dtype=bool)})
    # Fine cells over world rows 5-13 and columns 14-22, every one 500 m:
    # below the lake's level and joined to it.
    lat = 90.0 - (5 + (np.arange(90) + 0.5) / 10.0) * 10.0
    lon = -180.0 + (14 + (np.arange(90) + 0.5) / 10.0) * 10.0
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    window = SimpleNamespace(lat=lat2, lon=lon2, reached=np.ones(lat2.shape, dtype=bool))
    z = np.full(lat2.shape, 500.0)
    lake, surface, ids = world_lakes(window, crop, z, np.ones(z.shape, dtype=bool))
    row, col = crop.cell_of(lat2, lon2)
    ring = (np.abs(row - 9) <= 1) & (np.abs(col - 18) <= 1)
    assert lake[ring].all()
    assert not lake[~ring].any()
    assert np.all(surface[lake] == 1000.0) and np.all(ids[lake] == 0)


def _longest_straight_run(receiver, cells):
    longest = 0
    flat = receiver.ravel()
    for start in np.flatnonzero(cells.ravel()):
        cell, run, last = int(start), 0, None
        while flat[cell] >= 0 and cells.ravel()[cell]:
            step = int(flat[cell]) - cell
            run = run + 1 if step == last else 1
            longest = max(longest, run)
            last, cell = step, int(flat[cell])
    return longest


def test_water_crosses_a_filled_lowland_down_its_floor_not_in_ruled_lines():
    # A lowland basin under a metre high, walled but for one gap to the sea
    # in the west, is filled whole by the flood. Routed by the flood's
    # parents, its rivers ran in long straight rays from the gap; down the
    # hollow's own floor they gather and bend, and all its water still
    # leaves by the gap.
    import cv2
    from types import SimpleNamespace

    from world.continent_hydrology import _breach, _receivers, hollow_courses
    from world.regional_refinement_hydrology import priority_flood
    from world.regional_refinement_settings import _OFFSETS
    shape = (90, 90)
    rows, cols = np.indices(shape)
    rng = np.random.default_rng(4)
    noise = cv2.GaussianBlur(rng.standard_normal(shape).astype(np.float32), (0, 0), 6)
    z = 0.5 + 0.2 * noise / np.abs(noise).max()
    z = np.where((rows < 2) | (rows > 87) | (cols > 87) | (cols < 3), 3.0, z)
    z[45, 1:3] = 0.9
    land = cols > 0
    z = np.where(land, z, -5.0)
    seeds = land & (cols == 1)
    exits = np.zeros(shape, dtype=bool)
    filled, parent, _order = priority_flood(z, land, seeds)
    routing = _breach(z, land, filled, parent, seeds)
    steps = [np.full(shape, np.hypot(dy, dx)) for dy, dx in _OFFSETS]
    drainable = np.zeros((len(_OFFSETS),) + shape, dtype=bool)
    for k, (dy, dx) in enumerate(_OFFSETS):
        drainable[k] = ~np.roll(np.roll(land, -dy, axis=0), -dx, axis=1)
    receiver = _receivers(routing, land, parent, exits, steps, np.zeros(shape), drainable)
    window = SimpleNamespace(lat=10.0 - rows * 0.01, lon=20.0 + cols * 0.01, cell_km=1.0,
                             row0=0, col0=0)
    moved, order = hollow_courses(window, 6100.0, 7, receiver, land, filled - z, routing,
                                  exits, None)
    assert order is not None
    assert (land & ((filled - z) > 0.0)).sum() > 0.8 * land.sum()
    ruled = _longest_straight_run(receiver, land)
    wandering = _longest_straight_run(moved, land)
    assert ruled >= 40
    assert wandering <= 0.5 * ruled, (wandering, ruled)
    # Upstream cells first, and every drop leaves by the gap.
    rank = np.empty(order.size, dtype=np.int64)
    rank[order] = np.arange(order.size)
    flat = moved.ravel()
    going = np.flatnonzero(flat >= 0)
    assert np.all(rank[flat[going]] < rank[going])
    from world.continent_hydrology import accumulate_many
    (drainage,) = accumulate_many([land.astype(float)], moved, order, clamp=[False])
    assert drainage[45, 1] >= (land & (z < 3.0)).sum() - 1


def _plane_receivers(shape, rows):
    """Steepest descent down a plane falling to the south: every cell's
    water straight down its own column."""
    return np.where(rows < shape[0] - 1, (rows + 1) * shape[1] + np.indices(shape)[1], -1)


def test_water_on_an_even_slope_wanders_and_joins_rather_than_running_down_its_column():
    # Steepest descent sends every cell of a plane's water down its own
    # column, a comb of parallel runs. Scattered and turned cell by cell
    # (continent_hydrology.even_scatter), the courses leave the grid's
    # directions, still only fall, and gather: far fewer columns reach the
    # foot carrying water.
    from types import SimpleNamespace

    from world.channel_wander import upstream_first
    from world.continent_hydrology import accumulate_many, even_scatter, swing_on_plane
    shape = (80, 80)
    rows, cols = np.indices(shape)
    routing = 200.0 - rows * 1.0
    receiver = _plane_receivers(shape, rows)
    land = np.ones(shape, dtype=bool)
    fixed = rows == shape[0] - 1
    window = SimpleNamespace(lat=10.0 - rows * 0.01, lon=20.0 + cols * 0.01, cell_km=1.0,
                             row0=0, col0=0, shape=shape)
    fields = (np.zeros(shape), np.zeros(shape))
    swung = swing_on_plane(routing, receiver, land, fixed, fields, 1.0,
                           scatter=even_scatter(window, 6100.0, 7))
    flat = swung.ravel()
    going = flat >= 0
    # Every edge still falls, so no cycle forms.
    assert np.all(routing.ravel()[flat[going]] < routing.ravel()[going])
    moved = (swung != receiver) & land & ~fixed
    assert 0.3 < moved.mean() < 0.8
    order = upstream_first(swung)[::-1]
    (drainage,) = accumulate_many([np.ones(shape)], swung, order, clamp=[False])
    foot = drainage[-1]
    assert foot.sum() == land.sum()
    # Down its own column each foot cell gathers its column; joined, a few
    # gather most of the plane.
    assert (foot >= 0.5 * shape[0]).sum() < 0.6 * shape[1]
    assert foot.max() >= 4 * shape[0]


def test_a_low_coast_gathers_its_water_to_a_few_mouths():
    # A coastal plain falling half a metre a kilometre to the sea: down its
    # columns every shore cell was a mouth carrying its own column's water.
    # Crossed as a flat along a shore is (continent_hydrology.low_coast), its
    # water reaches the sea by a few larger mouths, and all of it still does.
    import cv2
    from types import SimpleNamespace

    from world.continent_hydrology import (_breach, _receivers, accumulate_many, hollow_courses,
                                           low_coast, open_waters)
    from world.regional_refinement_hydrology import _downstream_order, priority_flood
    from world.regional_refinement_settings import _OFFSETS
    shape = (40, 120)
    rows, cols = np.indices(shape)
    cell = 6.65
    rng = np.random.default_rng(3)
    noise = cv2.GaussianBlur(rng.standard_normal(shape).astype(np.float32), (0, 0), 2)
    land = rows < 36
    z = np.where(land, 1.0 + (35 - rows) * cell * 0.5 + noise / np.abs(noise).max(), -20.0)
    seeds = land & (rows == 35)
    exits = np.zeros(shape, dtype=bool)
    filled, parent, flood_order = priority_flood(z, land, seeds)
    routing = _breach(z, land, filled, parent, seeds)
    steps = [np.full(shape, np.hypot(dy, dx) * cell) for dy, dx in _OFFSETS]
    drainable = np.zeros((len(_OFFSETS),) + shape, dtype=bool)
    for k, (dy, dx) in enumerate(_OFFSETS):
        drainable[k] = ~np.roll(np.roll(land, -dy, axis=0), -dx, axis=1)
    receiver = _receivers(routing, land, parent, exits, steps, np.zeros(shape), drainable)
    waters = open_waters(land, np.full(shape, -1))
    assert low_coast(receiver, land, routing, exits, waters, cell, 0.0).sum() > 0.3 * land.sum()
    window = SimpleNamespace(lat=10.0 - rows * 0.06, lon=20.0 + cols * 0.06, cell_km=cell,
                             row0=0, col0=0)
    moved, order = hollow_courses(window, 6100.0, 7, receiver, land, filled - z, routing, exits,
                                  None, waters=waters, sea_level=0.0)

    def mouths(down, ordering):
        (drainage,) = accumulate_many([land.astype(float)], down, ordering, clamp=[False])
        flat = down.ravel()
        into_sea = land.ravel() & (flat >= 0) & ~land.ravel()[np.maximum(flat, 0)]
        return drainage.ravel()[into_sea]

    before = mouths(receiver, _downstream_order(routing, flood_order))
    after = mouths(moved, order)
    assert after.sum() == before.sum() == land.sum()
    assert (before >= 30).sum() >= 100
    assert (after >= 30).sum() <= 0.25 * (before >= 30).sum()
    assert after.max() >= 10 * before.max()


def test_a_finer_region_step_holds_the_step_above_s_rivers_along_bends():
    # Held along the straight links between the step above's cell centres, a
    # river running nine of its cells on one diagonal ran ruled straight on
    # the finer step (continent_terrain.bent_links): each link now bends, the
    # course runs on unbroken from link to link, and stays near the links.
    from types import SimpleNamespace

    from world.continent_terrain import LINK_BEND_CELLS, bent_links
    n, f = 12, 8
    land = np.ones((n, n), dtype=bool)
    rivers = np.zeros((n, n), dtype=bool)
    receiver = np.full((n, n), -1, dtype=np.int64)
    for i in range(1, 10):
        rivers[i, i] = True
        receiver[i, i] = (i + 1) * n + (i + 1)
    crop = SimpleNamespace(
        fields={"land": land, "is_river": rivers, "drainage_km2": np.where(rivers, 1e4, 1.0),
                "channel_receiver": receiver},
        rows=np.arange(n), cols=np.arange(n), width=n,
        place=lambda window, r, c: ((np.asarray(r, float) + 0.5) * f,
                                    (np.asarray(c, float) + 0.5) * f),
        cell_area_km2=lambda: np.full(n, 1.0))
    window = SimpleNamespace(factor=f, row0=0, col0=0, cell_km=1.0,
                             frame=SimpleNamespace(y_max_km=0.0, x_min_km=0.0))
    links = bent_links(window, crop, 11)
    assert sorted(links) == [i * n + i for i in range(1, 10)]
    chain = [links[i * n + i] for i in range(1, 10)]
    for here, there in zip(chain[:-1], chain[1:]):
        assert np.allclose(here[-1], there[0])
    points = np.asarray([p for piece in chain for p in piece])
    # Laid on the fine cells the curve crosses, centre to centre: one cell's
    # step at a time.
    assert np.allclose(points % 1.0, 0.5)
    for piece in chain:
        step = np.abs(np.diff(np.asarray(piece), axis=0))
        assert step.max() <= 1.0 and (step.sum(axis=1) > 0).all()
    # Square to the diagonal, in the step above's cells: the bend, and half
    # a fine cell's diagonal for the cells it crosses.
    off = np.abs(points[:, 0] - points[:, 1]) / np.sqrt(2.0) / f
    assert off.max() <= LINK_BEND_CELLS + 0.5 * np.sqrt(2.0) / f + 1e-9
    assert off.max() >= 0.3 * LINK_BEND_CELLS
    assert bent_links(window, crop, 11) == links


def test_paving_an_existing_course_changes_saved_tile_receivers(tmp_path, small_tiles):
    world, grid, saved = _saved_world(tmp_path)
    gen.generate(str(world), 1, workers=1)
    cf = cn.frame_continent(str(world), 1)
    frame = cf.frame
    rows, cols = np.indices(frame.shape)
    lat, lon = frame.inverse_km(frame.x_min_km + (cols + .5) * frame.cell_km,
                                frame.y_max_km - (rows + .5) * frame.cell_km)
    row = np.clip(((90. - lat) * grid.h / 180.).astype(int), 0, grid.h - 1)
    col = ((lon + 180.) * grid.w / 360.).astype(int) % grid.w
    mask = np.zeros_like(saved["land"])
    mask[33:36, 9:11] = True
    paved = mask[row, col]
    names = ["land", "lake", "is_river", "flow_direction", "discharge_mean_m3s"]
    before = gen.generated_fields(str(world), 1, names)
    assert np.any(before["is_river"] & paved)
    np.savez_compressed(world / "world_data.npz", **saved, sealed_runoff_mask=mask)
    result = gen.generate(str(world), 1, workers=1)
    assert result["status"] == "generated"
    after = gen.generated_fields(str(world), 1, names)
    assert not np.any((after["is_river"] | after["lake"]) & paved)
    down = _receivers(after, frame.shape).ravel()
    sources = np.flatnonzero(after["land"].ravel() & ~paved.ravel() & (down >= 0))
    assert not paved.ravel()[down[sources]].any()
    assert after["is_river"].any() and after["discharge_mean_m3s"].max() > 0.
