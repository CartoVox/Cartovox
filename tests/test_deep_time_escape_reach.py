"""How far a collision's escaping crust may travel (Deep Time, 2026-10-15).

Each collision reaches as far as its front is wide, the front read from the
overlap the step made and the distance the two plates closed in it, between
``collision_escape_min_reach_deg`` and ``collision_escape_reach_deg``. The
cohort is in docs/scientific-evidence/deep-time-plates-2026-10-15/.
"""
import dataclasses

import numpy as np
import pytest

from world.geologic_history import CycleConfig, GeologicCycle


def _cycle(**overrides):
    base = dict(seed=7, width=240, height=120, duration_myr=360.0,
                breakup_end_myr=360.0 * 0.36,
                convergence_start_myr=360.0 * 0.46)
    base.update(overrides)
    return GeologicCycle(dataclasses.replace(CycleConfig(), **base).validate())


def _meridian_front(cycle, half_length_deg):
    """One front on the meridian through lon 0, between plates 0 and 1."""
    g = cycle.grid
    lat, lon = g.lat2d_deg, np.rad2deg(g.lon2d)
    column = int(np.argmin(np.abs(lon[0])))
    labels = np.full((g.h, g.w), -1, dtype=np.int64)
    rows = np.abs(lat[:, column]) < half_length_deg
    labels[rows, column] = 0
    first = np.zeros((g.h, g.w), dtype=np.int16)
    second = np.ones((g.h, g.w), dtype=np.int16)
    return labels, first, second


def _still(cycle):
    cycle.plate_speed_deg_myr[:] = 0.0


def test_a_front_reaches_as_far_as_it_is_wide():
    cycle = _cycle()
    _still(cycle)
    labels, first, second = _meridian_front(cycle, 5.0)
    reach = cycle._escape_reach_deg(labels, 1, first, second, 5.0)
    # Ten degrees of front, one 1.5-degree cell deep.
    assert reach[0] == pytest.approx(10.0, abs=1.5)


def test_reach_stays_between_the_old_four_degrees_and_indochinas_fifteen():
    cycle = _cycle()
    _still(cycle)
    labels, first, second = _meridian_front(cycle, 30.0)
    assert cycle._escape_reach_deg(labels, 1, first, second, 5.0)[0] \
        == pytest.approx(15.0)
    # Two cells either side of the equator: a three-degree front.
    labels, first, second = _meridian_front(cycle, 0.8)
    assert np.count_nonzero(labels >= 0) == 2
    assert cycle._escape_reach_deg(labels, 1, first, second, 5.0)[0] \
        == pytest.approx(4.0)


def test_a_front_closing_faster_than_a_cell_is_read_through_its_depth():
    # The overlap a step makes is as deep as the plates closed in it, so a
    # strip of cells 1.5 degrees wide is read as a front of its area over
    # the 4.5 degrees the plates closed: a third of its length.
    cycle = _cycle()
    _still(cycle)
    cycle.plate_euler_xyz[0] = np.array([0.0, 0.0, 1.0])
    cycle.plate_speed_deg_myr[0] = 0.9          # 4.5 degrees in 5 Myr
    labels, first, second = _meridian_front(cycle, 15.0)
    reach = cycle._escape_reach_deg(labels, 1, first, second, 5.0)
    cells = np.count_nonzero(labels >= 0)
    lat = cycle.grid.lat2d_deg[labels >= 0]
    closing = 4.5 * float(np.mean(np.cos(np.radians(lat))))
    assert reach[0] == pytest.approx(cells * 1.5 * 1.5 / closing, rel=0.05)
    assert reach[0] < 0.5 * cells * 1.5


def test_no_ceiling_means_no_escape_and_the_floor_never_exceeds_it():
    cycle = _cycle(collision_escape_reach_deg=0.0)
    labels, first, second = _meridian_front(cycle, 5.0)
    assert cycle._escape_reach_deg(labels, 1, first, second, 5.0)[0] == 0.0
    cycle = _cycle(collision_escape_reach_deg=2.0)
    _still(cycle)
    assert cycle._escape_reach_deg(labels, 1, first, second, 5.0)[0] \
        == pytest.approx(2.0)
    with pytest.raises(ValueError):
        dataclasses.replace(CycleConfig(),
                            collision_escape_min_reach_deg=-1.0).validate()


def test_a_run_lets_some_collision_reach_past_four_degrees():
    cycle = _cycle(width=96, height=48, duration_myr=200.0,
                   breakup_end_myr=72.0, convergence_start_myr=92.0)
    seen = []
    original = cycle._escape_reach_deg

    def record(*args, **kwargs):
        reach = original(*args, **kwargs)
        seen.append(reach.copy())
        return reach
    cycle._escape_reach_deg = record
    history = cycle.run()
    reaches = np.concatenate(seen)
    assert reaches.min() >= 4.0 - 1e-9 and reaches.max() <= 15.0 + 1e-9
    assert reaches.max() > 4.0
    assert sum(row.get("continental_escape", 0)
               for row in history.event_ledger) > 0
