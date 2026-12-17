"""Sculpting both ways (docs/continent-maps.md, C9): a stroke painted on a
continent folds back into the world as its mean over each world cell, the
continent keeps its fine shape on the tiles it reaches, edits apply in the
order they were made, and taking an edit away gives both maps their bytes
back."""

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from test_continent_generation import _saved_world, small_tiles  # noqa: F401 (fixture)
from world import continent_generation as gen
from world import continent_sculpt as cs
from world import continent_tiles as ct
from world import continents as cn
from world.sphere import Grid

RADIUS = 6100.0


@pytest.mark.skipif(not shutil.which("node"), reason="node is required to exercise browser modules")
def test_a_sculpt_rebuild_completes_on_its_reopened_home_region():
    script = r"""
const fs = require('node:fs');
const assert = require('node:assert/strict');
const [sculptFile, mapsFile] = process.argv.slice(1);
const sculpt = fs.readFileSync(sculptFile, 'utf8');
const maps = fs.readFileSync(mapsFile, 'utf8');
function sections(source, first, last) {
  const start = source.indexOf(first);
  const end = source.indexOf(last, start + first.length);
  assert.ok(start >= 0 && end > start);
  return source.slice(start, end);
}
const scenario = new Function('mode', `
  return (async () => {
    const old = {home: true, worldId: 'world', region: 'home', level: 'standard'};
    const other = {...old, home: false, region: 'another'};
    const state = {activeWorldId: 'world'};
    const world = {id: 'world', region_world: {region: 'home', level: 'standard',
      status: 'rebuild_needed', built: false}};
    const build = {kind: 'region_map'};
    const events = [];
    let open = old, openRequest = 0, openingHome = null, homeRegion = null, homeChip = null;
    let pendingJumpWorld = '';
    let updates = 0, starts = 0, opens = 0;
    let worldJob, regionJob;
    const appState = () => state;
    const t = value => value;
    const say = () => {};
    const words = () => ({done: 'done'});
    const isDisc = () => false;
    const close = () => { openRequest += 1; open = null; };
    const openRegion = async () => {
      opens += 1;
      open = {...old, info: {status: 'generated', revision: String(opens)}};
      return true;
    };
    const getJson = async (_url, options) => {
      assert.equal(options.method, 'POST');
      starts += 1;
      return {ok: true, body: {status: 'started'}};
    };
    const bridge = () => ({
      pollGenerationLogs(_id, callbacks) {
        if (callbacks.kind === build.kind) regionJob = callbacks;
        else worldJob = callbacks;
      },
      reloadWorld() {
        state.activeWorldData = {...world, region_world: {...world.region_world, built: true, status: 'ready'}};
        assert.equal(openHome(state.activeWorldData), openingHome.promise);
      },
    });
    const doc = {dispatchEvent: ({type, detail}) => events.push({type, detail})};
    const win = {CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } }};
    const panel = {dataset: {}};
    const stage = new Map();
    const viewer = {waitForHome: subject => matchesHome(subject, openingHome) ? openingHome.promise : null,
      stage: () => ({setAttribute: (key, value) => stage.set(key, value)})};
    const current = () => open;
    const worldSettled = async () => {};
    const bringUpToDate = () => { throw Error('home gets only one regional build'); };
    ${sections(maps, '    function matchesHome(', '    function init(')}
    ${sections(sculpt, '    async function rebuilt(', '    /* The rebuilt world')}
    ${sections(sculpt, '    function markUpdated(', '    async function apply(')}
    const operations = mode === 'apply-and-undo' ? 2 : 1;
    for (let operation = 0; operation < operations; operation += 1) {
      worldJob = null;
      regionJob = null;
      const repaired = rebuilt(open);
      const home = openHome(world);
      assert.equal(openHome(world), home);
      worldJob.onComplete();
      for (let i = 0; i < 6; i += 1) await Promise.resolve();
      assert.ok(regionJob);
      if (mode === 'navigate') { open = other; openRequest += 1; }
      if (mode === 'fail') regionJob.onFailure();
      else regionJob.onComplete();
      await repaired;
    }
    return {starts, opens, updates, shown: open.region,
      marker: stage.get('data-updated') ?? null, events};
  })();
`);
(async () => {
  const event = {type: 'cartovox:region-updated', detail: {worldId: 'world'}};
  const repaired = await scenario('apply-and-undo');
  assert.deepEqual(repaired, {starts: 2, opens: 2, updates: 2, shown: 'home', marker: '2',
    events: [event, event]});
  const away = await scenario('navigate');
  assert.deepEqual(away, {starts: 1, opens: 0, updates: 0, shown: 'another', marker: null, events: []});
  const failed = await scenario('fail');
  assert.deepEqual(failed, {starts: 1, opens: 0, updates: 0, shown: 'home', marker: null, events: []});
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    web = Path(__file__).resolve().parents[1] / "web"
    result = subprocess.run(["node", "-e", script, str(web / "continent-sculpt.js"),
                             str(web / "continent-maps.js")], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="node is required to exercise browser modules")
def test_region_update_watcher_keeps_one_read_and_discards_a_retired_reply():
    script = r"""
