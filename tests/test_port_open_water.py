"""A port faces water a ship can leave: the world's largest sea, or a sea
another harbour shares (civilization._open_water)."""
from types import SimpleNamespace

import numpy as np

from world.civilization import Civilization
from world.sphere import Grid


def _civilization(land, places):
    civ = Civilization.__new__(Civilization)
    civ.g = Grid(land.shape[1], land.shape[0], 1000.)
    civ.land = land
    civ.hydro = SimpleNamespace(lake=np.zeros_like(land))
    civ.cfg = SimpleNamespace(port_max_coast_km=1., port_share=.5)
    civ.cradles, civ.secondary = [], []
    civ.towns = [{"row": r, "col": c, "coast_distance_km": 0., "shore_distance_km": 0., "harbour": h}
                 for r, c, h in places]
    return civ


def test_a_town_whose_only_sea_is_a_pocket_no_ship_can_leave_is_no_port():
    land = np.zeros((32, 64), bool)
    land[4:12, 4:40] = True
    land[6:8, 30:33] = False          # a pocket of sea, the town at its shore alone on it
    land[7:9, 16:22] = False          # a sea two towns share, at two quays
    land[6, 36] = False               # one sea cell, two towns on its one quay
    civ = _civilization(land, [
        (5, 31, .9),                  # t1: the pocket's shore
        (6, 17, .8), (9, 20, .3),     # t2, t3: the shared sea
        (5, 36, .7), (7, 36, .7),     # t4, t5: the one cell
        (11, 12, .5), (11, 20, .4),   # t6, t7: the ocean shore
        (11, 30, .6),                 # t8: the ocean shore
    ])
    assert civ._open_water(civ.towns) == [False, True, True, False, False, True, True, True]
    civ._mark_ports()
    # The better-sheltered half of the eight near the sea are t1, t2, t4 and
    # t5; of them only t2 is on water a ship can leave. No less-sheltered
    # town takes the others' place: the shelter a port needs is unchanged.
    assert [town["port"] for town in civ.towns] == [False, True, False, False, False, False, False, False]
    assert all(town["coastal"] for town in civ.towns)


def test_a_lone_harbour_on_the_open_sea_is_a_port():
    # The world's largest sea is open water, though no other harbour is on it.
    land = np.zeros((32, 64), bool)
    land[4:12, 4:40] = True
    civ = _civilization(land, [(11, 12, .5)])
    assert civ._open_water(civ.towns) == [True]
    civ._mark_ports()
    assert civ.towns[0]["port"] is True


def test_no_place_near_the_sea_reads_no_water():
    civ = _civilization(np.ones((8, 16), bool), [(3, 3, .5)])
    civ.towns[0]["coast_distance_km"] = 999.
    del civ.hydro
    assert civ._open_water(civ.towns) == [False]
