"""World facts: summit prominence, river/range/lake measures and the read."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import numpy as np
import pytest

from professionalization_world import HEIGHT, WIDTH, build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from world import world_facts as facts
from world.prominence import summits


WORLD_ID = "world_professionalization"


# --------------------------------------------------------------------------
# Prominence
# --------------------------------------------------------------------------

def _by_cell(found, width):
    return {divmod(item.cell, width): item for item in found}


def test_two_summits_on_one_landmass_meet_at_their_key_col():
    elevation = np.full((5, 9), -100.0)
    elevation[2, 1:8] = [400, 1000, 600, 300, 500, 800, 200]
    land = elevation > 0
    found = _by_cell(summits(elevation, land), 9)
    assert set(found) == {(2, 2), (2, 6)}
    high, low = found[(2, 2)], found[(2, 6)]
    # The highest summit of a landmass is prominent by its whole height.
    assert high.prominence_m == 1000 and high.col_cell is None
    # The lower one stands 500 m above the 300 m col between them.
    assert low.prominence_m == 500 and low.col_m == 300
    assert divmod(low.col_cell, 9) == (2, 4) and low.parent_cell == 2 * 9 + 2


def test_islands_are_separate_and_the_seam_joins_land():
    elevation = np.full((4, 10), -50.0)
    elevation[1, 0] = 900      # these two touch across the seam
    elevation[1, 9] = 700
    elevation[2, 5] = 300      # an island of its own
    land = elevation > 0
    found = _by_cell(summits(elevation, land), 10)
    assert set(found) == {(1, 0), (2, 5)}
    assert found[(1, 0)].prominence_m == 900
    assert found[(2, 5)].prominence_m == 300


def test_a_col_below_the_sea_counts_at_sea_level():
    elevation = np.full((3, 7), -500.0)
    elevation[1, 1:6] = [600, 50, -40, 50, 450]
    land = np.zeros_like(elevation, dtype=bool)
    land[1, 1:6] = True        # a land bridge dipping below the sea
    found = _by_cell(summits(elevation, land), 7)
    assert found[(1, 5)].prominence_m == 450
    assert found[(1, 5)].col_m == -40


def _brute_prominence(elevation, land, row, col):
    """Lower the water from the summit's height until it reaches higher
    ground: the level it first does is the key col (eight neighbours,
    longitude wraps)."""
    height, width = elevation.shape
    peak = elevation[row, col]
    for level in sorted({float(v) for v in elevation[land] if v < peak}, reverse=True):
        seen = {(row, col)}
        queue = deque([(row, col)])
        while queue:
            r, c = queue.popleft()
            if elevation[r, c] > peak:
                return peak - max(level, 0.0)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    nr, nc = r + dr, (c + dc) % width
                    if 0 <= nr < height and (nr, nc) not in seen and land[nr, nc] \
                            and elevation[nr, nc] >= level:
                        seen.add((nr, nc))
                        queue.append((nr, nc))
    return max(peak, 0.0)


def test_prominence_matches_a_brute_force_reading():
    rng = np.random.default_rng(7)
    elevation = rng.uniform(-200.0, 3000.0, (9, 14))
    land = elevation > 0
    for summit in summits(elevation, land):
        row, col = divmod(summit.cell, 14)
        assert summit.prominence_m == pytest.approx(
            _brute_prominence(elevation, land, row, col))


def test_range_labels_join_across_the_seam():
    mask = np.zeros((4, 8), dtype=bool)
    mask[1, 0] = mask[1, 7] = True
    mask[3, 3] = True
    labels, count = facts._wrap_labels(mask)
    assert labels[1, 0] == labels[1, 7] != labels[3, 3]
    assert count >= 2 and len({int(labels[1, 0]), int(labels[3, 3])}) == 2


def test_extreme_places_are_kept_apart():
    grid = facts._Grid(180, 360, 6371.0)          # a degree, about 111 km, a cell
    values = np.zeros((180, 360))
    values[90, 100] = 50
    values[90, 102] = 49        # 220 km from the hottest: the same place
    values[30, 300] = 40
    cells = facts._distinct(grid, values, np.ones_like(values, dtype=bool), largest=True, count=2)
    assert [divmod(cell, 360) for cell in cells] == [(90, 100), (30, 300)]


# --------------------------------------------------------------------------
# The read
# --------------------------------------------------------------------------

def _dispatch(root: Path):
    return dispatch_world_read_route(f"/api/worlds/{WORLD_ID}/facts", query={},
                                     worlds_root=str(root))


def _tables(payload):
    return {table["key"]: table for section in payload["sections"] for table in section["tables"]}


def _hydrology(world: Path) -> None:
    """Give the fixture a measured river, basin, lake and range."""
    with np.load(world / "world_data.npz") as saved:
        fields = {name: saved[name] for name in saved.files}
    land = fields["land"]
    # Lift the ridge above 1,800 m, where a range begins (worldbook.py).
    fields["elevation"] = np.where(fields["elevation"] > 1500, fields["elevation"] + 400,
                                   fields["elevation"]).astype(np.float32)
    basin = np.where(land, 1, 0).astype(np.int32)
    mean = np.zeros((HEIGHT, WIDTH), dtype=np.float32)
    peak = np.zeros((HEIGHT, WIDTH), dtype=np.float32)
    mean[5:19, 14] = np.linspace(10, 420, 14)
    peak[5:19, 14] = np.linspace(20, 900, 14)
    lake_id = np.full((HEIGHT, WIDTH), -1, dtype=np.int32)
    lake_id[8, 10] = 0
    np.savez_compressed(world / "world_data.npz", **fields, drainage_basin_id=basin,
                        discharge_mean_m3s=mean, discharge_peak_m3s=peak, lake_id=lake_id)
    end_cell = 18 * WIDTH + 14
    graph = {
        "schema_version": 2,
        "lake_routing": {"seconds_per_year": 1000.0},
        "drainage_basins": [{"id": 1, "area_km2": 900000.0, "terminal_kind": "ocean",
                             "terminal_cell": end_cell, "lake_id": -1}],
        "lakes": [{"id": 0, "regime": "open", "hydrologically_open": True,
                   "area_km2": 12000.0, "level_m": 260.0, "volume_km3": 33.5,
                   "maximum_depth_m": 48.0,
                   "pit": {"cell": 8 * WIDTH + 10, "row": 8, "column": 10,
                           "latitude": 18.75, "longitude": -101.25},
                   "annual_water_balance_m3": {"inflow": 9000.0, "outflow": 7000.0},
                   "residence_time_years": 2.5}],
        "river_courses": [{"rank": 1, "length_km": 1555.5, "drainage_km2": 880000.0,
                           "source": {"row": 5, "column": 14, "latitude": 63.75, "longitude": -71.25},
                           "end": {"cell": end_cell, "row": 18, "column": 14,
                                   "latitude": -63.75, "longitude": -71.25},
                           "ends_in": "sea", "end_lake_id": -1, "flows_into": None,
                           "end_mean_discharge_m3s": 420.0}],
    }
    (world / "hydrology_graph.json").write_text(json.dumps(graph), encoding="utf-8")
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["names"]["rivers"] = {"R1": "The Meridian"}
    summary["names"]["ranges"] = {"M1": "Spine Hills"}
    summary["names"]["lake_sites"] = [{"row": 8, "col": 10, "name": "Glass Mere", "lake_id": 0,
                                       "area_km2": 12000.0}]
    summary["mountain_ranges"] = [{"rank": 1, "length_km": 1400.0, "area_km2": 260000.0,
                                   "max_elev_m": 2150.0, "summit": {"row": 9, "col": 19},
                                   "mean_elev_m": 1630.0, "centroid": "11.2°N 22.5°W",
                                   "origin": "continental collision"}]
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")


def test_the_read_gathers_every_section(tmp_path):
    build_professionalization_world(tmp_path)
    response = _dispatch(tmp_path)
    assert response.status == 200
    payload = response.body
    assert [section["key"] for section in payload["sections"]] == [
        "land", "water", "climate", "peoples", "economy"]
    for section in payload["sections"]:
        for table in section["tables"]:
            keys = {column["key"] for column in table["columns"]}
            for row in table["rows"]:
                assert keys <= set(row), (table["key"], keys - set(row))
                if "lat" in row:
                    assert -90 <= row["lat"] <= 90 and -180 <= row["lon"] <= 180
    tables = _tables(payload)
    realms = {row["name"]: row for row in tables["realms"]["rows"]}
    assert set(realms) == {"Westreach", "Eastmark"}
    assert realms["Westreach"]["area_km2"] > 0
    assert realms["Westreach"]["capital"] == "Westhaven"
    # The fixture's ridge is its only summit worth the name.
    assert tables["tallest_peaks"]["rows"][0]["height_m"] == 1750
    assert tables["tallest_peaks"]["rows"][0]["prominence_m"] == 1750
    # What is not modelled is said, not invented.
    peoples = next(section for section in payload["sections"] if section["key"] == "peoples")
    assert any("not modelled" in note for note in peoples["notes"])
    economy = next(section for section in payload["sections"] if section["key"] == "economy")
    assert tables["markets"]["rows"] == [] and economy["notes"]
    assert payload["cached"] is False
    again = _dispatch(tmp_path).body
    assert again["cached"] is True and again["sections"] == payload["sections"]


def test_rivers_basins_lakes_and_ranges_are_measured_from_the_saved_graph(tmp_path):
    world = build_professionalization_world(tmp_path)
    _hydrology(world)
    tables = _tables(_dispatch(tmp_path).body)
    river = tables["rivers"]["rows"][0]
    assert river["name"] == "The Meridian"
    assert river["length_km"] == 1556 and river["basin_km2"] == 880000
    assert river["mean_m3s"] == 420 and river["peak_m3s"] == 900
    assert river["ends"] == "The sea"
    assert (river["lat"], river["lon"]) == (-63.75, -71.25)
    basin = tables["basins"]["rows"][0]
    assert basin["name"] == "Basin of the Meridian" and basin["river"] == "The Meridian"
    assert basin["outflow_m3s"] == 420
    lake = tables["lakes"]["rows"][0]
    assert lake["name"] == "Glass Mere" and lake["kind"] == "Open lake"
    assert lake["depth_m"] == 48 and lake["volume_km3"] == 33.5
    # The yearly balance over the saved seconds in a year.
    assert lake["inflow_m3s"] == 9.0 and lake["outflow_m3s"] == 7.0
    rng = tables["ranges"]["rows"][0]
    assert rng["name"] == "Spine Hills" and rng["highest_m"] == 2150 and rng["peaks"] == 1
    peak = tables["tallest_peaks"]["rows"][0]
    assert peak["range"] == "Spine Hills"


def test_a_missing_world_is_not_found(tmp_path):
    response = dispatch_world_read_route("/api/worlds/nowhere/facts", query={},
                                         worlds_root=str(tmp_path))
    assert response.status == 404


def _peak_notes(payload):
    notes = []
    for section in payload["sections"]:
        for table in section.get("tables") or []:
            if table.get("key") in ("tallest_peaks", "prominent_peaks") and table.get("note"):
                notes.append(str(table["note"]))
    return " ".join(notes).lower()


def _mark_disc(world):
    (world / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
        "region": "disc-home",
        "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                 "span": "wide", "rim_deg": 70.0, "edge": "falls",
                 "globe_radius_km": 871.723}}}), encoding="utf-8")
    from world import disc_worlds
    disc_worlds._CACHE.clear()


def _mark_flat(world):
    path = world / "world_config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                   "flat_height_km": 3000.0, "flat_edge": "sea"})
    path.write_text(json.dumps(config), encoding="utf-8")


def test_a_globe_peak_note_still_names_the_equator(tmp_path):
    world = build_professionalization_world(tmp_path)
    said = _peak_notes(facts.world_facts(str(world)))
    assert "equator" in said


def test_a_disc_peak_note_names_the_hub_not_the_equator(tmp_path):
    world = build_professionalization_world(tmp_path)
    _mark_disc(world)
    said = _peak_notes(facts.world_facts(str(world)))
    assert "equator" not in said
    assert "hub" in said


def test_a_flat_peak_note_names_the_sheet_not_the_equator(tmp_path):
    world = build_professionalization_world(tmp_path)
    _mark_flat(world)
    said = _peak_notes(facts.world_facts(str(world)))
    assert "equator" not in said
    assert "sheet" in said or "middle" in said
