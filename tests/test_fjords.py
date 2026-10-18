"""Outlet glaciers cut fjords below the sea where their ice reached the coast."""

from dataclasses import replace

import numpy as np

from types import SimpleNamespace

from world.config import CONFIG
from world.field_schema import FIELD_METADATA, storage_contract
from world.glaciation import FJORD_NOTCH_M, FJORD_REACH_KM, Glaciation
from world.sea_basins import land_mask, sea_basins
from world.sphere import Grid, jump_flood_distance
from world.stage_checkpoint import TERRAIN_READ
from world.terrain_protection import TerrainProtection


def _world():
    """A polar continent north of 50 degrees with high coasts, a one-cell
    peninsula and a small island off it, and a lake hollow by the shore.
    Fine enough (360 x 180) that a shore cell's edge lies inside a fjord's
    reach."""
    grid = Grid(360, 180, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, np.degrees(grid.lon2d)
    land = lat > 50.0
    land |= (np.abs(lon - 0.5) < 0.6) & (lat > 42.0)            # a peninsula
    land |= (np.abs(lon - 20.5) < 1.6) & (np.abs(lat - 38.5) < 1.6)  # an island
    elevation = np.where(land, 1200.0 + 10.0 * np.maximum(lat - 50.0, 0.0), -2500.0)
    hollow = (np.abs(lon - 100.5) < 0.6) & (np.abs(lat - 52.5) < 0.6)
    assert hollow.sum() == 1
    elevation[hollow] = -20.0
    temp = -6.0 - 0.3 * np.maximum(lat - 50.0, 0.0)
    climate = SimpleNamespace(
        temp_annual=temp, temp_warmest=temp + 10.0,
        precip_annual=np.full(land.shape, 800.0),
        ice_fraction=np.zeros(land.shape))
    cfg = replace(CONFIG, width=360, height=180, seed=8317)
    return grid, cfg, elevation, land, climate, None


def _shore_km(grid, land):
    """From the cell's edge, as the glaciation measures it."""
    return jump_flood_distance(grid, ~land)[0] - 0.5 * float(grid.dlat_km)


def _outlets(args, **kwargs):
    """A glaciation whose ice drains as strongly through outlets on the coast
    as it does far inland."""
    grid, cfg, elevation, land, climate, tectonics = args
    glacial = Glaciation(grid, cfg, elevation, land, climate, tectonics, **kwargs)
    glacial._extent()
    glacial._flow()
    shore = _shore_km(grid, land)
    columns = np.arange(land.shape[1])[None, :] % 12 == 6
    # Outlet streams every twelfth column of the coast, and ice over the whole
    # peninsula and island.
    coastal = land & (shore < 0.6 * FJORD_REACH_KM) & (columns | (grid.lat2d_deg < 50.0))
    inland = land & (shore > 4.0 * FJORD_REACH_KM)
    assert coastal.any() and inland.any()
    glacial.ice_flux = np.where(coastal | inland, 1.0, 0.0)
    glacial.intensity = np.where(coastal | inland, 0.9, glacial.intensity)
    glacial._terrain_response()
    glacial._summarize()
    return glacial, coastal, inland


def test_outlet_ice_cuts_below_the_sea_only_where_it_reached_the_coast():
    args = _world()
    grid, _, elevation, land, _, _ = args
    glacial, coastal, inland = _outlets(args)

    fjord = glacial.fjord_sea
    assert fjord.any()
    assert not (fjord & inland).any()
    assert np.all(_shore_km(grid, land)[fjord] < FJORD_REACH_KM)
    assert np.all(glacial.elevation[fjord] < 0.0)
    # Deep enough to drown the cell, no deeper than the setting allows.
    assert float(glacial.elevation[fjord].min()) >= -float(args[1].glacial_fjord_depth_m)
    assert np.all(glacial.erosion_m[fjord] > FJORD_NOTCH_M * 0.35)
    # Everywhere else the land floor holds as before, and the lake hollow
    # keeps its own depth.
    assert np.all(glacial.elevation[land & ~fjord & (elevation > 0.0)] >= 1.0)
    assert np.all(glacial.elevation[land & (elevation <= 0.0)] < 0.0)
    assert glacial.summary["fjord_cells"] == int(fjord.sum())


def test_a_cut_trough_is_sea_through_its_own_cells_not_a_lake():
    args = _world()
    grid, _, _, land, _, _ = args
    glacial, _, _ = _outlets(args)
    fjord = glacial.fjord_sea
    assert fjord.any()
    # The land mask read off the carved heights is the old land less the
    # fjords: each one reaches the ocean, none is an enclosed hollow.
    assert np.array_equal(land_mask(grid, glacial.elevation), land & ~fjord)
    labels, _ = sea_basins(grid, ~(land & ~fjord))
    assert np.all(labels[fjord] >= 0)


def test_a_trough_still_under_todays_ice_is_not_cut():
    grid, cfg, elevation, land, climate, tectonics = _world()
    climate.ice_fraction = np.ones(land.shape)
    glacial, _, _ = _outlets((grid, cfg, elevation, land, climate, tectonics))
    assert not glacial.fjord_sea.any()
    assert not glacial.fjord_density.any()
    assert np.all(glacial.elevation[land & (elevation > 0.0)] >= 1.0)


def test_held_and_kept_ground_is_never_cut():
    args = _world()
    grid, _, elevation, land, _, _ = args
    held, _, _ = _outlets(args, held=np.ones(land.shape, dtype=bool))
    assert not held.fjord_sea.any()
    assert not held.fjord_density.any()

    free, _, _ = _outlets(args)
    kept = TerrainProtection(free.fjord_sea.copy(), elevation[free.fjord_sea].copy())
    protected, _, _ = _outlets(args, terrain_protection=kept)
    assert not (protected.fjord_sea & kept.mask).any()
    np.testing.assert_array_equal(protected.elevation[kept.mask], elevation[kept.mask])


def test_no_trough_splits_a_landmass_or_drowns_a_peninsula_or_an_island():
    from world.glaciation import _land_pieces
    args = _world()
    _, _, _, land, _, _ = args
    glacial, _, _ = _outlets(args)
    assert glacial.fjord_sea.any()
    before = _land_pieces(land)
    after = _land_pieces(land & ~glacial.fjord_sea)
    assert before.max() == after.max()
    # The peninsula and the island the ice ran over are left standing.
    assert not (glacial.fjord_sea & (args[0].lat2d_deg < 50.0)).any()


def test_zero_depth_cuts_nothing_and_saves_an_empty_density():
    grid, cfg, elevation, land, climate, tectonics = _world()
    deep = _outlets((grid, cfg, elevation, land, climate, tectonics))[0]
    flat = _outlets((grid, replace(cfg, glacial_fjord_depth_m=0.0), elevation, land,
                     climate, tectonics))[0]
    assert deep.fjord_sea.any()
    assert not flat.fjord_sea.any() and not flat.fjord_density.any()
    # Away from the fjords the ground is the same either way.
    outside = ~deep.fjord_sea
    np.testing.assert_array_equal(flat.elevation[outside], deep.elevation[outside])

    off = Glaciation(grid, replace(cfg, glaciation_enabled=False), elevation, land,
                     climate, tectonics).run()
    assert not off.fjord_density.any() and not off.fjord_sea.any()


def test_fjord_density_is_a_saved_field():
    assert "fjord_density" in FIELD_METADATA
    assert storage_contract("fjord_density", (60, 120))["kind"] == "real"
    assert "fjord_density" in TERRAIN_READ["Glaciation"]


def test_a_trough_across_a_neck_is_refused():
    """The guard behind the walls rule: a cut that would leave two landmasses
    where there was one is undone, the trough beside it kept."""
    grid, cfg, elevation, land, climate, _ = _world()
    lat, lon = grid.lat2d_deg, np.degrees(grid.lon2d)
    # A two-lobed island south of the continent, joined by a neck one cell wide.
    lobe_a = (np.abs(lon - 60.5) < 2.6) & (np.abs(lat - 30.5) < 2.6)
    lobe_b = (np.abs(lon - 66.5) < 2.6) & (np.abs(lat - 30.5) < 2.6)
    neck = (np.abs(lon - 63.5) < 0.6) & (np.abs(lat - 30.5) < 0.6)
    land = land | lobe_a | lobe_b | neck
    glacial = Glaciation(grid, cfg, elevation, land, climate)
    notch = (np.abs(lon - 60.5) < 0.6) & (np.abs(lat - 32.5) < 0.6)   # a lobe's edge
    assert (neck & land).sum() == 1 and (notch & land).sum() == 1
    kept = glacial._keep_landmasses_whole(neck | notch)
    assert not (kept & neck).any()
    assert (kept & notch).any()
