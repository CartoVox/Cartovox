"""A child map draws the coast its world saved below the cell size
(world/regional_coasts.py): fjords up its own valleys where the world saved a
fjord density, drowned valleys where it drowned its coast, and worn shores.

The synthetic world is a 360 x 180 grid on a planet small enough that a cell
is 26.6 km, the Full tier's, with one domed continent whose rivers were
routed on the coarse grid (as in test_regional_refinement.py). Its northern
shore carries a fjord density, its southern one drowned valleys. What is
pinned: the fjords are carved, reach the sea, keep the parent's coast at the
parent's scale and its cell means; the refinement is reproducible; a world
with no coast fields is refined exactly as before; the algorithm version
moved.
"""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from world import downscale as ds
from world import regional_coasts, regional_refinement_hydrology as hydrology
from world import regional_refinement_settings
from world import regional_refinement as rr
from world.biomes import BIOME_INDEX
from world.regional_refinement_geometry import _neighbourhood
from world.regional_refinement_render import render_sheet

HEIGHT, WIDTH = 180, 360
RADIUS_KM = 6100.0 / 4.0
SEED = 4417
#: The fjord coast's child map: the dome's northern shore.
FJORD_BOUNDS = (14.0, 22.0, -10.0, 4.0)
#: The drowned coast's: its southern shore.
RIA_BOUNDS = (-22.0, -14.0, -6.0, 8.0)


def _fields():
    lat = 90.0 - (np.arange(HEIGHT) + 0.5)
    lon = -180.0 + (np.arange(WIDTH) + 0.5)
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    r2 = (lat2 / 20.0) ** 2 + (lon2 / 26.0) ** 2
    rough = 160.0 * np.sin(lat2 * 1.3) * np.cos(lon2 * 1.1)
    elevation = 1600.0 * (1.0 - r2) - 150.0 + rough
    elevation = np.where(r2 < 1.25, elevation, -2600.0)
    land = elevation > 0.0
    seeds = land & ~_neighbourhood(land, np.min)
    filled, parent, order = hydrology.priority_flood(elevation, land, seeds)
    step = np.pi * RADIUS_KM / HEIGHT
    dx = step * np.cos(np.deg2rad(lat))
    steps = hydrology._steps_km(elevation.shape, step, dx)
    routing = hydrology.breach(elevation, land, filled, parent, seeds)
    receiver = hydrology.receivers(routing, land, parent, np.zeros_like(land), steps, 0.0)
    area = np.broadcast_to((step * dx)[:, None], elevation.shape)
    drainage = hydrology.accumulate(np.where(land, area, 0.0), receiver,
                                    hydrology._downstream_order(routing, order), land)
    is_river = land & (drainage >= 9000.0)
    temperature = 12.0 - 0.4 * np.abs(lat2) - 6.2 * np.maximum(elevation, 0.0) / 1000.0
    precip = np.full(elevation.shape, 1200.0)
    biome = np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"]).astype(np.int16)
    # Sea distance in cells, for the coast fields.
    sea_distance = cv2.distanceTransform(land.astype(np.uint8), cv2.DIST_L2, 5)
    fields = {
        "elevation": elevation.astype(np.float32), "land": land,
        "is_river": is_river, "lake": np.zeros(land.shape, bool),
        "drainage_km2": drainage.astype(np.float32),
        "discharge_mean_m3s": (drainage * 0.012).astype(np.float32),
        "flow_receiver_a": receiver.astype(np.int32),
        "flow_receiver_b": receiver.astype(np.int32),
        "flow_fraction_a": np.ones(land.shape, np.float32),
        "flow_fraction_b": np.zeros(land.shape, np.float32),
        "temp_annual": temperature.astype(np.float32),
        "temp_warmest": (temperature + 8.0).astype(np.float32),
        "temp_coldest": (temperature - 8.0).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "runoff_annual_mm": (precip * 0.5).astype(np.float32),
        "wind_u": np.full(land.shape, 6.0, np.float32),
        "wind_v": np.zeros(land.shape, np.float32),
        "biome_id": biome,
    }
    # The north shore was under tidewater ice: troughs fading inland over
    # five cells (133 km), as world/glaciation.py saves them.
    fields["fjord_density"] = np.where(land & (lat2 > 12.0),
                                       np.clip(1.1 - sea_distance / 5.0, 0.0, 1.0),
                                       0.0).astype(np.float32)
    # The south shore was drowned: the world lowered its coast cells.
    fields["coastal_form_m"] = np.where(land & (lat2 < -12.0) & (sea_distance <= 2.0),
                                        -30.0, 0.0)
    return fields