const fs = require('node:fs');
const assert = require('node:assert/strict');
const maps = fs.readFileSync(process.argv[1], 'utf8');
const method = maps.slice(maps.indexOf('    function followUpdate('),
  maps.indexOf('    /* The open map read again whole.'));
const scenario = new Function(`
  return (async () => {
    let updateWatch = 0, seq = 0, draws = 0;
    let open = {worldId:'world', region:'home', info:{revision:'old'}};
    const timers = new Map(), readers = [];
    const win = {setInterval(fn) { timers.set(++seq, fn); return seq; },
      clearInterval(id) { timers.delete(id); }};
    const UPDATE_WATCH_MS = 2000, stage = null;
    const subjectQuery = () => 'region=home';
    const getJson = url => new Promise(resolve => readers.push({url, resolve}));
    const draw = () => { draws++; };
    ${method}
    followUpdate(true);
    const tick = timers.get(updateWatch);
    const pending = tick();
    await tick();
    await tick();
    assert.equal(readers.length, 1);
    followUpdate(false);
    followUpdate(true);
    readers[0].resolve({ok:true, body:{revision:'retired'}});
    await pending;
    assert.equal(open.info.revision, 'old');
    const current = timers.get(updateWatch)();
    readers[1].resolve({ok:true, body:{revision:'current'}});
    await current;
    assert.equal(open.info.revision, 'current');
    assert.equal(draws, 1);
  })();
`);
scenario().catch(error => { console.error(error); process.exitCode = 1; });
"""
    maps = Path(__file__).resolve().parents[1] / "web" / "continent-maps.js"
    result = subprocess.run(["node", "-e", script, str(maps)], capture_output=True,
                            text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def _stroke(lat, lon, tool="raise", **extra):
    return {"tool": tool, "path": [{"lat": lat, "lon": lon},
                                   {"lat": lat - 3.0, "lon": lon + 4.0}],
            "radius_km": 60.0, "hardness": 0.3, "strength": 1.0, "delta_m": 400.0, **extra}


def _world_cell_means(world, number, field):
    """Each world cell's mean of the continent's stored ``field``, which
    world cells the stored cells cover whole, and which hold some of the
    continent's sea."""
    cf = cn.frame_continent(str(world), number)
    owner = gen.tile_owner(str(world), number)
    fine_land = gen.generated_fields(str(world), number, ["land"])["land"].astype(bool)
    grid = Grid(144, 72, RADIUS)
    lat, lon = np.nan_to_num(cf.frame.lat_deg), np.nan_to_num(cf.frame.lon_deg)
    cell = cs.world_cells(grid, lat, lon)
    stored = owner >= 0
    n = grid.w * grid.h
    count = np.bincount(cell[stored], minlength=n)
    total = np.bincount(cell[stored], weights=field[stored].astype(float), minlength=n)
    whole = (count == np.bincount(cell.ravel(), minlength=n)) & (count > 0)
    fine_sea = np.bincount(cell[stored], weights=(~fine_land[stored]).astype(float), minlength=n)
    return total / np.maximum(count, 1), whole, fine_sea > 0


def _assert_land_means_kept(means, whole, wet, world_z, world_land):
    """Rule 1 on the world's land cells: each whole one keeps the world's
    mean, but a land cell the tile's coast took sea into counts that sea at
    a coast's depth (continent_terrain.moved_world_means, d60082115), so its
    mean falls and never rises."""
    kept = whole & world_land & ~wet
    moved = whole & world_land & wet
    assert kept.sum() > 20
    assert np.abs(means[kept] - world_z[kept]).max() < 0.02
    assert (means[moved] <= world_z[moved] + 0.02).all()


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


def _digests(record):
    return {t["id"]: (t["digest"], t.get("water_digest"))
            for t in record["levels"]["standard"]["tiles"]}


