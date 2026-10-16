"""Deep Time's mantle driver: plates moved by a low-degree mantle.

Contracts:

* the mantle is degree one and two only, and the surface flows down its
  temperature gradient, from upwellings to downwellings;
* a continent warms the mantle in proportion to how much of the planet's
  crust is welded into its block, so a supercontinent insulates and the
  same crust scattered does not;
* the driver steers plates once the breakup plan has run, about each
  plate's own speed: an author's starting speed of zero stays zero, and the
  tempo still sets how fast plates go;
* plumes are born, erupt a head that is recorded as an igneous province,
  leave a track carried by the plate, and die;
* a world built from a Deep Time era finds the history's provinces and
  plumes where the plates carried them;
* the timetable model is still there, and records no mantle.

The measurements behind the constants are in
docs/scientific-evidence/mantle-driver-2026-10-16/.
"""
import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

from world import geologic_history as gh
from world.geologic_history import CONTINENTAL, CycleConfig, GeologicCycle
from world.geologic_mantle import INSULATION_MYR, MantleDriver
from world.sphere import Grid


def _cycle(**overrides):
    base = dict(seed=7, width=96, height=48, duration_myr=360.0,
                breakup_end_myr=360.0 * 0.36,
                convergence_start_myr=360.0 * 0.46)
    base.update(overrides)
    return GeologicCycle(dataclasses.replace(CycleConfig(), **base).validate())


@pytest.fixture(scope="module")
def long_run():
    cycle = _cycle(duration_myr=600.0, snapshot_interval_myr=20.0)
    return cycle, cycle.run()


def _cap(grid, centre, radius_deg):
    return np.degrees(np.arccos(np.clip(
        grid.xyz @ np.asarray(centre, dtype=float), -1.0, 1.0))) < radius_deg


# -- the field ----------------------------------------------------------------


def test_a_degree_one_and_two_field_projects_onto_itself():
    grid = Grid(240, 120, 6100.0)
    driver = MantleDriver(grid, np.zeros((120, 240)))
    a = np.array([0.3, -0.2, 0.5])
    q = np.array([[0.2, 0.1, 0.0], [0.1, -0.5, 0.3], [0.0, 0.3, 0.3]])
    xyz = grid.xyz.reshape(-1, 3)
    field = xyz @ a + np.einsum("ni,ij,nj->n", xyz, q, xyz)
    got_a, got_q = driver.project(field)
    np.testing.assert_allclose(got_a, a, atol=2e-3)
    np.testing.assert_allclose(got_q, q, atol=2e-3)


def test_the_surface_flows_away_from_a_warm_continent():
    grid = Grid(240, 120, 6100.0)
    centre = np.array([1.0, 0.0, 0.0])
    driver = MantleDriver(grid, _cap(grid, centre, 50.0).astype(float))
    hot = driver.summary()["upwelling_lat_lon"]
    assert abs(hot[0]) < 3.0 and abs(hot[1]) < 3.0
    # The downwelling is on the far side: a ring round it, for a cap this
    # wide, as Pangaea was ringed by subduction.
    lat, lon = np.radians(driver.summary()["downwelling_lat_lon"])
    assert np.cos(lat) * np.cos(lon) < -0.2
    flow = driver.surface_flow()
    xyz = grid.xyz.reshape(-1, 3)
    off_centre = (xyz @ centre > 0.3) & (xyz @ centre < 0.95)
    away = xyz[off_centre] - centre
    assert np.all(np.einsum("ni,ni->n", flow[off_centre], away) > 0.0)


def test_the_warming_relaxes_towards_its_source():
    grid = Grid(96, 48, 6100.0)
    cap = _cap(grid, [0.0, 0.0, 1.0], 40.0).astype(float)
    driver = MantleDriver(grid, np.zeros((48, 96)))
    nothing = np.zeros(48 * 96, dtype=bool)
    driver.advance(INSULATION_MYR, cap, nothing)
    first = driver.summary()["insulation_power"]
    for _ in range(20):
        driver.advance(INSULATION_MYR, cap, nothing)
    full = driver.summary()["insulation_power"]
    # One e-folding time reaches 1 - 1/e of the amplitude.
    assert np.sqrt(first / full) == pytest.approx(1.0 - np.exp(-1.0), abs=0.02)


def test_sinking_slabs_make_a_downwelling():
    grid = Grid(96, 48, 6100.0)
    driver = MantleDriver(grid, np.zeros((48, 96)))
    trench = _cap(grid, [0.0, 1.0, 0.0], 12.0).reshape(-1)
    for _ in range(10):
        driver.advance(25.0, np.zeros((48, 96)), trench)
    cold = driver.summary()["downwelling_lat_lon"]
    assert abs(cold[0]) < 8.0 and abs(cold[1] - 90.0) < 8.0


# -- the driver on the plates ---------------------------------------------------