def _world(root, name, fields):
    world = root / name
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **fields)
    (world / "world_config.json").write_text(json.dumps({
        "seed": SEED, "width": WIDTH, "height": HEIGHT, "radius_km": RADIUS_KM,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
        "river_threshold_km2": 9000.0, "river_min_mean_discharge_m3s": 6.0}))
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": [], "secondary_centres": [], "towns": [], "names": {"cities": {}}}))
    (world / "world.json").write_text(json.dumps({"id": name, "name": name}))
    return world


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("coasts")
    fields = _fields()
    plain = {name: value for name, value in fields.items()
             if name not in regional_coasts.COAST_FIELDS}
    zeroed = {**plain, **{name: np.zeros_like(fields[name])
                          for name in ("fjord_density", "coastal_form_m")}}
    return {"coast": _world(root, "coast", fields), "plain": _world(root, "plain", plain),
            "zeroed": _world(root, "zeroed", zeroed), "fields": fields}


@pytest.fixture(scope="module")
def fjords(worlds):
    return rr.run(str(worlds["coast"]), FJORD_BOUNDS, 8)


def _inner(result):
    factor = result["factor"]
    r0, r1, c0, c1 = result["window"]["inner"]
    return (slice(r0 * factor, r1 * factor), slice(c0 * factor, c1 * factor))


def _parent_sea(result, fields):
    window = result["window"]
    coarse = np.asarray(fields["land"])[np.ix_(window["rows"], window["cols"])]
    return ds._expand(~coarse, result["factor"]).astype(bool) & ~result["land"]


def test_fjords_are_cut_up_the_valleys_to_the_sea(worlds, fjords):
    kind = fjords["coast_kind"]
    fjord = kind == regional_coasts.KINDS["fjord"]
    report = fjords["coast_forms"]["fjord"]
    assert fjord.sum() > 50 and report["count"] >= 5
    # Narrow, deep troughs: 1-5 km wide, under the sea, no deeper than the
    # world's trough (its density times the notch depth, 250 m).
    low, mid, high = report["width_km_p10_p50_p90"]
    assert regional_coasts.FJORD_WIDTH_KM[0] <= low <= mid <= high <= regional_coasts.FJORD_WIDTH_KM[1]
    floors = fjords["elevation"][fjord]
    assert floors.max() < 0.0 and -floors.min() <= 250.0 + 1e-6
    assert not fjords["land"][fjord].any()
    # Every one reaches the open sea through water: no fjord is a lake.
    wet = (~fjords["land"]).astype(np.uint8)
    _count, labels = cv2.connectedComponents(wet, connectivity=8)
    open_labels = np.unique(labels[_parent_sea(fjords, worlds["fields"])])
    assert np.isin(labels[fjord], open_labels[open_labels > 0]).all()
    # They run inland from the shore, where the density says, and branch:
    # some system is longer than its trunk could be on one line of cells.
    assert report["longest_system_km"] > 40.0
    window = fjords["window"]
    density = np.asarray(worlds["fields"]["fjord_density"])[np.ix_(window["rows"], window["cols"])]
    fine = ds._bilinear(np.where(density > 0, density, _neighbourhood(density, np.max)),
                        fjords["factor"])
    assert (fine[fjord] >= regional_coasts.FJORD_MIN_DENSITY - 1e-6).all()
    # The sill: the shallowest fjord cells stand at the mouths.
    mouths = fjord & _neighbourhood(~fjords["land"] & (kind == 0), np.max)
    assert np.median(fjords["elevation"][mouths]) > np.median(floors)


def test_the_fjord_coast_still_matches_the_parent_at_its_scale(worlds, fjords):
    m = fjords["measurements"]
    assert m["coast"]["parent_cells_agreeing_share"] >= 0.97
    # The open coast stays within one parent cell of the parent's; the
    # fjords' own shores run inland and are counted apart.
    assert m["coast"]["max_offset_km"] <= 1.5 * m["coast"]["parent_cell_km"]
    assert 0.0 < m["coast"]["formed_shore_share"] < 1.0
    # Every parent land cell keeps most of its fine cells as land.
    factor = fjords["factor"]
    window = fjords["window"]
    coarse_land = np.asarray(worlds["fields"]["land"])[np.ix_(window["rows"], window["cols"])]
    rows, cols = coarse_land.shape
    share = fjords["land"].reshape(rows, factor, cols, factor).mean(axis=(1, 3))
    formed = (fjords["coast_kind"] > 0).reshape(rows, factor, cols, factor).any(axis=(1, 3))
    assert (share[coarse_land & formed] >= regional_coasts.MIN_BLOCK_LAND - 1e-9).all()
    # And its mean height: the walls carry what the trough took.
    coarse_z = np.asarray(worlds["fields"]["elevation"], dtype=float)[
        np.ix_(window["rows"], window["cols"])]
    means = fjords["elevation"].reshape(rows, factor, cols, factor).mean(axis=(1, 3))
    assert np.abs(means - coarse_z)[formed].max() < 1e-6
    assert m["rivers"]["reproduced_share"] == 1.0