def test_a_continent_stroke_folds_back_as_its_mean_and_keeps_its_shape(tmp_path, small_tiles):
    world = tmp_path / "world_c9"
    _saved_world(tmp_path, "world_c9")
    first = gen.generate(str(world), 1, workers=1)
    before = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    with np.load(world / "world_data.npz") as data:
        world_before = data["elevation"].astype(float)

    folded = cs.fold(str(world), 1, _stroke(8.0, 168.0, delta_m=40.0))
    record = folded["record"]
    assert record["mode"] == "fold" and record["made_on"]["number"] == 1
    assert record["made_on"]["detail_km"] == pytest.approx(cn.frame_continent(str(world), 1)
                                                           .frame.cell_km, abs=1e-3)
    assert cs.validate_fold(record)["tool"] == "raise"
    # The fold is the fine change's mean over every world cell's fine cells.
    preview = folded["preview"]
    change = np.frombuffer(__import__("base64").b64decode(preview["delta_f32"]), "<f4") \
        .reshape(preview["rows"], preview["cols"]).astype(float)
    cf = cn.frame_continent(str(world), 1)
    full = np.zeros(cf.frame.shape)
    full[preview["row0"]:preview["row0"] + preview["rows"],
         preview["col0"]:preview["col0"] + preview["cols"]] = change
    grid = Grid(144, 72, RADIUS)
    lat, lon = cf.frame.lat_deg, cf.frame.lon_deg
    reached = np.isfinite(lat) & np.isfinite(lon)
    cell = cs.world_cells(grid, np.nan_to_num(lat), np.nan_to_num(lon))
    count = np.bincount(cell[reached], minlength=grid.size if hasattr(grid, "size") else 144 * 72)
    mean = np.bincount(cell[reached], weights=full[reached], minlength=count.size) \
        / np.maximum(count, 1)
    folded_mean = np.zeros(count.size)
    folded_mean[record["fold"]["cells"]] = record["fold"]["delta_m"]
    assert np.abs(folded_mean - mean).max() <= 0.0006
    assert 0 < len(record["fold"]["cells"]) < 40
    assert change.max() == pytest.approx(40.0, rel=0.02)
    # Conservation of the fold: what the world gains is what the fine
    # ground gains, cell for cell and in total.
    area = np.bincount(cell[reached], minlength=count.size).astype(float)
    assert np.sum(folded_mean * area) == pytest.approx(full[reached].sum(), rel=1e-4)

    # The world takes the fold; the continent is out of date and comes back
    # with only the tiles the stroke reaches built again.
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    assert cn.continent_record(str(world), 1)["status"] == "out_of_date"
    second = gen.generate(str(world), 1, workers=1)
    measured = second["generation"]["measured"]
    tiles = len(second["levels"]["standard"]["tiles"])
    assert 0 < measured["tiles_built"] < tiles
    assert measured["tiles_kept"] == tiles - measured["tiles_built"]
    unchanged = [k for k, v in _digests(first).items() if _digests(second)[k][0] == v[0]]
    # A kept tile is the same bytes (a rebuilt one whose stored cells the
    # stroke misses can be too).
    assert len(unchanged) >= measured["tiles_kept"]
    after = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    # Rule 1 both ways: every whole world cell's fine mean is the world's.
    with np.load(world / "world_data.npz") as data:
        world_after = data["elevation"].astype(float).ravel()
        world_land = data["land"].ravel()
    means, whole, wet = _world_cell_means(world, 1, after)
    _assert_land_means_kept(means, whole, wet, world_after, world_land)
    # The world rose by the stroke's mean where it reached.
    rose = world_after - world_before.ravel()
    assert np.allclose(rose[record["fold"]["cells"]], record["fold"]["delta_m"], atol=1e-3)
    # The fine shape is on the continent: the ground under the stroke's
    # path rose by far more than the world cell's mean.
    gained = after - before
    peak = np.unravel_index(np.argmax(np.where(np.isfinite(full), full, -1)), full.shape)
    assert gained[peak] > 20.0
    assert np.corrcoef(gained[full > 1.0], full[full > 1.0])[0, 1] > 0.7

    # The same list gives the same ground: built afresh from this world and
    # its edits, the continent is the bytes the update made.
    gen.delete(str(world), 1)
    afresh = gen.generate(str(world), 1, workers=1)
    assert _digests(afresh) == _digests(second)
    assert afresh["generation"]["scales"] == second["generation"]["scales"]

    # Undo: the edit taken away, the world as it was; both maps get their
    # bytes back.
    _apply_to_world(world, [])
    np.savez_compressed(world / "world_data.npz", **{
        **{name: np.asarray(v) for name, v in np.load(world / "world_data.npz").items()},
        "elevation": world_before.astype(np.float32)})
    cn._ANALYSES.clear()
    third = gen.generate(str(world), 1, workers=1)
    assert _digests(third) == _digests(first)
    assert third["generation"]["reaches"]["digest"] == first["generation"]["reaches"]["digest"]


