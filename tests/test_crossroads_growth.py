"""Crossroads growth in the build (world/settlement_population.py): a place where the
world's roads meet, or where one crosses its river, grows once the roads are laid; the
grown figure is the one every output reads, and a rebuild grows it from its ground
figure again rather than from the grown one."""
from types import SimpleNamespace

import numpy as np

from world import settlement_population as sp


def _line(points):
    """A road through the given (row, col) corners, cell by cell."""
    cells = [points[0]]
    for end in points[1:]:
        r, c = cells[-1]
        while (r, c) != tuple(end):
            r += int(np.sign(end[0] - r))
            c += int(np.sign(end[1] - c))
            cells.append((r, c))
    return np.asarray(cells)


def test_a_road_through_a_place_leaves_it_both_ways_and_one_ending_there_one_way():
    through = _line([(10, 2), (10, 18)])
    ending = _line([(2, 10), (10, 10)])
    legs = sp.road_legs(10, 10, [ending, through], ["spur", "trunk"], width=40, cos_lat=1.0, wrap=True)
    assert sorted(round(leg["bearing_deg"]) for leg in legs) == [0, 90, 270]
    # The trunk road's legs come first, so a track beside it counts as the trunk.
    assert [leg["kind"] for leg in legs] == ["trunk", "trunk", "spur"]
    far = _line([(14, 2), (14, 18)])
    assert sp.road_legs(10, 10, [far], ["trunk"], width=40, cos_lat=1.0, wrap=True) == []


def test_a_place_grows_once_from_its_ground_figure():
    grid = SimpleNamespace(h=24, w=40)
    roads = [_line([(12, 2), (12, 22)]), _line([(2, 12), (22, 12)])]
    town = {"row": 12, "col": 12, "population": 5000, "site_on": "river"}
    lonely = {"row": 4, "col": 30, "population": 900}
    civ = SimpleNamespace(cradles=[], secondary=[], towns=[town, lonely])
    settle = SimpleNamespace(roads=roads, road_kind=["royal", "trunk"], road_class=["trunk", "trunk"])
    sites = SimpleNamespace(course_bearing=lambda row, col: 0.0)
    assert sp.grow_at_crossroads(grid, None, None, None, civ, settle, sites=sites) == 1
    # Four trunk roads out (two past a through road's two), and the east-west road
    # crosses the river running north-south: 16% and 10%.
    assert town["crossroads"] == {"roads": 4, "road_weight": 4.0, "river_crossing": True, "growth": 0.26}
    assert town["ground_population"] == 5000 and town["population"] == 6300
    assert lonely["population"] == lonely["ground_population"] == 900
    assert lonely["crossroads"]["growth"] == 0
    # Run again on the grown records (a resumed or repeated step): the same figure.
    sp.grow_at_crossroads(grid, None, None, None, civ, settle, sites=sites)
    assert town["population"] == 6300 and town["ground_population"] == 5000


def test_a_tiers_ceiling_holds_a_grown_place():
    assert sp.grown(59000, .2, sp.BOUNDS["town"][1]) == 60000
    assert sp.grown(1234, 0.0, 60000) == 1234


def test_a_local_rebuild_starts_a_kept_place_from_its_ground_figure(monkeypatch):
    """The rebuild's roads are laid between the places as the ground peoples them, and
    a kept place grows again from there: never from its grown figure."""
    from world.civilization import Civilization

    def assign(_grid, _suitability, _land, _lake, tiers):
        for rows in tiers:
            for rec in rows:
                rec["population"], rec["hinterland_people"] = 777, 5

    monkeypatch.setattr(sp, "assign", assign)
    kept = {"row": 1, "col": 1, "population": 6300, "ground_population": 5000, "hinterland_people": 9,
            "crossroads": {"roads": 4, "road_weight": 4.0, "river_crossing": True, "growth": 0.26}}
    fresh = {"row": 2, "col": 2, "held_new": True}
    civ = SimpleNamespace(cradles=[], secondary=[], towns=[kept, fresh], g=None, suitability=None,
                          land=None, _lake=lambda: None)
    Civilization._size_places(civ, keep_saved=True)
    assert kept["population"] == 5000 and kept["hinterland_people"] == 9
    assert fresh["population"] == 777


def test_a_course_and_a_mask_line_give_their_bearing():
    from world.settlement_site import Sites
    reach = {"geometry_xy": [[2.5, 5.5], [5.5, 5.5], [8.5, 5.5]]}
    sites = Sites(12, 10, 20.0, reaches=[reach])
    assert round(sites.course_bearing(5, 5)) % 180 == 90
    assert sites.course_bearing(0, 0) is None
    mask = np.zeros((9, 9), dtype=bool)
    mask[:, 4] = True
    assert round(sp.line_bearing(mask, 4, 4)) % 180 == 0
    assert sp.line_bearing(np.zeros((9, 9), dtype=bool), 4, 4) is None


def test_a_region_grows_its_own_places_and_not_the_world_s():
    river = np.zeros((30, 30), dtype=bool)
    river[:, 15] = True
    places = [{"id": "rt1", "tier": "town", "cell": (15, 15), "population": 1000, "from_world": False},
              {"id": "t4", "tier": "town", "cell": (15, 15), "population": 4000, "from_world": True},
              {"id": "rc1", "tier": "castle", "cell": (3, 3), "population": 60, "from_world": False}]
    roads = [{"endpoints": ["rt1", "rv1"], "kind": "trunk", "work_path": [[15, 15], [15, 28]]},
             {"endpoints": ["rv2", "rt1"], "kind": "spur", "work_path": [[15, 2], [15, 15]]},
             {"endpoints": ["t4", "rv3"], "kind": "trunk", "work_path": [[15, 15], [2, 15]]}]
    assert sp.grow_region_places(places, roads, river) == 1
    town, world_town, castle = places
    assert town["crossroads"]["river_crossing"] and town["population"] == 1100
    assert town["ground_population"] == 1000
    assert "crossroads" not in world_town and world_town["population"] == 4000
    assert "crossroads" not in castle
