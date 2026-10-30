"""Child maps and the HD region draw what the sea built
(world/regional_deposits.py) and the sub-cell coast (world/regional_coasts.py).

The synthetic world is test_regional_coasts.py's dome, with a shallow shelf
on its east coast carrying a barrier density and one barrier the world built
(a barrier cell with its lagoon behind it), fringing reefs and an offshore
bank with cays on its west coast, and two atolls: an island the world built
and a sunken one. What is pinned: barrier strips stand offshore with their
lagoons behind, every lagoon reaches the open sea, the built cells stay as
built, the parent's land and sea agree at its scale, the reefs are a seabed
class the biomes and sheets draw, atolls are rings; and the HD region draws
the same coast with a guard, its means exact and its time bounded.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from tests.test_regional_coasts import FJORD_BOUNDS, _fields, _world
from world import downscale as ds
from world import regional_coasts, regional_deposits
from world import regional_refinement as rr
from world.biomes import BIOME_INDEX
from world.regional_refinement_geometry import _neighbourhood
from world.regional_refinement_render import render_sheet

KINDS = regional_coasts.KINDS


def _cell(lat, lon):
    return int(round(90.0 - lat - 0.5)), int(round(lon + 180.0 - 0.5))


def _deposit_fields():
    fields = dict(_fields())
    land = np.array(fields["land"])
    elevation = np.array(fields["elevation"], dtype=np.float32)
    shape = land.shape
    lat = 90.0 - (np.arange(shape[0]) + 0.5)
    lon = -180.0 + (np.arange(shape[1]) + 0.5)
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    shore = ~land & _neighbourhood(land, np.max)
    second = ~land & ~shore & _neighbourhood(shore, np.max)
    east = (lon2 > 0) & (np.abs(lat2) < 9)
    west = (lon2 < 0) & (np.abs(lat2) < 9)
    # A shallow shelf on both coasts, as the deposits need.
    elevation = np.where((east | west) & shore, -12.0, elevation)
    elevation = np.where((east | west) & second, -28.0, elevation)
    barrier = np.where(east & shore, 0.8, 0.0).astype(np.float32)
    kind = np.zeros(shape, dtype=np.int8)
    # One barrier the world built at the equator: its cell offshore, the
    # lagoon between it and the coast.
    rows, cols = np.nonzero(east & shore & (np.abs(lat2) < 1.0))
    lagoon_r, lagoon_c = int(rows[0]), int(cols[np.argmax(cols)])
    kind[lagoon_r, lagoon_c] = 2
    elevation[lagoon_r, lagoon_c] = -3.0
    kind[lagoon_r, lagoon_c + 1] = 1
    elevation[lagoon_r, lagoon_c + 1] = 2.0
    land[lagoon_r, lagoon_c + 1] = True
    barrier[lagoon_r, lagoon_c] = 0.0
    reef = np.where(west & shore, 1, 0).astype(np.int8)
    density = np.where(west & shore, 0.8, 0.0).astype(np.float32)
    # A bank offshore of the west coast, with cays on it.
    bank = (np.abs(lat2) < 2.5) & (lon2 > -40.5) & (lon2 < -36.0) & ~land
    elevation = np.where(bank, -6.0, elevation)
    reef = np.where(bank, 3, reef).astype(np.int8)
    density = np.where(bank, 0.9, density).astype(np.float32)
    cays = np.where(bank, 0.8, 0.0).astype(np.float32)
    # An atoll island the world built, and a sunken atoll, out east.
    island = _cell(0.5, 60.5)
    sunken = _cell(6.5, 60.5)
    elevation[island] = 2.0
    land[island] = True
    kind[island] = 5
    reef[island] = 4
    elevation[sunken] = -40.0
    reef[sunken] = 4
    fields.update({
        "elevation": elevation, "land": land, "coastal_deposit_kind": kind,
        "barrier_density": barrier, "spit_density": np.zeros(shape, np.float32),
        "reef_kind": reef, "reef_density": density, "cay_density": cays,
    })
    fields.pop("fjord_density")
    fields.pop("coastal_form_m")
    return fields, (lagoon_r, lagoon_c)


@pytest.fixture(scope="module")
def tropic(tmp_path_factory):
    fields, lagoon = _deposit_fields()
    world = _world(tmp_path_factory.mktemp("deposits"), "tropic", fields)
    return world, fields, lagoon


def _window_blocks(result, values):
    factor = result["factor"]
    rows, cols = len(result["window"]["rows"]), len(result["window"]["cols"])
    return values.reshape(rows, factor, cols, factor)


def _coarse(result, fields, name):
    window = result["window"]
    return np.asarray(fields[name])[np.ix_(window["rows"], window["cols"])]


def test_barrier_islands_stand_offshore_with_lagoons_that_reach_the_sea(tropic):
    world, fields, _lagoon = tropic
    result = rr.run(str(world), (-6.0, 6.0, 22.0, 34.0), 8)
    kind = result["coast_kind"]
    barrier = kind == KINDS["barrier"]
    lagoon = kind == KINDS["lagoon"]
    assert barrier.sum() > 20 and lagoon.sum() > 20
    # Low land, the lagoon shallow water behind it.
    assert result["land"][barrier].all()
    assert result["elevation"][barrier].max() <= regional_deposits.BARRIER_HEIGHT_M[1] + 1e-6
    assert not result["land"][lagoon].any()
    assert -5.0 - 1e-6 <= result["elevation"][lagoon].min()
    assert result["elevation"][lagoon].max() <= -2.0 + 1e-6
    # Every lagoon reaches the open sea, through an inlet or round an end.
    wet = (~result["land"]).astype(np.uint8)
    _count, labels = cv2.connectedComponents(wet, connectivity=8)
    coarse_land = _coarse(result, fields, "land")
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), result["factor"]).astype(bool)
    edge = np.zeros(wet.shape, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    open_labels = np.unique(labels[(keep_sea | edge) & (wet > 0)])
    assert np.isin(labels[lagoon], open_labels).all()
    # The parent's sea is still sea at its scale.
    share = _window_blocks(result, result["land"]).mean(axis=(1, 3))
    assert (share[~coarse_land] < 0.5).all()
    assert result["coast_forms"]["deposits"]["barrier_islands"] >= 1


def _cut_off(land, kind, coarse_land, factor):
    """Lagoon and inlet cells of a finished map whose water is not joined
    side to side to the open sea (the sea under the parent's open sea, or
    the map's edge): the stricter reading, which implies the corner one."""
    wet = ~land
    _count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=4)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), factor).astype(bool)
    edge = np.zeros(wet.shape, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    open_labels = np.unique(labels[(keep_sea | edge) & wet])
    laid = np.isin(kind, (KINDS["lagoon"], KINDS["inlet"]))
    return int((laid & ~np.isin(labels, open_labels)).sum())


@pytest.mark.parametrize("bounds, factor", [((-6.0, 6.0, 22.0, 34.0), 8),
                                            ((-8.0, 4.0, 24.0, 36.0), 16),
                                            ((-3.0, 3.0, 26.0, 32.0), 16)])
def test_no_lagoon_water_is_cut_off_in_the_finished_child_map(tropic, bounds, factor):
    # The last two windows left 11 and 9 lagoon cells cut off before the fix:
    # pools the generated coast closed, and shallow sea that putting the
    # parent's means back lifted into a dam.
    world, fields, _lagoon = tropic
    result = rr.run(str(world), bounds, factor)
    kind = result["coast_kind"]
    assert (kind == KINDS["lagoon"]).sum() > 50
    coarse_land = _coarse(result, fields, "land")
    assert _cut_off(result["land"], kind, coarse_land, result["factor"]) == 0
    # The parent's coast at its scale, as before the lagoons were joined.
    assert result["measurements"]["coast"]["parent_cells_agreeing_share"] >= 0.97


def test_no_lagoon_water_is_cut_off_in_the_hd_region():
    fields, _lagoon = _deposit_fields()
    north, south, west, east = 6.0, -6.0, 22.0, 34.0
    result = _hd(fields, (north, south, west, east), 8)
    factor = result["scale"]
    h, w = np.shape(fields["elevation"])
    row0 = int(np.floor((90.0 - north) / (180.0 / h)))
    col0 = int(np.floor((west + 180.0) / (360.0 / w)))
    rows, cols = (n // factor for n in result["land"].shape)
    coarse_land = np.asarray(fields["land"])[row0:row0 + rows, col0:col0 + cols]
    assert (result["coast_kind"] == KINDS["lagoon"]).sum() > 50
    assert _cut_off(result["land"], result["coast_kind"], coarse_land, factor) == 0
    assert result["conservation"]["max_block_mean_error_m"] == 0.0


def _join(**masks):
    """``_open_lagoons`` on a 12 x 24 coast: mainland in the first four
    columns, open sea from column 18, every cell under the parent's sea."""
    shape = (12, 24)
    land = np.zeros(shape, bool)
    land[:, :4] = True
    keep_sea = np.zeros(shape, bool)
    keep_sea[:, 18:] = True
    interior = np.zeros(shape, bool)
    interior[:, :2] = True
    given = {"raised": np.zeros(shape, bool), "water": np.zeros(shape, bool),
             "built": np.zeros(shape, bool)}
    given.update(masks.pop("masks", {}))
    land |= masks.pop("ground", np.zeros(shape, bool))
    return regional_deposits._open_lagoons(
        given["raised"], land & ~given["water"], given["water"], keep_sea, interior,
        np.ones(shape, bool), np.zeros(shape, bool), given["built"]), land


def _ring(shape, rows, cols, thickness):
    """Ground ``thickness`` cells round the box rows x cols, and the box."""
    box = np.zeros(shape, bool)
    box[rows, cols] = True
    ground = box.copy()
    for _ in range(thickness):
        ground = _neighbourhood(ground, np.max)
    return ground & ~box, box


def test_a_lagoon_on_a_pool_the_coast_pinched_off_is_joined_to_the_sea():
    ground, pool = _ring((12, 24), slice(3, 6), slice(7, 10), 1)
    (opened, channel, stranded), land = _join(ground=ground, masks={"water": pool})
    # One cell of ground opened, and the sea beyond it held as far as the
    # open sea (here the map's edge), so putting the means back cannot close
    # it again: the held cells alone join the pool to it, side to side.
    assert opened.sum() == 1 and land[opened].all()
    assert not stranded.any()
    assert channel.any() and not (channel & land).any() and not (channel & pool).any()
    held = pool | opened | channel
    _count, labels = cv2.connectedComponents(held.astype(np.uint8), connectivity=4)
    way = labels == labels[pool][0]
    assert way[pool].all() and way[opened].all() and way[channel].all()
    beside = way.copy()
    beside[1:] |= way[:-1]
    beside[:-1] |= way[1:]
    beside[:, 1:] |= way[:, :-1]
    beside[:, :-1] |= way[:, 1:]
    open_sea = ~land & ~held
    open_sea[1:-1, 1:18] = False
    assert (beside & open_sea).any()


def test_a_barrier_is_opened_before_the_ground():
    shape = (12, 24)
    ground, pool = _ring(shape, slice(3, 6), slice(7, 10), 1)
    raised = ground & (np.arange(shape[1]) >= 10)[None, :]
    (opened, _channel, stranded), _land = _join(ground=ground & ~raised,
                                                masks={"water": pool, "raised": raised})
    assert opened.sum() == 1 and raised[opened].all() and not stranded.any()


def test_a_canal_is_not_cut_to_a_pool_inside_the_land_unless_the_world_built_its_lagoon():
    ground, pool = _ring((12, 24), slice(4, 7), slice(9, 11), 3)
    (opened, channel, stranded), _land = _join(ground=ground, masks={"water": pool})
    assert stranded[pool].all() and not opened.any() and not channel.any()
    # The world's own lagoon reaches the sea whatever it takes.
    (opened, channel, stranded), land = _join(ground=ground,
                                              masks={"water": pool, "built": pool})
    assert not stranded.any() and opened.sum() == 3 and land[opened].all()


def test_the_barrier_the_world_built_stays_as_built(tropic):
    world, fields, (row, col) = tropic
    lat, lon = 90.0 - (row + 0.5), -180.0 + (col + 0.5)
    result = rr.run(str(world), (lat - 3.0, lat + 3.0, lon - 4.0, lon + 4.0), 8)
    window = result["window"]
    factor = result["factor"]
    local_r = row - window["row0"]
    local_c = (col - window["col0"]) % len(fields["land"][0])
    block = lambda r, c: (slice(r * factor, (r + 1) * factor), slice(c * factor, (c + 1) * factor))
    barrier = result["land"][block(local_r, local_c + 1)]
    lagoon = result["land"][block(local_r, local_c)]
    assert barrier.mean() >= 0.5 and lagoon.mean() < 0.5
    heights = result["elevation"][block(local_r, local_c + 1)][barrier]
    assert heights.max() <= 3.0 + 1e-6
    assert result["coast_forms"]["deposits"]["built_cells_kept"] == 2


def test_reefs_are_a_seabed_class_the_biomes_draw(tropic):
    world, fields, _lagoon = tropic
    result = rr.run(str(world), (-6.0, 6.0, -44.0, -24.0), 8)
    kind = result["coast_kind"]
    reefs = np.isin(kind, regional_coasts.REEF_KINDS)
    assert (kind == KINDS["fringing_reef"]).sum() > 10
    assert (kind == KINDS["bank_reef"]).sum() > 10
    assert not result["land"][reefs].any()
    # The biomes draw the reefs where they are drawn, and only there.
    assert (result["biome_id"][reefs] == BIOME_INDEX["reef"]).all()
    assert not (result["biome_id"][~reefs] == BIOME_INDEX["reef"]).any()
    # The sheets colour them.
    drawn = render_sheet(result, (-6.0, 6.0, -44.0, -24.0), "relief", width_px=500)
    plain = render_sheet({**result, "coast_kind": None}, (-6.0, 6.0, -44.0, -24.0), "relief",
                         width_px=500)
    assert drawn != plain


def test_cays_stand_on_the_bank_at_16x(tropic):
    world, _fields, _lagoon = tropic
    result = rr.run(str(world), (-3.0, 3.0, -42.0, -35.0), 16)
    cays = result["coast_kind"] == KINDS["cay"]
    assert cays.any() and result["land"][cays].all()
    # Single cells on the reef: a sliver of the bank.
    assert cays.sum() < 0.1 * np.isin(result["coast_kind"], regional_coasts.REEF_KINDS).sum()


def test_cays_are_drawn_a_cell_wide_at_8x_and_left_to_finer_maps_at_4x(tropic):
    # A 1 km cay covers a third of an 8x cell (3.3 km): drawn as one cell,
    # cartographic exaggeration; at 4x (6.7 km) it waits for a finer map.
    world, fields, _lagoon = tropic
    bounds = (-3.0, 3.0, -42.0, -35.0)
    result = rr.run(str(world), bounds, 8)
    cays = result["coast_kind"] == KINDS["cay"]
    assert cays.any() and result["land"][cays].all()
    count, labels = cv2.connectedComponents(cays.astype(np.uint8), connectivity=8)
    sizes = np.bincount(labels[cays])[1:]
    assert count - 1 >= 2 and np.median(sizes) == 1
    # Still a sliver of the bank, and the parent's sea is still sea.
    assert cays.sum() < 0.1 * np.isin(result["coast_kind"], regional_coasts.REEF_KINDS).sum()
    share = _window_blocks(result, result["land"]).mean(axis=(1, 3))
    assert (share[~_coarse(result, fields, "land")] < 0.5).all()
    coarser = rr.run(str(world), bounds, 4)
    assert not (coarser["coast_kind"] == KINDS["cay"]).any()


def test_a_spit_is_drawn_from_8x():
    # 1 km wide: a third of an 8x cell on the Full grid, a sixth of a 4x one.
    full_km = 26.6
    assert regional_deposits.SPIT_WIDTH_KM >= regional_deposits.DRAW_SHARE * full_km / 8
    assert regional_deposits.SPIT_WIDTH_KM < regional_deposits.DRAW_SHARE * full_km / 4
    assert regional_deposits.CAY_KM >= regional_deposits.DRAW_SHARE * full_km / 8


def test_atolls_are_rings(tropic):
    world, fields, _lagoon = tropic
    result = rr.run(str(world), (-2.0, 9.0, 56.0, 65.0), 8)
    kind = result["coast_kind"]
    island = kind == KINDS["atoll_island"]
    assert island.any() and result["land"][island].all()
    # The island's lagoon is water inside it, and its parent cell is land.
    row, col = _cell(0.5, 60.5)
    window = result["window"]
    factor = result["factor"]
    r, c = row - window["row0"], (col - window["col0"]) % 360
    block = (slice(r * factor, (r + 1) * factor), slice(c * factor, (c + 1) * factor))
    assert result["land"][block].mean() >= 0.5
    middle = (r * factor + factor // 2, c * factor + factor // 2)
    assert not result["land"][middle]
    # The sunken atoll is a reef ring with its lagoon inside.
    assert (kind == KINDS["atoll_reef"]).sum() > 8
    assert (kind == KINDS["reef_lagoon"]).any()


def test_the_deposits_are_reproducible(tropic):
    world, _fields, _lagoon = tropic
    first = rr.run(str(world), (-6.0, 6.0, 22.0, 34.0), 8)
    second = rr.run(str(world), (-6.0, 6.0, 22.0, 34.0), 8)
    for name in ("elevation", "land", "coast_kind", "biome_id"):
        assert np.array_equal(first[name], second[name]), name


# ---------------------------------------------------------------------------
# The HD region
# ---------------------------------------------------------------------------

def _hd(fields, bounds, scale, **kwargs):
    names = (*ds.SOURCE_FIELDS, *ds.COAST_SOURCE_FIELDS)
    return ds.downscale_window({name: fields[name] for name in names if name in fields},
                               bounds=bounds, scale=scale, seed=7, planet_radius_km=1525.0,
                               **kwargs)


def test_the_hd_region_draws_the_fjords_and_keeps_its_means():
    fields = _fields()
    south, north, west, east = FJORD_BOUNDS
    result = _hd(fields, (north, south, west, east), 8)
    kind = result["coast_kind"]
    fjord = kind == KINDS["fjord"]
    assert fjord.sum() > 30
    assert not result["land"][fjord].any()
    assert result["conservation"]["max_block_mean_error_m"] == 0.0
    # Interior land stays land and open sea stays sea: the parent's coast at
    # its scale.
    assert result["coast_forms"]["fjord"]["count"] >= 3
    again = _hd(fields, (north, south, west, east), 8)
    assert np.array_equal(again["elevation"], result["elevation"])
    assert np.array_equal(again["coast_kind"], kind)


def test_the_hd_region_draws_what_the_sea_built():
    fields, _lagoon = _deposit_fields()
    result = _hd(fields, (6.0, -6.0, 22.0, 34.0), 8)
    kind = result["coast_kind"]
    assert (kind == KINDS["barrier"]).any() and (kind == KINDS["lagoon"]).any()
    assert result["conservation"]["max_block_mean_error_m"] == 0.0
    path = None
    import tempfile, os
    with tempfile.TemporaryDirectory() as folder:
        path = ds.render_window(result, os.path.join(folder, "hd.png"))
        assert os.path.getsize(path) > 0


def test_the_hd_region_keeps_interior_land_and_open_sea():
    fields = {name: value for name, value in _fields().items()
              if name not in regional_coasts.COAST_FIELDS}
    south, north, west, east = FJORD_BOUNDS
    result = _hd(fields, (north, south, west, east), 4)
    assert result["coast_kind"] is None
    factor = result["scale"]
    margin = ds.MARGIN_CELLS
    h, w = np.shape(fields["elevation"])
    row0 = int(np.floor((90.0 - north) / (180.0 / h))) - margin
    col0 = int(np.floor((west + 180.0) / (360.0 / w))) - margin
    rows = np.arange(row0, row0 + result["land"].shape[0] // factor + 2 * margin)
    cols = np.arange(col0, col0 + result["land"].shape[1] // factor + 2 * margin) % w
    coarse = np.asarray(fields["land"])[np.ix_(rows, cols)]
    inner = coarse[margin:-margin, margin:-margin]
    interior = _neighbourhood(coarse, np.min)[margin:-margin, margin:-margin]
    open_sea = ~_neighbourhood(coarse, np.max)[margin:-margin, margin:-margin]
    blocks = result["land"].reshape(inner.shape[0], factor, inner.shape[1], factor).transpose(0, 2, 1, 3)
    assert blocks[interior].all()
    assert not blocks[open_sea].any()


def test_the_hd_version_moved():
    assert ds.SCHEMA_VERSION == 14