def _tree_digest(root):
    import hashlib
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def test_the_ground_painted_under_the_brush_is_the_ground_the_fold_measures(
        tmp_path, small_tiles):
    """The browser paints a stroke on the window ground_window answers
    (web/sculpt-ground-live.js); applied there by the same arithmetic, the
    stroke is the change fold measures and stages. Reading the ground
    writes nothing, and the measurement is the same after it."""
    import base64
    world = tmp_path / "world_ground"
    _saved_world(tmp_path, "world_ground")
    gen.generate(str(world), 1, workers=1)
    stroke = _stroke(8.0, 168.0, delta_m=40.0)
    first = cs.fold(str(world), 1, stroke)
    before = _tree_digest(world)
    frame = cn.frame_continent(str(world), 1).frame
    window = cs.ground_window(str(world), 1, (0, frame.h, 0, frame.w))
    assert _tree_digest(world) == before
    assert cs.fold(str(world), 1, stroke) == first
    assert (window["row0"], window["col0"], window["cells"]) == (0, 0, 1)
    assert (window["rows"], window["cols"]) == frame.shape

    def unpack(key):
        return np.frombuffer(base64.b64decode(window[key]), "<f4").astype(float) \
            .reshape(frame.shape)

    z, lat, lon = unpack("elevation_f32"), unpack("lat_f32"), unpack("lon_f32")
    reached = np.isfinite(z)
    stored = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    assert np.allclose(z[reached], stored[reached], atol=0.01)
    assert np.array_equal(reached, np.isfinite(frame.lat_deg) & np.isfinite(frame.lon_deg))
    params = cs.stroke_params({**stroke, "mode": "stroke"}, window["planet_radius_km"])
    painted = cs.stroke_ground(params, np.where(reached, z, 0.0), lat, lon, window["cell_km"],
                               reached=reached) - np.where(reached, z, 0.0)
    preview = first["preview"]
    measured = np.zeros(frame.shape)
    measured[preview["row0"]:preview["row0"] + preview["rows"],
             preview["col0"]:preview["col0"] + preview["cols"]] = np.frombuffer(
        base64.b64decode(preview["delta_f32"]), "<f4").reshape(preview["rows"], preview["cols"])
    assert measured.max() > 30.0
    # The window travels in float32, the fold reads float64: centimetres.
    assert np.abs(painted - measured).max() < 0.05


def test_a_ground_window_is_clipped_to_the_map_and_kept_to_its_budget():
    assert cs.window_bounds((-5, 40, -3, 900), 30, 500) == (0, 30, 0, 500)
    r0, r1, c0, c1 = cs.window_bounds((0, 4000, 0, 4000), 4000, 4000, limit=1_000_000)
    assert (r1 - r0) * (c1 - c0) <= 1_000_000 and r0 > 0 and c0 > 0
    with pytest.raises(ValueError):
        cs.window_bounds((10, 20, 600, 700), 30, 500)


