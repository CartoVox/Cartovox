"""A whole rebuild keeps every realm whose homeland still has land.

A two-stroke raise over a fifth of the land re-ranked the towns, and the seat
solve, picking the strongest towns afresh, did not seat two realms again
(4.3% and 1.7% of the territory) while their capitals still stood.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world import name_continuity as nc
from world.settlement import Settlements
from world.sphere import Grid


def _settle(pool, previous, homeland, land, *, cradles=(), removed=()):
    grid = Grid(48, 24, 6371.0)
    settle = Settlements.__new__(Settlements)
    settle.g, settle.land = grid, land
    settle.civ = SimpleNamespace(cradles=list(cradles), secondary=[], towns=list(pool) + list(removed))
    settle.previous_seats = {key: nc._cell(grid, *cell) for key, cell in previous.items()}
    settle.previous_seat_rows = None
    settle.previous_realm = homeland
    settle.seat_successors, settle.realms_ended = {}, []
    return settle


def test_a_previous_seat_is_seated_again_wherever_it_now_ranks():
    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    strong, weak = {"row": 4, "col": 4}, {"row": 12, "col": 30}
    settle = _settle([strong, weak], {"C2": (12, 30)}, homeland, land, cradles=[{"row": 20, "col": 2}])
    # The weak town was C2's seat; the solve would have taken the strong one.
    assert settle._previous_realm_seats([strong, weak], 1, 99) == {1: "C2"}
    assert settle.seat_successors == {} and settle.realms_ended == []


def test_a_realm_whose_capital_is_gone_seats_the_best_town_of_its_homeland():
    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    homeland[10:16, 20:30] = 1                       # C2's ground
    outside, inside_best, inside = {"row": 4, "col": 4}, {"row": 11, "col": 22}, {"row": 14, "col": 28}
    pool = [outside, inside_best, inside]
    # C2's capital stood at (12, 40), where no town stands now.
    settle = _settle(pool, {"C2": (12, 40)}, homeland, land, cradles=[{"row": 20, "col": 2}])
    homeland[12, 40] = 1
    assert settle._previous_realm_seats(pool, 1, 99) == {1: "C2"}
    assert settle.seat_successors == {"C2": nc._cell(settle.g, 11, 22)}


def test_a_realm_ends_only_when_its_land_or_every_town_on_it_is_gone():
    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    homeland[2:4, 40:44] = 1                          # C2: drowned below
    homeland[18:20, 40:44] = 2                        # C3: land, but no town
    land[2:4, 40:44] = False
    pool = [{"row": 8, "col": 8}]
    settle = _settle(pool, {"C2": (3, 42), "C3": (19, 42)}, homeland, land,
                     cradles=[{"row": 20, "col": 2}])
    assert settle._previous_realm_seats(pool, 1, 99) == {}
    assert settle.realms_ended == [{"id": "C2", "reason": "land"}, {"id": "C3", "reason": "town"}]


def test_a_realm_the_author_removed_stays_down_and_a_seat_now_a_hearth_is_the_hearths():
    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    homeland[:, 24:] = 1
    homeland[:, :24] = 2
    near_removed, near_hearth = {"row": 6, "col": 31}, {"row": 16, "col": 11}
    removed = {"row": 6, "col": 30, "no_seat": True}
    pool = [near_removed, near_hearth]
    settle = _settle(pool, {"C2": (6, 30), "C3": (16, 10)}, homeland, land,
                     cradles=[{"row": 16, "col": 10}], removed=[removed])
    # Neither the town beside the removed seat nor the one beside the new
    # hearth raises the old flag; C3 rules on as the hearth's realm.
    assert settle._previous_realm_seats(pool, 1, 99) == {}
    assert settle.realms_ended == []


def test_a_hearth_that_is_a_hearth_no_longer_is_seated_as_a_realm():
    # Old C2's capital stopped being a hearth; old C3's is C2 now.
    before = {"sites": {"cities": {"C1": [0.0, 0.0], "C2": [5.0, 5.0], "C3": [9.0, 9.0], "s1": [1.0, 1.0]}}}
    pairs = {"C1": "C1", "C2": "C3", "s4": "C2"}
    assert nc.fallen_hearths(before, pairs, 2) == {"C2": [5.0, 5.0]}
    # A hearth whose capital merely moved keeps its number.
    assert nc.fallen_hearths(before, {"C1": "C1", "C2": "C2"}, 3) == {}

    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    town = {"row": 8, "col": 8}
    settle = _settle([town], {}, homeland, land, cradles=[{"row": 20, "col": 2}, {"row": 20, "col": 30}])
    settle.previous_hearths = {"C2": nc._cell(settle.g, 8, 8)}
    assert settle._previous_realm_seats([town], 2, 99) == {0: "C2"}
    assert settle.seat_successors == {"C2": nc._cell(settle.g, 8, 8)}


def test_a_minor_realm_whose_seat_is_a_hearths_capital_now_names_the_hearths_realm():
    before = {"names": {"cities": {"C1": "Ash", "s9": "Dul"}, "realms": {"C1": "Ashland", "C2": "Duluthror"}},
              "sites": {"cities": {"C1": [0.0, 0.0], "s9": [9.0, 9.0]}, "realm_seats": {"C2": [9.0, 9.0]}}}
    named = {"cities": {"C1": "Ash", "C2": "Dul"}, "realms": {"C1": "Ashland", "C2": "Hiramroth"}}
    sites = {"cities": {"C1": [0.0, 0.0], "C2": [9.0, 9.0]}, "realm_seats": {}}
    report = nc.carry(before, named, sites, settlement_pairs={"C1": "C1", "C2": "s9"})
    assert named["realms"]["C2"] == "Duluthror"
    assert report["pairs"]["realms"]["C2"] == "C2"


def test_a_kept_seat_in_a_hearths_flood_cell_takes_another_town_of_its_homeland():
    land = np.ones((24, 48), bool)
    homeland = np.full((24, 48), -1, np.int16)
    homeland[8:16, 8:20] = 1
    # The old seat's town moved one cell, into the coarse cell a hearth holds.
    crowded, other = {"row": 9, "col": 9}, {"row": 14, "col": 18}
    pool = [crowded, other]
    settle = _settle(pool, {"C2": (9, 10)}, homeland, land, cradles=[{"row": 8, "col": 8}])
    cell_of = lambda place: (int(place["row"]) // 4, int(place["col"]) // 4)
    assert settle._previous_realm_seats(pool, 1, 99, cell_of, {(2, 2)}) == {1: "C2"}
    assert settle.seat_successors == {"C2": nc._cell(settle.g, 14, 18)}
    assert settle.realms_ended == []


def test_a_minor_realm_follows_its_moved_seat_and_a_new_seat_in_its_number_is_renamed():
    before = {"names": {"cities": {"C1": "Ash"}, "realms": {"C1": "Ashland", "C2": "Coldhold", "C3": "Skarn"}},
              "sites": {"cities": {"C1": [0.0, 0.0]}, "realm_seats": {"C2": [9.0, 9.0], "C3": [20.0, 20.0]}}}
    named = {"cities": {"C1": "Ash"}, "realms": {"C1": "Ashland", "C2": "Gale", "C3": "Skarn"}}
    # C2's capital is gone and its realm took a town of its homeland; a new
    # realm 6,000 km away drew C3's number and, with it, C3's name.
    sites = {"cities": {"C1": [0.0, 0.0]}, "realm_seats": {"C2": [11.0, 12.0], "C3": [-40.0, 120.0]}}
    report = nc.carry(before, named, sites, seat_moves={"C2": [11.0, 12.0]},
                      redraw=lambda bucket, key: ("Fresh", {"lang": "x"}))
    assert named["realms"]["C2"] == "Coldhold"
    assert report["pairs"]["realms"]["C2"] == "C2"
    assert "C3" not in report["pairs"]["realms"]
    assert named["realms"]["C3"] == "Fresh"
