"""What this world means: findings measured from a saved world and ranked.

The card on the World panel turns the decision maps into a few sentences
about one world. These tests hold it to three promises: the numbers are the
maps' own (no second arithmetic that could drift), different worlds lead
with different findings, and nothing is guessed when a world lacks the
fields a finding needs.
"""

from __future__ import annotations

import json
import os

import numpy as np
import pytest

from world import world_meaning as wm
from world.biomes import BIOME_INDEX
from world.decision_maps import (
    agricultural_calendar_fields, growing_slope, growing_slope_at,
    water_security_fields,
)
from world.sphere import Grid, jump_flood_distance


SHAPE = (36, 72)
SEASONS = ("midwinter", "spring", "midsummer", "autumn")
REGION_NAMES = ("The Ashen Plain", "Kernwood", "The Cold March")


def _cell(row: int, col: int) -> dict:
    return {"row": row, "col": col,
            "lat": 90.0 - (row + 0.5) * 180.0 / SHAPE[0],
            "lon": -180.0 + (col + 0.5) * 360.0 / SHAPE[1]}


def _world(*, dry_west: bool = True, cold: bool = False,
           mountain_border: bool = True):
    """A small saved world: one continent of three natural regions, two
    realms meeting along column 46, a river through the west, and a capital
    plus towns in every region.

    ``dry_west`` makes the Ashen Plain a desert; ``cold`` puts the whole
    continent in a short-summer climate, with the Cold March past the polar
    line (no month reaches 10 °C: tundra); ``mountain_border`` raises a
    range along the realms' border.
    """
    height, width = SHAPE
    land = np.zeros(SHAPE, dtype=bool)
    land[6:30, 10:62] = True
    columns = np.indices(SHAPE)[1]
    region = np.full(SHAPE, -1, dtype=np.int16)
    region[land & (columns < 30)] = 0
    region[land & (columns >= 30) & (columns < 46)] = 1
    region[land & (columns >= 46)] = 2
    west = region == 0
    realm = np.full(SHAPE, -1, dtype=np.int16)
    realm[land & (columns < 46)] = 0
    realm[land & (columns >= 46)] = 1

    def full(value):
        return np.full(SHAPE, float(value))

    def half(values_by_region):
        coarse = np.empty((height // 2, width // 2))
        coarse[:] = values_by_region[1]
        coarse[:, : 30 // 2] = values_by_region[0]
        return coarse

    dry = dry_west
    fields = {
        "land": land,
        "realm": realm,
        "physiographic_region": region,
        "aridity": np.where(west & dry, 0.1, 1.5),
        "runoff_annual_mm": np.where(west & dry, 5.0, 600.0),
        "groundwater_storage_mm": np.where(west & dry, 10.0, 1500.0),
        "precip_annual": np.where(west & dry, 80.0, 1200.0),
        "suitability": full(0.6),
        "elevation": np.where(land, 200.0, -3000.0),
        "soil_fertility": full(0.8),
        "soil_depth_m": full(1.5),
        "soil_drainage": full(0.6),
        "soil_rockiness": full(0.1),
        "farming_potential": full(0.6),
        "wild_crop_count": full(3),
        "is_river": np.zeros(SHAPE, dtype=bool),
        "lake": np.zeros(SHAPE, dtype=bool),
        "floodplain_width_km": np.zeros(SHAPE),
        "temp_coldest": full(-25.0 if cold else 8.0),
        "temp_warmest": full(12.0 if cold else 28.0),
        "biome_id": np.where(land, BIOME_INDEX["taiga" if cold else "temperate_forest"],
                             BIOME_INDEX["ocean"]).astype(np.int16),
    }
    if cold:
        march = land & (columns >= 46)
        fields["temp_warmest"][march] = 9.0
        fields["biome_id"][march] = BIOME_INDEX["tundra"]
    # Rain by source, summing to the annual rain: Kernwood recycles 45% of
    # its rain from the land, everywhere else a fifth.
    recycled = np.where((columns >= 30) & (columns < 46), 0.45, 0.2)
    fields["precip_recycled_source_mm"] = recycled * fields["precip_annual"]
    fields["precip_unresolved_source_mm"] = 0.05 * fields["precip_annual"]
    fields["precip_ocean_source_mm"] = (0.95 - recycled) * fields["precip_annual"]
    fields["is_river"][8:28, 20] = True
    fields["floodplain_width_km"][8:28, 20] = 9.0
    if mountain_border:
        fields["elevation"][land & (np.abs(columns - 46) <= 1)] = 2600.0
    rain = ([0.02, 0.3, 0.02, 0.3], [3.0, 4.0, 3.0, 4.0]) if dry else (
        [3.0, 4.0, 3.0, 4.0], [3.0, 4.0, 3.0, 4.0])
    temperature = ((-12.0, 4.0, 14.0, 4.0) if cold
                   else (14.0, 20.0, 26.0, 20.0))
    for index, season in enumerate(SEASONS):
        fields[f"season_{season}_precip_raw"] = half(
            (rain[0][index], rain[1][index]))
        fields[f"season_{season}_temperature"] = np.full(
            (height // 2, width // 2), temperature[index])
    fields["temp_annual"] = full(np.mean(temperature))

    capitals = [_cell(18, 20), _cell(18, 38), _cell(18, 54)]
    towns = [_cell(row, col) for row in (9, 14, 22, 27)
             for col in (12, 20, 26, 34, 40, 50, 58)]
    names = {f"C{index}": name for index, name in
             enumerate(("Dulgund", "Kernholt", "Ashur"), 1)}
    names.update({f"t{index}": f"Town {index}"
                  for index in range(1, len(towns) + 1)})
    summary = {
        "cradles": capitals,
        "secondary_centres": [],
        "towns": towns,
        "names": {"cities": names,
                  "realms": {"C1": "Velmark", "C2": "Ashur"}},
    }
    regions = [{"id": f"phys_{index:04d}", "name": name,
                "centroid": {"latitude_deg": 0.0,
                             "longitude_deg": -180.0 + (20 + 16 * index) * 5.0}}
               for index, name in enumerate(REGION_NAMES)]
    return fields, summary, regions


def _by_id(result):
    return {row["id"]: row for row in result["findings"]}


# --------------------------------------------------------------------------
# Ranking
# --------------------------------------------------------------------------

def _candidate(kind, salience):
    return {"id": kind, "sentence": f"{kind} sentence", "salience": salience}


def test_rank_orders_by_salience_and_stops_at_four():
    rows = [_candidate(kind, salience) for kind, salience in (
        ("water_security", 0.7), ("growing_window", 3.0),
        ("border_friction", 1.2), ("floodplain_exposure", 0.9),
        ("moisture_provenance", 2.1))]
    shown = wm.rank_findings(rows)
    assert [row["id"] for row in shown] == [
        "growing_window", "moisture_provenance", "border_friction",
        "floodplain_exposure"]


def test_rank_drops_the_ordinary_but_always_says_two_things():
    rows = [_candidate("water_security", 0.2),
            _candidate("growing_window", 0.4),
            _candidate("border_friction", 0.1),
            _candidate("floodplain_exposure", 0.6)]
    assert [row["id"] for row in wm.rank_findings(rows)] == [
        "floodplain_exposure", "growing_window"]
    # A world strong in three things shows those three, not a fourth weak one.
    rows = [_candidate("water_security", 1.5), _candidate("growing_window", 1.2),
            _candidate("border_friction", 0.9), _candidate("floodplain_exposure", 0.3)]
    assert [row["id"] for row in wm.rank_findings(rows)] == [
        "water_security", "growing_window", "border_friction"]


def test_rank_breaks_ties_in_a_fixed_order_and_skips_unmeasured_rows():
    rows = [_candidate("moisture_provenance", 1.0),
            _candidate("water_security", 1.0),
            {"id": "growing_window", "salience": 9.0}]
    assert [row["id"] for row in wm.rank_findings(rows)] == [
        "water_security", "moisture_provenance"]


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------

def test_different_worlds_lead_with_different_findings():
    dry = wm.measure_world(*_world(dry_west=True, cold=False), radius_km=6371.0)
    cold = wm.measure_world(*_world(dry_west=False, cold=True), radius_km=6371.0)
    # A desert in the west is a water finding (and, since nothing grows in
    # it, a growing one); a cold continent with water everywhere is not.
    assert "water_security" in {row["id"] for row in dry["findings"]}
    assert cold["findings"][0]["id"] == "growing_window"
    assert "water_security" not in {row["id"] for row in cold["findings"]}
    assert [row["id"] for row in dry["findings"]] != [
        row["id"] for row in cold["findings"]]
    for result in (dry, cold):
        assert 2 <= len(result["findings"]) <= wm.MAX_FINDINGS
        saliences = [row["salience"] for row in result["findings"]]
        assert saliences == sorted(saliences, reverse=True)
        assert {row["id"] for row in result["considered"]} == set(wm.FINDERS)


def test_water_finding_counts_the_maps_own_drought_layer():
    fields, summary, regions = _world(dry_west=True)
    finding = _by_id(wm.measure_world(fields, summary, regions))["water_security"]
    layer = water_security_fields(fields)["drought_exposure_index"]
    exposed = np.nan_to_num(layer) >= wm.DROUGHT_EXPOSED
    towns = wm._settlements(summary, SHAPE)
    expected = sum(bool(exposed[place["row"], place["col"]]) for place in towns)
    assert finding["evidence"]["exposed_settlements"] == expected > 0
    assert "The Ashen Plain" in finding["sentence"]
    assert finding["map"] == {"view": "water_security",
                              "variant": "drought_exposure",
                              "label": "Water security · drought exposure"}
    # The place it opens on is a settlement in that region, on exposed ground.
    place = finding["place"]
    assert place["kind"] == "settlement"
    assert exposed[place["row"], place["col"]]
    assert fields["physiographic_region"][place["row"], place["col"]] == 0
    assert finding["why"]["kind"] == "climate"


def test_growing_window_at_a_place_is_the_count_the_map_draws():
    fields, summary, regions = _world(dry_west=True, cold=True)
    finding = _by_id(wm.measure_world(fields, summary, regions))["growing_window"]
    windows = agricultural_calendar_fields(fields)["growing_window_count"]
    towns = wm._settlements(summary, SHAPE)
    at_towns = np.array([windows[place["row"], place["col"]] for place in towns])
    evidence = finding["evidence"]
    assert evidence["shortest_window"] == int(at_towns.min())
    assert evidence["short_window_settlements"] == int(np.sum(at_towns <= 1))
    assert evidence["year_round_settlements"] == int(np.sum(at_towns == 4))
    place = finding["place"]
    assert windows[place["row"], place["col"]] == evidence["shortest_window"]
    # A capital before a town when both are as short.
    assert place["name"] in {"Dulgund", "Kernholt", "Ashur"}
    # In the Cold March no month reaches 10 °C: no season is a window there.
    march = [count for place, count in zip(towns, at_towns) if place["col"] >= 46]
    assert march and max(march) == 0 and evidence["shortest_window"] == 0


def test_growing_finding_matches_map_on_irregular_tiny_rain_samples():
    fields, summary, regions = _world(dry_west=True, cold=True)
    rng = np.random.default_rng(9021)
    for season in SEASONS:
        fields[f"season_{season}_precip_raw"] = rng.uniform(.1, 4., (7, 13)) * 1e-12
    finding = _by_id(wm.measure_world(fields, summary, regions))["growing_window"]
    windows = agricultural_calendar_fields(fields)["growing_window_count"]
    towns = wm._settlements(summary, SHAPE)
    counts = np.array([windows[p["row"], p["col"]] for p in towns])
    assert finding["evidence"]["shortest_window"] == counts.min()
    assert finding["evidence"]["year_round_settlements"] == np.sum(counts == 4)


def test_border_finding_names_the_pair_and_what_makes_it_hard():
    fields, summary, regions = _world(mountain_border=True)
    finding = _by_id(wm.measure_world(fields, summary, regions))["border_friction"]
    assert "Velmark" in finding["sentence"] and "Ashur" in finding["sentence"]
    assert "mountains" in finding["sentence"]
    assert finding["evidence"]["pair_hard_share"] == 1.0
    # 24 rows of shared cell sides, each five degrees of a 6371 km sphere's
    # meridian, corrected from a staircase to a line.
    side_km = np.pi * 6371.0 / SHAPE[0]
    assert finding["evidence"]["pair_length_km"] == pytest.approx(
        24 * side_km * np.pi / 4.0, abs=0.05)
    assert finding["place"]["col"] in (45, 46)

    flat = wm.measure_world(*_world(mountain_border=False))
    considered = {row["id"]: row for row in flat["considered"]}
    assert considered["border_friction"]["share"] == 0.0


def test_floodplain_finding_counts_the_settlements_on_wide_floodplains():
    fields, summary, regions = _world()
    reading = wm._Reading(fields, summary, regions, 6371.0)
    result = wm._floodplain_exposure(reading)
    # The river runs down column 20: the western capital and four towns.
    assert result["evidence"]["wide_floodplain_settlements"] == 5
    assert result["share"] == pytest.approx(5 / 31)
    assert result["sentence"].startswith("5 of 31 settlements sit on floodplains")
    assert result["place"]["name"] == "Dulgund"
    assert "9 km across" in result["sentence"]


def test_moisture_finding_reads_the_recycled_share_of_the_wettest_region():
    fields, summary, regions = _world(dry_west=False)
    reading = wm._Reading(fields, summary, regions, 6371.0)
    result = wm._moisture_provenance(reading)
    assert "Kernwood" in result["sentence"]
    assert "45%" in result["sentence"]
    assert result["evidence"]["region_recycled_share"] == pytest.approx(0.45)


def test_a_world_without_the_fields_is_told_so_rather_than_guessed_at():
    fields, summary, regions = _world()
    for name in ("precip_recycled_source_mm", "floodplain_width_km"):
        del fields[name]
    result = wm.measure_world(fields, summary, regions)
    considered = {row["id"]: row for row in result["considered"]}
    assert considered["moisture_provenance"]["shown"] is False
    assert "not saved in this world: precip_recycled_source_mm" in \
        considered["moisture_provenance"]["reason"]
    assert "floodplain_width_km" in considered["floodplain_exposure"]["reason"]
    assert {row["id"] for row in result["findings"]}.isdisjoint(
        {"moisture_provenance", "floodplain_exposure"})


def test_a_world_with_one_realm_has_no_border_finding():
    fields, summary, regions = _world()
    fields["realm"] = np.where(fields["land"], 0, -1).astype(np.int16)
    considered = {row["id"]: row for row in
                  wm.measure_world(fields, summary, regions)["considered"]}
    assert considered["border_friction"]["reason"] == "fewer than two realms"


# --------------------------------------------------------------------------
# The shortcuts are the maps' arithmetic
# --------------------------------------------------------------------------

def test_slope_at_a_few_cells_is_the_full_grids_slope_there():
    rng = np.random.default_rng(7)
    elevation = rng.normal(500.0, 400.0, SHAPE)
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    full = growing_slope(elevation, grid)
    rows = np.array([0, 0, 1, 17, 34, 35, 35, 12])
    cols = np.array([0, 71, 36, 5, 70, 0, 35, 71])
    assert np.array_equal(growing_slope_at(elevation, rows, cols, 6371.0),
                          full[rows, cols])


def test_distance_at_a_few_cells_is_the_jump_floods_distance():
    mask = np.zeros(SHAPE, dtype=bool)
    mask[8:28, 20] = True
    mask[3, 60] = True
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    flood, _seed = jump_flood_distance(grid, mask)
    rows = np.array([0, 10, 18, 30, 35, 3])
    cols = np.array([0, 40, 21, 70, 36, 61])
    near = wm.distance_to_mask_km(mask, rows, cols, 6371.0)
    assert near == pytest.approx(flood[rows, cols], abs=1e-6)


# --------------------------------------------------------------------------
# The saved world and the route
# --------------------------------------------------------------------------

def _save(world_dir, fields, summary, regions):
    os.makedirs(world_dir, exist_ok=True)
    np.savez_compressed(os.path.join(world_dir, "world_data.npz"), **fields)
    with open(os.path.join(world_dir, "world_summary.json"), "w",
              encoding="utf-8") as handle:
        json.dump(summary, handle)
    with open(os.path.join(world_dir, "physiography.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"regions": regions}, handle)


def test_a_saved_world_is_read_once_until_it_changes(tmp_path):
    world_dir = str(tmp_path / "world_meaning_test")
    _save(world_dir, *_world())
    first = wm.world_meaning(world_dir)
    assert first["cached"] is False and first["findings"]
    assert first["schema_version"] == wm.WORLD_MEANING_SCHEMA_VERSION
    assert first["elapsed_ms"] >= 0
    again = wm.world_meaning(world_dir)
    assert again["cached"] is True
    assert again["findings"] == first["findings"]

    fields, summary, regions = _world(dry_west=False, cold=True)
    _save(world_dir, fields, summary, regions)
    os.utime(os.path.join(world_dir, "world_data.npz"),
             ns=(1, os.stat(os.path.join(world_dir, "world_data.npz")).st_mtime_ns + 10**9))
    changed = wm.world_meaning(world_dir)
    assert changed["cached"] is False
    assert changed["findings"][0]["id"] == "growing_window"


def test_a_world_without_saved_cells_has_no_findings(tmp_path):
    with pytest.raises(FileNotFoundError):
        wm.world_meaning(str(tmp_path))


def test_the_route_serves_the_findings(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route

    _save(str(tmp_path / "world_route"), *_world())
    response = dispatch_world_read_route(
        "/api/worlds/world_route/meaning", query={},
        worlds_root=str(tmp_path))
    assert response.status == 200
    assert [row["id"] for row in response.body["findings"]]
    os.makedirs(tmp_path / "world_empty")
    missing = dispatch_world_read_route(
        "/api/worlds/world_empty/meaning", query={},
        worlds_root=str(tmp_path))
    assert missing.status == 404
