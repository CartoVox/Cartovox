"""A whole rebuild holds each settlement where it stood unless its ground really changed.

Hearths, centres and towns are a greedy top-N, so a marginal town flipped for
any edit anywhere: an island in the open sea moves the planet's rain by a
fraction of a percent, and a town that had won its slot by less lost it, and
its name with it. The saved world's sites now keep their places unless the
site that would take one scores more than ``HOLD_MARGIN`` better
(world/civilization.Civilization ``previous``).
"""
import dataclasses
import json
import math
import os
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from world.civilization import HOLD_MARGIN, Civilization
from world import name_continuity
from world.config import CONFIG
from world.sphere import Grid


def test_a_saved_site_within_the_margin_keeps_its_place():
    work = np.array([0.0, 0.80, 0.80 * (1.0 - HOLD_MARGIN) + 1e-6, 0.5])
    assert Civilization._hold(work, 1, [2]) == 2
    # The new site wins by more than the margin: the ground changed.
    work[2] = 0.80 * (1.0 - HOLD_MARGIN) - 1e-3
    assert Civilization._hold(work, 1, [2]) == 1
    # Excluded or drowned (scored out), a saved site is not standing.
    work[2] = 0.0
    assert Civilization._hold(work, 1, [2]) == 1
    # The best standing site is the one held.
    work = np.array([0.0, 0.80, 0.78, 0.79])
    assert Civilization._hold(work, 1, [2, 3]) == 3
    assert Civilization._hold(work, 2, [2, 3]) == 2
    assert Civilization._hold(work, 1, []) == 1


def test_saved_hearths_keep_their_numbers_and_new_ones_their_slots():
    # Two hearths that kept their sites but traded rank keep their numbers.
    assert Civilization._in_saved_order([20, 10, 99], [10, 20]) == [10, 20, 99]
    assert Civilization._in_saved_order([99, 30, 10], [10, 20, 30]) == [99, 10, 30]
    assert Civilization._in_saved_order([5, 6], []) == [5, 6]


def test_previous_cells_reads_the_saved_sites_as_this_grids_cells():
    grid = Grid(24, 12, 6371.0)
    lists = SimpleNamespace(
        cradles=[{"lat": float(grid.lat2d_deg[3, 5]), "lon": float(grid.lon2d_deg[3, 5])}],
        secondary=[{"lat": float(grid.lat2d_deg[r, c]), "lon": float(grid.lon2d_deg[r, c])}
                   for r, c in ((7, 0), (2, 23))],
        towns=[{"lat": float(grid.lat2d_deg[r, c]), "lon": float(grid.lon2d_deg[r, c])}
               for r, c in ((11, 11), (0, 1), (6, 6))])
    before = {"sites": {"cities": name_continuity._settlement_points(grid, lists),
                        "authored": {"cities": ["t2"]}}, "grid_rows": 12}
    cells = name_continuity.previous_cells(before, grid)
    assert cells == {"cradles": [3 * 24 + 5], "secondary": [7 * 24, 2 * 24 + 23],
                     # A site the author named is theirs to place, not one to hold.
                     "towns": [11 * 24 + 11, 6 * 24 + 6]}
    # A resolution upgrade places every settlement afresh.
    assert name_continuity.previous_cells(before, Grid(48, 24, 6371.0)) is None
    assert name_continuity.previous_cells(None, grid) is None


def _km(a, b, radius=6371.0):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    cos = (math.sin(la1) * math.sin(la2)
           + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1))
    return math.acos(max(-1.0, min(1.0, cos))) * radius


def _sites(world):
    summary = json.loads((world / "world_summary.json").read_text())
    return {key: summary[key] for key in ("cradles", "secondary_centres", "towns")}


@pytest.fixture(scope="module")
def drowned(tmp_path_factory):
    root = tmp_path_factory.mktemp("hysteresis")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.override import resimulate_with_overrides
        base = root / "base"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(base), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        town = _sites(base)["towns"][0]
        sink = {"id": "edit_drown_town", "mode": "delta", "lat": town["lat"], "lon": town["lon"],
                "radius_km": 150.0, "delta_m": -4000.0, "strength": 1.0}
        world = root / "drowned"
        shutil.copytree(base, world)
        seed = int(json.loads((world / "world_config.json").read_text())["seed"])
        resimulate_with_overrides("probe", seed, "balanced", {"elevation_nudges": [sink]},
                                  output_dir=str(world), register=False, name_continuity=True,
                                  log_callback=lambda *_: None, local=False)
        yield SimpleNamespace(base=base, world=world, town=town)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_ground_lowered_into_the_sea_moves_the_town_on_it(drowned):
    with np.load(drowned.world / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        lake = saved["lake"].astype(bool)
    town = drowned.town
    # A 150 km sink on this ~200 km grid lowers about one cell: whether that
    # pit joins the sea or fills as a lake depends on the climate's water
    # budget, so either kind of water counts as drowned.
    assert lake[town["row"], town["col"]] or not land[town["row"], town["col"]]
    after = _sites(drowned.world)
    cells = {rec["index"] for rows in after.values() for rec in rows}
    assert town["index"] not in cells
    # Placed again somewhere else, not dropped.
    assert {key: len(rows) for key, rows in after.items()} == {
        key: len(rows) for key, rows in _sites(drowned.base).items()}


def test_settlements_far_from_the_drowned_ground_keep_their_cells(drowned):
    centre = (drowned.town["lat"], drowned.town["lon"])
    before, after = _sites(drowned.base), _sites(drowned.world)
    for key in before:
        far = [rec["index"] for rec in before[key]
               if _km((rec["lat"], rec["lon"]), centre) > 2000.0]
        assert far
        assert set(far) <= {rec["index"] for rec in after[key]}, key
    # The capitals keep their numbers as well as their sites.
    assert ([rec["index"] for rec in after["cradles"]]
            == [rec["index"] for rec in before["cradles"]])


def test_a_second_rebuild_places_every_settlement_where_the_first_did(drowned, tmp_path):
    # The towns held to their sites are a placement the next rebuild holds
    # again: rebuilt with nothing new, every site and number stays.
    from world.override import resimulate_with_overrides
    again = tmp_path / "again"
    shutil.copytree(drowned.world, again)
    seed = int(json.loads((again / "world_config.json").read_text())["seed"])
    resimulate_with_overrides("probe", seed, "balanced", {"elevation_nudges": []},
                              output_dir=str(again), register=False, name_continuity=True,
                              log_callback=lambda *_: None, local=False, reuse_checkpoint=False)
    before, after = _sites(drowned.world), _sites(again)
    assert ({key: [rec["index"] for rec in rows] for key, rows in after.items()}
            == {key: [rec["index"] for rec in rows] for key, rows in before.items()})
