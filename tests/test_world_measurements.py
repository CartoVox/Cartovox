"""Independent geometric expectations shared by map facts and generated prose."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from world.analysis import label_components, latitude_band_summary
from world.biomes import BIOME_INDEX, BIOME_NAMES
from world.calibration_world import collect_world_metrics
from world.handbook import measure_realm_geography
from world.lore import LoreForge
from world.measurements import area_mean, label_adjacency, spherical_distance_km, spherical_midpoint
from world.sphere import Grid


def test_area_means_distinguish_empty_zero_and_invalid_measurements():
    assert area_mean([0, 20], [1, 3]) == 15
    assert area_mean([0, 0], [1, 3]) == 0
    assert area_mean([], []) is None
    assert area_mean([10], [0]) is None
    with pytest.raises(ValueError, match="non-finite"):
        area_mean([0, np.nan], [1, 3])
    with pytest.raises(ValueError, match="shape"):
        area_mean([0, 20], [1])
    with pytest.raises(ValueError, match="nonnegative"):
        area_mean([0, 20], [1, -3])


@pytest.mark.parametrize("radius", [3200.0, 6100.0, 10000.0])
def test_lore_feature_story_and_question_distances_use_one_planet(radius):
    forge = LoreForge(1, {"rivers": {"R1": "Far River"}}, None, None, None,
                      None, {"planet": {"radius_km": radius},
                             "rivers": [{"mouth": "0.0°N 90.0°E"}]})
    expected = round(math.pi * radius / 2)
    assert forge._nearest_named(0, 0, "rivers")["distance_km"] == expected
    assert forge._story_distance_km((0, 0), (0, 90)) == expected
    assert forge._question_distance_km((0, 0), (0, 90)) == expected
    assert spherical_distance_km((0, 179), (0, -179), radius) == pytest.approx(
        math.pi * radius / 90)


def test_lore_measures_a_river_to_its_course_through_its_lakes_not_to_its_mouth():
    """A capital on a river's upper course, above the lake it runs through,
    lies on that river; measured to the mouth it was thousands of km away."""
    grid = Grid(72, 36, 6371.0)
    row = 10
    lower = np.array([row * 72 + col for col in range(35, 9, -1)], dtype=np.int64)
    upper = np.array([row * 72 + col for col in range(62, 40, -1)], dtype=np.int64)
    rivers = [{"path": lower, "drainage_km2": 9.0e5, "mouth": int(lower[-1])},
              {"path": upper, "drainage_km2": 6.0e5, "mouth": int(upper[-1])}]
    hydro = SimpleNamespace(g=grid, rivers=rivers, river_courses=[
        {"members": [1, 0], "path": lower, "drainage_km2": 9.0e5}])
    mouth = (float(grid.lat2d_deg[row, 10]), float(grid.lon2d_deg[row, 10]))
    capital = (float(grid.lat2d_deg[row, 55]), float(grid.lon2d_deg[row, 55]))
    stats = {"planet": {"radius_km": 6371.0}, "rivers": [
        {"rank": 1, "mouth": f"{abs(mouth[0]):.2f}°{'N' if mouth[0] >= 0 else 'S'} "
                             f"{abs(mouth[1]):.2f}°{'E' if mouth[1] >= 0 else 'W'}"}]}
    names = {"rivers": {"R1": "Long Water"}}
    on_course = LoreForge(1, names, None, hydro, None, None, stats)._nearest_named(*capital, "rivers")
    at_mouth = LoreForge(1, names, None, None, None, None, stats)._nearest_named(*capital, "rivers")
    assert on_course["id"] == at_mouth["id"] == "R1"
    assert on_course["distance_km"] == 0
    assert at_mouth["distance_km"] == round(spherical_distance_km(capital, mouth, 6371.0)) > 3000
    # Beside the course, it is as far as the nearest stretch of it.
    beside = (float(grid.lat2d_deg[row + 2, 50]), float(grid.lon2d_deg[row + 2, 50]))
    expected = spherical_distance_km(beside, (float(grid.lat2d_deg[row, 50]),
                                              float(grid.lon2d_deg[row, 50])), 6371.0)
    assert LoreForge(1, names, None, hydro, None, None, stats)._nearest_named(
        *beside, "rivers")["distance_km"] == round(expected)


def test_midpoints_follow_the_sphere_and_do_not_invent_an_antipodal_location():
    midpoint = spherical_midpoint((60, -60), (60, 60))
    assert midpoint[0] == pytest.approx(math.degrees(math.atan(2 * math.sqrt(3))))
    assert midpoint[1] == pytest.approx(0)
    seam = spherical_midpoint((0, 179), (0, -179))
    assert seam[0] == pytest.approx(0)
    assert abs(seam[1]) == pytest.approx(180)
    with pytest.raises(ValueError, match="Antipodal"):
        spherical_midpoint((0, 0), (0, 180))


def test_opposite_polar_realms_never_share_a_border():
    realm = np.full((6, 8), -1, dtype=np.int16)
    realm[0, :] = 0
    realm[-1, :] = 1
    forge = LoreForge(1, {}, None, None, None, SimpleNamespace(realm=realm), {})
    assert forge._adjacent() == {}


def test_narrow_territories_survive_adjacency_and_longitude_still_wraps():
    realm = np.full((360, 720), -1, dtype=np.int16)
    realm[100:110, 100] = 0
    realm[100:110, 101] = 1
    realm[100:110, 102] = 2
    realm[20:30, 0] = 3
    realm[20:30, -1] = 4
    forge = LoreForge(1, {}, None, None, None, SimpleNamespace(realm=realm), {})
    assert forge._adjacent() == {0: {1}, 1: {0, 2}, 2: {1}, 3: {4}, 4: {3}}
    realm[100:110, 101] = -1
    assert label_adjacency(realm) == {3: {4}, 4: {3}}


def test_realm_biomes_and_lake_area_use_the_actual_cells():
    grid = Grid(8, 6, 6100)
    shape = (6, 8)
    land = np.ones(shape, bool)
    realm = np.zeros(shape, np.int16)
    biomes = np.full(shape, BIOME_INDEX["temperate_forest"], np.int16)
    biomes[0] = BIOME_INDEX["taiga"]
    lakes = np.zeros(shape, bool)
    lakes[0, 1:3] = True
    hydro = SimpleNamespace(lake=lakes, rivers=[])
    result = measure_realm_geography(
        grid, land, np.zeros(shape), hydro, SimpleNamespace(cradles=[{}]),
        SimpleNamespace(realm=realm), None, biomes, {})["C1"]
    shares = {row["biome"]: row["share_pct"] for row in result["biomes"]}
    # A 30-degree polar cap is (1 - sin(60 degrees)) / 2 of a sphere.
    assert shares[BIOME_NAMES[BIOME_INDEX["taiga"]]] == pytest.approx(6.7)
    assert result["lakes"] == 2
    assert result["lake_area_km2"] == pytest.approx(grid.cell_area_km2[0, 1] * 2)
    assert result["lake_area_km2"] < grid.cell_area_km2[2, 1]
    assert measure_realm_geography(grid, land, np.zeros(shape), hydro,
                                   SimpleNamespace(), None, None, biomes, {}) == {}


def test_latitude_and_calibration_readings_agree_on_same_saved_fields(tmp_path):
    grid = Grid(8, 6, 6371)
    shape = (6, 8)
    land = np.ones(shape, bool)
    temp = np.zeros(shape)
    temp[0] = 20
    rain = temp * 100
    climate = SimpleNamespace(temp_annual=temp, temp_warmest=temp + 10,
                              temp_coldest=temp - 10, precip_annual=rain)
    np.savez(tmp_path / "world_data.npz", land=land, temp_annual=temp,
             temp_warmest=temp + 10, temp_coldest=temp - 10, precip_annual=rain)
    metrics = collect_world_metrics(tmp_path)["metrics"]
    band = latitude_band_summary(grid, land, climate, None, bands=[(-90, 90)])[0]
    expected = 20 * (1 - math.sin(math.pi / 3)) / 2
    assert metrics["land_temperature_mean_c"] == pytest.approx(expected)
    assert band["temp_c"] == pytest.approx(expected)
    assert band["precip_mm"] == pytest.approx(metrics["land_precipitation_mean_mm"])
    assert metrics["land_seasonality_mean_c"] == pytest.approx(20)


def test_continent_centroid_uses_area_not_polar_pixel_count():
    grid = Grid(8, 6, 6371)
    mask = np.zeros((6, 8), bool)
    mask[:3, 4] = True
    _, components = label_components(grid, mask)
    # Integrate the three latitude strip centre-vectors with cos(latitude).
    lat = np.radians([75, 45, 15])
    expected = math.degrees(math.atan2(
        float(np.sum(np.sin(lat) * np.cos(lat))), float(np.sum(np.cos(lat) ** 2))))
    assert components[0]["centroid_lat"] == pytest.approx(expected)
    assert components[0]["centroid_lon"] == pytest.approx(22.5)


def test_lore_territory_shares_leave_lakes_out_as_history_does():
    """Audit 3, finding 15: the lore's territory share counted lakes as land
    and Living History did not, so the two differed at one decimal."""
    from world.history_engine import LAND_BASIS as HISTORY_BASIS
    from world.measurements import LAND_BASIS, land_outside_lakes
    grid = Grid(8, 4, 6371.0)
    land = np.zeros((4, 8), bool)
    land[1:3, :] = True
    realm = np.full((4, 8), -1, np.int32)
    realm[1:3, :4] = 0
    realm[1:3, 4:] = 1
    lake = np.zeros((4, 8), bool)
    lake[1:3, :2] = True  # half of realm 0 is lake
    settle = SimpleNamespace(g=grid, land=land, realm=realm)
    forge = LoreForge(1, {}, None, SimpleNamespace(lake=lake), None, settle, {})
    assert forge._realm_share(0, 2) == round(100 / 3, 1)
    assert forge._realm_share(1, 2) == round(200 / 3, 1)
    # Without a lake mask every land cell counts.
    assert LoreForge(1, {}, None, None, None, settle, {})._realm_share(0, 2) == 50.0
    assert LAND_BASIS == HISTORY_BASIS == "the world's land outside lakes"
    with pytest.raises(ValueError, match="lake mask"):
        land_outside_lakes(land, lake[:2])