def test_edits_lay_on_in_the_order_they_were_made(tmp_path, small_tiles):
    world = tmp_path / "world_order"
    _saved_world(tmp_path, "world_order")
    gen.generate(str(world), 1, workers=1)
    raised = cs.fold(str(world), 1, _stroke(8.0, 168.0))["record"]
    flat = cs.fold(str(world), 1, _stroke(8.0, 168.0, tool="flatten", target_m=200.0,
                                           strength=0.9))["record"]
    cf = cn.frame_continent(str(world), 1)
    crop = ct.WorldCrop(72, 144, RADIUS, 0, 72, 0, 144, {})

    def reach(window, order):
        return cs.reaching(order, cf.frame, window.row0, window.row1, window.col0,
                           window.col1, RADIUS)

    windows = [ct.TileWindow(cf.frame, cf.factor, tile, cf.reach_km) for tile in cf.tiles]
    window = next(w for w in windows if len(reach(w, [raised, flat])) == 2)
    z = np.full(window.shape, 500.0) + np.arange(window.shape[1])[None, :]
    one = cs.lay_on(z, window, crop, reach(window, [raised, flat]), RADIUS)
    other = cs.lay_on(z, window, crop, reach(window, [flat, raised]), RADIUS)
    assert np.any(one != z)
    # Raise then flatten is flat ground; flatten then raise is a ridge: the
    # list's order is the order the ground takes them in.
    assert not np.allclose(one, other)
    by_hand = z.copy()
    for op in (raised, flat):
        params = cs.stroke_params({**op, "mode": "stroke"}, RADIUS)
        by_hand = cs.stroke_ground(params, by_hand, window.lat, window.lon, window.cell_km,
                                   reached=window.reached)
    # What is laid on is that change less its mean over each world cell,
    # spread smoothly across the cell rather than taken as one flat step.
    row, col = crop.cell_of(window.lat, window.lon)
    block = (row * 144 + col).ravel()
    count = np.bincount(block, minlength=144 * 72)
    mean = np.bincount(block, weights=(by_hand - z).ravel(), minlength=144 * 72) \
        / np.maximum(count, 1)
    taken = np.bincount(block, weights=(by_hand - one).ravel(), minlength=144 * 72) \
        / np.maximum(count, 1)
    assert np.allclose(taken, mean, atol=1e-6)
    # Each world cell keeps its mean whatever is laid on it.
    row, col = crop.cell_of(window.lat, window.lon)
    block = (row * 144 + col).ravel()
    for laid in (one, other):
        diff = np.bincount(block, weights=(laid - z).ravel(), minlength=144 * 72)
        assert np.abs(diff).max() < 1e-6


def test_a_fold_on_another_grid_paints_the_stroke_and_bad_folds_are_refused():
    grid = Grid(144, 72, RADIUS)
    record = {"mode": "fold", **_stroke(10.0, 20.0),
              "made_on": {"map": "continent", "number": 1, "detail_km": 17.0},
              "fold": {"grid": [36, 72], "cells": [5, 9], "delta_m": [1.5, 2.0]}}
    assert cs.validate_fold(record)["tool"] == "raise"
    z = np.zeros((72, 144))
    cs.apply_fold(grid, z, record)
    # Not the grid it was folded on: the stroke itself, painted on the world.
    assert 100.0 < z.max() <= 400.0 and np.count_nonzero(z) >= 1
    same = {**record, "fold": {"grid": [72, 144], "cells": [5, 9], "delta_m": [1.5, 2.0]}}
    z = np.zeros((72, 144))
    cs.apply_fold(grid, z, same)
    assert z.ravel()[5] == 1.5 and z.ravel()[9] == 2.0 and np.count_nonzero(z) == 2
    for broken in ({**same, "fold": {**same["fold"], "cells": [9, 5]}},
                   {**same, "fold": {**same["fold"], "delta_m": [1.0]}},
                   {**same, "made_on": {"map": "elsewhere"}},
                   {**same, "tool": "forest"}):
        with pytest.raises(ValueError):
            cs.validate_fold(broken)


def _open_sea(world, frame):
    """The continent's cells whose world cell and its eight neighbours are
    all sea."""
    with np.load(world / "world_data.npz") as data:
        land = np.asarray(data["land"], dtype=bool)
    grown = land.copy()
    grown[1:] |= land[:-1]
    grown[:-1] |= land[1:]
    grown = grown | np.roll(grown, 1, axis=1) | np.roll(grown, -1, axis=1)
    cells = cs.world_cells(Grid(144, 72, RADIUS), np.nan_to_num(frame.lat_deg),
                           np.nan_to_num(frame.lon_deg))
    return ~grown.ravel()[cells]


