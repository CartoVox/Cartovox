"""Native coast edits, basin topology and conservative tier changes."""
import numpy as np
import pytest

from world.candidate_replay import replay
from world.candidate_selection import rematch, selection
from world.candidate_transforms import Conflict, operations
from world.sphere import Grid


def _base():
    grid = Grid(144, 72, 6371)
    z = np.full((72, 144), -800., np.float32)
    z[25:46, 30:53] = 150.
    return grid, z, selection(grid, z > 0, "test")


def _stroke(grid, key, *cells, add=False, **changes):
    points = [[round(grid.lon_deg[x] * 1e6), round(grid.lat_deg[y] * 1e6)] for x, y in cells]
    return dict(id=key, kind="add" if add else "erase", points=points,
                height_m=200 if add else -70, radius_m=1000) | changes


def _run(base, *steps, **kw):
    return replay(*base, "test", list(steps), **kw)


def test_diagonal_cut_opens_passage_and_later_moves_resolve_children():
    base = _base()
    grid, z, index = base
    cut = _stroke(grid, "cut", (32, 24), (49, 46))
    result = _run(base, cut)
    report, = result.reports
    assert report["before"] == 1 and report["after"] == 2
    assert report["ocean_cells"] == report["core_cells"] > 22
    assert report["minimum_cells"] > 0
    assert len(selection(grid, result.elevation == -70, "core").parts) == 1
    parent = index.parts[0]["id"]
    assert report["split"] == [parent]
    child, = report["parents"]
    moved = _run(base, cut, dict(kind="move", id="next", targets=[child],
                                  pivot=[-90000000, 0], destination=[0, 0]))
    for part in result.index.parts:
        x, y = part["anchor"]
        assert moved.index.hit(x + (36 if part["id"] == child else 0), y)["id"] == part["id"]
    assert np.array_equal(_run(base).elevation, z)
    assert _run(base, cut).index.parts == result.index.parts


def test_wrapped_channel_and_bridge_take_the_short_arc_and_retire_both_parents():
    grid, z, _ = _base()
    z.fill(-300)
    z[30:41, np.r_[:6, 138:144]] = 700
    base = grid, z, selection(grid, z > 0, "test")
    cut = _stroke(grid, "cut", (137, 35), (6, 35))
    split = _run(base, cut)
    assert split.reports[0]["ocean_cells"] == 14
    assert not split.land[35].any() and len(split.index.parts) == 2
    bridge = _stroke(grid, "bridge", (143, 34), (0, 36), add=True)
    joined = _run(base, cut, bridge)
    assert len(joined.index.parts) == 1 and joined.elevation[35, 0] == 200
    parents = sorted(p["id"] for p in split.index.parts)
    assert joined.reports[1]["parents"] == {joined.index.parts[0]["id"]: parents}
    with pytest.raises(Conflict, match="target"):
        _run(base, cut, bridge, dict(kind="delete", targets=parents, id="stale"))


def test_hollow_inland_sea_and_open_basin_are_distinct_and_dry_world_stays_dry():
    base = _base()
    grid = base[0]
    hollow = _stroke(grid, "pit", (41, 34))
    lake = _run(base, hollow)
    assert lake.land[34, 41] and lake.reports[0]["hollow_cells"] == 1
    inland = _stroke(grid, "inland", (41, 34), (43, 34))
    assert _run(base, inland).reports[0]["inland_sea_cells"] == 3
    channel = _stroke(grid, "drain", (40, 34), (29, 34))
    opened = _run(base, hollow, channel)
    assert not opened.land[34, 41] and opened.origin[34, 41] == -1
    assert opened.reports[-1]["changed_cells"] == 12
    held = np.zeros_like(lake.land)
    held[34, 41] = True
    with pytest.raises(Conflict, match="held"):
        _run((grid, lake.elevation, lake.index), channel, held=held)
    z = np.ones_like(base[1])
    dry = _run((grid, z, selection(grid, z > 0, "test")), channel, dry=True)
    assert dry.land.all() and dry.reports[0]["ocean_cells"] == 0


def test_island_creation_growth_removal_and_undo():
    base = _base()
    grid, z, index = base
    dot = _stroke(grid, "dot", (80, 32), add=True)
    first = _run(base, dot)
    island = first.index.hit(80, 32)["id"]
    assert first.origin[32, 80] == -1 and first.reports[0]["parents"][island] == []
    grow = _stroke(grid, "grow", (80, 32), (84, 34), add=True)
    assert _run(base, dot, grow).index.hit(84, 34)["id"] == island
    gone = _run(base, dot, _stroke(grid, "sink", (80, 32)))
    assert gone.index.parts == index.parts and gone.reports[-1]["removed"] == [island]
    undone = _run(base, dot)
    assert undone.index.parts == first.index.parts
    np.testing.assert_array_equal(undone.elevation, first.elevation)
    np.testing.assert_array_equal(undone.origin, first.origin)
    assert z[32, 80] == -800


def test_detail_changes_only_the_margin_and_is_repeatable():
    base = _base()
    dot = _stroke(base[0], "detail", (80, 32), radius_m=900000, detail_seed=24, add=True)
    z = _run(base, dot).elevation
    assert z[32, 80] == 200 and z[32, 84] == -800
    assert np.any((z < 200) & (z > -800))
    np.testing.assert_array_equal(z, _run(base, dot).elevation)
    assert np.any(z != _run(base, dict(dot, detail_seed=25)).elevation)


@pytest.mark.parametrize("bad", [dict(points=[]), dict(points=[[0, 0]] * 257), dict(radius_m=True),
                                 dict(height_m=50), dict(points=[[0, 0], [-180000000, 0]]),
                                 dict(targets=[]), dict(hardness_ppm=-1)])
def test_bad_stroke(bad):
    with pytest.raises(ValueError):
        operations([_stroke(_base()[0], "bad", (0, 0), **bad)])


def test_registered_overlap_requires_reciprocal_unique_witnesses():
    grid, z, index = _base()
    other = Grid(288, 144, 6371)
    mask = np.roll(np.repeat(np.repeat(z > 0, 2, 0), 2, 1), -72, 1)
    key = index.parts[0]["id"]

    def match():
        return rematch(grid, index, key, other, selection(other, mask, "test"), shift_turns=-.25)

    assert match()["cells"] == index.parts[0]["cells"] * 4
    mask[70] = False
    with pytest.raises(Conflict):
        match()
    mask[:] = False
    with pytest.raises(Conflict):
        match()
    mask[:] = True  # merged with a larger landmass
    with pytest.raises(Conflict):
        match()