def test_a_welded_supercontinent_insulates_more_than_the_same_crust_apart():
    cycle = _cycle()
    plate = cycle.state.plate_id
    crust = cycle.state.crust_kind
    apart = cycle._mantle_insulation(plate, crust).sum()
    carried = np.unique(plate[crust == CONTINENTAL])
    cycle.plate_group_id[carried] = int(carried.min())
    together = cycle._mantle_insulation(plate, crust).sum()
    assert together > 2.0 * apart
    assert together == pytest.approx(float((crust == CONTINENTAL).sum()))


def test_the_breakup_plan_holds_until_the_handover():
    cycle = _cycle()
    euler = cycle.plate_euler_xyz.copy()
    speed = cycle.plate_speed_deg_myr.copy()
    cycle._mantle_steer(gh.MANTLE_HANDOVER_MYR - 5.0, 5.0)
    np.testing.assert_array_equal(cycle.plate_euler_xyz, euler)
    np.testing.assert_array_equal(cycle.plate_speed_deg_myr, speed)
    cycle._mantle_steer(gh.MANTLE_HANDOVER_MYR, 5.0)
    assert not np.array_equal(cycle.plate_euler_xyz, euler)


def test_speeds_stay_within_the_tempo_and_earths_range(long_run):
    cycle, history = long_run
    lo, hi = gh.MANTLE_SPEED_RANGE
    for snapshot in history.snapshots[1:]:
        assert np.all(snapshot.plate_speed_deg_myr
                      <= cycle.cfg.plate_speed_max_deg_myr * hi + 1e-9)
    # Area-weighted surface speed, in cm a year, as Earth's plates go.
    g = cycle.grid
    speeds = []
    for snapshot in history.snapshots[3:]:
        omega = np.radians(snapshot.plate_speed_deg_myr)[:, None] \
            * snapshot.plate_euler_xyz
        v = np.linalg.norm(np.cross(omega[snapshot.state.plate_id], g.xyz),
                           axis=-1) * g.radius_km * 0.1
        speeds.append(float(np.average(v, weights=g.cell_area_km2)))
    assert 1.0 <= float(np.median(speeds)) <= 10.0


def test_a_restless_tempo_drives_faster_than_a_gentle_one():
    def mean_speed(tempo):
        cycle = GeologicCycle(gh.with_tectonic_tempo(dataclasses.replace(
            CycleConfig(), seed=7, width=96, height=48, duration_myr=120.0,
            breakup_end_myr=43.0, convergence_start_myr=55.0), tempo))
        for _ in range(20):
            cycle.step()
        return float(np.mean(cycle.plate_speed_deg_myr))

    assert mean_speed("restless") > 1.3 * mean_speed("gentle")


def test_an_authors_still_plate_stays_still_under_the_mantle():
    ids = np.full((48, 96), 9, dtype=np.int16)
    ids[:, 24:72] = 3
    cfg = dataclasses.replace(
        CycleConfig(), width=96, height=48, n_plates=2,
        plate_mask="initial_plates.png",
        plate_initial_speeds=((3, 0.6), (9, 0.0))).validate()
    cycle = GeologicCycle(cfg, None, ids)
    still = cycle.painted_numbers.index(9)
    moving = cycle.painted_numbers.index(3)
    assert cycle.plate_base_speed[still] == 0.0
    assert cycle.plate_base_speed[moving] == pytest.approx(0.6)
    for _ in range(16):
        cycle.step()
    assert cycle.plate_speed_deg_myr[still] == pytest.approx(0.0, abs=1e-9)
    assert cycle.plate_speed_deg_myr[moving] > 0.0


# -- plumes, provinces and tracks ----------------------------------------------


def test_plumes_are_born_erupt_a_head_and_die(long_run):
    cycle, history = long_run
    births = [plume for plume in cycle.plumes if plume.get("born_myr", -1) >= 0]
    assert births, "no plume was born in 600 million years"
    assert all(not plume.get("head") for plume in births)
    assert len(cycle.igneous_provinces) == len(births)
    for province in cycle.igneous_provinces:
        assert province["setting"] in ("continental", "oceanic")
        assert province["radius_km"] > cycle.cfg.hotspot_radius_km
    dead = [plume for plume in cycle.plumes
            if plume["born_myr"] + plume["life_myr"] < cycle.state.time_myr]
    assert dead, "no plume died in 600 million years"
    live = history.snapshots[-1].metrics["mantle"]["live_plumes"]
    assert {row["id"] for row in live}.isdisjoint(
        {plume["id"] for plume in dead})


def test_provinces_ride_their_plates_from_where_they_erupted(long_run):
    _cycle_, history = long_run
    moved = []
    for snapshot in history.snapshots:
        for province in snapshot.metrics["mantle"]["igneous_provinces"]:
            assert province["age_myr"] >= 0.0
            if province["age_myr"] >= 40.0:
                a, b = (np.radians(province["lat_lon"]),
                        np.radians(province["erupted_lat_lon"]))
                cos = (np.sin(a[0]) * np.sin(b[0])
                       + np.cos(a[0]) * np.cos(b[0]) * np.cos(a[1] - b[1]))
                moved.append(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))
    assert moved and float(np.median(moved)) > 3.0


