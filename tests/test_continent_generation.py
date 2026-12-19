"""Continent maps at the Standard level: tiles generated from the world, kept,
resumed and deleted (docs/continent-maps.md, phase C2)."""

import hashlib
import json
import os
import time

import numpy as np
import pytest

from world import continent_generation as gen
from world import continent_tiles as ct
from world import continents as cn
from world.sphere import Grid

RADIUS = 6100.0


def test_tile_distance_is_the_same_across_simd_rounding_paths(monkeypatch):
    import cv2
    rows, cols = np.indices((32, 64))
    source = (rows == 4) & (cols == 11)
    expected = np.sqrt((rows - 4) ** 2 + (cols - 11) ** 2).astype(np.float32)
    # Model an x86 vector lane that returns an adjacent float for sqrt(2).
    adjacent = expected.copy()
    diagonal = (rows == 5) & (cols == 12)
    adjacent[diagonal] = np.nextafter(adjacent[diagonal], np.float32(np.inf))
    monkeypatch.setattr(cv2, "distanceTransform", lambda *args: adjacent)
    np.testing.assert_array_equal(ct.tile_distance_km(source, 1.25),
                                  expected.astype(float) * 1.25)
    assert np.isinf(ct.tile_distance_km(source & False, 1.25)).all()


@pytest.fixture
def small_tiles(monkeypatch):
    """48-cell tiles, so a small world's continent spans several of them."""
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    cn._ANALYSES.clear()
    yield
    cn._ANALYSES.clear()


def _saved_world(root, name="world_c2"):
    """A 144 x 72 world (139 km cells, 17 km fine cells at 8x): a hilly
    continent across the date line with a river, and an island off it."""
    grid = Grid(144, 72, RADIUS)
    rng = np.random.default_rng(7)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[24:44, 132:] = True
    land[24:44, :14] = True
    land[47, 6] = True
    rows, cols = np.indices(land.shape)
    hills = 300.0 + 900.0 * np.sin(rows / 3.0) * np.cos(cols / 4.0) ** 2
    elevation = np.where(land, hills + rng.normal(0, 60, land.shape), -2500.0)
    labels = cn.landmass_labels(grid, land)
    plate = np.where(cols < 70, 1, 2).astype(np.int16)
    boundary = np.zeros(land.shape, dtype=np.int8)
    boundary[:, 69:71] = 1
    drainage = np.where(land, 2000.0, 0.0)
    river = np.zeros(land.shape, dtype=bool)
    river[34, 1:13] = True
    drainage[34, 1:13] = np.linspace(20000, 90000, 12)
    receiver = np.full(land.shape, -1, dtype=np.int32)
    for c in range(1, 13):
        receiver[34, c] = 34 * grid.w + c + 1
    arrays = {
        "elevation": elevation.astype(np.float32), "land": land, "landmass_id": labels,
        "continental_crust": land, "plate_id": plate, "boundary_type": boundary,
        "realm": np.where(land, 0, -1).astype(np.int16),
        "drainage_km2": drainage.astype(np.float32), "is_river": river,
        "channel_receiver": receiver, "discharge_mean_m3s": (drainage / 100).astype(np.float32),
        "terrain_slope_m_m": np.full(land.shape, 0.01, dtype=np.float32),
        "surface_crust_age_myr": np.where(cols < 70, 900.0, 300.0).astype(np.float32),
        "bedrock_id": np.where(land, 3, 0).astype(np.int16),
        "physiographic_region": np.where(land, np.where(cols < 70, 0, 1), -1).astype(np.int16),
        "temp_annual": (14.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_warmest": (24.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "temp_coldest": (2.0 - 0.006 * np.maximum(elevation, 0.0)).astype(np.float32),
        "precip_annual": (600.0 + 300.0 * np.sin(cols / 5.0) ** 2).astype(np.float32),
        "wind_u": np.full(land.shape, 6.0, dtype=np.float32),
        "wind_v": np.zeros(land.shape, dtype=np.float32),
        "runoff_annual_mm": np.where(land, 150.0, 0.0).astype(np.float32),
    }
    world = root / name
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
    (world / "world.json").write_text(json.dumps({"id": name, "active_revision": "r0001"}))
    return world


def _hashes(world):
    """Every file of the world outside its continent maps, its render
    cache (where the World map's river courses the tiles read are kept,
    world/render_cache.py) and its kept answers (a continent's description,
    status and labels, world/kept_answers.py)."""
    from world.render_cache import DIRNAME as RENDER_CACHE
    from world.geosite_specs import CACHE_DIR as GEOSITE_CACHE
    from world.kept_answers import KEPT_DIR
    out = {}
    for base, _dirs, files in os.walk(world):
        for name in files:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, world)
            if relative.split(os.sep)[0] in (cn.CACHE_DIR, RENDER_CACHE, GEOSITE_CACHE, KEPT_DIR):
                continue
            with open(path, "rb") as handle:
                out[relative] = hashlib.sha256(handle.read()).hexdigest()
    return out


