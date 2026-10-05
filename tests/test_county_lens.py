"""The county lens: lenses smaller than 500 km, refined finer as they shrink,
and a town planned on the refined ground (world/regions.py,
world/regional_refinement.py, world/settlement_context.py).

What is pinned: which radii a world offers is decided by its cell size (a
lens spans about seven of the world's cells); the refinement factor grows
as the child map shrinks and never passes 16x; a county-sized child map is
refined 16x within the cell budget; a town opened from a refined child map
is planned on its refined site; and nothing a child map already had moves.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from world import (
    regional_refinement_geometry,
    regional_refinement_hydrology,
    regional_refinement_settings,
)
from world import regional_refinement as rr
from world import regions
from world.biomes import BIOME_INDEX
from world.regional_projects import (
    _bounds,
    _normalise_project,
    update_regional_projects,
)

SEED = 4242
#: A 720 x 360 grid on a 6,100 km planet: 53 km cells, so the smallest lens
#: it shows honestly is 250 km (seven cells across).
HEIGHT, WIDTH = 360, 720


def _world_config(path: Path, height: int, width: int, **extra) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "world_config.json").write_text(json.dumps({
        "seed": SEED, "width": width, "height": height, "radius_km": 6100.0, **extra}))


def _fields():
    lat = 90.0 - (np.arange(HEIGHT) + 0.5) * 180.0 / HEIGHT
    lon = -180.0 + (np.arange(WIDTH) + 0.5) * 360.0 / WIDTH
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    r2 = (lat2 / 20.0) ** 2 + (lon2 / 26.0) ** 2
    ridge = 900.0 * np.exp(-((lon2 - 0.3 * lat2 - 4.0) / 3.0) ** 2)
    rough = 140.0 * np.sin(lat2 * 1.7) * np.cos(lon2 * 1.3)
    elevation = 1600.0 * (1.0 - r2) - 200.0 + ridge * (r2 < 1) + rough
    elevation = np.where(r2 < 1.3, elevation, -3000.0)
    land = elevation > 0.0
    seeds = land & ~regional_refinement_geometry._neighbourhood(land, np.min)
    filled, parent, order = regional_refinement_hydrology.priority_flood(elevation, land, seeds)
    step = np.pi * 6100.0 / HEIGHT
    dx = step * np.cos(np.deg2rad(lat))
    steps = regional_refinement_hydrology._steps_km(elevation.shape, step, dx)
    routing = regional_refinement_hydrology.breach(elevation, land, filled, parent, seeds)
    receiver = regional_refinement_hydrology.receivers(routing, land, parent, np.zeros_like(land), steps, 0.0)
    area = np.broadcast_to((step * dx)[:, None], elevation.shape)
    drainage = regional_refinement_hydrology.accumulate(np.where(land, area, 0.0), receiver,
                             regional_refinement_hydrology._downstream_order(routing, order), land)
    is_river = land & (drainage >= 9000.0)
    temperature = 27.0 - 0.5 * np.abs(lat2) - 6.2 * np.maximum(elevation, 0.0) / 1000.0
    precip = np.clip(1200.0 - 8.0 * np.abs(lat2) + 250.0 * np.sin(lon2 / 5.0), 150.0, None)
    biome = np.full(elevation.shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["temperate_forest"]
    biome[land & (elevation > 1300.0)] = BIOME_INDEX["alpine"]
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "is_river": is_river, "lake": np.zeros(land.shape, bool),
        "drainage_km2": drainage.astype(np.float32),
        "discharge_mean_m3s": (drainage * 0.012).astype(np.float32),
        "discharge_peak_m3s": (drainage * 0.04).astype(np.float32),
        "flow_receiver_a": receiver.astype(np.int32),
        "flow_receiver_b": receiver.astype(np.int32),
        "flow_fraction_a": np.ones(land.shape, np.float32),
        "flow_fraction_b": np.zeros(land.shape, np.float32),
        "temp_annual": temperature.astype(np.float32),
        "temp_warmest": (temperature + 6.0).astype(np.float32),
        "temp_coldest": (temperature - 6.0).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "runoff_annual_mm": (precip * 0.35).astype(np.float32),
        "wind_u": np.full(land.shape, 6.0, np.float32),
        "wind_v": np.zeros(land.shape, np.float32),
        "biome_id": biome,
    }


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    folder = tmp_path_factory.mktemp("worlds") / "world_county"
    fields = _fields()
    _world_config(folder, HEIGHT, WIDTH, sea_level_m=0.0, lapse_rate_c_per_km=6.2,
                  river_threshold_km2=9000.0, river_min_mean_discharge_m3s=6.0)
    np.savez_compressed(folder / "world_data.npz", **fields)
    # A town on the ridge's flank, beside one of the world's rivers.
    rows, cols = np.nonzero(fields["is_river"] & (fields["elevation"] > 300))
    row, col = int(rows[len(rows) // 2]), int(cols[len(cols) // 2])
    town = {"row": row, "col": col, "lat": 90.0 - (row + 0.5) * 180.0 / HEIGHT,
            "lon": -180.0 + (col + 0.5) * 360.0 / WIDTH, "suitability": 0.9,
            "kind": "river town"}
    (folder / "world_summary.json").write_text(json.dumps({
        "cradles": [town], "secondary_centres": [], "towns": [],
        "names": {"cities": {"C1": "Ashford"}}}))
    (folder / "world.json").write_text(json.dumps({"id": "world_county", "name": "County"}))
    return folder, fields, town


# -- which lenses a world offers ------------------------------------------------

@pytest.mark.parametrize("height, width, smallest, floor", [
    (720, 1440, 100, 94.0),     # Full: 27 km cells
    (360, 720, 250, 187.0),     # 53 km cells
    (180, 360, 500, 250.0),     # Sketch: 106 km cells keep the old floor
])
def test_a_world_offers_the_lenses_its_cells_can_show(tmp_path, height, width, smallest, floor):
    _world_config(tmp_path, height, width)
    options = regions.radius_options(str(tmp_path))
    assert options[0] == smallest
    # The regional sizes stay on every world, as they always were.
    assert options[-5:] == list(regions.RADIUS_OPTIONS_KM)
    assert regions.lens_floor_km(str(tmp_path)) == floor
    cell = math.pi * 6100.0 / height
    for radius in options:
        if radius in regions.COUNTY_RADII_KM:
            # Seven of the world's cells across, or the lens is not offered.
            assert 2 * radius / cell >= regions.LENS_MIN_CELLS_ACROSS


def test_the_grid_is_read_from_the_saved_header_when_the_config_is_silent(tmp_path):
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6100.0}))
    np.savez_compressed(tmp_path / "world_data.npz", land=np.zeros((720, 1440), bool))
    assert regions.world_grid(str(tmp_path)) == (720, 1440, 6100.0)
    assert regions.radius_options(str(tmp_path))[0] == 100


def test_a_lens_smaller_than_the_world_allows_is_widened_to_its_floor(world):
    folder, _fields, town = world
    brief = regions.regional_brief(str(folder), town["lat"], town["lon"], 50)
    assert brief["radius_km"] == 187
    # A lens the world allows is what was asked for.
    assert regions.regional_brief(str(folder), town["lat"], town["lon"], 250)["radius_km"] == 250


# -- how finely a child map is refined -------------------------------------------

def test_the_factor_grows_as_the_child_map_shrinks():
    """On the Full grid: 1,400 km is refined 4x, 900 km 8x, 500 km or less 16x."""
    expected = {100: 16, 250: 16, 500: 16, 900: 8, 1400: 4, 2200: 4, 3500: 2}
    for radius, factor in expected.items():
        bounds = _bounds(20.0, 10.0, radius)
        assert regional_refinement_geometry.auto_factor(bounds, 720, 1440) == factor, radius
        options = regional_refinement_geometry.factor_options(bounds, 720, 1440, 6100.0)
        assert options[-1]["factor"] == factor
        # Every factor offered fits the budget as asked: none is served coarser.
        for option in options:
            assert regional_refinement_geometry.fit_factor(bounds, option["factor"], 720, 1440) == option["factor"]
    sizes = [row["fine_cell_km"] for row in regional_refinement_geometry.factor_options(_bounds(20.0, 10.0, 100), 720, 1440, 6100.0)]
    assert sizes == [13.31, 6.65, 3.33, 1.66]


def test_sixteen_is_the_finest_refinement():
    assert regional_refinement_settings.FACTORS[-1] == 16
    with pytest.raises(ValueError, match="Refinement must be one of"):
        regional_refinement_geometry.fit_factor(_bounds(20.0, 10.0, 100), 32, 720, 1440)
    # Asked for 16 on a map too big for it, the budget picks the next one.
    assert regional_refinement_geometry.fit_factor(_bounds(20.0, 10.0, 900), 16, 720, 1440) == 8
    # Too big even for 2x is refused, not simulated.
    with pytest.raises(ValueError, match="too large to refine"):
        regional_refinement_geometry.auto_factor([-60.0, 60.0, -80.0, 80.0], 720, 1440)


def test_a_county_child_map_is_refined_sixteen_times_within_budget(world):
    folder, _fields, town = world
    data = update_regional_projects(str(folder), {
        "action": "create", "title": "Ashford county", "lat": town["lat"],
        "lon": town["lon"], "radius_km": 250})
    project = next(row for row in data["projects"] if row["id"] == data["active_id"])
    assert project["radius_km"] == 250
    assert [row["factor"] for row in project["refine_options"]] == [2, 4, 8, 16]
    assert data["county_radius_km"] == 250
    data = update_regional_projects(str(folder), {
        "action": "refine", "project_id": project["id"], "factor": "auto"})
    refined = next(row for row in data["projects"] if row["id"] == project["id"])
    record = refined["refinement"]
    assert record["factor"] == record["requested_factor"] == 16
    assert math.prod(record["shape"]) <= regional_refinement_settings.MAX_FINE_CELLS
    assert record["fine_cell_km"] == pytest.approx(math.pi * 6100.0 / HEIGHT / 16, abs=1e-3)
    # The world still decides: its rivers run in the refinement, its coast
    # and every cell's mean height, heat and rain are kept.
    m = record["measurements"]
    assert m["rivers"]["reproduced_share"] == 1.0
    assert m["conservation"]["elevation_median_error_m"] < 1e-6
    assert m["conservation"]["temperature_max_error_c"] < 1e-6
    assert m["conservation"]["rainfall_max_error_share"] < 1e-6
    assert record["settlements"]["C1"]["moved_km"] <= math.pi * 6100.0 / HEIGHT * 1.5


def test_a_county_lens_remembers_the_child_map_it_was_opened_from(world):
    folder, _fields, town = world
    data = update_regional_projects(str(folder), {
        "action": "create", "title": "Ashford region", "lat": town["lat"],
        "lon": town["lon"], "radius_km": 900})
    region = data["active_id"]
    data = update_regional_projects(str(folder), {
        "action": "create", "title": "Ashford", "lat": town["lat"], "lon": town["lon"],
        "radius_km": 250, "parent_project_id": region})
    county = next(row for row in data["projects"] if row["id"] == data["active_id"])
    assert county["parent_project_id"] == region
    # The region itself has no parent, and says nothing about one.
    assert "parent_project_id" not in next(row for row in data["projects"] if row["id"] == region)


def test_a_saved_child_map_reads_back_unchanged():
    """A child map saved before the county lens normalises to the same record:
    no new keys, its radius and bounds as they were."""
    saved = {
        "id": "regional_old", "title": "Old reach", "description": "", "notes": "",
        "center": {"lat": 12.5, "lon": -40.25}, "radius_km": 900,
        "bounds": [round(value, 6) for value in _bounds(12.5, -40.25, 900)],
        "view": "relief", "inherited_feature_ids": ["C1"], "pins": [], "routes": [],
        "parent_world_id": "world_x", "parent_revision": None,
        "created_at": 10, "updated_at": 20,
    }
    assert _normalise_project(saved) == saved
    small = {**saved, "radius_km": 250, "bounds": [round(v, 6) for v in _bounds(12.5, -40.25, 250)]}
    assert _normalise_project(small) == small


# -- a town planned on the refined ground ----------------------------------------

def test_a_town_from_a_refined_child_map_is_planned_on_its_refined_ground(world):
    from world.settlement_context import settlement_context

    folder, _fields, town = world
    data = update_regional_projects(str(folder), {
        "action": "create", "title": "Ashford fields", "lat": town["lat"],
        "lon": town["lon"], "radius_km": 250})
    project_id = data["active_id"]
    plain = settlement_context(str(folder), "world_county", "C1")
    # Unrefined, the child map changes nothing about the town's plan.
    unrefined = settlement_context(str(folder), "world_county", "C1", region=project_id)
    for result in (plain, unrefined):
        result["context"]["source"].pop("captured_at")
    assert unrefined == plain

    data = update_regional_projects(str(folder), {
        "action": "refine", "project_id": project_id, "factor": 16})
    record = next(row for row in data["projects"] if row["id"] == project_id)["refinement"]
    site = record["settlements"]["C1"]
    refined = settlement_context(str(folder), "world_county", "C1", region=project_id)
    evidence = refined["context"]["evidence"]
    ground = evidence["refined_ground"]
    assert ground["child_map_id"] == project_id and ground["factor"] == 16
    assert evidence["grid_cell_km"]["north_south"] == pytest.approx(ground["fine_cell_km"])
    assert ground["fine_cell_km"] < plain["context"]["evidence"]["grid_cell_km"]["north_south"] / 10
    # It stands where the refinement put it, and its height and climate are
    # the refined ground's, within its world cell's range.
    source = refined["context"]["source"]
    assert (source["lat"], source["lon"]) == (site["lat"], site["lon"])
    assert evidence["elevation"] != plain["context"]["evidence"]["elevation"]
    assert evidence["regional_relief_m"] is not None
    assert "Refined child-map ground" in refined["context"]["scope"]
    # A child map that does not hold the town, or does not exist, is ignored.
    assert settlement_context(str(folder), "world_county", "C1", region="nope")["context"]["evidence"] \
        .get("refined_ground") is None
