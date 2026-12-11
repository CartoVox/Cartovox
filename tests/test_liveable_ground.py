"""No one settles on an ice sheet or where no month thaws: a tidally locked
world's night side, at -100 C, took cities and realm seats because the
harbour, workable ground and nearby mountains still scored there (world
sweep, 2026-12-11)."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.biomes import BIOME_INDEX
from world.civilization import THAW_LINE_C, Civilization, liveable_ground
from world.config import CONFIG
from world.sphere import Grid


def _scored(warmest, ice):
    width, height = 40, 20
    shape = (height, width)
    grid = Grid(width, height, CONFIG.radius_km)
    seasons = {str(i): {"temperature": warmest - d} for i, d in enumerate((20.0, 10.0, 0.0, 10.0))}
    climate = SimpleNamespace(
        temp_annual=warmest - 10.0, temp_coldest=warmest - 20.0, temp_warmest=warmest,
        precip_annual=np.full(shape, 600.0), seasons=seasons, ice_fraction=ice)
    hydro = SimpleNamespace(
        max_slope=np.full(shape, 0.006), discharge_m3yr=np.full(shape, 2.0e8),
        drainage_km2=np.full(shape, 4000.0), water=np.zeros(shape, bool), tides=None,
        is_river=np.zeros(shape, bool), lake=np.zeros(shape, bool),
        discharge_min_m3s=np.zeros(shape, np.float32), channel_regime_id=np.zeros(shape, np.int8))
    land = np.ones(shape, bool)
    land[:, :3] = False                     # a coast, so the harbour scores
    civ = Civilization(
        grid, replace(CONFIG, width=width, height=height), np.full(shape, 250.0),
        land, climate, hydro, np.full(shape, BIOME_INDEX["tundra"], np.int16),
        np.zeros(shape), np.full(shape, 1.0))
    return civ.score()


def test_frozen_and_ice_covered_ground_scores_nothing():
    shape = (20, 40)
    warmest = np.full(shape, 8.0)
    warmest[:, 20:] = -60.0                 # the night side
    ice = np.zeros(shape)
    ice[10:, :20] = 1.0                     # an ice sheet on the day side
    suitability = _scored(warmest, ice)
    assert suitability[:10, 3:12].max() > 0.1
    assert suitability[:, 24:].max() == 0.0
    assert suitability[12:, 3:16].max() == 0.0


def test_the_thaw_line_rises_from_none_to_full():
    cold, warm = THAW_LINE_C
    values = liveable_ground(np.array([cold - 1.0, cold, (cold + warm) / 2, warm, warm + 5.0]))
    np.testing.assert_allclose(values, [0.0, 0.0, 0.5, 1.0, 1.0])
    assert liveable_ground(np.array([10.0]), np.array([0.75]))[0] == 0.25


def test_ground_drawn_as_ice_cap_scores_nothing_whatever_its_ice_fraction():
    # A surveyed ice shelf: the ice cap biome, no ice fraction, a summer at 5 C.
    values = liveable_ground(np.array([5.0, 5.0]), np.zeros(2),
                             np.array([BIOME_INDEX["ice_cap"], BIOME_INDEX["tundra"]]))
    np.testing.assert_array_equal(values, [0.0, 1.0])


def test_realms_measure_their_ruled_share_over_liveable_ground():
    from world.settlement import Settlements as Settlement
    land = np.ones((4, 6), bool)
    land[:, 0] = False
    settle = Settlement.__new__(Settlement)
    settle.land = land
    settle.civ = SimpleNamespace(liveable=np.zeros((4, 6), bool))
    # Nothing liveable recorded at all: every land cell counts, as before.
    np.testing.assert_array_equal(settle._rulable(), land)
    liveable = np.zeros((4, 6), bool)
    liveable[:2, :] = True                 # the thawed half
    settle.civ = SimpleNamespace(liveable=liveable)
    np.testing.assert_array_equal(settle._rulable(), land & liveable)
    settle.civ = SimpleNamespace()         # a civilisation without the field
    np.testing.assert_array_equal(settle._rulable(), land)
