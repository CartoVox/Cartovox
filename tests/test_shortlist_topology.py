"""One seed keeps its global kinematics across shortlist and production grids."""
import copy
import dataclasses
from unittest.mock import patch

import numpy as np
import pytest

from world.config import CONFIG
from world.presets import get_preset_config
from world.preview import generate_preview
from world.sphere import Grid
from world.tectonics import Tectonics


def tectonics(width, seed=1808296636, intent=None, rng=None):
    cfg = dataclasses.replace(get_preset_config('balanced'), seed=seed,
                              width=width, height=width//2, center_continents=False)
    tec = Tectonics(Grid(width, width//2, cfg.radius_km), cfg,
                    rng if rng is not None else np.random.default_rng(seed))
    tec.intent = intent
    tec.build_plates()
    return tec


@pytest.mark.parametrize('seed', [1808296636, 1221730512, 20261020])
def test_spreading_systems_and_euler_poles_are_identical_at_every_tier(seed):
    reference = tectonics(240, seed)
    for width in [360, 720, 1440]:
        actual = tectonics(width, seed)
        assert actual.motion_reference_grid == (240, 120)
        assert actual.grid.w == width
        assert [a['pair'] for a in actual.primary_ridge_anchors] == [
            a['pair'] for a in reference.primary_ridge_anchors]
        np.testing.assert_array_equal(
            [a['xyz'] for a in actual.primary_ridge_anchors],
            [a['xyz'] for a in reference.primary_ridge_anchors])
        np.testing.assert_array_equal([p.euler for p in actual.plates],
                                      [p.euler for p in reference.plates])


def test_reference_uses_the_supplied_rng_state_without_consuming_the_main_stream():
    rng = np.random.Generator(np.random.Philox(1821))
    rng.random(17)  # A caller may supply an advanced stream, not default_rng(seed).
    reference = tectonics(240, rng=copy.deepcopy(rng))
    actual = tectonics(360, rng=copy.deepcopy(rng))
    np.testing.assert_array_equal([p.euler for p in actual.plates],
                                  [p.euler for p in reference.plates])
    np.testing.assert_array_equal(actual.rng.random(16), reference.rng.random(16))


def test_pinned_drift_bearings_and_cratons_survive_the_shared_reference():
    from world.tectonic_intent import bearing_vector, normalise
    intent = normalise({'plates': [
        {'id': 'north', 'lat': 35, 'lon': -30, 'drift_bearing_deg': 90}],
        'cratons': [{'id': 'shield', 'lat': 20, 'lon': 10, 'radius_km': 1500}]})
    for width in [240, 720]:
        actual = tectonics(width, intent=intent)
        desired = bearing_vector(35, -30, 90)
        velocity = actual.plates[0].velocity(actual.plates[0].seed_xyz)
        assert np.dot(velocity / np.linalg.norm(velocity), desired) > .999999
        assert actual.cratons[0]['intent_id'] == 'shield'
        assert actual.intent == intent


def test_shortlist_does_not_secretly_build_a_larger_grid():
    original = Tectonics.__init__
    grids = []

    def record(self, grid, *args, **kwargs):
        grids.append((grid.w, grid.h))
        original(self, grid, *args, **kwargs)

    with patch.object(Tectonics, '__init__', record):
        result = generate_preview(1808296636, width=240, height=120, include_image=False)
    assert grids == [(240, 120)]
    assert result['preview']['resolution'] == [240, 120]


def test_import_refit_keeps_its_authored_boundary_geometry():
    tec = tectonics(240, seed=991)
    land = (tec.craton_field > 0)
    poles = np.array([p.euler.copy() for p in tec.plates])
    result = tec.refit_plates_to_land(land)
    np.testing.assert_array_equal(poles, [p.euler for p in tec.plates])
    assert result['kind'] == 'import_plate_refit'


def test_authored_plate_guides_do_not_use_reference_plates():
    grid = Grid(360, 180, CONFIG.radius_km)
    owners = (grid.lon2d_deg > 0).astype(np.int32)
    land = (np.abs(grid.lat2d_deg) < 45) & (np.abs(grid.lon2d_deg) < 90)
    guide = {'plate_id': owners, 'authored_land': land, 'report': {}}
    cfg = dataclasses.replace(CONFIG, seed=991, width=360, height=180)
    tec = Tectonics(grid, cfg, np.random.default_rng(991), plate_guide=guide)
    tec.build_plates()
    tec.classify_boundaries()
    np.testing.assert_array_equal(tec.plate_id, owners)
    assert tec.motion_reference_grid == (360, 180)


# Only the two reported Balanced seeds are pinned. Shared motions improve the
# average, not every world: in the epoch-73 measurement
# (docs/scientific-evidence/shortlist-topology-2026-10-20) Drowned 1808296636
# still moves 21.5 points of largest-landmass share at Quick, Drowned 1234567
# 11.5 at Sketch and Balanced 60613 39.5 at Full, where a thin bridge in the
# 240-wide shortlist splits on the finer grid. Those are open research items,
# not cases this test is meant to pass.
@pytest.mark.parametrize('seed', [1808296636, 1221730512])
def test_the_reported_shortlist_worlds_keep_their_landmass_share_at_build_detail(seed):
    coarse = generate_preview(seed, width=240, height=120, include_image=False)
    for tier in ['sketch', 'quick', 'full']:
        detail = generate_preview(seed, tier=tier, include_image=False)
        gap = abs(coarse['metrics']['largest_land_share']
                  - detail['metrics']['largest_land_share'])*100
        assert gap < 3, (seed, tier, gap)
