"""Deep Time plates that carry whole continents, at varied sizes.

The v0.9.1 tester: "the plates and landforms don't line up as they should
(continental plates vs. oceanic plates). They're just random blobs about the
same sizes." Evidence: docs/scientific-evidence/deep-time-continent-plates-
2026-09-25.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.geologic_history import (CONTINENTAL, CycleConfig, GeologicCycle,
                                    plate_domain)


def _cycle(seed, **overrides):
    settings = {"seed": seed, "width": 120, "height": 60, "n_plates": 12}
    settings.update(overrides)
    return GeologicCycle(dataclasses.replace(CycleConfig(), **settings))


def _gini(values):
    v = np.sort(np.asarray(values, dtype=float))
    n = len(v)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(v) / (n * v.sum()))


def test_continent_aware_is_the_default_and_legacy_is_the_even_mosaic():
    assert CycleConfig().plate_layout == "continent_aware_v1"
    legacy = _cycle(7, plate_layout="legacy")
    assert legacy.plate_reach is None and legacy.continent_plate_id is None
    plain = plate_domain(legacy.noise, legacy.grid.xyz, legacy.plate_seed_xyz)
    assert np.array_equal(legacy.state.plate_id, plain)
    with pytest.raises(ValueError, match="plate_layout"):
        CycleConfig(plate_layout="pangaea").validate()


@pytest.mark.parametrize("seed", [1, 3, 12])
def test_no_ocean_plate_starts_with_a_slice_of_the_continent(seed):
    cycle = _cycle(seed)
    crust = cycle.state.crust_kind == CONTINENTAL
    carried = cycle.continental_plate_count
    assert carried > 0
    assert (cycle.state.plate_id[crust] < carried).all()


@pytest.mark.parametrize("seed", [1, 3, 12])
def test_the_sea_is_split_the_way_the_continent_is(seed):
    # The mosaic every later step recomputes gives each crust cell to the
    # continental plate it was drawn onto: a coast is the middle of a plate.
    cycle = _cycle(seed)
    crust = cycle.initial_mask
    owner = plate_domain(cycle.noise, cycle.grid.xyz, cycle.plate_seed_xyz,
                         reach=cycle.plate_reach)
    assert np.array_equal(owner[crust], cycle.continent_plate_id[crust])
    assert np.array_equal(cycle.state.plate_id[crust], owner[crust])


def _ocean_share_error(cycle, plate_id):
    carried = cycle.continental_plate_count
    area = np.bincount(plate_id.ravel(), weights=cycle.grid.cell_area_km2.ravel(),
                       minlength=cycle.cfg.n_plates)[carried:]
    return float(np.abs(area / area.sum() - cycle._ocean_share).sum())


@pytest.mark.parametrize("seed", [1, 3, 12])
def test_ocean_plates_hold_their_shares_and_the_continents_their_crust(seed):
    """Each ocean plate holds a log-normal share of the ocean plates' area
    through the run, nearer it than the plain mosaic comes, while every
    continental plate keeps its crust (packet
    docs/scientific-evidence/deep-time-plate-shares-2026-11-12)."""
    cycle = _cycle(seed)
    for _ in range(8):
        cycle.step()
    state = cycle.state
    plain = plate_domain(cycle.noise, cycle.grid.xyz, cycle.plate_seed_xyz,
                         reach=cycle.plate_reach)
    assert _ocean_share_error(cycle, state.plate_id) < 0.6 * _ocean_share_error(cycle, plain)
    carried = cycle.continental_plate_count
    held = cycle._held_mosaic()
    kept = (plain < carried) & (state.crust_kind == CONTINENTAL)
    # Crust a continental plate owns in the plain mosaic stays its, while
    # the ocean plates' boundaries move.
    assert kept.any() and np.array_equal(held[kept], plain[kept])
    assert np.any(held[plain >= carried] != plain[plain >= carried])


def test_plates_start_less_alike_in_size_than_the_even_mosaic():
    area = None
    spread = {"legacy": [], "continent_aware_v1": []}
    for seed in range(1, 9):
        for layout in spread:
            cycle = _cycle(seed, plate_layout=layout)
            area = cycle.grid.cell_area_km2
            plates = cycle.state.plate_id
            spread[layout].append(_gini(
                [area[plates == p].sum() for p in np.unique(plates)]))
    assert np.median(spread["continent_aware_v1"]) > np.median(spread["legacy"])


def test_zero_spread_and_margin_are_accepted_and_bounds_are_checked():
    _cycle(5, plate_size_spread=0.0, continental_size_spread=0.0,
           continental_margin_deg=0.0)
    for field, value in (("plate_size_spread", 2.0),
                         ("continental_size_spread", -0.1),
                         ("ocean_plate_reach_deg", 45.0),
                         ("continental_margin_deg", 25.0)):
        with pytest.raises(ValueError, match=field):
            dataclasses.replace(CycleConfig(), **{field: value}).validate()


def test_placed_plates_still_land_where_the_author_put_them():
    cycle = _cycle(9, n_plates=10, plate_hints=((10.0, 20.0, 90.0),))
    lat, lon = np.radians(10.0), np.radians(20.0)
    point = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                      np.sin(lat)])
    assert float(np.max(cycle.plate_seed_xyz @ point)) > 0.9999