def test_move_island_on_a_continent_moves_the_world_landmass_or_the_continent_island(
        tmp_path, small_tiles):
    """Move island on a continent map: the world's landmass is picked up
    as the world's own record, made on the continent; an island only the
    continent holds is moved on its fine ground and stands at its new place
    over the world's open sea, and taking the edit away gives the continent
    its bytes back."""
    import cv2
    from world import continent_island_moves as cim
    from world import island_moves
    world = tmp_path / "world_move"
    _saved_world(tmp_path, "world_move")
    first = gen.generate(str(world), 1, workers=1)
    frame = cn.frame_continent(str(world), 1).frame
    z = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    _count, labels = cv2.connectedComponents((z > 0).astype(np.uint8), connectivity=4)
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0

    # The continent itself is the world's landmass.
    rows, cols = np.nonzero(labels == int(np.argmax(sizes)))
    middle = len(rows) // 2
    mainland = {"lat": float(frame.lat_deg[rows[middle], cols[middle]]),
                "lon": float(frame.lon_deg[rows[middle], cols[middle]])}
    picked = cim.pick(str(world), 1, mainland["lat"], mainland["lon"])
    assert picked["kind"] == "world"
    island_moves.validate(picked["record"])
    assert cs.made_on(picked["record"]) == {"map": "continent", "number": 1, "level": "standard",
                                            "detail_km": round(frame.cell_km, 4)}
    assert len(picked["outline_cells"]) == len(picked["record"]["polygon"]) >= 4

    # A small island of the continent's own, moved out over open sea.
    k = next(k for k in np.argsort(-sizes) if 6 <= sizes[k] <= 40)
    islet = labels == k
    rows, cols = np.nonzero(islet)
    picked = cim.pick(str(world), 1, float(frame.lat_deg[rows[0], cols[0]]),
                      float(frame.lon_deg[rows[0], cols[0]]))
    assert picked["kind"] == "continent"
    assert picked["area_km2"] == pytest.approx(islet.sum() * frame.cell_km ** 2)
    sea_rows, sea_cols = np.nonzero(_open_sea(world, frame) & (z < -500.0))
    reach = (sea_rows - rows.mean()) ** 2 + (sea_cols - cols.mean()) ** 2
    inside = ((sea_rows > 4) & (sea_cols > 4) & (sea_rows < frame.h - 5)
              & (sea_cols < frame.w - 5) & (reach >= 36))
    best = int(np.argmin(np.where(inside, reach, np.inf)))
    tr, tc = int(sea_rows[best]), int(sea_cols[best])
    target = {"lat": float(frame.lat_deg[tr, tc]), "lon": float(frame.lon_deg[tr, tc])}
    moved = cim.move(str(world), 1, {"mode": "island_move", "pick": picked["pick"],
                                     "target": target, "rotation_deg": 20})
    record = moved["record"]
    assert record["mode"] == "fold" and record["tool"] == "move_island"
    assert record["id"].startswith("edit_continent_")
    assert cs.validate_fold(record)["tool"] == "move_island"
    assert record["made_on"] == picked["made_on"]
    assert moved["summary"]["set_down_cells"] >= 0.6 * islet.sum()
    # A stroke measured with the move pending before it.
    assert cs.fold(str(world), 1, _stroke(8.0, 168.0, delta_m=40.0), [record])["record"]["fold"]
    with pytest.raises(ValueError, match="world's own landmass"):
        cim.move(str(world), 1, {"pick": mainland, "target": target})

    with np.load(world / "world_data.npz") as data:
        world_before = np.asarray(data["elevation"])
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    gen.generate(str(world), 1, workers=1)
    moved_z = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    # The old site is sea; the island stands out over the world's open sea.
    assert (moved_z[islet] < 0.0).all()
    assert (moved_z[tr - 2:tr + 3, tc - 2:tc + 3] > 0.0).sum() >= 0.5 * islet.sum()
    # The continent keeps every whole world land cell's mean.
    with np.load(world / "world_data.npz") as data:
        world_after = data["elevation"].astype(float).ravel()
        world_land = data["land"].ravel()
    means, whole, wet = _world_cell_means(world, 1, moved_z)
    _assert_land_means_kept(means, whole, wet, world_after, world_land)

    # Undo: the world as it was gives the continent its bytes back.
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    arrays["elevation"] = world_before
    np.savez_compressed(world / "world_data.npz", **arrays)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
    cn._ANALYSES.clear()
    assert _digests(gen.generate(str(world), 1, workers=1)) == _digests(first)


