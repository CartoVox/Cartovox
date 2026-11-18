"""A built island in the HD region, "Show real detail" and a refined child map.

Both finer simulations read the saved world and generate relief from the
range of heights round each cell. A platform 4 m up in a 3 km sea read as
3 km of relief, so the window drew green hills with rivers on the paving
(tester report, 23 October 2026). A built island is simulated as the sea it
stands in and stood on it afterwards (world/built_islands.py): flat at its
height, a sheer wall, sealed, Built ground, nothing of the natural shore on
its wall.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from test_regional_refinement import HEIGHT, WIDTH, _parent_fields
from world import built_islands as bi
from world import downscale as ds
from world import regional_refinement_simulation as simulation
from world.biomes import BIOME_INDEX
from world.regional_coasts import KINDS

#: The platform: 5 x 4 one-degree cells in a shallow warm sea east of the
#: synthetic continent, where bank reefs grow.
ROWS = slice(88, 92)
COLS = slice(222, 227)
PLATFORM_M = 6.0
BOUNDS = (6.0, -6.0, 36.0, 54.0)


def _with_platform():
    fields = _parent_fields()
    built = np.zeros((HEIGHT, WIDTH), dtype=bool)
    built[ROWS, COLS] = True
    shallows = bi.wall_zone(bi.wall_zone(built)) & ~built
    fields["elevation"] = np.where(shallows, -30.0, fields["elevation"]).astype(np.float32)
    fields["elevation"][built] = PLATFORM_M
    fields["land"] = fields["land"] | built
    fields["biome_id"] = np.where(built, BIOME_INDEX["built_ground"], fields["biome_id"])
    fields["canopy"] = np.zeros((HEIGHT, WIDTH), np.float32)
    # The world saved bank reefs on the cells round the wall.
    fields["reef_kind"] = np.where(shallows, 3, 0).astype(np.int8)
    fields["reef_density"] = shallows.astype(np.float32)
    return fields, built


def _fine(built, rows, cols, factor):
    return np.repeat(np.repeat(built[np.ix_(rows, cols)], factor, 0), factor, 1)


def test_saved_platform_reads_built_ground_and_nothing_else():
    fields, built = _with_platform()
    assert np.array_equal(bi.saved_platform(fields["biome_id"], fields["land"]), built)
    assert bi.saved_platform(_parent_fields()["biome_id"]) is None
    ground = bi.ground_without(fields["elevation"], built)
    # The sea floor beside the wall, not the paving's 6 m.
    assert np.all(ground[built] < 0.0)
    assert np.array_equal(ground[~built], fields["elevation"][~built].astype(float))


@pytest.mark.parametrize("scale", [4, 8])
def test_the_hd_region_keeps_a_built_island_flat_walled_and_sealed(scale):
    fields, built = _with_platform()
    result = ds.downscale_window(fields, bounds=BOUNDS, scale=scale, seed=5,
                                 cfg=SimpleNamespace())
    north, south, west, east = result["bounds"]
    row0 = int(np.floor((90.0 - north)))
    col0 = int(np.floor((west + 180.0)))
    shape = result["elevation"].shape
    rows = row0 + np.arange(shape[0] // scale)
    cols = col0 + np.arange(shape[1] // scale)
    fine = _fine(built, rows, cols, scale)
    assert fine.sum() == built.sum() * scale * scale
    assert np.array_equal(result["built"], fine)
    # Flat at its height: before, -2,700 m to 1,500 m of generated hills.
    assert np.all(result["elevation"][fine] == PLATFORM_M)
    assert np.all(result["land"][fine])
    # Sealed: no river on the paving (161 river cells at 8x before).
    assert not result["is_river"][fine].any()
    # A sheer wall: every fine cell touching it outside is sea.
    ring = bi.wall_zone(fine) & ~fine
    assert not result["land"][ring].any()
    # No reef the natural shore would grow is drawn on its wall.
    if result["coast_kind"] is not None:
        zone = _fine(bi.wall_zone(built), rows, cols, scale)
        assert not np.any(result["coast_kind"][zone])
    assert result["conservation"]["max_block_mean_error_m"] < 1e-6


def test_the_hd_plate_paints_the_paving_in_built_grounds_colour(tmp_path):
    from PIL import Image

    from world.biomes import BIOME_COLORS
    fields, built = _with_platform()
    result = ds.downscale_window(fields, bounds=BOUNDS, scale=4, seed=5, cfg=SimpleNamespace())
    out = ds.render_window(result, str(tmp_path / "plate.png"), max_width=4000)
    rgb = np.asarray(Image.open(out).convert("RGB"), dtype=float)
    inner = result["built"] & ~(bi.wall_zone(~result["built"]))
    paving = BIOME_COLORS[BIOME_INDEX["built_ground"]].astype(float)
    # Flat ground under the one sun: the paving colour times one shade.
    colours = rgb[inner]
    ratio = colours / paving
    assert np.allclose(ratio, ratio[0], atol=0.02)


def test_a_child_map_refines_a_built_island_as_the_world_has_it():
    fields, built = _with_platform()
    result = simulation.simulate(fields, SimpleNamespace(), (BOUNDS[1], BOUNDS[0], BOUNDS[2], BOUNDS[3]), 4, 11)
    window = result["window"]
    fine = _fine(built, window["rows"], window["cols"], result["factor"])
    assert fine.any()
    assert np.all(result["elevation"][fine] == PLATFORM_M)
    assert np.all(result["land"][fine])
    assert not result["is_river"][fine].any()
    assert not result["river_drawn"][fine].any()
    assert not result["lake"][fine].any()
    assert np.all(result["biome_id"][fine] == BIOME_INDEX["built_ground"])
    # Built ground is no other cell's analogue.
    assert not np.any((result["biome_id"] == BIOME_INDEX["built_ground"]) & ~fine)
    assert np.all(result["canopy"][fine] == 0.0)
    ring = bi.wall_zone(fine) & ~fine
    assert not result["land"][ring].any()
    zone = _fine(bi.wall_zone(built), window["rows"], window["cols"], result["factor"])
    assert not np.isin(result["coast_kind"][zone], list(KINDS.values())).any()
    # Each parent cell's mean height is kept, the paving's included.
    from world.regional_refinement_geometry import _take
    coarse = _take(fields, "elevation", window)
    means = ds._block_mean(result["elevation"], result["factor"])
    assert np.max(np.abs(means - coarse)) < 1e-3


def test_a_bounded_valley_routes_the_river_around_an_inland_town():
    from world.regional_refinement_hydrology import _route, _steps_km

    rows, cols = np.indices((13, 24))
    z = cols * 20. + np.abs(rows - 6) * 30. + 5.
    z[:, 0] = -10.
    land = z > 0.
    paved = np.zeros_like(land)
    paved[5:8, 8:10] = True
    area = np.ones_like(z)
    inlet = np.zeros_like(z)
    inlet[6, 15] = 10000.
    args = z, land, np.zeros_like(land), _steps_km(z.shape, 1., np.ones(13)), 0., area, inlet
    _, old, _, _ = _route(*args)
    _, down, _, total = _route(*args, paved=paved)
    track = 6 * z.shape[1] + 15
    old_path = []
    while track >= 0:
        old_path.append(track)
        track = int(old.flat[track])
    assert paved.ravel()[old_path].any()
    track = old_path[0]
    visited = set()
    while down.flat[track] >= 0:
        assert track not in visited and not paved.flat[track]
        assert total.flat[track] >= 10000.
        visited.add(track)
        track = int(down.flat[track])
    assert not land.flat[track]


def test_sharpen_diverts_an_existing_inland_river_around_saved_paving():
    fields = _parent_fields()
    bounds = (6., -6., -20., 0.)
    factor = 4
    options = dict(bounds=bounds, scale=factor, seed=5, cfg=SimpleNamespace())
    before = ds.downscale_window(fields, **options)
    # Find the largest river away from the border. Pave its parent cell.
    inside = before["is_river"].copy()
    inside[:factor] = inside[-factor:] = False
    inside[:, :factor] = inside[:, -factor:] = False
    assert inside.any()
    flow = np.where(inside, before["flow_accumulation_km2"], -1.)
    r, c = np.unravel_index(flow.argmax(), flow.shape)
    north, _, west, _ = before["bounds"]
    mask = np.zeros_like(fields["land"])
    mask[int(90 - north) + r // factor, int(180 + west) + c // factor] = True
    after = ds.downscale_window({**fields, "sealed_runoff_mask": mask}, **options)
    paved = after["built"].ravel()
    assert paved[r * flow.shape[1] + c]
    assert not np.any(paved & (after["is_river"] | after["lake"]).ravel())
    down = after["receiver"].ravel()
    sources = ~paved & after["land"].ravel() & (down >= 0)
    assert not paved[down[sources]].any()
    assert after["is_river"].any()
