"""Regional refinement: a child map simulated again on a finer grid, nested
in its world (world/regional_refinement.py).

The synthetic world here is a Sketch-sized planet (360 x 180) with one
domed continent whose rivers were routed on the coarse grid, so the parent
has real channels, receivers and catchments for the refinement to agree
with. What is pinned: the refinement agrees with its parent at its edges
(rivers, coast, climate), it is reproducible, and the parent's files are
the same bytes before and after.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from world.storage import CACHE_DIRS
from world import (
    regional_refinement_geometry,
    regional_refinement_hydrology,
    regional_refinement_settings,
)
from world import regional_refinement as rr
from world.biomes import BIOME_INDEX
from world.regional_projects import _bounds

HEIGHT, WIDTH = 180, 360
SEED = 991


def _parent_fields():
    lat = 90.0 - (np.arange(HEIGHT) + 0.5)
    lon = -180.0 + (np.arange(WIDTH) + 0.5)
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    r2 = (lat2 / 24.0) ** 2 + (lon2 / 30.0) ** 2
    ridge = 700.0 * np.exp(-((lon2 - 0.4 * lat2) / 4.0) ** 2)
    rough = 120.0 * np.sin(lat2 * 0.9) * np.cos(lon2 * 0.7)
    elevation = 1900.0 * (1.0 - r2) - 250.0 + ridge * (r2 < 1) + rough
    elevation = np.where(r2 < 1.35, elevation, -3200.0)
    land = elevation > 0.0
    # Rivers routed on the coarse grid with the refinement's own tools, so
    # the parent has a real channel network with receivers into the sea.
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
    # Three cells of catchment before a channel is drawn, as a real Sketch
    # world's discharge rules come to.
    is_river = land & (drainage >= 34000.0)
    temperature = 28.0 - 0.5 * np.abs(lat2) - 6.2 * np.maximum(elevation, 0.0) / 1000.0
    precip = np.clip(1300.0 - 10.0 * np.abs(lat2) + 200.0 * np.sin(lon2 / 6.0), 150.0, None)
    biome = np.full(elevation.shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["temperate_forest"]
    biome[land & (temperature > 22.0)] = BIOME_INDEX["savanna"]
    biome[land & (elevation > 1500.0)] = BIOME_INDEX["alpine"]
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "is_river": is_river, "lake": np.zeros(land.shape, bool),
        "drainage_km2": drainage.astype(np.float32),
        "discharge_mean_m3s": (drainage * 0.012).astype(np.float32),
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
def parent(tmp_path_factory):
    world = tmp_path_factory.mktemp("worlds") / "world_refine"
    world.mkdir()
    fields = _parent_fields()
    np.savez_compressed(world / "world_data.npz", **fields)
    (world / "world_config.json").write_text(json.dumps({
        "seed": SEED, "width": WIDTH, "height": HEIGHT, "radius_km": 6100.0,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
        "river_threshold_km2": 34000.0, "river_min_mean_discharge_m3s": 6.0}))
    rivers = np.argwhere(fields["is_river"] & (fields["drainage_km2"] > 30000))
    row, col = (int(v) for v in rivers[len(rivers) // 2])
    town = {"row": row, "col": col, "lat": 90.0 - (row + 0.5), "lon": -180.0 + (col + 0.5),
            "suitability": 0.9, "kind": "river town"}
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": [town], "secondary_centres": [], "towns": [],
        "names": {"cities": {"C1": "Fordham"}}}))
    (world / "world.json").write_text(json.dumps({"id": "world_refine", "name": "Refine"}))
    return world, fields, town


def _project(world: Path, lat: float, lon: float, radius_km: float = 900):
    from world.regional_projects import update_regional_projects
    data = update_regional_projects(str(world), {
        "action": "create", "title": "Fordham reach", "lat": lat, "lon": lon,
        "radius_km": radius_km})
    return next(row for row in data["projects"] if row["id"] == data["active_id"])


def _digest(world: Path) -> dict:
    """Every parent file's bytes; the child map's own files are left out."""
    out = {}
    for path in sorted(world.rglob("*")):
        relative = path.relative_to(world).as_posix()
        # Derived caches (world/storage.py CACHE_DIRS) are not the parent's
        # saved data; reading its ground may measure geosites into one.
        if (path.is_dir() or relative == "regional_projects.json"
                or relative.split("/", 1)[0] in CACHE_DIRS):
            continue
        out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def test_the_refinement_agrees_with_its_parent_at_its_edges(parent):
    world, fields, town = parent
    result = rr.run(str(world), _bounds(town["lat"], town["lon"], 900), 4)
    m = result["measurements"]
    # Every parent river inside the child map still runs there, most of them
    # with a refined channel of the same size (x1.5) within one parent cell,
    # and where they cross its edge a channel of their size (x2) runs near.
    # Measured on this world at 4x: 1.0, 0.85, 0.80, 7 of 10, 0.6.
    assert m["rivers"]["parent_river_cells"] > 0
    assert m["rivers"]["reproduced_share"] == 1.0
    assert m["rivers"]["catchment_matched_share"] >= 0.8
    assert 0.67 < m["rivers"]["catchment_ratio_median"] < 1.5
    assert m["rivers"]["edge_crossings"] > 0
    assert m["rivers"]["edge_crossings_matched"] >= 0.6 * m["rivers"]["edge_crossings"]
    assert m["rivers"]["edge_within_one_parent_cell_share"] >= 0.5
    # The coast stays within one parent cell of the parent's.
    assert m["coast"]["parent_cells_agreeing_share"] >= 0.97
    assert m["coast"]["max_offset_km"] <= 1.5 * m["coast"]["parent_cell_km"]
    # Heat and water are only moved about inside a parent cell.
    assert m["conservation"]["temperature_max_error_c"] < 1e-6
    assert m["conservation"]["rainfall_max_error_share"] < 1e-6
    assert m["conservation"]["elevation_median_error_m"] < 1e-6
    # And it says something the parent could not: more, closer channels.
    assert m["drainage_density_gain"] > 1.5
    assert m["refined"]["river_cells"] > m["parent"]["river_cells"] * 4


def test_a_river_entering_the_child_map_brings_its_catchment(parent):
    world, fields, _town = parent
    # A window over the lower course only: the river enters from upstream.
    drainage = fields["drainage_km2"]
    rows, cols = np.nonzero(fields["is_river"] & (drainage > 60000))
    pick = int(np.argmax(drainage[rows, cols] * (fields["elevation"][rows, cols] > 30)))
    lat, lon = 90.0 - (rows[pick] + 0.5), -180.0 + (cols[pick] + 0.5)
    bounds = _bounds(lat, lon, 350)
    result = rr.run(str(world), bounds, 4)
    boundary = result["boundary"]
    assert boundary["inflow_area"].sum() > 0.0
    # Downstream of the entry the refined river carries at least the water
    # that came in, not only what fell inside the window.
    assert result["drainage_km2"][result["is_river"]].max() >= boundary["inflow_area"].max()


def test_refining_is_reproducible(parent):
    world, _fields, town = parent
    bounds = _bounds(town["lat"], town["lon"], 700)
    first = rr.run(str(world), bounds, 4)
    second = rr.run(str(world), bounds, 4)
    for name in ("elevation", "is_river", "receiver", "drainage_km2", "precip_mm",
                 "temperature_c", "biome_id", "lake"):
        assert np.array_equal(first[name], second[name]), name
    assert first["measurements"] == second["measurements"]
    assert first["settlements"] == second["settlements"]
    # A different factor is a different simulation, not a resample.
    other = rr.run(str(world), bounds, 2)
    assert other["elevation"].shape != first["elevation"].shape


def test_a_child_map_refined_leaves_the_parent_byte_identical(parent):
    from studio_routes.world_read import dispatch_world_read_route
    from world.regional_projects import load_regional_projects, update_regional_projects

    world, _fields, town = parent
    before = _digest(world)
    project = _project(world, town["lat"], town["lon"])
    data = update_regional_projects(str(world), {"action": "refine", "project_id": project["id"],
                                                 "factor": 4})
    refined = next(row for row in data["projects"] if row["id"] == project["id"])
    record = refined["refinement"]
    assert record["factor"] == 4 and record["seed"] == SEED and not record["stale"]
    assert record["algorithm"] == regional_refinement_settings.ALGORITHM
    # The town inherited from the parent stands on the refined ground,
    # inside its own parent cell.
    site = record["settlements"]["C1"]
    assert abs(site["lat"] - town["lat"]) <= 0.5 and abs(site["lon"] - town["lon"]) <= 0.5
    inherited = {row["id"]: row for row in refined["inherited_features"]}
    assert inherited["C1"]["refined_site"] and inherited["C1"]["lat"] == site["lat"]

    # The child map's sheets are drawn from the refinement.
    worlds_root = str(world.parent)
    query = {"lat": [str(project["center"]["lat"])], "lon": [str(project["center"]["lon"])],
             "radius_km": [str(project["radius_km"])], "view": ["relief"]}
    lens = dispatch_world_read_route(f"/api/worlds/{world.name}/region/image",
                                     query=query, worlds_root=worlds_root)
    sheet = dispatch_world_read_route(f"/api/worlds/{world.name}/region/image",
                                      query={**query, "project_id": [project["id"]]},
                                      worlds_root=worlds_root)
    assert sheet.status == 200 and sheet.body[:8] == b"\x89PNG\r\n\x1a\n"
    assert sheet.body != lens.body
    folder = Path(rr.refinement_dir(str(world), refined["id"], record["input_digest"]))
    assert (folder / "relief.png").read_bytes() == sheet.body

    # Cleared to save space, it is simulated again to the same sheet.
    for path in folder.iterdir():
        path.unlink()
    again = dispatch_world_read_route(f"/api/worlds/{world.name}/region/image",
                                      query={**query, "project_id": [project["id"]]},
                                      worlds_root=worlds_root)
    assert again.body == sheet.body

    load_regional_projects(str(world))
    assert _digest(world) == before

    # Refining writes nothing but the child map and its cache.
    from world.storage import classify_path
    assert classify_path(f"{regional_refinement_settings.CACHE_DIR}/{project['id']}/refinement.npz") == "derived_cache"

    # Deleting the child map takes its refinement with it.
    update_regional_projects(str(world), {"action": "delete", "project_id": project["id"]})
    assert not folder.exists()


def test_a_refinement_the_world_has_moved_past_is_stale(parent, tmp_path):
    import shutil

    from world.regional_projects import load_regional_projects, update_regional_projects

    world, _fields, town = parent
    copy = tmp_path / "world_copy"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    project = _project(copy, town["lat"], town["lon"], 600)
    update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"], "factor": 2})
    data = load_regional_projects(str(copy))
    assert data["projects"][0]["refinement"]["stale"] is False
    # A rebuild writes the world's data again.
    path = copy / "world_data.npz"
    path.write_bytes(path.read_bytes())
    data = load_regional_projects(str(copy))
    stale = data["projects"][0]
    assert stale["refinement"]["stale"] is True
    assert not any(row.get("refined_site") for row in stale["inherited_features"])
    assert rr.refined_sheet(str(copy), stale, "relief") is None
    # Clearing it goes back to the world's own cells.
    data = update_regional_projects(str(copy), {"action": "clear_refinement",
                                                "project_id": project["id"]})
    assert "refinement" not in data["projects"][0]


def test_refined_biomes_keep_to_their_side_of_the_polar_line(tmp_path):
    """Analogue downscaling gave each fine cell whichever class its parent
    cell and the eight around it drew nearest its climate, so a valley under
    tundra whose own warmest month reaches 10 °C stayed tundra and a ridge
    in forest where none does stayed forest: 1.8% and 4.1% of the fine land
    in windows across the line on the compact and Dim Star worlds. Each fine
    cell now takes a class drawn on its own side, as the world's classifier
    draws it. Here 36 tundra and 157 forest cells were across it."""
    from world.biomes import EITHER_SIDE_CLASSES, POLAR_CLASSES
    fields = _parent_fields()
    land = fields["land"]
    for key in ("temp_warmest", "temp_annual", "temp_coldest"):
        fields[key] = (fields[key] - 8.0).astype(np.float32)   # the line in the uplands
    biome = fields["biome_id"]
    biome[land & (biome != BIOME_INDEX["alpine"]) & (fields["temp_warmest"] < 10.0)] = \
        BIOME_INDEX["tundra"]
    world = tmp_path / "world_polar"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **fields)
    (world / "world_config.json").write_text(json.dumps({
        "seed": SEED, "width": WIDTH, "height": HEIGHT, "radius_km": 6100.0,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
        "river_threshold_km2": 34000.0, "river_min_mean_discharge_m3s": 6.0}))
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": [], "secondary_centres": [], "towns": []}))
    (world / "world.json").write_text(json.dumps({"id": "world_polar", "name": "Polar"}))
    result = rr.run(str(world), _bounds(-14.5, -3.5, 400), 4)
    fine, warmest = result["biome_id"], result["temp_warmest"]
    ground = result["land"] & ~result["lake"]
    polar = np.isin(fine, [BIOME_INDEX[key] for key in POLAR_CLASSES])
    warm_only = ~polar & ~np.isin(fine, [BIOME_INDEX[key] for key in EITHER_SIDE_CLASSES])
    assert (ground & polar).sum() > 300 and (ground & warm_only).sum() > 2000
    assert not (ground & polar & (warmest >= 10.0)).any()
    assert not (ground & warm_only & (warmest < 10.0)).any()


def test_a_fine_cell_with_no_class_on_its_side_nearby_takes_the_classifiers():
    from world.regional_refinement_simulation import _polar_counterpart
    picks = np.array([BIOME_INDEX[key] for key in (
        "temperate_forest", "cold_desert", "tundra", "polar_desert", "tundra", "taiga")])
    polar = np.array([True, True, False, False, False, True])
    coldest = np.array([-20.0, -20.0, -12.0, -12.0, -3.0, -30.0])
    assert [int(v) for v in _polar_counterpart(picks, polar, coldest)] == [
        BIOME_INDEX[key] for key in ("tundra", "polar_desert", "taiga", "cold_desert",
                                     "temperate_forest", "tundra")]


def test_a_refinement_refuses_what_it_cannot_do(parent):
    from world.regional_projects import update_regional_projects

    world, _fields, town = parent
    project = _project(world, town["lat"], town["lon"], 600)
    with pytest.raises(ValueError):
        update_regional_projects(str(world), {"action": "refine", "project_id": project["id"],
                                              "factor": 3})
    # A child map too large for its factor is refined coarser, and says so.
    assert regional_refinement_geometry.fit_factor([-60.0, 60.0, -80.0, 80.0], 8, HEIGHT, WIDTH) < 8
    update_regional_projects(str(world), {"action": "delete", "project_id": project["id"]})


def test_atlas_bookkeeping_keeps_refined_child_current(parent):
    import json
    from world.regional_projects import load_regional_projects, update_regional_projects

    world, _fields, town = parent
    project = _project(world, town['lat'], town['lon'], 600)
    update_regional_projects(str(world), {'action': 'refine', 'project_id': project['id'], 'factor': 2})
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary.update(atlas_render={'completed_count': 4}, atlas_edition={'page': 'a4'},
                   atlas_plates=[{'path': 'plates/00-world.png'}])
    path.write_text(json.dumps(summary))
    child = load_regional_projects(str(world))['projects'][0]
    assert child['refinement']['stale'] is False
    assert any(row.get('refined_site') for row in child['inherited_features'])


def test_a_child_map_too_large_even_at_twice_is_refused():
    """The cell budget holds at every factor: a child map that is several
    times over it at 2x was once simulated anyway (1.8 GB, synchronously)."""
    bounds = [-60.0, 60.0, -80.0, 80.0]
    with pytest.raises(ValueError, match="too large to refine"):
        regional_refinement_geometry.fit_factor(bounds, 2, 720, 1440)
    with pytest.raises(ValueError, match="too large to refine"):
        regional_refinement_geometry.fit_factor(bounds, 8, 720, 1440)
    # Whatever factor is chosen stays within the budget.
    for height, width in ((180, 360), (360, 720)):
        for asked in regional_refinement_settings.FACTORS:
            try:
                factor = regional_refinement_geometry.fit_factor(bounds, asked, height, width)
            except ValueError:
                continue
            rows = 120.0 / (180.0 / height) + 2 * regional_refinement_settings.MARGIN_CELLS + 1
            cols = 160.0 / (360.0 / width) + 2 * regional_refinement_settings.MARGIN_CELLS + 1
            assert rows * cols * factor * factor <= regional_refinement_settings.MAX_FINE_CELLS
    # A child map the budget fits keeps the factor asked for.
    assert regional_refinement_geometry.fit_factor([0.0, 10.0, 0.0, 10.0], 8, HEIGHT, WIDTH) == 8


def test_a_parent_cell_is_placed_on_the_near_side_of_a_wide_window():
    """A cell just west of a window about half a world wide is at column -1
    of the window, not width - 1 on its far side."""
    window = {"row0": 0, "row1": 20, "col0": 100, "col1": 280}
    west = regional_refinement_hydrology._local(5 * WIDTH + 99, window, WIDTH)
    assert west == (5, -1, False)
    east = regional_refinement_hydrology._local(5 * WIDTH + 285, window, WIDTH)
    assert east == (5, 185, False)
    assert regional_refinement_hydrology._local(5 * WIDTH + 100, window, WIDTH) == (5, 0, True)
    assert regional_refinement_hydrology._local(5 * WIDTH + 279, window, WIDTH) == (5, 179, True)
    # A narrow window across the date line, as before.
    narrow = {"row0": 0, "row1": 20, "col0": 350, "col1": 370}
    assert regional_refinement_hydrology._local(5 * WIDTH + 2, narrow, WIDTH) == (5, 12, True)
    assert regional_refinement_hydrology._local(5 * WIDTH + 349, narrow, WIDTH) == (5, -1, False)
    assert regional_refinement_hydrology._local(5 * WIDTH + 12, narrow, WIDTH) == (5, 22, False)


def test_a_failed_sheet_render_leaves_nothing_and_an_empty_sheet_is_redrawn(parent, tmp_path,
                                                                              monkeypatch):
    import shutil

    from world.regional_projects import load_regional_projects, update_regional_projects

    world, _fields, town = parent
    copy = tmp_path / "world_sheet"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    project = _project(copy, town["lat"], town["lon"], 600)
    update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"], "factor": 2})
    project = load_regional_projects(str(copy))["projects"][0]
    folder = Path(rr.refinement_dir(str(copy), project["id"], project["refinement"]["input_digest"]))
    sheet = folder / "relief.png"

    # A sheet left empty by a render that died half way is drawn again.
    sheet.write_bytes(b"")
    body = rr.refined_sheet(str(copy), project, "relief")
    assert body[:8] == b"\x89PNG\r\n\x1a\n"
    assert sheet.read_bytes() == body

    # A render that fails leaves no sheet (and no temporary file) behind.
    sheet.unlink()

    def broken(*_args, **_kwargs):
        raise MemoryError("out of memory")

    monkeypatch.setattr(rr, "render_sheet", broken)
    with pytest.raises(MemoryError):
        rr.refined_sheet(str(copy), project, "relief")
    assert not sheet.exists()
    assert not [path.name for path in folder.iterdir() if "relief" in path.name]
    monkeypatch.undo()
    assert rr.refined_sheet(str(copy), project, "relief") == body


def test_a_pin_saved_while_the_child_map_refines_is_kept(parent, tmp_path, monkeypatch):
    """Refining takes seconds; it once saved the whole projects file it read
    before simulating, and a pin saved meanwhile disappeared."""
    import shutil
    import threading

    from world.regional_projects import load_regional_projects, update_regional_projects

    world, _fields, town = parent
    copy = tmp_path / "world_pins"
    shutil.copytree(world, copy, ignore=shutil.ignore_patterns("regional_projects.json", regional_refinement_settings.CACHE_DIR))
    project = _project(copy, town["lat"], town["lon"], 600)
    started, release = threading.Event(), threading.Event()
    real = rr.refine_project

    def slow(world_dir, row, factor=regional_refinement_settings.DEFAULT_FACTOR):
        started.set()
        assert release.wait(30)
        return real(world_dir, row, factor)

    monkeypatch.setattr(rr, "refine_project", slow)
    errors = []

    def refine():
        try:
            update_regional_projects(str(copy), {"action": "refine", "project_id": project["id"],
                                                 "factor": 2})
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    worker = threading.Thread(target=refine)
    worker.start()
    try:
        assert started.wait(30)
        # The projects file is free while the child map simulates.
        saver = threading.Thread(target=update_regional_projects, args=(str(copy), {
            "action": "save_pin", "project_id": project["id"],
            "pin": {"id": "pin_well", "title": "The well", "lat": town["lat"], "lon": town["lon"]}}))
        saver.start()
        saver.join(30)
        assert not saver.is_alive()
    finally:
        release.set()
        worker.join(60)
    assert not errors
    saved = load_regional_projects(str(copy))["projects"][0]
    assert [pin["id"] for pin in saved["pins"]] == ["pin_well"]
    assert saved["refinement"]["factor"] == 2 and not saved["refinement"]["stale"]