def test_a_raise_stroke_painted_out_at_sea_stands_on_the_continent(tmp_path, small_tiles):
    """A raise stroke out over the world's open sea leaves an islet on the
    continent, held as land by the coast checks, the settle and the world's
    coast as a moved island is; over the world's land it lays on as
    before."""
    world = tmp_path / "world_islet"
    _saved_world(tmp_path, "world_islet")
    gen.generate(str(world), 1, workers=1)
    cf = cn.frame_continent(str(world), 1)
    frame = cf.frame
    z = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    # Open sea on the tiles the continent stores, a few cells in from them.
    stored = gen.tile_owner(str(world), 1) >= 0
    stored[:4] = stored[-4:] = False
    stored[:, :4] = stored[:, -4:] = False
    for _ in range(4):
        stored[1:] &= stored[:-1].copy()
        stored[:-1] &= stored[1:].copy()
        stored[:, 1:] &= stored[:, :-1].copy()
        stored[:, :-1] &= stored[:, 1:].copy()
    sea_rows, sea_cols = np.nonzero(_open_sea(world, frame) & stored)
    row, col = int(sea_rows[0]), int(sea_cols[0])
    lat, lon = float(frame.lat_deg[row, col]), float(frame.lon_deg[row, col])
    stroke = {"tool": "raise", "path": [{"lat": lat, "lon": lon}], "radius_km": 70.0,
              "hardness": 0.3, "strength": 1.0, "delta_m": round(-z[row, col] + 700.0)}
    record = cs.fold(str(world), 1, stroke)["record"]
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    gen.generate(str(world), 1, workers=1)
    islet = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    # It keeps its shape: land of some height, not a skin at the shore.
    near = islet[row - 3:row + 4, col - 3:col + 4]
    assert (near > 0.0).sum() >= 3 and near.max() > 100.0
    with np.load(world / "world_data.npz") as data:
        assert not data["land"].ravel()[cs.world_cells(Grid(144, 72, RADIUS), lat, lon)]

    # Laid on a tile, the stroke marks its land as set down only over sea.
    window = next(w for w in (ct.TileWindow(cf.frame, cf.factor, tile, cf.reach_km)
                              for tile in cf.tiles)
                  if w.row0 <= row < w.row1 and w.col0 <= col < w.col1)
    base = np.full(window.shape, -100.0)
    edits = [{key: value for key, value in record.items() if key != "fold"}]
    for land, marked in ((False, True), (True, False)):
        crop = ct.WorldCrop(72, 144, RADIUS, 0, 72, 0, 144, {"land": np.full((72, 144), land)})
        mask = np.zeros(window.shape, dtype=bool)
        laid = cs.lay_on(base, window, crop, edits, RADIUS, set_down=mask)
        assert mask.any() == marked
        if not marked:
            assert np.array_equal(laid, cs.lay_on(base, window, crop, edits, RADIUS))


def test_the_open_sea_ease_leaves_an_islet_set_down_there_as_it_was(
        tmp_path, small_tiles, monkeypatch):
    """Far out at sea the tiles ease the world's floor between its cells
    (continent_terrain.ease_open_sea). That ease moves only the sea: an
    islet a raise stroke (or a moved island) set down in such a world cell
    is the same ground as on tiles built with no ease at all. Eased with
    the rest of its cell, a moved islet went back under the sea."""
    from world import continent_terrain as terrain
    world = tmp_path / "world_eased_islet"
    _saved_world(tmp_path, "world_eased_islet")
    # The saved world's sea floor is flat, which the ease leaves be: a
    # floor that rolls between its cells is eased.
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    rows, cols = np.indices(arrays["elevation"].shape)
    roll = 400.0 * ((rows + cols) % 2) - 200.0
    arrays["elevation"] = np.where(arrays["land"], arrays["elevation"],
                                   arrays["elevation"] + roll).astype(np.float32)
    np.savez_compressed(world / "world_data.npz", **arrays)
    gen.generate(str(world), 1, workers=1)
    frame = cn.frame_continent(str(world), 1).frame
    z = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    ease = terrain.sea_floor_ease(arrays["elevation"].astype(float), arrays["land"].astype(bool))
    cells = cs.world_cells(Grid(144, 72, RADIUS), np.nan_to_num(frame.lat_deg),
                           np.nan_to_num(frame.lon_deg))
    # Where the ease lowers the floor most.
    lowered = np.where(gen.tile_owner(str(world), 1) >= 0, ease.ravel()[cells], 0.0)
    assert lowered.min() <= -100.0, "the test world has open sea the tiles ease down"
    row, col = np.unravel_index(int(np.argmin(lowered)), lowered.shape)
    lat, lon = float(frame.lat_deg[row, col]), float(frame.lon_deg[row, col])
    stroke = {"tool": "raise", "path": [{"lat": lat, "lon": lon}], "radius_km": 200.0,
              "hardness": 0.3, "strength": 1.0, "delta_m": round(-z[row, col] + 300.0)}
    _apply_to_world(world, [cs.fold(str(world), 1, stroke)["record"]])
    still = tmp_path / "world_still_sea"
    shutil.copytree(world, still)
    cn._ANALYSES.clear()
    gen.generate(str(world), 1, workers=1)
    eased = gen.generated_fields(str(world), 1, ["elevation"])["elevation"].astype(float)
    monkeypatch.setattr(terrain, "sea_floor_ease",
                        lambda elevation, *_a, **_k: np.zeros(np.shape(elevation), np.float32))
    cn._ANALYSES.clear()
    gen.generate(str(still), 1, workers=1)
    plain = gen.generated_fields(str(still), 1, ["elevation"])["elevation"].astype(float)
    islet = (eased > 0.0) & (z <= 0.0)
    assert islet.sum() >= 3
    assert np.array_equal(eased[islet], plain[islet])
    # The sea round it is eased all the same.
    assert not np.array_equal(eased[~islet & (z <= 0.0)], plain[~islet & (z <= 0.0)])