def test_a_hotspot_track_runs_from_the_plume_back_along_its_plate(long_run):
    _cycle_, history = long_run
    mantle = history.snapshots[-1].metrics["mantle"]
    tracks = mantle["hotspot_tracks"]
    assert tracks
    spans = []
    for track in tracks:
        ages = [point[2] for point in track["points"]]
        assert ages == sorted(ages), "youngest link first"
        assert ages[-1] <= gh.HOTSPOT_TRACK_SPAN_MYR + 1e-6
        first, last = (np.radians(track["points"][0][:2]),
                       np.radians(track["points"][-1][:2]))
        cos = (np.sin(first[0]) * np.sin(last[0])
               + np.cos(first[0]) * np.cos(last[0]) * np.cos(first[1] - last[1]))
        spans.append(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))
    assert float(np.max(spans)) > 5.0


def test_the_mantle_and_the_phases_are_recorded(long_run):
    _cycle_, history = long_run
    phases = {snapshot.phase for snapshot in history.snapshots}
    assert history.snapshots[0].phase == "assembled supercontinent"
    assert phases <= {"assembled supercontinent", "breakup", "dispersal",
                      "reassembly"}
    assert "breakup" in phases
    for snapshot in history.snapshots:
        mantle = snapshot.metrics["mantle"]
        assert mantle["model"] == "convection_v1"
        assert len(mantle["upwelling_lat_lon"]) == 2
        assert 0.0 <= mantle["degree1_share"] <= 1.0


def test_a_supercontinent_assembles_and_the_mantle_breaks_it(long_run):
    cycle, history = long_run
    shares = [snapshot.metrics["largest_continental_component_share"]
              for snapshot in history.snapshots]
    assembled = [index for index, share in enumerate(shares) if share >= 0.75]
    assert assembled, "no supercontinent assembled"
    assert min(shares[assembled[0]:]) < 0.75, "the supercontinent never broke"
    assert cycle._supercontinent_rifts >= 1


def test_saved_history_and_foundation_carry_the_mantle(tmp_path, long_run):
    _cycle_, history = long_run
    manifest = gh.save_history(history, str(tmp_path), render_frames=False)
    assert manifest["model_scope"]["mantle_driver"] == "convection_v1"
    assert all(row["phase"] for row in manifest["snapshots"])
    mantle = manifest["selected_foundation"]["metrics"]["mantle"]
    assert "igneous_provinces" in mantle and "live_plumes" in mantle


# -- the finished world ----------------------------------------------------------


def test_a_deep_time_world_places_the_historys_provinces_and_plumes():
    from world.config import CONFIG
    from world.tectonics import Tectonics
    from world.tectonic_intent import seed_xyz

    cfg = dataclasses.replace(CONFIG, seed=60613, width=240, height=120,
                              n_igneous_provinces=2)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tectonics.run()
    mantle = {
        "igneous_provinces": [
            {"lat_lon": [10.0, 40.0], "age_myr": 300.0, "radius_km": 700.0,
             "plume": 4},
            {"lat_lon": [-35.0, -120.0], "age_myr": 20.0, "radius_km": 600.0,
             "plume": 9},
            {"lat_lon": [-34.0, -121.0], "age_myr": 50.0, "radius_km": 600.0,
             "plume": 2},
        ],
        "live_plumes": [{"id": 9, "lat_lon": [-20.0, 150.0], "born_myr": 1.0}],
    }
    tectonics.foundation = SimpleNamespace(manifest={
        "grid": {"radius_km": 6100.0}, "metrics": {"mantle": mantle}})
    tectonics._igneous_provinces()
    placed = tectonics.igneous_provinces
    # Youngest first; the 50 Myr one stands on the 20 Myr one's ground.
    assert [row["erupted_age_myr"] for row in placed] == [20.0, 300.0]
    np.testing.assert_allclose(placed[0]["xyz"], seed_xyz(-35.0, -120.0))
    assert placed[0]["radius_km"] == pytest.approx(600.0 / 6100.0 * grid.radius_km)
    roots = tectonics._history_plume_roots()
    np.testing.assert_allclose(roots[0], seed_xyz(-20.0, 150.0))


def test_an_ordinary_world_does_not_read_a_history():
    from world.config import CONFIG
    from world.tectonics import Tectonics

    cfg = dataclasses.replace(CONFIG, seed=60613, width=240, height=120)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    assert tectonics._history_provinces() is None
    assert tectonics._history_plume_roots() == []


# -- the timetable ---------------------------------------------------------------


def test_the_scripted_model_has_no_mantle_and_fixed_plumes():
    cycle = _cycle(mantle_model="scripted", duration_myr=60.0)
    history = cycle.run()
    assert cycle.mantle is None
    assert "mantle" not in history.snapshots[-1].metrics
    assert all("born_myr" not in plume for plume in cycle.plumes)
    assert all(snapshot.phase is None for snapshot in history.snapshots)


def test_an_unknown_mantle_model_is_refused():
    with pytest.raises(ValueError, match="mantle_model"):
        dataclasses.replace(CycleConfig(), mantle_model="lava lamp").validate()