def _owner(world, number):
    """Which tile stores each cell of the Standard frame (-1: none)."""
    cf = cn.frame_continent(str(world), number)
    owner = np.full(cf.frame.shape, -1)
    for k, tile in enumerate(cf.tiles):
        arrays = gen.read_tile(gen.tile_path(str(world), number, tile["id"]))
        r0, r1, c0, c1, _f = (int(v) for v in arrays["window"])
        rr0, cc0 = max(r0, 0), max(c0, 0)
        rr1, cc1 = min(r1, cf.frame.h), min(c1, cf.frame.w)
        part = arrays["owned"][rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
        region = owner[rr0:rr1, cc0:cc1]
        assert not (part & (region >= 0)).any(), "two tiles store one cell"
        region[part] = k
    return cf, owner


def test_the_noise_is_the_continents_and_agrees_in_any_window():
    y = 1000.0 - (np.arange(200) + 0.5) * 7.0
    x = -500.0 + (np.arange(240) + 0.5) * 7.0
    whole = ct.coordinate_fbm(5, y, x, 56.0, 5, 0.72)
    part = ct.coordinate_fbm(5, y[37:150], x[90:211], 56.0, 5, 0.72)
    assert np.array_equal(whole[37:150, 90:211], part)
    assert abs(float(whole.mean())) < 0.25 and 0.2 < float(whole.std()) < 1.0
    assert not np.array_equal(whole, ct.coordinate_fbm(6, y, x, 56.0, 5, 0.72))


@pytest.mark.parametrize("latitude,longitude", [(0, 179), (88, -179)])
def test_crop_samples_match_the_full_tile_at_its_edges(latitude, longitude):
    from world.frames import LAEAFrame

    frame = LAEAFrame(latitude, longitude, 300.0, 117, 101, RADIUS)
    tile = {"halo": [0, 101, 0, 117]}
    window = ct.TileWindow(frame, 8, tile, 2 * RADIUS)
    sampled_lat, sampled_lon = window.sample_points(step=9)
    assert "_fine_grid" not in vars(window)
    rows = np.unique(np.r_[np.arange(0, window.shape[0], 9), window.shape[0] - 1])
    cols = np.unique(np.r_[np.arange(0, window.shape[1], 9), window.shape[1] - 1])
    np.testing.assert_array_equal(sampled_lat, window.lat[np.ix_(rows, cols)])
    np.testing.assert_array_equal(sampled_lon, window.lon[np.ix_(rows, cols)])
    assert not window.reached.all()


def test_tile_archives_are_the_same_bytes_and_load(tmp_path):
    arrays = {"elevation": np.arange(12, dtype=np.float32).reshape(3, 4),
              "land": np.eye(3, 4, dtype=bool)}
    first = gen.write_archive(str(tmp_path / "a.npz"), arrays)
    time.sleep(1.1)
    second = gen.write_archive(str(tmp_path / "b.npz"), dict(reversed(list(arrays.items()))))
    assert first == second
    assert (tmp_path / "a.npz").read_bytes() == (tmp_path / "b.npz").read_bytes()
    loaded = gen.read_tile(str(tmp_path / "a.npz"))
    assert np.array_equal(loaded["elevation"], arrays["elevation"])
    assert loaded["land"].dtype == np.bool_
    selected = gen.read_tile(str(tmp_path / "a.npz"), iter(["land"]))
    assert list(selected) == ["land"]


def test_a_continent_is_generated_faithful_to_its_world_and_leaves_the_world_alone(
        tmp_path, small_tiles):
    world = _saved_world(tmp_path)
    before = _hashes(world)
    record = gen.generate(str(world), 1, workers=1)
    assert record["status"] == "generated"
    assert record["generation"]["algorithm"] == gen.TERRAIN_ALGORITHM
    tiles = record["levels"]["standard"]["tiles"]
    assert len(tiles) > 3
    for tile in tiles:
        assert tile["digest"] == gen.file_digest(gen.tile_path(str(world), 1, tile["id"]))
    assert cn.continent_record(str(world), 1)["status"] == "generated"
    cf, owner = _owner(world, 1)
    # Every cell on the continent's land is stored by exactly one tile.
    fields = gen.generated_fields(str(world), 1, ["elevation", "land", "plate_id",
                                                 "physiographic_region", "bedrock_id"])
    grid = Grid(144, 72, RADIUS)
    lat, lon = np.nan_to_num(cf.frame.lat_deg), np.nan_to_num(cf.frame.lon_deg)
    crop = ct.WorldCrop(grid.h, grid.w, RADIUS, 0, grid.h, 0, grid.w, {})
    row, col = crop.cell_of(lat, lon)
    cell = row * grid.w + col
    with np.load(world / "world_data.npz") as saved:
        world_z = saved["elevation"].astype(float).ravel()
        world_land = saved["land"].ravel()
        labels = saved["landmass_id"].ravel()
    on_continent = labels[cell] == 1
    assert (owner[on_continent] >= 0).all()
    # Rule 1: each world cell of the continent keeps its mean height.
    stored = owner >= 0
    n = grid.w * grid.h
    count = np.bincount(cell[stored], minlength=n)
    total = np.bincount(cell[stored], weights=fields["elevation"][stored], minlength=n)
    whole = (labels == 1) & (count == np.bincount(cell.ravel(), minlength=n)) & (count > 0)
    assert whole.sum() > 100
    # A land cell the tile's coast took sea into counts that sea at a
    # coast's depth (continent_terrain.moved_world_means): its mean falls,
    # never rises, and its land stands nearer the world's height (held to
    # the world's mean, it stood about twice as high: median +103% here).
    fine_sea = np.bincount(cell[stored], weights=(~fields["land"][stored]).astype(float),
                           minlength=n)
    moved = whole & world_land & (fine_sea > 0)
    kept = whole & ~moved
    assert kept.sum() > 100
    assert np.abs(total[kept] / count[kept] - world_z[kept]).max() < 0.01
    assert (total[moved] / count[moved] <= world_z[moved] + 0.01).all()
    fine_land = stored & fields["land"]
    land_total = np.bincount(cell[fine_land], weights=fields["elevation"][fine_land], minlength=n)
    land_part = land_total[moved] / np.maximum(count[moved] - fine_sea[moved], 1)
    assert np.median(np.abs(land_part - world_z[moved]) / np.maximum(world_z[moved], 1.0)) < 0.5
    # Rule 2: at the world's cells the fine land is the world's land.
    share = np.bincount(cell[stored], weights=fields["land"][stored].astype(float), minlength=n)
    assert np.array_equal(share[whole] / count[whole] > 0.5, world_land[whole])
    # Rule 1 for the climate (phase C3): the year's and the extremes'
    # temperature to 0.05 °C, the rain and the runoff to 1%.
    climate = gen.generated_fields(str(world), 1, ["temp_annual", "temp_warmest", "temp_coldest",
                                                  "precip_annual", "runoff_annual_mm",
                                                  "season_midsummer_temperature", "aridity"])
    with np.load(world / "world_data.npz") as saved:
        for name in ("temp_annual", "temp_warmest", "temp_coldest"):
            mean = np.bincount(cell[stored], weights=climate[name][stored], minlength=n) / \
                np.maximum(count, 1)
            assert np.abs(mean[whole] - saved[name].ravel()[whole]).max() < 0.05, name
        mean = np.bincount(cell[stored], weights=climate["precip_annual"][stored],
                           minlength=n) / np.maximum(count, 1)
        world_value = saved["precip_annual"].ravel()[whole].astype(float)
        assert np.all(np.abs(mean[whole] - world_value) <= 0.01 * world_value + 1e-3)
        # The runoff is a depth over the land: kept as the mean of a world
        # land cell's fine land (docs/scientific-evidence/region-audit-2026-10-29).
        fine_land = stored & fields["land"]
        land_count = np.bincount(cell[fine_land], minlength=n)
        mean = np.bincount(cell[fine_land], weights=climate["runoff_annual_mm"][fine_land],
                           minlength=n) / np.maximum(land_count, 1)
        held = whole & world_land & (land_count > 0)
        world_value = saved["runoff_annual_mm"].ravel()[held].astype(float)
        kept = np.abs(mean[held] - world_value) <= 0.01 * world_value + 1e-3
        assert kept.mean() > 0.95
        # The rest are held up by their fine land's rain less its potential
        # evaporation (a coastal cell's land is drier of demand than the
        # world cell): never below the world's runoff here.
        assert np.all(mean[held][~kept] > world_value[~kept])
        assert np.all(climate["runoff_annual_mm"][fine_land]
                      <= climate["precip_annual"][fine_land] + 1e-3)
    # Higher ground is colder within a world cell, and the warm season warmer.
    inland = stored & fields["land"]
    assert np.corrcoef(fields["elevation"][inland], climate["temp_annual"][inland])[0, 1] < -0.5
    assert np.all(climate["season_midsummer_temperature"][inland]
                  >= climate["temp_annual"][inland] - 1e-3)
    assert np.isfinite(climate["aridity"][inland]).all()
    # Rule 6: the fine relief carries detail a plain resampling has not.
    z = fields["elevation"].astype(float)
    inland = stored & fields["land"]
    assert np.std(np.diff(z, axis=1)[inland[:, 1:] & inland[:, :-1]]) > 5.0
    # Geology lands on the fine cells: two plates, regions kept by number.
    assert set(np.unique(fields["plate_id"][stored & on_continent])) <= {1, 2}
    regions = set(np.unique(fields["physiographic_region"][inland]).tolist())
    assert regions <= {-1, 0, 1} and {0, 1} <= regions
    # A continent read through its field source is the same fields.
    from world.field_source import ContinentFieldSource, WorldFieldSource
    source = ContinentFieldSource(WorldFieldSource(str(world)), 1)
    assert "elevation" in source.available()
    read = source.fields(["elevation"])
    assert read.frame.same_grid(cf.frame)
    assert np.array_equal(read["elevation"], fields["elevation"])
    # Generating again finds every tile built and touches none of them.
    stamps = {t["id"]: os.stat(gen.tile_path(str(world), 1, t["id"])).st_mtime_ns for t in tiles}
    again = gen.generate(str(world), 1, workers=1)
    assert [t["digest"] for t in again["levels"]["standard"]["tiles"]] == [t["digest"] for t in tiles]
    assert stamps == {t["id"]: os.stat(gen.tile_path(str(world), 1, t["id"])).st_mtime_ns
                      for t in tiles}
    # Delete moves the map to the continents' Trash; the record starts afresh.
    moved = gen.delete(str(world), 1)
    assert moved["moved_to"].startswith(os.path.join(cn.CACHE_DIR, gen.TRASH_DIR))
    assert os.path.isfile(world / moved["moved_to"] / "standard" / f"{tiles[0]['id']}.npz")
    assert cn.continent_record(str(world), 1)["status"] == "not_generated"
    # Rule 8: no file of the world's own changed.
    assert _hashes(world) == before
    # A week later the Trash clears itself on the next delete.
    later = gen.delete(str(world), 1, now=time.time() + 8 * 86400)
    assert later["cleared"] and not os.listdir(world / cn.CACHE_DIR / gen.TRASH_DIR)


def test_tiles_are_the_same_bytes_in_any_order_and_on_any_workers(tmp_path, small_tiles,
                                                                   monkeypatch):
    world = _saved_world(tmp_path)
    record = gen.generate(str(world), 1, workers=1)
    digests = [t["digest"] for t in record["levels"]["standard"]["tiles"]]
    analysis = cn.analyse(str(world))
    continent = cn._find(analysis, 1)
    inputs = gen._world_inputs(str(world), analysis, continent)
    inputs["seed"] = record["generation"]["seed"]
    cf = continent["frames"]["standard"]
    tasks = gen._tasks(str(world), 1, cf, inputs, record["generation"]["scales"], "build",
                       cf.tiles)
    backwards = {}
    for task in reversed(tasks):
        task["path"] = str(tmp_path / "reversed" / f"{task['tile']['id']}.npz")
        backwards[task["tile"]["id"]] = gen.run_tile(task)["digest"]
    assert [backwards[t["id"]] for t in cf.tiles] == digests
    # Two worker processes build the same bytes.
    import shutil
    shutil.rmtree(gen.continent_dir(str(world), 1))
    # One set of worker processes for every phase (GPU1, 6 Dec 2026): a
    # pool a phase spent 4.9 of 11 s starting and winding down.
    import concurrent.futures
    pools = []

    class Counted(concurrent.futures.ProcessPoolExecutor):
        def __init__(self, *args, **kwargs):
            pools.append(kwargs.get("max_workers"))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", Counted)
    pooled = gen.generate(str(world), 1, workers=2)
    assert [t["digest"] for t in pooled["levels"]["standard"]["tiles"]] == digests
    assert pools == [2]


def test_a_tile_cleared_while_the_open_map_reads_it_is_not_a_conflict(tmp_path, small_tiles,
                                                                       monkeypatch):
    """A build that frames the land afresh clears the old tiles while the
    open map still reads them: one gone between the read's look and its
    load answered 409 (FileNotFoundError) and the browser logged it. The
    world stands in for it, as for a tile never built; a continent not
    generated still answers 409."""
    from studio_routes.continent_reads import get_continent_map, get_continent_tile
    world = _saved_world(tmp_path)
    query = {"number": ["1"]}
    assert get_continent_map("w", str(world), query, {}).status == 409
    gen.generate(str(world), 1, workers=1)
    names = ["elevation", "land"]
    first = cn.map_frame(str(world), 1).tiles[0]["id"]
    os.remove(gen.tile_path(str(world), 1, first))
    expected = gen.generated_fields(str(world), 1, names)
    # Every archive was there when looked for; the first is gone at its load.
    monkeypatch.setattr(gen.os.path, "isfile", lambda _path: True)
    raced = gen.generated_fields(str(world), 1, names)
    assert all(np.array_equal(raced[name], expected[name]) for name in names)
    tile = get_continent_tile("w", str(world), {**query, "view": ["relief"], "level": ["0"],
                                                "x": ["0"], "y": ["0"]}, {})
    assert getattr(tile, "status", 200) == 200 and tile.body[:4] == b"\x89PNG"


def test_a_stopped_generation_keeps_its_tiles_and_carries_on(tmp_path, small_tiles):
    world = _saved_world(tmp_path)
    built = []

    def stop():
        return len(built) >= 2

    def progress(_fraction, label):
        if label.startswith("Building"):
            built.append(label)

    with pytest.raises(gen.GenerationStopped):
        gen.generate(str(world), 1, workers=1, stop=stop, progress=progress)
    partial = cn.continent_record(str(world), 1)
    assert partial["status"] == "partial"
    done = [t for t in partial["levels"]["standard"]["tiles"] if t.get("digest")]
    assert len(done) == 2
    stamps = {t["id"]: os.stat(gen.tile_path(str(world), 1, t["id"])).st_mtime_ns for t in done}
    record = gen.generate(str(world), 1, workers=1)
    assert record["status"] == "generated"
    assert all(t.get("digest") for t in record["levels"]["standard"]["tiles"])
    assert stamps == {t["id"]: os.stat(gen.tile_path(str(world), 1, t["id"])).st_mtime_ns
                      for t in done}


def test_the_routes_generate_through_a_job_and_delete_to_the_trash(tmp_path, small_tiles):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.library import dispatch_library_route
    from world.jobs import JobRegistry, MemoryGate
    world = _saved_world(tmp_path)
    before = _hashes(world)
    registry = JobRegistry("continents-test", gate=MemoryGate())
    context = {"launch": registry.launch}

    def post(path, body=None):
        return dispatch_job_route(path, body=body or {}, worlds_root=str(tmp_path),
                                  context=context)

    assert post("/api/worlds/world_c2/continents/9/generate").status == 404
    assert post("/api/worlds/world_c2/continents/L1/generate").status == 404
    assert post("/api/worlds/world_c2/continents/1/generate", {"level": "fine"}).status == 400
    started = post("/api/worlds/world_c2/continents/1/generate")
    assert started.status == 200 and started.body["continent"] == 1
    deadline = time.time() + 300
    while registry.jobs["world_c2"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    job = registry.jobs["world_c2"]
    assert job["status"] == "completed", job.get("error")
    assert job["kind"] == "continent_map" and job["outputs"]["status"] == "generated"
    assert post("/api/worlds/world_c2/continents/1/generate").body["status"] == "ready"
    assert cn.continent_record(str(world), 1)["status"] == "generated"

    def delete(path):
        return dispatch_library_route("DELETE", path, query={}, worlds_root=str(tmp_path))

    assert delete("/api/worlds/world_c2/continents/7").status == 404
    gone = delete("/api/worlds/world_c2/continents/1")
    assert gone.status == 200 and gone.body["moved_to"]
    assert cn.continent_record(str(world), 1)["status"] == "not_generated"
    assert _hashes(world) == before


def test_the_open_seas_means_ease_within_their_bound_and_nothing_else_moves():
    """docs/scientific-evidence/seabed-2026-10-30: out in the open sea the
    world's cells' means are eased between them, at most the cap either way
    and never shallower than a shelf; coasts, shelves and land keep theirs,
    and their fine ground to the bit."""
    from world import continent_terrain as terrain
    from world.frames import LAEAFrame
    grid = Grid(360, 180, RADIUS)
    elevation = np.full((grid.h, grid.w), -4000.0)
    land = np.zeros(elevation.shape, dtype=bool)
    land[84:87, 178:182] = True
    elevation[land] = 300.0
    elevation[87, 180] = -150.0          # a shelf beside the coast
    elevation[95, 175] = -600.0          # a lone rise on the abyss
    elevation[95, 0] = -600.0            # one across the date line
    ease = terrain.sea_floor_ease(elevation, land)
    opened = terrain.open_sea(elevation, land)
    assert not opened[82:89, 176:184].any() and not opened[87, 180]
    assert np.all(ease[~opened] == 0.0)
    assert np.abs(ease).max() <= terrain.SEA_FLOOR_EASE_CAP_M + 1e-3
    assert np.all((elevation + ease)[opened] <= -terrain.OPEN_SEA_DEPTH_M + 1e-3)
    # The lone rises sink by the cap, their neighbours rise a little, the
    # flat floor far from them stays: the eased floor is the world's, smoothed.
    for col in (175, 0):
        assert ease[95, col] == pytest.approx(-terrain.SEA_FLOOR_EASE_CAP_M)
        assert ease[95, (col + 1) % grid.w] > 0.0 and ease[95, col - 1] > 0.0
    assert ease[95, 0] == pytest.approx(ease[95, 175])
    assert ease[120, 100] == 0.0
    # On a tile's fine cells only the eased world cells move, each by its ease.
    frame = LAEAFrame(-4.0, -3.0, 12.0, 120, 100, RADIUS)
    tile = {"id": "0-0", "row": 0, "col": 0, "core": [0, 100, 0, 120],
            "halo": [0, 100, 0, 120]}
    window = ct.TileWindow(frame, 8, tile, reach_km=1.0e6, margin_blocks=0)
    crop = ct.WorldCrop(grid.h, grid.w, RADIUS, 0, grid.h, 0, grid.w,
                        {"elevation": elevation, "land": land})
    fy, fx = crop.local(window.lat, window.lon)
    z = crop.bilinear(np.minimum(elevation, -1.0), fy, fx)
    high = np.full(z.shape, -terrain.SHORE_MARGIN_M)
    out = terrain.ease_open_sea(z, window, crop, ease, high)
    row, col = crop.cell_of(window.lat, window.lon)
    moved = ease[row, col] != 0.0
    assert moved.any() and (~moved).any()
    assert np.array_equal(out[~moved], z[~moved])
    cell = (row * grid.w + col)[moved]
    shift = np.bincount(cell, weights=(out - z)[moved]) / np.maximum(np.bincount(cell), 1)
    seen = np.unique(cell)
    assert np.allclose(shift[seen], ease.ravel()[seen], atol=1e-6)
    assert np.all(out <= -terrain.SHORE_MARGIN_M)
    # The change fades out towards the cells kept exactly: no step there.
    beside = moved & ~np.pad(moved, 1, mode="edge")[1:-1, 2:]
    assert np.abs((out - z)[beside]).max() < 0.25 * terrain.SEA_FLOOR_EASE_CAP_M


def _trench_world():
    """A 10 km deep trench of world cells across an abyss at -4 km, and a
    tile over it: the trench's ground as the tiles hold it before the means
    go back (the world read between its cells, plus detail as deep as the
    tiles draw it beside a trench)."""
    from world import continent_terrain as terrain
    from world.frames import LAEAFrame
    grid = Grid(360, 180, RADIUS)
    elevation = np.full((grid.h, grid.w), -4000.0)
    elevation[90:92, 170:190] = -10000.0
    land = np.zeros(elevation.shape, dtype=bool)
    frame = LAEAFrame(-1.0, 0.0, 12.0, 120, 120, RADIUS)
    tile = {"id": "0-0", "row": 0, "col": 0, "core": [0, 120, 0, 120],
            "halo": [0, 120, 0, 120]}
    window = ct.TileWindow(frame, 8, tile, reach_km=1.0e6, margin_blocks=0)
    crop = ct.WorldCrop(grid.h, grid.w, RADIUS, 0, grid.h, 0, grid.w,
                        {"elevation": elevation, "land": land,
                         terrain.SEA_FLOOR_BOUND_FIELD: terrain.sea_floor_bound(elevation)})
    fy, fx = crop.local(window.lat, window.lon)
    # Detail scaled by the local relief, as the tiles draw it.
    relief = crop.bilinear(crop.neighbourhood(elevation, np.max)
                           - crop.neighbourhood(elevation, np.min), fy, fx)
    rng = np.random.default_rng(3)
    z = np.minimum(crop.bilinear(elevation, fy, fx), -1.0) \
        + rng.normal(0.0, 1.0, fy.shape) * 0.25 * relief
    high = np.full(z.shape, -terrain.SHORE_MARGIN_M)
    return terrain, elevation, window, crop, z, np.full(z.shape, -np.inf), high


def test_a_trench_on_a_tile_is_no_deeper_than_the_world_cells_over_it():
    """docs/scientific-evidence/trench-depth-2026-11-06: the world's means put
    back between a trench's cells and its shallower neighbours, with the
    detail on them, drew trenches kilometres deeper than any world cell. The
    sea floor stays within the margin of the deepest world cell round it,
    and every world cell keeps its mean."""
    terrain, elevation, window, crop, z, low, high = _trench_world()
    target = elevation
    unbound = terrain.keep_world_means(z, window, crop, target, low, high, iterations=24)
    assert unbound.min() < -10000.0 - 2000.0
    floor = terrain.tile_floor(window, crop)
    out = terrain.keep_world_means(z, window, crop, target, low, high, iterations=24,
                                   floor=floor)
    row, col = crop.cell_of(window.lat, window.lon)
    assert np.all(out >= floor - 1e-6)
    assert out.min() >= -10000.0 - terrain.SEA_FLOOR_MARGIN_M - terrain.SEA_FLOOR_LIFT_CAP_M - 1e-6
    cell = (row * crop.width + col).ravel()
    seen = np.unique(cell)
    means = np.bincount(cell, weights=out.ravel()) / np.maximum(np.bincount(cell), 1)
    assert np.allclose(means[seen], elevation.ravel()[seen], atol=1e-6)
    # The trench keeps its depth, and the change fades within a few world
    # cells of it: the abyss beyond is the ground it was without a floor.
    assert out.min() < -10000.0
    away = np.minimum(np.abs(row - 90), np.abs(row - 91)) >= 5
    assert away.mean() > 0.2
    assert np.abs(out - unbound)[away].max() < 5.0


def test_a_coastal_cell_whose_sea_must_sink_past_the_floor_keeps_its_mean_and_coast():
    """A world sea cell nearly half land whose sea must lie twice its depth
    to hold its mean lowers its floor for itself: its mean is kept exactly
    and its land stays land (no correction spills onto it)."""
    from world.regional_refinement_geometry import conserve_by_room
    rng = np.random.default_rng(5)
    n = 64
    land = np.zeros(n, dtype=bool)
    land[:30] = True
    z = np.where(land, rng.uniform(5.0, 50.0, n), rng.uniform(-300.0, -100.0, n))
    low = np.where(land, 0.5, -np.inf)
    high = np.where(land, np.inf, -0.5)
    floor = np.full(n, -2300.0)
    block = np.zeros(n, dtype=np.int64)
    goal = np.array([-2000.0])
    out = conserve_by_room(z, block, goal, low, high, lambda v: np.full(n, v[0]),
                           floor=floor)
    assert out.mean() == pytest.approx(-2000.0, abs=1e-6)
    assert np.all(out[land] > 0.5) and np.all(out[~land] < -0.5)
    assert np.corrcoef(z[~land], out[~land])[0, 1] > 0.5


def test_held_cells_move_where_the_rest_would_sink_past_the_floor():
    """A block whose free sea would have to sink past the floor to keep its
    mean while its held cells keep theirs lets them go."""
    from world.regional_refinement_geometry import release_pinned
    n = 100
    z = np.full(n, -7000.0)
    fixed = np.zeros(n, dtype=bool)
    fixed[:20] = True
    block = np.zeros(n, dtype=np.int64)
    low = np.full(n, -np.inf)
    high = np.full(n, -0.5)
    goal = np.array([-10900.0])
    assert np.array_equal(release_pinned(z, block, goal, low, high, fixed), fixed)
    assert not release_pinned(z, block, goal, low, high, fixed,
                              floor=np.full(n, -11200.0)).any()
    # With room above the floor they hold.
    assert np.array_equal(release_pinned(z, block, goal, low, high, fixed,
                                         floor=np.full(n, -13000.0)), fixed)


def test_the_sea_floor_bound_is_the_deepest_cell_round_each_less_the_margin():
    from world import continent_terrain as terrain
    elevation = np.full((6, 8), -3000.0)
    elevation[2, 0] = -9000.0
    bound = terrain.sea_floor_bound(elevation)
    # A pit six kilometres under its neighbours takes the whole widening.
    deep = -9000.0 - terrain.SEA_FLOOR_MARGIN_M - terrain.SEA_FLOOR_LIFT_CAP_M
    # Columns wrap: the cell's neighbours across the date line see it.
    for r, c in ((1, 7), (2, 7), (3, 1), (2, 0)):
        assert bound[r, c] == pytest.approx(deep)
    assert bound[2, 2] == pytest.approx(-3000.0 - terrain.SEA_FLOOR_MARGIN_M)
    assert bound[5, 4] == pytest.approx(-3000.0 - terrain.SEA_FLOOR_MARGIN_M)


def test_the_margin_widens_under_a_cell_its_neighbours_stand_above():
    """trench-depth-2026-11-06, the shelf's edge as steps: a deep cell
    beside a shelf may sink by its lift (the shelf's pull on its mean read
    between cells) times the share, flat ground and the shelf keep the
    margin, and no cell goes past the cap."""
    from world import continent_terrain as terrain
    elevation = np.full((7, 10), -1500.0)
    elevation[:, :3] = -200.0
    elevation[:, 9] = 500.0
    margin = terrain.sea_floor_margin(elevation)
    # One side neighbour and two corners 1.3 km up: 8/64 of it.
    assert margin[3, 3] == pytest.approx(terrain.SEA_FLOOR_MARGIN_M
                                         + terrain.SEA_FLOOR_LIFT_SHARE * 8.0 / 64.0 * 1300.0)
    assert margin[3, 5] == pytest.approx(terrain.SEA_FLOOR_MARGIN_M)
    assert margin[3, 1] == pytest.approx(terrain.SEA_FLOOR_MARGIN_M)
    # Land beside the sea pulls as the sea's level, not its own height.
    assert margin[3, 8] == pytest.approx(terrain.SEA_FLOOR_MARGIN_M
                                         + terrain.SEA_FLOOR_LIFT_SHARE * 8.0 / 64.0 * 1500.0)
    # The shelf's bound reaches down to the deep cell's widened floor.
    bound = terrain.sea_floor_bound(elevation)
    assert bound[3, 2] == pytest.approx(-1500.0 - margin[3, 3])
    # No cell's margin passes the cap.
    elevation[3, 5] = -9000.0
    assert terrain.sea_floor_margin(elevation)[3, 5] == pytest.approx(
        terrain.SEA_FLOOR_MARGIN_M + terrain.SEA_FLOOR_LIFT_CAP_M)


def test_a_finer_region_step_reads_the_worlds_floor_between_its_cells():
    """Every step keeps the world's bound, read smoothly, not the step
    above's: a finer step's floor is the world's at its parent blocks."""
    from world import continent_terrain as terrain
    from world import region_steps as rs
    assert terrain.SEA_FLOOR_BOUND_FIELD in rs.world_names("procedural")
    assert terrain.SEA_FLOOR_BOUND_FIELD in rs.world_names("simulated")
    _t, elevation, window, crop, _z, _low, _high = _trench_world()
    read = rs._world_fields(crop, window.coarse_lat, window.coarse_lon)
    fy, fx = crop.local(window.coarse_lat, window.coarse_lon)
    expected = crop.bilinear(crop.fields[terrain.SEA_FLOOR_BOUND_FIELD], fy, fx)
    assert np.allclose(read[terrain.SEA_FLOOR_BOUND_FIELD], expected)


def _continent_coast_deviation(world, number, corners):
    """The continent map's drawn coast against a drawn rectangle: the coast
    tiles' lines at the deepest level, (max, mean) km from its edge."""
    from world import continent_views as cv
    from world.crisp_coasts import signed_distance_km
    frame = cn.frame_continent(str(world), number).frame
    lat = np.nan_to_num(frame.lat_deg)
    lon = (np.nan_to_num(frame.lon_deg) - frame.lon0 + 180.0) % 360.0 - 180.0 + frame.lon0
    shape = {"corners": np.asarray(corners, dtype=float), "land": True}
    level = cv.pyramid(frame.w, frame.h)["max_level"]
    first = cv.tile_window(frame.w, frame.h, level, 0, 0)
    found = []
    for ty in range(first["rows"]):
        for tx in range(first["columns"]):
            window = cv.tile_window(frame.w, frame.h, level, tx, ty)
            for path in json.loads(cv.render_geography(str(world), number, level, tx, ty))["paths"]:
                points = np.array([[float(v) for v in token[1:].split(",")]
                                   for token in path["d"].split()])
                r = window["y0"] + points[:, 1] / window["scale"]
                c = window["x0"] + points[:, 0] / window["scale"]
                r0 = np.clip(np.floor(r).astype(int), 0, lat.shape[0] - 2)
                c0 = np.clip(np.floor(c).astype(int), 0, lat.shape[1] - 2)
                fr, fc = r - r0, c - c0

                def at(f):
                    return ((f[r0, c0] * (1 - fc) + f[r0, c0 + 1] * fc) * (1 - fr)
                            + (f[r0 + 1, c0] * (1 - fc) + f[r0 + 1, c0 + 1] * fc) * fr)
                distance = np.abs(signed_distance_km(at(lat), at(lon), shape, RADIUS, 1.0e5))
                if np.nanmin(distance) < 50.0:
                    found.append(distance)
    found = np.concatenate(found)
    return float(found.max()), float(found.mean())


def test_a_crisp_island_edge_is_the_continent_maps_coast(tmp_path, small_tiles):
    """The synthetic continent is a rectangle of world cells; drawn as a
    crisp island over exactly those cells (world/crisp_coasts.py), its
    continent map's coast is the drawn rectangle -- straight, sharp at the
    corners, across the date line -- where without it the coast wanders
    within the world's cells."""
    corners = [(30.0, 150.0), (30.0, 215.0), (-20.0, 215.0), (-20.0, 150.0)]
    plain = _saved_world(tmp_path, "world_plain")
    gen.generate(str(plain), 1, workers=1)
    natural = _continent_coast_deviation(plain, 1, corners)
    crisp = _saved_world(tmp_path, "world_crisp")
    record = {"id": "edit_crisp_continent", "mode": "island", "shape": "polygon", "crisp": True,
              "delta_m": 900, "lat": 5.0, "lon": -177.5, "radius_km": 3500.0,
              "polygon": [{"lat": lat, "lon": (lon + 180.0) % 360.0 - 180.0}
                          for lat, lon in corners]}
    (crisp / "overrides.json").write_text(json.dumps({"elevation_nudges": [record]}))
    from world.crisp_coasts import task_edges
    with np.load(crisp / "world_data.npz") as saved:
        edges = task_edges(str(crisp), saved["land"])
    assert edges["shapes"][0]["off"] == []
    gen.generate(str(crisp), 1, workers=1)
    worst, mean = _continent_coast_deviation(crisp, 1, corners)
    frame = cn.frame_continent(str(crisp), 1).frame
    assert worst < 0.02 * frame.cell_km and mean < 0.005 * frame.cell_km, (worst, mean)
    assert natural[1] > 10 * mean, natural
    # The tiles' ground holds the edge as land and sea, with no coast form.
    from world.crisp_coasts import signed_distance_km
    fields = gen.generated_fields(str(crisp), 1, ["land", "coast_kind"])
    signed = signed_distance_km(np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg),
                                {"corners": np.asarray(corners), "land": True}, RADIUS,
                                np.pi * RADIUS / 72)
    _cf, owner = _owner(crisp, 1)
    band = np.isfinite(signed) & (owner >= 0)
    assert band.sum() > 100
    assert np.array_equal(fields["land"][band], signed[band] > 0.0)
    assert not np.any(fields["coast_kind"][band])


def test_a_continents_tiles_hold_the_world_maps_drawn_courses(tmp_path, small_tiles,
                                                              monkeypatch):
    # A continent's tiles carry the World map's drawn courses round their
    # crop, as a region's first step does, so its rivers are held along them
    # (continent_terrain.tile_boundary ``fixed``); the surface reads none.
    from world import upsample
    world = _saved_world(tmp_path)
    # The World map's course of the river along row 34, swinging off its row.
    x = np.linspace(1.5, 12.5, 45)
    reach = {"path": np.arange(1, 13) + 34 * 144,
             "geometry_xy": np.column_stack((x, 34.5 + 0.3 * np.sin(x))),
             "path_drainage_km2": np.linspace(20000, 90000, 12)}
    monkeypatch.setattr(upsample, "saved_river_reaches", lambda *_a, **_k: [reach])
    analysis = cn.analyse(str(world))
    continent = cn._find(analysis, 1)
    cf = continent["frames"][gen.LEVEL]
    inputs = gen._world_inputs(str(world), analysis, continent)
    inputs["seed"] = 1
    assert inputs["courses"]["starts"]
    built = gen._tasks(str(world), 1, cf, inputs, {"relief_m": 500.0}, "build", cf.tiles)
    held = [task for task in built if task.get("courses")]
    assert held, "no tile holds the river's course"
    for task in held:
        rows = np.asarray(task["courses"]["rows"])
        assert np.abs(rows - 34.0).min() < 1.0
        assert task["courses"]["covered"]
    surface = gen._tasks(str(world), 1, cf, inputs, {"relief_m": 500.0}, "surface", cf.tiles)
    assert not any("courses" in task for task in surface)