def test_a_continent_stamp_folds_back_and_its_tiles_match_a_fresh_build(tmp_path, small_tiles):
    """A heightmap stamp (world/sculpt_stamp.py) painted on a continent is
    measured, folded and laid on the tiles as every stroke is: its level is
    pinned where it was placed, the world rises by its mean, only the tiles
    it reaches are built again, and built afresh from the same world and
    edits the continent is the same bytes; undone, both maps are as they
    were."""
    world = tmp_path / "world_stamp"
    _saved_world(tmp_path, "world_stamp")
    first = gen.generate(str(world), 1, workers=1)
    with np.load(world / "world_data.npz") as data:
        world_before = data["elevation"].astype(float)
    stamp = {"tool": "stamp", "path": [{"lat": 8.0, "lon": 168.0}], "radius_km": 90.0,
             "delta_m": 600.0, "bearing_deg": 40.0, "hardness": 0.8, "strength": 1.0,
             "stamp_shape": "caldera", "stamp_blend": "replace"}
    folded = cs.fold(str(world), 1, stamp)
    record = folded["record"]
    assert record["tool"] == "stamp" and record["base_m"] is not None
    assert cs.validate_fold(record)["stamp_shape"] == "caldera"
    assert folded["summary"]["fine_raised_m"] > 50.0
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    second = gen.generate(str(world), 1, workers=1)
    measured = second["generation"]["measured"]
    assert 0 < measured["tiles_built"] < len(second["levels"]["standard"]["tiles"])
    with np.load(world / "world_data.npz") as data:
        rose = data["elevation"].astype(float).ravel() - world_before.ravel()
    assert np.allclose(rose[record["fold"]["cells"]], record["fold"]["delta_m"], atol=1e-3)
    gen.delete(str(world), 1)
    afresh = gen.generate(str(world), 1, workers=1)
    assert _digests(afresh) == _digests(second)
    _apply_to_world(world, [])
    np.savez_compressed(world / "world_data.npz", **{
        **{name: np.asarray(v) for name, v in np.load(world / "world_data.npz").items()},
        "elevation": world_before.astype(np.float32)})
    cn._ANALYSES.clear()
    assert _digests(gen.generate(str(world), 1, workers=1)) == _digests(first)


def test_a_continent_coast_lasso_reaches_only_its_loop_after_rebuild(tmp_path, small_tiles):
    world = _saved_world(tmp_path, "world_coast")
    gen.generate(str(world), 1, workers=1)
    frame = cn.frame_continent(str(world), 1).frame
    before = gen.generated_fields(str(world), 1, ["elevation", "land"])
    path = [{"lat": lat, "lon": lon} for lat, lon in [(31, 167), (31, 173), (29, 173), (29, 167)]]
    edit = {"tool": "coast_lasso", "fill": "polygon", "path": path, "roughness_km": 90,
            "bays_km": 150, "islands_km": 80, "shelf_depth_m": 210}
    payload = cs.fold(str(world), 1, edit)
    assert payload["summary"]["fine_cells"] > 0
    record = payload["record"]
    assert not record["fold"]["cells"]
    lat, lon = frame.lat_deg, frame.lon_deg
    inside = (lat < 31) & (lat > 29) & (lon > 167) & (lon < 173)
    _apply_to_world(world, [record])
    cn._ANALYSES.clear()
    gen.generate(str(world), 1, workers=1)
    after = gen.generated_fields(str(world), 1, ["elevation", "land"])
    assert np.any(after["elevation"][inside] != before["elevation"][inside])
    for field in after:
        assert after[field][~inside].tobytes() == before[field][~inside].tobytes(), field
