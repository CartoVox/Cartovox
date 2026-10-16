"""Deep Time leftovers from the September 2026 tester round (A-10).

Two contracts:

* a welded block moves as its members' torques balance, not as their
  average: two continents meeting off-centre carry a couple, and the joined
  block turns about a pivot inside it -- and the reassembly's steering moves
  the block without straightening that turn out;
* the crust an overlap squeezes out is conserved: what finds no coast
  within the reach stays in the overlap as thickening instead of vanishing.

The cohort behind both is in
docs/scientific-evidence/deep-time-welded-rotation-2026-09-27/.
"""
import dataclasses

import numpy as np
import pytest

from world.geologic_history import CONTINENTAL, CycleConfig, GeologicCycle


def _cycle(**overrides):
    base = dict(seed=7, width=96, height=48, duration_myr=360.0,
                breakup_end_myr=360.0 * 0.36,
                convergence_start_myr=360.0 * 0.46)
    base.update(overrides)
    return GeologicCycle(dataclasses.replace(CycleConfig(), **base).validate())


def _two_blocks(cycle, north_deg, south_deg):
    """Plate 0 north of the equator, plate 1 south of it, both at lon 0."""
    g = cycle.grid
    lat, lon = g.lat2d_deg, np.rad2deg(g.lon2d)
    plate = np.full((g.h, g.w), 2, dtype=np.int16)
    band = np.abs(lon) < 20.0
    plate[band & (lat > 0) & (lat < north_deg)] = 0
    plate[band & (lat < 0) & (lat > -south_deg)] = 1
    return plate


def _mismatch(cycle, cells, shared, own):
    """Area-weighted mean square of the velocity change over some cells."""
    g = cycle.grid
    change = np.cross(np.asarray(shared) - np.asarray(own), g.xyz[cells])
    area = g.cell_area_km2[cells]
    return float(np.sum(area * np.sum(change ** 2, axis=1)) / area.sum())


def _weld(cycle, plate, angular):
    for index, vector in enumerate(angular):
        speed = float(np.linalg.norm(vector))
        cycle.plate_euler_xyz[index] = np.asarray(vector) / speed
        cycle.plate_speed_deg_myr[index] = speed
    cycle.plate_group_id[1] = 0
    cycle._synchronise_plate_groups(plate, {0})
    return cycle.plate_euler_xyz[0] * cycle.plate_speed_deg_myr[0]


def test_two_blocks_meeting_off_centre_turn_about_a_pivot_between_them():
    cycle = _cycle()
    plate = _two_blocks(cycle, 20.0, 20.0)
    # Plate 0 drives east, plate 1 west: a couple about the point between
    # them. Their average angular velocity is exactly zero.
    angular = [np.array([0.0, 0.0, 0.5]), np.array([0.0, 0.0, -0.5])]
    shared = _weld(cycle, plate, angular)
    assert np.allclose(cycle.plate_euler_xyz[1], cycle.plate_euler_xyz[0])
    assert cycle.plate_speed_deg_myr[1] == cycle.plate_speed_deg_myr[0]
    # The joined block spins about the pivot at (0 N, 0 E) between the two.
    pivot = np.array([1.0, 0.0, 0.0])
    assert abs(float(shared.dot(pivot))) / np.linalg.norm(shared) > 0.99
    assert np.linalg.norm(shared) > 0.1

    def total(candidate):
        return sum(_mismatch(cycle, plate == index, candidate, angular[index])
                   * float(cycle.grid.cell_area_km2[plate == index].sum())
                   for index in (0, 1))
    # It is the rigid motion that keeps the most of what the two were doing:
    # a stop (their average) and any nearby turn keep less.
    assert total(shared) < total(np.zeros(3))
    for step in (np.array([0.02, 0, 0]), np.array([0, 0.02, 0]),
                 np.array([0, 0, 0.02])):
        assert total(shared) < total(shared + step)
        assert total(shared) < total(shared - step)


def test_a_large_plate_carries_a_small_one_instead_of_meeting_it_half_way():
    cycle = _cycle()
    plate = _two_blocks(cycle, 40.0, 6.0)
    angular = [np.array([0.0, 0.0, 0.5]), np.array([0.0, -0.5, 0.0])]
    shared = _weld(cycle, plate, angular)
    mean = (angular[0] + angular[1]) / 2.0
    big, small = plate == 0, plate == 1
    # The big plate's ground barely changes course; the small one's does.
    assert _mismatch(cycle, big, shared, angular[0]) \
        < 0.2 * _mismatch(cycle, small, shared, angular[1])
    # The average would have turned the big plate half way to the small
    # plate's course.
    assert _mismatch(cycle, big, shared, angular[0]) \
        < 0.2 * _mismatch(cycle, big, mean, angular[0])


