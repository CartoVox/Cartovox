"""A built island's edge is a clean wall, saved and drawn.

Testers saw small loops of coastline and pale reef-coloured blobs along a
platform's stair-step edge on the biomes, relief and Render Studio maps. Two
causes: every sea cell touching the wall was saved as a fringing reef, and a
map drawn finer than the grid interpolated the 4 m paving into the 3 km sea,
so the coast ran through the edge cells' centres, their outer halves were
drawn as pale shallows and a bicubic's overshoot left loops at the corners
(world/built_islands.py walled_coast, Walls).
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from test_built_islands import rebuilt  # noqa: F401  (the module's rebuilt world)
from world import built_islands as bi
from world.biomes import BIOME_INDEX
from world.render_studio import sample_categorical, sample_continuous

PAVED = BIOME_INDEX["built_ground"]


def _saved(world):
    with np.load(world / "world_data.npz") as saved:
        return {name: np.asarray(saved[name]) for name in saved.files}


def test_nothing_of_the_natural_shore_is_saved_on_the_wall(rebuilt):  # noqa: F811
    fields = _saved(rebuilt.world)
    built = fields["biome_id"] == PAVED
    ring = bi.wall_zone(built, wrap=True) & ~built
    assert built.any() and ring.any()
    # On main every one of these sea cells was a fringing reef.
    for name in ("reef_kind", "reef_density", "cay_density", "coastal_deposit_kind",
                 "barrier_density", "spit_density"):
        assert not np.any(fields[name][ring]), name
    # Reefs elsewhere are still grown.
    assert np.any(fields["reef_kind"] > 0)


def _platform():
    elevation = np.full((24, 32), -3000.0)
    built = np.zeros(elevation.shape, dtype=bool)
    built[8:14, 10:20] = True
    built[14:17, 10:14] = True          # a stair step
    elevation[built] = 4.0
    return elevation, built


def test_drawn_finer_the_coast_runs_along_the_cells_edges():
    elevation, built = _platform()
    box, size = (0.0, 0.0, 32.0, 24.0), (32 * 16, 24 * 16)
    cells = sample_categorical(built, box, size)
    before = sample_continuous(elevation, box, size) > 0.0
    after = sample_continuous(bi.walled_coast(elevation, built), box, size) > 0.0
    # Before: the outer half of every edge cell drawn as sea.
    assert (cells & ~before).sum() > 0.4 * 16 * 16 * 20
    # After: only the corners of the stair are cut, each by under a quarter
    # of a cell, and the sign at every cell is its own.
    corners = 6
    assert (cells ^ after).sum() < corners * 0.25 * 16 * 16
    walled = bi.walled_coast(elevation, built)
    assert np.array_equal(walled > 0.0, elevation > 0.0)


def test_drawn_finer_the_paving_is_flat_and_the_sea_beside_it_deep():
    elevation, built = _platform()
    land = elevation > 0.0
    biome = np.where(built, PAVED, BIOME_INDEX["ocean"])
    walls = bi.walls(elevation, land, biome)
    box, size = (0.0, 0.0, 32.0, 24.0), (32 * 16, 24 * 16)
    drawn_land = sample_continuous(bi.walled_coast(elevation, built), box, size) > 0.0
    z, paved = walls.stand(sample_continuous(walls.sea_floor, box, size), drawn_land,
                           lambda field: sample_categorical(field, box, size))
    assert np.array_equal(paved, drawn_land)
    assert np.all(z[paved] == 4.0)
    # No pale shallows along the wall: the sea beside it is the sea floor.
    assert z[~drawn_land].max() < -2500.0
    classes = walls.classes(sample_categorical(biome, box, size), drawn_land, paved,
                            lambda field: sample_categorical(field, box, size))
    assert np.array_equal(classes == PAVED, drawn_land)


def test_a_world_without_one_draws_the_same():
    elevation, _built = _platform()
    elevation[:] = -3000.0
    assert bi.walls(elevation, elevation > 0.0, np.zeros(elevation.shape, int)) is None


@pytest.mark.parametrize("view", ["relief", "biomes"])
def test_the_world_maps_tiles_draw_one_clean_wall(rebuilt, view):  # noqa: F811
    from PIL import Image

    from world import map_tiles
    island = rebuilt.islands[0]
    level = 5
    columns, rows = 2 ** (level + 1), 2 ** level
    x = int((island["lon"] + 180) / 360 * columns)
    y = int((90 - island["lat"]) / 180 * rows)
    bounds = map_tiles.tile_bounds(level, x, y)
    ink = json.loads(map_tiles.render_tile(str(rebuilt.world), view, level, x, y,
                                           geography=True).read_text())
    image = np.asarray(Image.open(map_tiles.render_tile(str(rebuilt.world), view, level, x, y))
                       .convert("RGB"), dtype=float)
    # The tile's own pixels, without the bleed under its neighbours.
    image = image[map_tiles.BLEED:map_tiles.BLEED + 512, map_tiles.BLEED:map_tiles.BLEED + 512]
    fields = _saved(rebuilt.world)
    h, w = fields["elevation"].shape
    built = bi.island_mask(__import__("world.sphere", fromlist=["Grid"]).Grid(w, h, 6371.0), island)
    # The tile's pixels over the platform's inner cells (an edge cell's
    # width in from its wall) are all one paving colour: no hole of sea.
    scale = bounds["width"] / w
    px = (np.arange(512) + bounds["x"] + 0.5) / scale
    py = (np.arange(512) + bounds["y"] + 0.5) / scale
    cell_x, cell_y = np.floor(px).astype(int) % w, np.floor(py).astype(int)
    inner = built & ~bi.wall_zone(~built, wrap=True)
    over = inner[np.clip(cell_y, 0, h - 1)][:, cell_x]
    assert over.sum() > 1000
    colours = image[over]
    assert np.ptp(colours, axis=0).max() <= 2.0
    # And no little loop of coastline drawn on or round it.
    for path in ink["paths"]:
        if path["kind"] != "coastline":
            continue
        points = np.array([[float(v) for v in step[1:].split(",")] for step in path["d"].split()])
        span = np.ptp(points, axis=0)
        assert span.max() > scale, "a loop smaller than a cell"


# ---------------------------------------------------------------------------
# The cell inspector on a built island
# ---------------------------------------------------------------------------

def test_why_here_says_the_author_built_it_not_the_climate(rebuilt):  # noqa: F811
    from world.cell_inspector import inspect_world_cell
    # The named one (its record keeps the first's lat/lon: read its middle).
    lat, lon = bi.centre(rebuilt.islands[1])
    cell = inspect_world_cell(str(rebuilt.world), lat, lon)
    assert cell["surface"]["built_island"]["name"] == "Harbour Mole"
    target = next(row for row in cell["why_here"]["targets"] if row["id"] == "biome")
    # On main: "Biome · Built ground", "a deterministic classification of the
    # saved climate", with the Köppen code as the decisive evidence.
    assert target["label"] == "Built ground · Harbour Mole"
    assert target["classification"] == "author-built ground"
    assert "built by the author" in target["summary"]
    assert "not classified from the climate" in target["summary"]
    decisive = {row["label"] for row in target["evidence"] if row["role"] == "decisive"}
    assert decisive == {"Built by the author", "Height", "Sealed and paved"}


def test_the_inspector_is_titled_by_the_island_as_built_ground():
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is required to exercise browser modules")
    from test_cell_inspector_module import _cell, _run
    cell = _cell()
    cell["surface"] = {"kind": "land", "elevation_m": 4,
                       "built_island": {"id": "edit_x", "name": "Harbour Mole"}}
    cell["ecology"] = {"biome": "Built ground", "biome_id": PAVED}
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      process.stdout.write(JSON.stringify({{title:title.textContent}}));
    """)
    # On main: "Second Vale · land".
    assert result["title"] == "Harbour Mole · Built ground"