def test_drowned_valleys_follow_the_childs_rivers(worlds):
    result = rr.run(str(worlds["coast"]), RIA_BOUNDS, 8)
    kind = result["coast_kind"]
    drowned = kind == regional_coasts.KINDS["drowned_valley"]
    assert drowned.sum() > 0
    assert not (kind == regional_coasts.KINDS["fjord"]).any()
    assert not result["land"][drowned].any()
    # Below the sea, by no more than the world's lowstand (120 m).
    assert result["elevation"][drowned].max() < 0.0
    assert -result["elevation"][drowned].min() <= 120.0 + 1e-6
    wet = (~result["land"]).astype(np.uint8)
    _count, labels = cv2.connectedComponents(wet, connectivity=8)
    open_labels = np.unique(labels[_parent_sea(result, worlds["fields"])])
    assert np.isin(labels[drowned], open_labels[open_labels > 0]).all()
    assert result["measurements"]["coast"]["parent_cells_agreeing_share"] >= 0.97


def test_a_dry_hollow_on_the_fjord_coast_stays_land(worlds, fjords, tmp_path):
    # A land cell below the datum the sea cannot reach (world/sea_basins.py),
    # put where the fjords run: the troughs keep off it and it stays land.
    fields = dict(worlds["fields"])
    window = fjords["window"]
    factor = fjords["factor"]
    blocks = (fjords["coast_kind"] > 0).reshape(len(window["rows"]), factor,
                                                len(window["cols"]), factor).sum(axis=(1, 3))
    row, col = np.unravel_index(int(np.argmax(blocks)), blocks.shape)
    row, col = int(window["rows"][row]), int(window["cols"][col])
    elevation = np.array(fields["elevation"], dtype=np.float32)
    assert fields["land"][row, col]
    elevation[row, col] = -40.0
    fields["elevation"] = elevation
    result = rr.run(str(_world(tmp_path, "hollow", fields)), FJORD_BOUNDS, 8)
    local_row = row - window["row0"]
    local_col = (col - window["col0"]) % WIDTH
    block = (slice(local_row * factor, (local_row + 1) * factor),
             slice(local_col * factor, (local_col + 1) * factor))
    hollow = np.zeros(result["land"].shape, dtype=bool)
    hollow[block] = result["land"][block] & (result["elevation"][block] <= 0.0)
    assert hollow.any()
    assert not (_neighbourhood(hollow, np.max) & (result["coast_kind"] > 0)).any()


def test_a_2x_child_map_draws_no_fjord_of_its_own(worlds):
    # Its 13 km cells are wider than twice the widest fjord.
    result = rr.run(str(worlds["coast"]), FJORD_BOUNDS, 2)
    kind = result["coast_kind"]
    assert kind is None or not (kind == regional_coasts.KINDS["fjord"]).any()


def test_the_coast_forms_are_reproducible(worlds, fjords):
    again = rr.run(str(worlds["coast"]), FJORD_BOUNDS, 8)
    for name in ("elevation", "land", "coast_kind", "is_river", "drainage_km2", "biome_id"):
        assert np.array_equal(again[name], fjords[name]), name
    assert again["measurements"] == fjords["measurements"]


def test_a_world_without_coast_fields_is_refined_as_before(worlds):
    plain = rr.run(str(worlds["plain"]), FJORD_BOUNDS, 8)
    zeroed = rr.run(str(worlds["zeroed"]), FJORD_BOUNDS, 8)
    assert plain["coast_kind"] is None and zeroed["coast_kind"] is None
    for name, value in plain.items():
        if isinstance(value, np.ndarray):
            assert np.array_equal(value, zeroed[name]), name
    assert plain["measurements"] == zeroed["measurements"]
    assert "forms" not in plain["measurements"]["coast"]


def test_the_sheet_draws_the_fjords_as_water(fjords):
    bounds = FJORD_BOUNDS
    drawn = render_sheet(fjords, bounds, "relief", width_px=600)
    hidden = render_sheet({**fjords, "coast_kind": None}, bounds, "relief", width_px=600)
    assert drawn != hidden


def test_the_algorithm_version_moved():
    assert regional_refinement_settings.ALGORITHM == "cartovox-regional-refinement-v19"
    assert "sealed_runoff_mask" in regional_refinement_settings.PARENT_FIELDS
    for name in regional_coasts.COAST_FIELDS:
        assert name in regional_refinement_settings.PARENT_FIELDS