def test_only_a_group_that_gained_a_member_is_given_a_new_motion():
    cycle = _cycle(collision_weld_myr=0.0)
    calls = []
    real = cycle._synchronise_plate_groups
    cycle._synchronise_plate_groups = lambda plate_id=None, groups=None: (
        calls.append(sorted(groups)), real(plate_id, groups))
    cycle._suture_contact_km = {}
    cycle._apply_sutures(5.0)
    assert calls == []
    cycle._suture_contact_km = {(2, 3): 2000.0}
    cycle._apply_sutures(5.0)
    assert calls == [[2]]
    # The same pair next step is already one group: nothing to rebalance.
    cycle._apply_sutures(5.0)
    assert calls == [[2]]


def test_steering_moves_a_welded_block_but_keeps_its_turn():
    cycle = _cycle()
    for _ in range(4):
        cycle.step()
    crust = cycle.state.crust_kind == CONTINENTAL
    carrying = [p for p in range(cycle.cfg.n_plates)
                if (crust & (cycle.state.plate_id == p)).any()
                and p not in set(cycle.aloof_plates.tolist())]
    first, second = carrying[:2]
    cycle.plate_group_id[:] = np.arange(cycle.cfg.n_plates)
    cycle.plate_group_id[second] = first
    members = np.array([first, second])
    g = cycle.grid
    carried = crust & np.isin(cycle.state.plate_id, members)
    centre = np.sum(g.xyz[carried] * g.cell_area_km2[carried][:, None], axis=0)
    centre /= np.linalg.norm(centre)
    # A slide plus a turn about the block's own middle.
    slide = np.cross(centre, np.array([0.0, 0.0, 1.0]))
    slide = slide / np.linalg.norm(slide) * 0.4
    angular = slide + 0.3 * centre
    cycle.plate_euler_xyz[members] = angular / np.linalg.norm(angular)
    cycle.plate_speed_deg_myr[members] = np.linalg.norm(angular)
    cycle._steer_motions(cycle.cfg.convergence_start_myr)
    after = cycle.plate_euler_xyz[first] * cycle.plate_speed_deg_myr[first]
    assert np.allclose(cycle.plate_euler_xyz[second], cycle.plate_euler_xyz[first])
    assert float(after.dot(centre)) == pytest.approx(0.3, abs=1e-9)
    assert not np.allclose(after - 0.3 * centre, slide), "the slide is steered"


def test_crust_with_nowhere_to_go_thickens_instead_of_vanishing():
    # With no reach nothing can escape, so the overlap must keep all of its
    # crust -- exactly what a collision without escape does.
    nowhere = _cycle(duration_myr=120.0, collision_escape_reach_deg=0.0).run()
    no_escape = _cycle(duration_myr=120.0, collision_escape_share=0.0).run()
    assert sum(row.get("continental_collision", 0)
               for row in nowhere.event_ledger) > 0
    assert all(row.get("continental_escape", 0) == 0
               for row in nowhere.event_ledger)
    for a, b in zip(nowhere.snapshots, no_escape.snapshots):
        assert np.array_equal(a.state.crust_thickness_km,
                              b.state.crust_thickness_km)
        assert np.array_equal(a.state.elevation_m, b.state.elevation_m)


def test_a_run_whose_plates_never_weld_never_rebalances_a_group():
    cycle = _cycle(duration_myr=120.0, collision_weld_myr=1.0e9)

    def refuse(*args, **kwargs):
        raise AssertionError("no group formed, so none may be rebalanced")
    cycle._synchronise_plate_groups = refuse
    history = cycle.run()
    assert len(np.unique(history.snapshots[-1].plate_group_id)) \
        == cycle.cfg.n_plates


# --- A-10b: a weld needs a front, and supercontinents rift ------------------


