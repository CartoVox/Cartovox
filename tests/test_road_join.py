"""Where a road's end joins a town: one rule, the Sculptor's and the rebuild's.

The Road tool used to show an end joined to a town within 14 screen pixels,
and the rebuild then took any end within 1.5 coarse road cells (six grid
cells, about 660 km at Sketch) to the nearest town: a road drawn to open
country two towns away was built to a town the author never touched. Now an
end joins the nearest town within ``author_route_join_km`` of it -- 30 km on
the ground, or one grid cell where a cell is larger (a town is a whole cell)
-- in the browser (web/sculpt-landmarks.js roadJoin) and in
Settlements._lay_author_routes alike; an end the author joined follows its
town twice as far, so a sculpt that moves the town a cell keeps the road on
it. These tests run the browser module under node against the builder.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import textwrap
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from world.feature_edits import configure_author_roads
from world.settlement import (AUTHOR_ROUTE_FOLLOW, AUTHOR_ROUTE_JOIN_CELLS,
                              AUTHOR_ROUTE_JOIN_KM, Settlements, author_route_join_km,
                              ground_km)
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "sculpt-landmarks.js").as_posix()
NODE = shutil.which("node")

# Sketch: 360 x 180 on an Earth-sized planet, 111 km cells.
SHAPE = (180, 360)
RADIUS = 6371.0
CELL_KM = math.pi * RADIUS / SHAPE[0]
TOWNS = {"C1": (90, 180), "s1": (60, 200), "t1": (95, 150)}


def node(script: str):
    source = textwrap.dedent(f"""
        const api = require({json.dumps(MODULE)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr.strip() or "node failed")
    return json.loads(done.stdout)


def _world(**settings):
    grid = Grid(SHAPE[1], SHAPE[0], RADIUS)
    config = replace(CONFIG, build_roads=False, road_coarsen=4, **settings)
    rows = {key: {"row": row, "col": col, "coast_distance_km": 9999.0}
            for key, (row, col) in TOWNS.items()}
    civilization = SimpleNamespace(cradles=[rows["C1"]], secondary=[rows["s1"]],
                                   towns=[rows["t1"]])
    hydrology = SimpleNamespace(max_slope=np.zeros(SHAPE), is_river=np.zeros(SHAPE, dtype=bool))
    settlement = Settlements(grid, config, np.zeros(SHAPE), np.ones(SHAPE, dtype=bool),
                             hydrology, np.zeros(SHAPE, dtype=np.int16), civilization)
    return grid, settlement


def _centre(row, col):
    return (-180.0 + (col + 0.5) * 360.0 / SHAPE[1], 90.0 - (row + 0.5) * 180.0 / SHAPE[0])


def _offset(role, cells_north):
    """A point due north of a town by a number of cells (lon, lat)."""
    lon, lat = _centre(*TOWNS[role])
    return [lon, lat + cells_north * 180.0 / SHAPE[0]]


def test_the_join_distance_is_a_few_tens_of_km_or_one_cell():
    assert (AUTHOR_ROUTE_JOIN_KM, AUTHOR_ROUTE_JOIN_CELLS, AUTHOR_ROUTE_FOLLOW) == (30.0, 1.0, 2.0)
    # Sketch (180 rows), Quick (360), Full (720) on an Earth-sized planet.
    reach = {rows: author_route_join_km(math.pi * RADIUS / rows) for rows in (180, 360, 720)}
    assert [round(value) for value in reach.values()] == [111, 56, 30]
    assert round(author_route_join_km(CELL_KM, joined=True)) == 222
    # It used to be 1.5 coarse road cells (x4) with a 60 km floor: 667 km at Sketch.
    assert round(max(1.5 * 4 * CELL_KM, 60.0)) == 667


def test_an_end_joins_only_a_town_it_was_drawn_on_or_beside():
    grid, settlement = _world()
    far = [_centre(*TOWNS["C1"])[0] + 20.0, _centre(*TOWNS["C1"])[1]]  # open country
    cases = [
        ("half a cell off C1", _offset("C1", 0.5), [False, False], "C1"),
        ("a cell and a half off C1", _offset("C1", 1.5), [False, False], ""),
        ("the same, joined by the Road tool", _offset("C1", 1.5), [True, False], "C1"),
        ("five cells off: joined or not, too far", _offset("C1", 5.0), [True, False], ""),
    ]
    operations = [{"id": f"edit_road_{index}", "domain": "settlement", "action": "draw",
                   "feature_type": "road", "points": [start, far],
                   "ends": ["town" if joined[0] else "", ""]}
                  for index, (_label, start, joined, _want) in enumerate(cases)]
    configure_author_roads(settlement, operations)
    settlement.build_routes()
    got = [ends[0] for ends in settlement.road_ends]
    assert got == [want for *_rest, want in cases], list(zip([c[0] for c in cases], got))
    # A joined end is laid from the town's own cell.
    assert tuple(settlement.roads[0][0]) == TOWNS["C1"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_sculptor_and_the_rebuild_join_the_same_town():
    """The browser's rule and the builder's, case by case on one world."""
    places = [{"name": role, "lat": _centre(*cell)[1], "lon": _centre(*cell)[0]}
              for role, cell in TOWNS.items()]
    rng = np.random.default_rng(5)
    points = []
    for role in TOWNS:
        lon, lat = _centre(*TOWNS[role])
        for _ in range(12):
            # Around each town, out to three cells, at every bearing.
            distance, bearing = rng.uniform(0.0, 3.0), rng.uniform(0, 2 * math.pi)
            points.append([lon + distance * math.cos(bearing) / math.cos(math.radians(lat)),
                           lat + distance * math.sin(bearing)])
    join_km = author_route_join_km(CELL_KM)
    browser = node(f"""
      const places = {json.dumps(places)};
      const points = {json.dumps(points)};
      return {{
        km: [api.roadJoinKm({CELL_KM}), api.roadJoinKm({CELL_KM}, true), api.roadJoinKm(5)],
        ground: api.groundKm(10, 20, 11.5, 21, 6371),
        joined: points.map(([lon, lat]) => api.roadJoin(places, {{lat, lon}},
          {{joinKm: {join_km}, radiusKm: {RADIUS}}})?.place.name || ''),
      }};
    """)
    assert browser["km"] == pytest.approx([join_km, author_route_join_km(CELL_KM, joined=True),
                                           author_route_join_km(5)])
    assert browser["ground"] == pytest.approx(float(ground_km(10, 20, 11.5, 21, 6371)))

    grid, settlement = _world()
    far = [-170.0, -60.0]
    configure_author_roads(settlement, [
        {"id": f"edit_road_{index}", "domain": "settlement", "action": "draw",
         "feature_type": "road", "points": [point, far]} for index, point in enumerate(points)])
    settlement.build_routes()
    built = [ends[0] for ends in settlement.road_ends]
    assert built == browser["joined"]
    # The cases are not all one answer: some join, some stay in open country.
    assert "" in built and {"C1", "s1", "t1"} <= set(built)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_dot_aimed_at_on_screen_is_put_on_the_town():
    """Zoomed out, a town's dot is aimed at by pixels; the end is then on the
    town, which the rebuild joins at any distance rule."""
    result = node("""
      const places = [{name: 'Far', lat: 10, lon: 10}, {name: 'Near', lat: 0, lon: 0.1}];
      const screen = {Far: 9, Near: 40};
      const aimed = api.roadJoin(places, {lat: 3, lon: 8},
        {joinKm: 30, radiusKm: 6371, screenPx: place => screen[place.name]});
      const ground = api.roadJoin(places, {lat: 0, lon: 0},
        {joinKm: 30, radiusKm: 6371, screenPx: place => screen[place.name]});
      const none = api.roadJoin(places, {lat: 40, lon: 40},
        {joinKm: 30, radiusKm: 6371, screenPx: () => 200});
      return [aimed && [aimed.place.name, aimed.by], ground && [ground.place.name, ground.by], none];
    """)
    # The ground rule wins where it answers (it is what the rebuild does).
    assert result == [["Far", "screen"], ["Near", "ground"], None]
