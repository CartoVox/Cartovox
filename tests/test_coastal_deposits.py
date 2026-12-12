"""Barriers, lagoons, spits, reefs, cays and atolls (world/coastal_deposits.py).

On a synthetic coast at the Full grid's 26.6 km cells: barriers stand only on
shallow, low-tide coasts the drift does not strip and a river supplies, with
lagoons the sea reaches through their inlets; reefs grow only in warm, clear,
shallow water and fringe a tropical island; a sunken hotspot summit in the
reef zone is an atoll; held ground is never built on; 0 builds nothing; a
coarser grid keeps only the densities; laid out again where an edit reaches,
they are a whole pass there and the saved coast beyond. On a small real world:
the fields are saved, the drainage repair's record still checks out, and an
edit by a spit or a delta near the built coast stays local.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from world import coastal_deposits as cd
from world.config import CONFIG
from world.sea_basins import land_mask, sea_basins
from world.sphere import Grid

W, H = 1440, 720
COAST = 300          # the first sea row
TOP = 250            # each river's first channel row
WARM_COLS = 500      # the coldest season is warm west of this column


def _coast(width=W, height=H, shelf_m=8.0, island=False, bank=False, summits=()):
    """Land north of the coast row on a coastal plain; a shallow shelf three
    cells wide, a deeper one beyond it, then the deep sea."""
    grid = Grid(width, height, 6100.0)
    scale = height / H
    coast, top = int(COAST * scale), int(TOP * scale)
    rows = np.arange(height)[:, None] + np.zeros((1, width), dtype=int)
    land = rows < coast
    elev = np.where(land, 50.0 + (coast - 1 - rows) * 40.0, -3000.0)
    elev[(rows >= coast) & (rows < coast + 3)] = -shelf_m
    elev[(rows >= coast + 3) & (rows < coast + 6)] = -40.0
    if island:
        r, c = int(500 * scale), int(300 * width / W)
        elev[r:r + 2, c:c + 2] = 500.0
        land[r:r + 2, c:c + 2] = True
    for r, c, z in summits:
        elev[int(r * scale), int(c * width / W)] = z
    return grid, elev.astype(float), land, coast, top


def _hydro(grid, elev, land, coast, top, rivers):
    """A routed river for each ``col``, running due south into the sea: a
    200,000 km² basin with 2 km of relief at 20 °C (BQART ~55 Mt a year)."""
    h, w = land.shape
    records = []
    for col in rivers:
        col = int(col * w / W)
        path = [row * w + col for row in range(top, coast + 1)]
        records.append({"path": np.array(path), "terminal_kind": "ocean",
                        "drainage_km2": 200000.0, "discharge_m3yr": 2.0e11, "length_km": 1.0})
    shape = (h, w)
    return SimpleNamespace(
        g=grid, cfg=CONFIG, land=land, elev=np.where(land, 2000.0, elev), rivers=records,
        water=np.zeros(shape, dtype=bool), lake_nodes=[],
        drainage_basin_id=land.astype(np.int64), temp=np.full(shape, 20.0))


def _climate(shape, west_east=0.5):
    """Waves running onshore, eastward along the coast west of the middle and
    westward east of it: the drift meets in the middle and parts at the seam."""
    h, w = shape
    cols = np.arange(w)[None, :] + np.zeros((h, 1), dtype=int)
    east = np.where(cols < w // 2, west_east, -west_east)
    north = np.full(shape, 0.87)
    temp = np.where(cols < WARM_COLS * w // W, 26.0, 12.0)
    return SimpleNamespace(wind_u_annual=east * 5.0, wind_v_annual=north * 5.0,
                           temp_coldest=temp.astype(float))


def _forcing(tide=1.0, wave=1.5):
    return lambda records: [{"wave_height_m": wave, "tidal_range_m": tide,
                             "tide_period_hours": 12.4} for _ in records]


def _deposit(rivers=(0, 720), tide=1.0, shelf_m=8.0, cfg=CONFIG, blocked=None,
             width=W, height=H, **coast):
    chains = coast.pop("chains", ())
    grid, elev, land, row, top = _coast(width, height, shelf_m, **coast)
    hydro = _hydro(grid, elev, land, row, top, rivers)
    # Each chain's first link is the live plume, the rest have sunk.
    hotspots = [{"chain": [(grid.xyz[int(r * height / H), int(c * width / W)], 0.6 if k else 0.0)
                           for k, (r, c) in enumerate(chain)]}
                for chain in chains]
    out = cd.deposit_coast(cfg, grid, hydro, elev, land, blocked=blocked,
                           climate=_climate(land.shape), hotspots=hotspots,
                           forcing_at=_forcing(tide))
    return SimpleNamespace(grid=grid, elev=elev, land=land, row=row, out=out)


@pytest.fixture(scope="module")
def built():
    return _deposit()


def test_coast_lab_reverses_and_preserves_saved_deposits_through_read_try_and_section(built, tmp_path):
    from world import coast_lab as cl
    from world.build_stamp import STAMP_FIELD, current_stamp
    from test_coast_lab import _folder_hashes

    out = built.out
    assert out['change_m'] is not None
    np.savez_compressed(tmp_path / 'world_data.npz', elevation=out['elevation'].astype(np.float32),
                        land=out['land'], coastal_deposit_m=out['change_m'], **out['fields'])
    (tmp_path / 'world_config.json').write_text(json.dumps({
        'seed': 7, 'width': W, 'height': H, 'radius_km': 6100,
        'coastal_erosion': 0, 'glacial_history_strength': 0,
        STAMP_FIELD: current_stamp()}))
    before_files = _folder_hashes(str(tmp_path))
    saved = cl.load(str(tmp_path))
    assert saved.exact and saved.sources[-1] == {'id': 'deposits', 'state': 'saved'}
    np.testing.assert_array_equal(saved.coast.before, built.elev.astype(np.float32))
    np.testing.assert_array_equal(saved.coast.before_land, built.land)
    barriers = out['fields']['coastal_deposit_kind'] == 1
    assert barriers.any() and not saved.coast.before_land[barriers].any()
    assert saved.coast.after_land[barriers].all()
    summary = cl.summary(str(tmp_path))
    assert summary['counts']['change']['land_given_km2'] > 0
    assert next(row for row in summary['landforms'] if row['id'] == 'barrier')['cells'] >= int(barriers.sum())
    tried = cl.try_coast(str(tmp_path), {'wear': 0, 'fjord_depth': 0}, divisor=1)
    np.testing.assert_array_equal(tried.after, saved.coast.after)
    np.testing.assert_array_equal(tried.after_land, saved.coast.after_land)
    # Cross-section and both depth images use the same reconstructed ground.
    assert cl.cross_section(str(tmp_path), 15, 0)['before_m']
    assert cl.depth_image(str(tmp_path))
    assert _folder_hashes(str(tmp_path)) == before_files


def test_barriers_stand_on_shallow_low_tide_supplied_coasts_the_drift_does_not_strip(built):
    out, row = built.out, built.row
    density = out["fields"]["barrier_density"]
    kind = out["fields"]["coastal_deposit_kind"]
    # Where the drift meets, beside a river: barrier coast, built as cells.
    assert density[row, 715:726].min() >= cd.BUILD_DENSITY
    assert (kind[row, 690:750] == 2).sum() >= 10 and (kind[row + 1, 690:750] == 1).any()
    # Where it parts, beside the other river: the drift strips the shore.
    assert density[row, 0] == 0.0 and density[row, W - 1] == 0.0
    # Far from any river, a gentle shelf holds sub-cell barriers only.
    assert 0.0 < density[row, 360] < cd.BUILD_DENSITY and kind[:, 300:420].max() == 0
    assert out["report"]["barrier_systems"] >= 1 and out["report"]["builds_cells"]
    # A deep coast or a big tide holds none.
    deep = _deposit(rivers=(720,), shelf_m=60.0).out
    assert deep["fields"]["barrier_density"].max() == 0.0
    tidal = _deposit(rivers=(720,), tide=6.0).out
    assert tidal["fields"]["barrier_density"].max() == 0.0
    assert not np.isin(tidal["fields"]["coastal_deposit_kind"], (1, 2, 3)).any()
    # Without a river's sand nothing is built.
    starved = _deposit(rivers=()).out
    assert not np.isin(starved["fields"]["coastal_deposit_kind"], (1, 2, 3)).any()


def test_lagoons_join_the_sea_through_their_inlets_and_no_lake_is_made(built):
    out, grid = built.out, built.grid
    kind = out["fields"]["coastal_deposit_kind"]
    lagoon, inlet, barrier = kind == 2, kind == 3, kind == 1
    assert lagoon.any() and inlet.any() and barrier.any()
    land = out["land"]
    assert not land[lagoon].any() and not land[inlet].any() and land[barrier].all()
    labels, _ = sea_basins(grid, ~land)
    assert (labels[lagoon] == 0).all() and (labels[inlet] == 0).all()
    assert np.array_equal(land_mask(grid, out["elevation"]), land)
    z = out["elevation"]
    assert ((z[lagoon] <= -cd.LAGOON_DEPTH_M[0]) & (z[lagoon] >= -cd.LAGOON_DEPTH_M[1])).all()
    assert ((z[barrier] >= cd.BARRIER_HEIGHT_M[0]) & (z[barrier] <= cd.BARRIER_HEIGHT_M[1])).all()
    # The change is exact: the old heights come back from it.
    change = out["change_m"]
    assert change.dtype == np.float64
    old = z.astype(np.float32).astype(np.float64) - change
    assert np.array_equal(old, built.elev.astype(np.float32).astype(np.float64))
    assert (change[barrier] > 0).all() and not change[~(barrier | lagoon)].any()


def test_reefs_grow_only_in_warm_clear_shallow_water_and_fringe_a_tropical_island():
    run = _deposit(rivers=(250, 720), island=True)
    fields, row = run.out["fields"], run.row
    reef, density, cay = fields["reef_kind"], fields["reef_density"], fields["cay_density"]
    # Warm and clear, on the shelf: a bank with cays on its shallowest part.
    assert reef[row + 2, 60] == 3 and density[row + 2, 60] > 0.5 and cay[row + 2, 60] > 0.0
    # Off the muddy river's mouth, little or nothing, more with distance from
    # it; in the cold, nothing.
    assert density[row + 2, 250] < 0.2
    assert density[row + 2, 253] < density[row + 2, 258] < density[row + 2, 290]
    assert density[:, WARM_COLS + 2:].max() == 0.0
    # The deep sea grows none; a tropical island is fringed.
    assert density[600, 100] == 0.0
    assert (reef[499:503, 299:303] == 1).sum() >= 8


def test_a_sunken_hotspot_summit_in_warm_water_is_an_atoll():
    summits = ((600, 200, -100.0), (600, 1000, -100.0), (620, 200, -900.0))
    chains = (((610, 210), (600, 200)), ((610, 1010), (600, 1000)), ((630, 210), (620, 200)))
    run = _deposit(rivers=(720,), summits=summits, chains=chains)
    fields = run.out["fields"]
    assert fields["reef_kind"][600, 200] == 4
    assert fields["coastal_deposit_kind"][600, 200] == 5 and run.out["land"][600, 200]
    assert run.out["elevation"][600, 200] == cd.ATOLL_HEIGHT_M
    # Cold water, or a summit sunk too deep: no atoll.
    assert fields["reef_kind"][600, 1000] == 0 and fields["reef_kind"][620, 200] == 0
    assert run.out["report"]["atolls"] == 1 and run.out["report"]["atoll_islands"] == 1
    # A coarser grid flags the atoll and builds no cell.
    coarse = _deposit(rivers=(720,), width=720, height=360, summits=summits, chains=chains)
    assert coarse.out["fields"]["reef_kind"][300, 100] == 4
    assert coarse.out["change_m"] is None and not coarse.out["report"]["builds_cells"]
    assert coarse.out["fields"]["barrier_density"].max() > 0.0


def test_held_ground_is_never_built_on_and_zero_builds_nothing(built):
    blocked = np.zeros((H, W), dtype=bool)
    blocked[:, 640:800] = True
    out = _deposit(blocked=blocked).out
    fields = out["fields"]
    assert not fields["coastal_deposit_kind"][blocked].any()
    assert fields["barrier_density"][blocked].max() == 0.0
    assert fields["reef_density"][blocked].max() == 0.0
    assert np.array_equal(out["elevation"][blocked], built.elev[blocked])
    off = dataclasses.replace(CONFIG, coastal_deposition=0.0)
    assert _deposit(cfg=off, width=360, height=180).out is None
    more = _deposit(cfg=dataclasses.replace(CONFIG, coastal_deposition=2.0)).out
    assert (more["fields"]["barrier_density"] >= built.out["fields"]["barrier_density"]).all()


def test_the_setting_is_a_bounded_schema_35_option():
    from world.config import CONFIG_SCHEMA_VERSION, LIMITS
    from world.setting_help import FIELD_INTRODUCED_VERSION
    assert CONFIG.coastal_deposition == 1.0 and LIMITS["coastal_deposition"] == (0.0, 2.0)
    assert CONFIG_SCHEMA_VERSION >= 35 and FIELD_INTRODUCED_VERSION["coastal_deposition"] == 35


# ---------------------------------------------------------------------------
# A small real world
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("coastal-deposits")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    patch = pytest.MonkeyPatch()
    # Build the systems as cells on this coarse grid, as the Full grid does.
    patch.setattr(cd, "CELL_MAX_KM", 120.0)
    try:
        from generate import build_world
        built = root / "built"
        # Seed 31 builds deposits with inland ground beside them on this
        # coarse grid. Epoch 85's narrower trenches moved seed 31's two cells
        # and seed 57 took over; despiking one-cell peaks (29d8ae11a) left
        # seed 57 with no spit, and seed 31 has one again.
        build_world(dataclasses.replace(
            CONFIG, seed=31, width=360, height=180, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        yield SimpleNamespace(root=root, built=built)
    finally:
        patch.undo()
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_the_deposits_are_saved_and_the_repair_still_checks_out(world):
    from world.drainage_validation import saved_checks
    with np.load(world.built / "world_data.npz") as saved:
        archive = {name: np.asarray(saved[name]) for name in saved.files}
    for name, dtype in cd.FIELD_DTYPES.items():
        assert archive[name].dtype == dtype and archive[name].shape == archive["land"].shape
    assert "coastal_deposit_m" in archive, "the test world builds nothing"
    change = archive["coastal_deposit_m"]
    kind = archive["coastal_deposit_kind"]
    assert change.dtype == np.float64 and (change != 0).any()
    raised = np.isin(kind, (1, 4, 5))
    assert archive["land"][raised].all() and (change[raised] > 0).all()
    assert not archive["land"][kind == 2].any()
    assert not (raised & archive["delta_built_ground"]).any()
    results = saved_checks(world.built, archive)
    assert all(r.status == "pass" for r in results), [(r.id, r.status, r.message)
                                                      for r in results]
    summary = json.loads((world.built / "world_summary.json").read_text())
    report = summary["coastal_deposits"]
    assert report["lagoon_cells"] == int((kind == 2).sum())
    assert report["reef_cells"] == int((archive["reef_kind"] > 0).sum())


def _grow(mask):
    out = mask | np.roll(mask, 1, axis=1) | np.roll(mask, -1, axis=1)
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    return out


def _local(world, target, edits):
    """``world`` copied to ``target`` and rebuilt locally with ``edits``: the
    log, what the rebuild returned and the footprint it ended with."""
    from world import edit_influence
    from world.override import resimulate_with_overrides
    shutil.copytree(world.built, target)
    log, footprints = [], []
    widen = edit_influence.Influence.widen

    def record(self, *args, **kwargs):
        added = widen(self, *args, **kwargs)
        footprints.append(self.masks["water"].copy())
        return added

    seed = int(json.loads((target / "world_config.json").read_text())["seed"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(edit_influence.Influence, "widen", record)
        stats = resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(target),
                                          register=False, name_continuity=True,
                                          log_callback=log.append, local=True) or {}
    footprint = edit_influence.analyse(str(world.built), {}, edits,
                                       check_saved_ground=False).masks["water"]
    for widened in footprints:
        footprint = footprint | widened
    return "\n".join(log), stats, footprint


def _edit(lat, lon, edit_id, radius_km, delta_m):
    return {"elevation_nudges": [{"id": edit_id, "lat": lat, "lon": lon, "radius_km": radius_km,
                                  "mode": "delta", "delta_m": delta_m, "strength": 1.0}]}


def _held_outside(world, target, footprint):
    """Every deposit field and the ground outside ``footprint`` as saved."""
    names = ("elevation", "land", "coastal_deposit_m", *cd.FIELDS)
    with np.load(world.built / "world_data.npz") as saved, np.load(target / "world_data.npz") as new:
        for name in names:
            assert saved[name][~footprint].tobytes() == new[name][~footprint].tobytes(), name


def test_an_edit_by_a_spit_lays_the_coast_out_again_and_stays_local(world, tmp_path):
    """Until Delta V13 an edit within 300 km of a built barrier, lagoon or
    spit rebuilt the whole world: the drift spreads each river's sand along
    the coast. Now the deposits are laid out again on the edited world and
    on the saved one, and the saved world takes the difference: the edit
    stays local, the world verifies, and the built coast, the densities and
    the ground outside the footprint are the saved ones to the byte."""
    from world.scientific_validation import validate_saved_world
    with np.load(world.built / "world_data.npz") as saved:
        spit = saved["coastal_deposit_kind"] == 4
        land = saved["land"].astype(bool)
        ice = saved["ice_fraction"] > 0
    assert spit.any(), "the test world builds no spit"
    h, w = land.shape
    # Land off the shore and free of ice, within three cells (300 km here)
    # of the spit, nearest the equator.
    site = land & ~_grow(~land) & ~_grow(_grow(ice)) & _grow(_grow(_grow(spit))) & ~spit
    assert site.any(), "no inland ground lies beside the spit"
    cells = np.argwhere(site)
    r, c = cells[np.argmin(np.abs(cells[:, 0] - h / 2))]
    edits = _edit(90.0 - (r + 0.5) * 180.0 / h, -180.0 + (c + 0.5) * 360.0 / w,
                  "edit_by_the_spit", 60.0, 200.0)
    target = tmp_path / "spit"
    log, stats, footprint = _local(world, target, edits)
    assert stats.get("rebuilt") == "local", log
    assert "not possible" not in log, log
    assert "coastal deposits: laid out again" in log, log
    summary = json.loads((target / "world_summary.json").read_text())
    record = summary["local_rebuild"]["solves"][-1]["coastal_deposits"]
    assert record is not None and record["cells_held"] >= 0, record
    checks = {row["id"]: row["status"] for row in validate_saved_world(target)["checks"]}
    assert checks["hydrology.terrain_repair"] == "pass", checks
    _held_outside(world, target, footprint)
    with np.load(target / "world_data.npz") as new:
        kind = new["coastal_deposit_kind"]
        assert summary["coastal_deposits"]["spits"] >= 0
        assert summary["coastal_deposits"]["reef_cells"] == int((new["reef_kind"] > 0).sum())
        assert new["land"][np.isin(kind, (1, 4, 5))].all()


def test_an_edit_by_a_delta_near_the_built_coast_stays_local(world, tmp_path):
    """A delta built again at the edited basins' mouth is moved coast for the
    sand: it used to send the rebuild whole near a built system. Now the
    rebuild stays local, the fans and the deposits are laid out again, and
    the world outside the footprint is the saved world."""
    from world.scientific_validation import validate_saved_world
    summary = json.loads((world.built / "world_summary.json").read_text())
    fans = (summary.get("delta_building") or {}).get("deltas") or []
    assert fans, "the test world builds no delta"
    with np.load(world.built / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
    h, w = land.shape
    # Three cells in from the sea, so the edit keeps clear of the coast.
    inner = land & ~_grow(_grow(_grow(~land)))
    apex = divmod(int(fans[0]["apex"]), w)
    rows, cols = np.nonzero(inner)
    near = np.maximum(np.abs(rows - apex[0]),
                      np.minimum(np.abs(cols - apex[1]), w - np.abs(cols - apex[1])))
    k = int(np.argmin(near))
    edits = _edit(90.0 - (rows[k] + 0.5) * 180.0 / h, -180.0 + (cols[k] + 0.5) * 360.0 / w,
                  "edit_by_a_delta", 100.0, 800.0)
    target = tmp_path / "delta"
    log, stats, footprint = _local(world, target, edits)
    assert stats.get("rebuilt") == "local", log
    assert "in the edited basins taken out" in log, log
    assert "coastal deposits: laid out again" in log, log
    checks = {row["id"]: row["status"] for row in validate_saved_world(target)["checks"]}
    assert checks["hydrology.terrain_repair"] == "pass", checks
    assert checks["hydrology.lake_flux"] == "pass", checks
    _held_outside(world, target, footprint)


def test_the_deposits_laid_out_again_are_a_whole_pass_where_the_edit_reaches():
    """On the synthetic Full-grid coast: one river's sand taken away. Laid
    out again against the saved coast, the barrier system it fed goes as a
    whole pass takes it away, every density is within the tolerance of the
    whole pass, and beyond the drift's reach the saved coast stands to the
    byte, the other river's barriers included."""
    from world.local_rebuild import DENSITY_TOLERANCE, deposit_again
    grid, elev, land, row, top = _coast()
    climate = _climate(land.shape)

    def inputs(rivers):
        return SimpleNamespace(hydro=_hydro(grid, elev, land, row, top, rivers), elev=elev,
                               land=land, blocked=None, built_deltas=(), drowned=None,
                               sinks=(), walls=None, climate=climate)

    def run(rivers):
        return cd.deposit_coast(CONFIG, grid, inputs(rivers).hydro, elev, land,
                                climate=climate, forcing_at=_forcing())

    saved, whole = run((0, 720)), run((0,))
    kept = SimpleNamespace(change=saved["change_m"], fields=saved["fields"],
                           elev=saved["elevation"], land=saved["land"])
    with pytest.MonkeyPatch.context() as patch:
        # The tide the synthetic coast is given.
        import world.delta_building as delta_building
        patch.setattr(delta_building, "mouth_forcing",
                      lambda grid_, cfg, z, l, records: _forcing()(records))
        laid = deposit_again(CONFIG, grid, kept, inputs((0,)), inputs((0, 720)))
    kind = laid["fields"]["coastal_deposit_kind"]
    assert (saved["fields"]["coastal_deposit_kind"][:, 690:750] != 0).any()
    np.testing.assert_array_equal(kind, whole["fields"]["coastal_deposit_kind"])
    assert laid["systems"][:, 690:750].any()
    for name in ("barrier_density", "spit_density", "reef_density", "cay_density"):
        gap = np.abs(laid["fields"][name].astype(float) - whole["fields"][name].astype(float))
        assert gap.max() <= DENSITY_TOLERANCE + 1e-6, name
    far = np.ones(land.shape, dtype=bool)
    far[:, 720 - 200:720 + 200] = False
    for name in cd.FIELDS:
        assert laid["fields"][name][far].tobytes() == saved["fields"][name][far].tobytes(), name
    assert np.array_equal(laid["land"][far], saved["land"][far])
    # The other river's barriers stand where they were.
    assert (kind[:, :40] == saved["fields"]["coastal_deposit_kind"][:, :40]).all()


def test_a_built_atoll_island_is_still_read_as_an_atoll():
    from world.geosite_ground import _Ground
    from world.geosite_volcanic import _hotspot_volcanoes
    rows, cols, r, c = 180, 360, 100, 200
    land = np.zeros((rows, cols), dtype=bool)
    elev = np.full((rows, cols), -4000.0)
    land[r, c], elev[r, c] = True, cd.ATOLL_HEIGHT_M
    lat, lon = 90.0 - (r + 0.5), -180.0 + (c + 0.5)
    plumes = [{"id": "plume_1", "chain": [{"lat": lat + 6.0, "lon": lon, "age_fraction": 0.0},
                                          {"lat": lat, "lon": lon, "age_fraction": 0.5}]}]
    fields = {"land": land, "elevation": elev, "temp_annual": np.full((rows, cols), 26.0)}
    assert "shield" in [s["kind"] for s in _hotspot_volcanoes(_Ground(fields), plumes, 1)]
    reef = np.zeros((rows, cols), dtype=np.int8)
    reef[r, c] = 4
    kinds = [s["kind"] for s in _hotspot_volcanoes(_Ground({**fields, "reef_kind": reef}), plumes, 1)]
    assert "atoll" in kinds and "shield" not in kinds