def test_a_touch_is_not_a_suture():
    cycle = _cycle(collision_weld_myr=10.0, weld_min_contact_km=500.0)
    # One cell's worth of contact, however long it lasts, never welds.
    for _ in range(6):
        cycle._suture_contact_km = {(0, 1): 120.0}
        cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] != cycle.plate_group_id[1]
    # A front has to be held: a dip below the length restarts the clock.
    cycle._suture_contact_km = {(0, 1): 900.0}
    cycle._apply_sutures(5.0)
    cycle._suture_contact_km = {(0, 1): 120.0}
    cycle._apply_sutures(5.0)
    cycle._suture_contact_km = {(0, 1): 900.0}
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] != cycle.plate_group_id[1]
    cycle._apply_sutures(5.0)
    assert cycle.plate_group_id[0] == cycle.plate_group_id[1]


def test_the_contact_is_measured_along_the_front_in_km():
    cycle = _cycle()
    cycle.step()
    for pair, km in cycle._suture_contact_km.items():
        assert pair[0] < pair[1] and km > 0.0
    widths = np.sqrt(cycle.grid.cell_area_km2)
    # Nothing shorter than half the narrowest cell can be recorded.
    assert all(km >= 0.5 * widths.min() - 1e-9
               for km in cycle._suture_contact_km.values())


def _weld_all(cycle, order):
    for first, second in order:
        cycle._suture_contact_km = {(first, second): 5000.0}
        cycle._apply_sutures(cycle.cfg.collision_weld_myr)


def test_a_supercontinent_rifts_along_its_last_suture_after_its_tenure():
    # Tenure is the timetable's clock; the mantle driver has none.
    cycle = _cycle(supercontinent_tenure_myr=20.0, supercontinent_share=0.1,
                   collision_weld_myr=0.0, mantle_model="scripted")
    carrying = [p for p in range(cycle.cfg.n_plates)
                if ((cycle.state.crust_kind == CONTINENTAL)
                    & (cycle.state.plate_id == p)).any()]
    first, second, third = carrying[:3]
    _weld_all(cycle, [(first, second), (second, third)])
    group = cycle.plate_group_id[first]
    assert cycle.plate_group_id[third] == group
    plate, crust = cycle.state.plate_id, cycle.state.crust_kind
    # Hold the share for less than the tenure: still one plate.
    cycle._rift_supercontinents(10.0, plate, crust, 10.0)
    assert cycle.plate_group_id[third] == group
    before = cycle.plate_euler_xyz.copy()
    cycle._rift_supercontinents(10.0, plate, crust, 20.0)
    # The last weld (the third block) comes undone; the first stays welded.
    assert cycle.plate_group_id[first] == cycle.plate_group_id[second]
    assert cycle.plate_group_id[third] != cycle.plate_group_id[first]
    assert cycle._supercontinent_rifts == 1 and cycle._last_rift_myr == 20.0
    # The two sides move apart, and the summons waits a whole cycle again.
    assert not np.allclose(cycle.plate_euler_xyz[third],
                           cycle.plate_euler_xyz[first])
    assert not np.allclose(before[third], cycle.plate_euler_xyz[third])
    assert cycle._convergence_from == pytest.approx(
        20.0 + cycle.cfg.convergence_start_myr)
    # The half that is left remembers its own weld, and can rift in turn.
    assert cycle._group_history[int(cycle.plate_group_id[first])][:2] == (
        (min(first, second),), (max(first, second),))


def test_after_a_rift_the_phase_starts_again():
    from world.geologic_history import cycle_phase
    cfg = dataclasses.replace(CycleConfig(), breakup_end_myr=150.0,
                              convergence_start_myr=190.0)
    assert cycle_phase(cfg, 300.0) == "reassembly"
    assert cycle_phase(cfg, 300.0, 280.0) == "breakup"
    assert cycle_phase(cfg, 450.0, 280.0) == "dispersal"
    assert cycle_phase(cfg, 480.0, 280.0) == "reassembly"


def test_a_whole_cycle_rifts_its_supercontinent_unless_tenure_is_off():
    long = dict(duration_myr=420.0, breakup_end_myr=420.0 * 0.36,
                convergence_start_myr=420.0 * 0.46)
    frozen = _cycle(supercontinent_tenure_myr=0.0, **long)
    frozen.run()
    assert frozen._supercontinent_rifts == 0
    cycling = _cycle(**long)
    history = cycling.run()
    assert cycling._supercontinent_rifts >= 1
    rifted = [s for s in history.snapshots if s.last_rift_myr is not None]
    assert rifted and all(s.age_myr >= s.last_rift_myr for s in rifted)
