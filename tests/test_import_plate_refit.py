"""An imported map should get tectonics that belong to it.

"maybe work on having the imports generate tectonics so that itll generate
stuff right."

The run draws a plate mosaic, builds relief from it, and then the imported
heightfield replaces that relief wholesale -- leaving a mosaic that belongs to
continents which no longer exist. Everything downstream reads it: the
tectonics sheet, the geological survey, bedrock, resources, where earthquakes
and volcanoes are. Boundaries slice the author's continents at random.

Measured on a real imported world, plate boundary falling on the author's land
went from 40.0% to 4.1% once the mosaic was fitted to the coastline they
actually supplied. Land is 36.7% of that world, so the mosaic it replaced was
no better than one that had never seen the map.

Two of the three wrong turns on the way here are held below, because both
measured *worse* than doing nothing and neither was visible by eye.
"""
from __future__ import annotations

import numpy as np
import pytest

from world.presets import get_preset_config
from world.sphere import Grid
from world.tectonics import Tectonics

H, W = 48, 96


@pytest.fixture(scope="module")
def fitted():
    """A small world, then a coastline of our own fitted onto its mosaic."""
    cfg = get_preset_config("balanced")
    cfg.width, cfg.height = W, H
    cfg.seed = 7
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tec.run()

    land = np.zeros((H, W), dtype=bool)
    land[10:22, 8:30] = True      # a continent
    land[28:38, 50:74] = True     # another, well away from it
    land[14:18, 92:] = True       # one that crosses the seam...
    land[14:18, :4] = True        # ...and continues on the other side
    land[40, 40] = True           # a single-cell island
    before = np.asarray(tec.is_boundary, dtype=bool).copy()
    report = tec.refit_plates_to_land(land)
    return tec, land, before, report


def _share_on_land(boundary, land):
    boundary = np.asarray(boundary, dtype=bool)
    total = int(boundary.sum())
    return float(boundary[land].sum()) / float(max(1, total))


def test_the_mosaic_stops_cutting_through_the_author_s_continents(fitted):
    """The whole point. A boundary through the middle of a drawn continent is
    a mountain range, a rift and an earthquake belt the author did not ask
    for, in a place they did not put one."""
    tec, land, before, _report = fitted
    after = np.asarray(tec.is_boundary, dtype=bool)
    assert _share_on_land(after, land) < _share_on_land(before, land)
    # And decisively, not by a hair: land is a third of this world, so a
    # mosaic that had never seen the map would score about a third.
    assert _share_on_land(after, land) < land.mean() / 2


def test_a_landmass_is_not_split_between_two_plates(fitted):
    """The flood starts from every cell of a landmass at once, so it is
    wholly claimed before the flood reaches the shore."""
    tec, land, _before, _report = fitted
    from world.analysis import label_components

    _labels, components = label_components(tec.grid, land)
    big = sorted(components, key=lambda row: row["area_km2"], reverse=True)[:3]
    for component in big:
        cells = np.asarray(component["cells"])
        owners = tec.plate_id[cells[:, 0], cells[:, 1]]
        assert len(np.unique(owners)) == 1, (
            f"landmass {component['id']} was split across "
            f"{len(np.unique(owners))} plates")


def test_a_continent_crossing_the_seam_is_one_plate_not_two(fitted):
    """The regression that made two earlier attempts measure worse than the
    mosaic they replaced: a component's cells are (row, column) pairs, and
    reading them as flat indices scattered the mask across the wrong half of
    the world. A seam-crossing continent is where that shows."""
    tec, land, _before, _report = fitted
    west = tec.plate_id[14:18, :4]
    east = tec.plate_id[14:18, 92:]
    assert len(np.unique(np.concatenate([west.ravel(), east.ravel()]))) == 1


def test_a_single_cell_island_joins_a_plate_rather_than_owning_one(fitted):
    """Giving every islet a plate to itself turns its whole coastline into a
    plate boundary. A world of islands then has *more* boundary on land than
    before -- which is what the second attempt measured."""
    tec, land, _before, report = fitted
    island = int(tec.plate_id[40, 40])
    assert int((tec.plate_id == island).sum()) > 50, (
        "the islet kept a plate of its own")
    assert report["landmasses_fitted"] <= report["plates"] // 2, (
        "every plate centred on a continent leaves no ocean plate for them "
        "to move against")


def test_the_mosaic_keeps_its_plates_and_its_motions(fitted):
    """A re-fit moves boundaries. It is not a second tectonic history: ages,
    speeds and craton crust are the ones the run already chose."""
    tec, _land, _before, report = fitted
    assert report["plates"] == len(tec.plates)
    assert tec.vel_mag.shape == tec.plate_id.shape
    assert np.isfinite(tec.vel_mag).all()
    # Velocity is the owning plate's, so a re-fit cell carries its new plate's
    # motion rather than the one that used to be underneath it.
    for plate in tec.plates[:4]:
        mask = tec.plate_id == plate.id
        if not mask.any():
            continue
        expected = plate.velocity(tec.grid.xyz)[mask]
        assert np.allclose(tec.vel_vec[mask], expected)


def test_it_refuses_rather_than_guesses_when_there_is_nothing_to_fit(fitted):
    tec, _land, _before, _report = fitted
    assert tec.refit_plates_to_land(np.zeros((H, W), dtype=bool)) is None
    assert tec.refit_plates_to_land(np.zeros((4, 4), dtype=bool)) is None


def test_only_an_imported_world_is_re_fitted():
    """A generated world's mosaic came first and the land was built from it;
    re-fitting that would be sanding off the very thing that made the map."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    # The first build and every rebuild both fit it. Only the rebuild did
    # until 2026-09-25, so a new imported world's first rebuild moved 14,172
    # of 16,200 plate cells and renumbered 235 of 441 towns on a Sketch world.
    # Both now run one pipeline (world.override).
    for path in (root / "world" / "override.py",):
        source = path.read_text(encoding="utf-8")
        call = source.index("refit_plates_to_land")
        branch = source.rindex("if cfg.terrain_heightmap_path:", 0, call)
        # Nothing closes that branch between the test and the call.
        between = source[branch:call]
        assert "\n    # " not in between.replace("\n    #  ", ""), \
            f"the re-fit must sit inside the imported-heightfield branch of {path.name}"
        assert "terrain_import.elevation" in between, path.name
