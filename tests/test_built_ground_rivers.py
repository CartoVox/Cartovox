"""A river reaching built ground runs under it.

Testers asked for "a landmass made of stone or manmade designation so it
doesn't put rivers on my manmade city and walls". A described region read as
built ground already let no river rise there; a river rising outside still
ran across the streets. Now its water passes on in culverts: native routing
is retained, no channel is drawn or graphed across the built
ground, and the channel below it is the same river. Sealed runoff model 1
now adds the built area's liquid to those routes instead of discarding it;
native routing stays the same while downstream discharge can increase.
"""
import dataclasses

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.hydrology import Hydrology
from world import region_briefs
from world.sphere import Grid
from world.tectonics import Tectonics


@pytest.fixture(scope="module")
def world():
    cfg = dataclasses.replace(CONFIG, seed=60613, width=180, height=90,
                              moisture_iterations=25, current_iterations=60,
                              erosion_passes=0)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    elevation = tectonics.run()
    land = tectonics.land
    climate = Climate(grid, cfg, elevation, land).run()
    return grid, cfg, elevation, land, climate


def _solve(world, sealed=None):
    grid, cfg, elevation, land, climate = world
    return Hydrology(grid, cfg, elevation, land, climate.precip_annual,
                     climate.temp_annual, climate=climate, sealed=sealed).run()


def test_a_river_through_built_ground_runs_under_it_and_stays_one_river(world):
    grid = world[0]
    before = _solve(world)
    # The longest river on the ground. (The one with the most cells on this
    # coarse grid runs its last cells beside a parallel row that shares its
    # flow, so the town's drain water tips its mouth to the next cell.)
    river = max(before.rivers, key=lambda r: r["length_km"])
    path = [int(i) for i in river["path"]]
    land = world[3].reshape(-1)
    inland = [i for i in path if land[i]]
    middle = inland[len(inland) // 2]
    row, col = divmod(middle, grid.w)
    sealed = np.zeros((grid.h, grid.w), dtype=bool)
    sealed[max(0, row - 1):row + 2, [(col + d) % grid.w for d in (-1, 0, 1)]] = True
    sealed &= world[3]

    after = _solve(world, sealed)
    assert not (after.is_river & sealed).any(), "no channel across the streets"
    # Nor is one drawn there: every reach stops at the town's edge.
    flat = sealed.reshape(-1)
    assert not any(flat[int(c)] for reach in after.river_reaches for c in reach["path"])
    assert any(flat[int(c)] for reach in before.river_reaches for c in reach["path"])
    # Upstream and downstream of the town the river is still drawn.
    position = path.index(middle)
    above = [i for i in path[:position] if not sealed.reshape(-1)[i]][-1]
    below = [i for i in path[position:] if not sealed.reshape(-1)[i] and land[i]]
    assert after.is_river.reshape(-1)[above]
    assert below and after.is_river.reshape(-1)[below[0]]
    # The water passed through: nothing above the town changed, and all of
    # it comes out below, together with the town's newly accounted drain rain.
    q_above = before.discharge_m3yr.reshape(-1)[above]
    assert after.discharge_m3yr.reshape(-1)[above] == pytest.approx(q_above)
    assert after.discharge_m3yr.reshape(-1)[below[0]] >= q_above * 0.999
    assert after.discharge_m3yr.reshape(-1)[below[0]] > before.discharge_m3yr.reshape(-1)[below[0]]
    # One river, one mouth.
    assert any(int(r["mouth"]) == int(river["mouth"]) for r in after.rivers)
    assert len(after.rivers) == len(before.rivers)


def test_ground_with_no_built_region_is_unchanged(world):
    plain = _solve(world)
    empty = _solve(world, np.zeros(world[3].shape, dtype=bool))
    assert np.array_equal(plain.is_river, empty.is_river)
    assert np.array_equal(plain.discharge_m3yr, empty.discharge_m3yr)


@pytest.mark.parametrize("text", [
    "a floating city made of stone", "a walled town", "cobbled streets and masonry",
    "a stone platform", "my manmade city, all stone"])
def test_a_stone_or_built_place_reads_as_built_ground(text):
    reading = region_briefs.read_description(text)
    assert reading["hydrology"] == "sealed" and reading["kind"] == "Built ground"
    assert not reading["unread"]


def test_every_example_the_region_prompt_offers_is_read_in_full():
    """The "What is here?" prompt teaches by example; each example must be
    one the reader acts on, word for word."""
    import re
    from pathlib import Path
    editor = (Path(__file__).resolve().parents[1] / "web" / "editor.js").read_text()
    start = editor.index("'What is here?'")
    prompt = editor[start:editor.index("confirmLabel", start)]
    examples = re.findall(r'"([^"]+)"', prompt)
    assert "a walled stone city" in examples and len(examples) >= 4
    for example in examples:
        reading = region_briefs.read_description(example)
        # A wall is an edit of its own, not a kind of region.
        assert (reading["kind"] or reading["wall"]) and not reading["unread"], example
