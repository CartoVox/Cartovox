"""Transparent decision-map recipes and water-resilience components."""

import numpy as np

from world.biomes import BIOME_INDEX
from world.decision_maps import (SEASONS, agricultural_calendar_fields,
                                 border_trade_fields,
                                 derived_map_recipe,
                                 floodplain_exposure_fields,
                                 maritime_accessibility_fields,
                                 water_security_fields)


def _fields(shape=(6, 12)):
    land = np.ones(shape, dtype=bool)
    columns = np.indices(shape)[1] / (shape[1] - 1)
    river = np.zeros(shape, dtype=bool)
    river[:, 2] = True
    lake = np.zeros(shape, dtype=bool)
    lake[2:4, 8:10] = True
    result = {
        "land": land,
        "aridity": 0.35 + columns * 1.5,
        "runoff_annual_mm": 40.0 + columns * 900.0,
        "groundwater_storage_mm": 1200.0 - columns * 900.0,
        "suitability": columns,
        "is_river": river,
        "lake": lake,
        # A month reaches 25 °C, on broadleaf forest: warm enough to farm.
        "temp_warmest": np.full(shape, 25.0, dtype=np.float32),
        # An even annual mean: the seasons read as their frames.
        "temp_annual": np.full(shape, 15.0, dtype=np.float32),
        "biome_id": np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16),
    }
    for index, season in enumerate(
            ("midwinter", "spring", "midsummer", "autumn"), 1):
        result[f"season_{season}_precip_raw"] = np.full(
            (3, 6), 60.0 * index, dtype=np.float32)
    return result


def test_water_security_is_bounded_deterministic_and_component_complete():
    first = water_security_fields(_fields(), radius_km=1000.0)
    second = water_security_fields(_fields(), radius_km=1000.0)
    assert set(first) == {
        "water_security_index", "drought_exposure_index",
        "dry_season_runoff_proxy_mm", "surface_water_distance_km",
        "groundwater_storage_mm", "seasonal_reliability", "aridity_ratio",
        "settlement_attraction",
    }
    for name in first:
        np.testing.assert_allclose(first[name], second[name])
        assert first[name].shape == (6, 12)
    assert np.nanmin(first["water_security_index"]) >= 0.0
    assert np.nanmax(first["water_security_index"]) <= 1.0
    assert np.nanmin(first["drought_exposure_index"]) >= 0.0
    assert np.nanmax(first["drought_exposure_index"]) <= 1.0
    assert first["surface_water_distance_km"][:, 2].max() == 0.0


def test_recipe_states_provenance_normalization_and_non_forecast_limits():
    recipe = derived_map_recipe("water_security")
    assert recipe["schema_version"] == 1
    assert recipe["classification"] == "deterministic authoring proxy"
    assert recipe["provenance"]["source"] == "saved world_data.npz fields"
    assert sum(recipe["composite"]["supply_weights"].values()) == 1.0
    assert any("not literal water reserves" in row
               for row in recipe["limitations"])
    assert any("do not predict individual drought years" in row
               for row in recipe["limitations"])
    assert derived_map_recipe("unknown") is None


def test_agricultural_calendar_counts_four_samples_and_exposes_constraints():
    fields = _fields()
    shape = fields["land"].shape
    fields.update({
        "elevation": np.tile(np.linspace(0, 1800, shape[1]), (shape[0], 1)),
        "soil_fertility": np.full(shape, 0.72),
        "soil_depth_m": np.full(shape, 1.5),
        "soil_drainage": np.full(shape, 0.68),
        "soil_rockiness": np.full(shape, 0.18),
        "farming_potential": np.full(shape, 0.64),
        "wild_crop_count": np.full(shape, 4),
        "precip_annual": np.full(shape, 900.0),
    })
    for season, temperature in (
            ("midwinter", 4.0), ("spring", 16.0),
            ("midsummer", 27.0), ("autumn", 17.0)):
        fields[f"season_{season}_temperature"] = np.full(
            (3, 6), temperature, dtype=np.float32)
    result = agricultural_calendar_fields(fields, radius_km=1000.0)
    assert set(result) == {
        "growing_window_count", "growing_midwinter", "growing_spring",
        "growing_midsummer", "growing_autumn", "cold_constraint",
        "heat_constraint", "moisture_constraint", "soil_terrain_constraint",
        "domestication_context", "irrigation_availability",
    }
    assert np.nanmin(result["growing_window_count"]) >= 0
    assert np.nanmax(result["growing_window_count"]) <= 4
    assert np.nanmean(result["growing_spring"]) \
        > np.nanmean(result["growing_midwinter"])
    for name in ("cold_constraint", "heat_constraint",
                 "moisture_constraint", "soil_terrain_constraint",
                 "domestication_context"):
        assert np.nanmin(result[name]) >= 0.0
        assert np.nanmax(result[name]) <= 1.0


def test_growing_windows_read_the_relative_rainfall_samples_as_mm_per_year():
    """``season_*_precip_raw`` is the solver's uncalibrated rainfall: a few
    units at a town that gets 933 mm a year. Read as mm/year, every season
    of a tropical savanna heartland came out too dry to grow in, and the
    map showed no window for 426 of 431 settlements of a saved world. Each
    sample is rescaled so the season-weighted mean is the annual rainfall,
    as Koppen reads them."""
    from world.decision_maps import seasonal_precip_rates

    shape = (6, 12)
    fields = _fields(shape)
    fields.update({
        "elevation": np.full(shape, 300.0),
        "soil_fertility": np.full(shape, 0.9),
        "soil_depth_m": np.full(shape, 2.0),
        "soil_drainage": np.full(shape, 0.6),
        "soil_rockiness": np.zeros(shape),
        "farming_potential": np.full(shape, 0.8),
        "wild_crop_count": np.full(shape, 3),
        "precip_annual": np.full(shape, 933.0),
        "groundwater_storage_mm": np.full(shape, 84.0),
        "is_river": np.zeros(shape, dtype=bool),
        "lake": np.zeros(shape, dtype=bool),
    })
    # Dul'Gund's four samples and temperatures, as saved.
    for season, raw, temperature in (
            ("midwinter", 0.044, 19.9), ("spring", 4.73, 22.7),
            ("midsummer", 0.434, 22.0), ("autumn", 4.73, 22.7)):
        fields[f"season_{season}_precip_raw"] = np.full((3, 6), raw)
        fields[f"season_{season}_temperature"] = np.full((3, 6), temperature)
    result = agricultural_calendar_fields(fields, radius_km=1000.0)
    # The wet spring and autumn are viable everywhere, the dry midwinter
    # nowhere; read as mm/year, no season was viable anywhere.
    assert np.nanmin(result["growing_spring"]) >= 0.55
    assert np.nanmin(result["growing_autumn"]) >= 0.55
    assert np.nanmax(result["growing_midwinter"]) < 0.55
    assert np.nanmin(result["growing_window_count"]) >= 2

    rates = seasonal_precip_rates(
        np.array([0.044, 4.73, 0.434, 4.73])[:, None], np.array([933.0]))
    assert abs(float(np.mean(rates)) - 933.0) < 1e-9
    weighted = seasonal_precip_rates(
        np.array([1.0, 3.0, 1.0, 3.0])[:, None], np.array([800.0]),
        np.array([2.0, 1.0, 1.0, 1.0]))
    assert abs(float(np.dot([0.4, 0.2, 0.2, 0.2], weighted[:, 0])) - 800.0) < 1e-9


def test_no_growing_window_where_it_is_too_cold_to_farm():
    """A mild maritime fringe of the tundra (seasons 5-8 °C, the warmest
    month under 10 °C) scored one to three viable windows, while its
    settlement was a cold margin whose market grows no crop. Below the polar
    line, or on ground the map draws as tundra, polar desert or ice, no
    season is a window; just above it the warmest season is, read a few
    tenths under 10 °C or not, and the 7.5 °C spring and autumn are not."""
    shape = (6, 12)
    fields = _fields(shape)
    fields.update({
        "elevation": np.full(shape, 40.0),
        "soil_fertility": np.full(shape, 0.95),
        "soil_depth_m": np.full(shape, 2.0),
        "soil_drainage": np.full(shape, 0.65),
        "soil_rockiness": np.zeros(shape),
        "farming_potential": np.full(shape, 0.5),
        "wild_crop_count": np.full(shape, 2),
        "precip_annual": np.full(shape, 1200.0),
        "groundwater_storage_mm": np.full(shape, 2500.0),
    })
    for season, temperature in (("midwinter", 5.0), ("spring", 7.5),
                                ("midsummer", 9.8), ("autumn", 7.5)):
        fields[f"season_{season}_temperature"] = np.full((3, 6), temperature)
    fields["temp_warmest"][:, :4] = 9.9          # no month reaches 10 °C
    fields["temp_warmest"][:, 4:8] = 10.4        # just warm enough
    fields["biome_id"][:, 8:] = BIOME_INDEX["tundra"]   # drawn as tundra
    result = agricultural_calendar_fields(fields, radius_km=1000.0)
    windows = result["growing_window_count"]
    assert (windows[:, :4] == 0).all() and (windows[:, 8:] == 0).all()
    assert (windows[:, 4:8] == 1).all()
    assert (result["growing_midsummer"][:, 4:8] >= 0.55).all()
    assert (result["cold_constraint"][:, :4] == 1.0).all()
    for season in ("midwinter", "spring", "midsummer", "autumn"):
        assert np.nanmax(result[f"growing_{season}"][:, :4]) == 0.0


def test_a_cool_shoulder_season_is_not_a_growing_window():
    """The soft 2-10 °C cold ramp let a 7 °C spring or autumn on good,
    well-watered farmland score a viable window (0.69 of full support), so
    a farming town's calendar counted three seasons where crops grow in one.
    A season is warm enough at the 10 °C the farming line reads; a 10 °C
    spring still is."""
    shape = (6, 12)
    fields = _fields(shape)
    fields.update({
        "elevation": np.full(shape, 40.0),
        "soil_fertility": np.full(shape, 0.95),
        "soil_depth_m": np.full(shape, 2.0),
        "soil_drainage": np.full(shape, 0.65),
        "soil_rockiness": np.zeros(shape),
        "farming_potential": np.full(shape, 0.5),
        "wild_crop_count": np.full(shape, 2),
        "precip_annual": np.full(shape, 1200.0),
        "groundwater_storage_mm": np.full(shape, 2500.0),
    })
    for season, temperature in (("midwinter", 2.0), ("spring", 7.0),
                                ("midsummer", 22.0), ("autumn", 7.0)):
        fields[f"season_{season}_temperature"] = np.full(shape, temperature)
    fields["season_spring_temperature"][:, 6:] = 10.0
    result = agricultural_calendar_fields(fields, radius_km=1000.0)
    windows = result["growing_window_count"]
    assert (windows[:, :6] == 1).all()
    assert (windows[:, 6:] == 2).all()
    assert np.nanmax(result["growing_autumn"]) == 0.0
    assert np.nanmax(result["growing_spring"][:, :6]) == 0.0
    assert (result["growing_spring"][:, 6:] >= 0.55).all()
    assert (result["cold_constraint"] == 0.0).all()


def test_ground_whose_only_wet_seasons_are_cool_is_too_cold_by_its_seasons():
    """On the Dim Star world farming towns past the warmest-month line had
    no growing window, their only wet seasons being 7-10 °C and their warm
    one dry, while their markets sold grain. ``seasons_too_cold`` marks that
    ground: no window, but one were its wet seasons warm enough. A dry desert
    with no window, and ground with a window, are not marked."""
    from world.decision_maps import (growing_conditions, seasons_too_cold,
                                     seasons_too_cold_cells)
    shape = (6, 12)
    fields = _fields(shape)
    fields.update({
        "elevation": np.full(shape, 40.0),
        "is_river": np.zeros(shape, dtype=bool), "lake": np.zeros(shape, dtype=bool),
        "soil_fertility": np.full(shape, 0.95), "soil_depth_m": np.full(shape, 2.0),
        "soil_drainage": np.full(shape, 0.65), "soil_rockiness": np.full(shape, 0.3),
        "farming_potential": np.full(shape, 0.5), "wild_crop_count": np.full(shape, 2),
        "precip_annual": np.full(shape, 900.0),
        "groundwater_storage_mm": np.full(shape, 2500.0),
        "temp_warmest": np.full(shape, 12.5, dtype=np.float32),
    })
    for season, temperature, rain in (("midwinter", 3.0, 1.0), ("spring", 8.5, 3.0),
                                      ("midsummer", 12.0, 0.01), ("autumn", 8.5, 3.0)):
        fields[f"season_{season}_temperature"] = np.full(shape, temperature)
        fields[f"season_{season}_precip_raw"] = np.full(shape, rain)
    fields["season_midsummer_precip_raw"][:, 4:8] = 3.0      # a wet summer
    for season in ("midwinter", "spring", "midsummer", "autumn"):
        fields[f"season_{season}_temperature"][:, 8:] = 15.0  # a warm desert
    fields["precip_annual"][:, 8:] = 20.0
    fields["temp_warmest"][:, 8:] = 16.0
    windows = agricultural_calendar_fields(fields, radius_km=1000.0)["growing_window_count"]
    assert (windows[:, :4] == 0).all() and (windows[:, 4:8] >= 1).all() and (windows[:, 8:] == 0).all()
    cold = seasons_too_cold_cells(fields, radius_km=1000.0)
    assert cold[:, :4].all() and not cold[:, 4:].any()
    # The whole calendar and the one-season-at-a-time reading agree, and
    # asking for the warm reading leaves the calendar's scores as they were.
    grown = growing_conditions(fields, radius_km=1000.0, if_warm=True)
    np.testing.assert_array_equal(seasons_too_cold(grown["scores"], grown["scores_if_warm"]), cold)
    np.testing.assert_array_equal(grown["scores"],
                                  growing_conditions(fields, radius_km=1000.0)["scores"])
    # Below the polar line the cold is the line's, not the seasons'.
    fields["temp_warmest"][:, :4] = 9.5
    assert not seasons_too_cold_cells(fields, radius_km=1000.0)[:, :4].any()


def _solved_seasons(shape=(12, 24)):
    """Full-resolution seasons a climate solved, and the archive's view of
    them: a range down columns 10-11 (6.5 °C/km), a cold-air basin at
    column 20 the ground's height cannot tell, each season's half-resolution
    box means in float16 and the annual mean on the land grid."""
    from world.grid_sampling import box_grid
    elevation = np.full(shape, 40.0)
    elevation[:, 10:12] = 2400.0
    local = -6.5 * elevation / 1000.0
    local[:, 20] -= 1.2                               # a frost hollow
    solved = {season: base + local
              for season, base in zip(SEASONS, (4.0, 11.0, 17.0, 11.0))}
    fields = {
        "land": np.ones(shape, dtype=bool), "elevation": elevation,
        "is_river": np.zeros(shape, dtype=bool), "lake": np.zeros(shape, dtype=bool),
        "biome_id": np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16),
        "soil_fertility": np.full(shape, 0.95), "soil_depth_m": np.full(shape, 2.0),
        "soil_drainage": np.full(shape, 0.65), "soil_rockiness": np.zeros(shape),
        "farming_potential": np.full(shape, 0.5), "wild_crop_count": np.full(shape, 2),
        "precip_annual": np.full(shape, 1200.0),
        "groundwater_storage_mm": np.full(shape, 2500.0),
        "temp_annual": np.mean([solved[s] for s in SEASONS], axis=0).astype(np.float32),
        "temp_warmest": (solved["midsummer"] + 0.5).astype(np.float32),
    }
    for season in SEASONS:
        fields[f"season_{season}_temperature"] = box_grid(
            solved[season], (shape[0] // 2, shape[1] // 2)).astype(np.float16)
        fields[f"season_{season}_precip_raw"] = np.full(
            (shape[0] // 2, shape[1] // 2), 1.0, dtype=np.float32)
    return fields, solved


def test_the_calendar_reads_each_season_with_the_annual_means_detail():
    """The archive keeps each season as half-resolution box means, so a
    valley beside a range read their average height: on the compact world
    the calendar's seasons were 0.78 °C (RMSE on land) and up to 9.7 °C from
    the ones the climate solved. Moved by the lapse rate from the box's
    height to the cell's (2b2b4fd5) they were 0.24 °C off, and no lapse
    can see a frost hollow or a warm shore. Each season keeps its departure
    from the annual mean at the frame's scale and takes the fine detail from
    the annual mean, saved on the land grid (the snow map's reading): 0.18
    °C. A place reads exactly what the map draws, and every reader reads it."""
    from world.decision_maps import _resize, growing_scores_at, growing_season_temperatures
    from world.seasonal_temperature import (season_temperature_at, season_temperature_grid,
                                            season_temperature_grids)
    shape, radius = (12, 24), 3000.0
    fields, solved = _solved_seasons(shape)
    temperatures = growing_season_temperatures(fields, shape)
    grids = season_temperature_grids(fields)
    for season, values in zip(SEASONS, temperatures):
        frame = _resize(np.asarray(fields[f"season_{season}_temperature"]), shape)
        assert np.abs(frame - solved[season]).max() > 3.0
        assert abs(frame[5, 20] - solved[season][5, 20]) > 0.5      # the hollow
        np.testing.assert_allclose(values, solved[season], atol=0.01)
        np.testing.assert_array_equal(values, grids[season])
        np.testing.assert_array_equal(values, season_temperature_grid(fields, season))
        for row, col in ((0, 0), (5, 8), (5, 13), (5, 20), (11, 23)):
            assert season_temperature_at(fields, season, row, col) == values[row, col]
    # The lowland at the range's foot reaches 10 °C in spring and autumn as
    # solved; the box it shares with the range's flank read 9.4 °C.
    windows = agricultural_calendar_fields(fields, radius_km=radius)["growing_window_count"]
    assert (windows[:, [8, 13]] == 3).all()
    assert (windows[:, 10:12] == 0).all()
    rows, cols = np.full(5, 5), np.array([0, 8, 9, 13, 20])
    scores = growing_scores_at(fields, rows, cols, radius_km=radius)
    np.testing.assert_array_equal((scores >= 0.55).sum(axis=0), windows[rows, cols])
    # Seasons already on the land grid are read as they are.
    native = {**fields, **{f"season_{s}_temperature": solved[s] for s in SEASONS}}
    for season, values in zip(SEASONS, growing_season_temperatures(native, shape)):
        np.testing.assert_array_equal(values, solved[season])


def _desert(shape=(12, 32)):
    """A warm, rainless plain on good soil (15.7 km cells at radius 60 km):
    down column 4 a perennial river with a 41,359 km2 catchment still
    carrying 21 m3/s in its driest season (compact 576601 t332's), down
    column 16 a perennial stream carrying 3, down column 27 a river
    draining 116,000 km2 that the hydrology calls seasonal though its
    driest season carries 12; a fresh lake and a salt lake."""
    fields = {
        "land": np.ones(shape, dtype=bool), "elevation": np.full(shape, 100.0),
        "is_river": np.zeros(shape, dtype=bool), "lake": np.zeros(shape, dtype=bool),
        "drainage_km2": np.full(shape, 500.0, dtype=np.float32),
        "discharge_min_m3s": np.zeros(shape, dtype=np.float32),
        "channel_regime_id": np.zeros(shape, dtype=np.int8),
        "lake_regime_id": np.zeros(shape, dtype=np.int8),
        "biome_id": np.full(shape, BIOME_INDEX["hot_desert"], dtype=np.int16),
        "soil_fertility": np.full(shape, 0.8), "soil_depth_m": np.full(shape, 1.5),
        "soil_drainage": np.full(shape, 0.65), "soil_rockiness": np.full(shape, 0.1),
        "farming_potential": np.full(shape, 0.5), "wild_crop_count": np.full(shape, 2),
        "precip_annual": np.full(shape, 20.0), "groundwater_storage_mm": np.full(shape, 20.0),
        "temp_warmest": np.full(shape, 31.0, dtype=np.float32),
    }
    for season, temperature in (("midwinter", 14.0), ("spring", 22.0),
                                ("midsummer", 29.0), ("autumn", 22.0)):
        fields[f"season_{season}_temperature"] = np.full(shape, temperature)
        fields[f"season_{season}_precip_raw"] = np.ones(shape)
    for col, drainage, low_flow, regime in (
            (4, 41_359.0, 21.3, 1),      # a river a town waters its fields from
            (16, 500.0, 3.0, 1),         # a stream: a village's water
            (27, 116_000.0, 12.0, 2)):   # a great catchment, seasonal
        fields["is_river"][:, col] = True
        fields["drainage_km2"][:, col] = drainage
        fields["discharge_min_m3s"][:, col] = low_flow
        fields["channel_regime_id"][:, col] = regime
    fields["lake"][5:7, 9:11] = True
    fields["lake_regime_id"][5:7, 9:11] = 1           # open, fresh
    fields["lake"][5:7, 20:22] = True
    fields["lake_regime_id"][5:7, 20:22] = 3          # closed, saline
    return fields


def test_a_reliable_river_or_fresh_lake_waters_a_desert_field():
    """Compact 576601 t332 is a desert town (88 mm of rain) on a perennial
    river still carrying 21 m3/s in its driest season, but draining 41,359
    km2: under a 50,000 km2 catchment line it was too dry to farm, while a
    great catchment that runs dry in a season passed. Reliable water is what
    the hydrology saves of a river's flow: perennial, and at least
    RELIABLE_RIVER_MIN_M3S (10 m3/s) in its driest season; or a fresh lake.
    Within reach of it a season short of rain is watered; a stream, a
    seasonal great river, a salt lake and the open desert water nothing."""
    from world.decision_maps import (RELIABLE_RIVER_MIN_M3S, growing_conditions,
                                     growing_scores_at, irrigated_cells, reliable_water,
                                     seasons_farming_limits)
    from world.species_ranges import Habitat
    fields, radius = _desert(), 60.0
    irrigated = irrigated_cells(fields, radius_km=radius)
    windows = agricultural_calendar_fields(fields, radius_km=radius)["growing_window_count"]
    assert (windows[:, 4] == 4).all() and irrigated[:, 4].all()
    mid = slice(3, 9)                                  # 12-15 km cells, away from the poles
    assert (windows[mid, 2:7] > 0).all()               # within 35 km of the river
    for col in (13, 16, 19, 22, 27):                   # desert, stream, salt shores, seasonal river
        assert (windows[mid, col] == 0).all() and not irrigated[mid, col].any(), col
    assert windows[6, 8] > 0 and windows[6, 11] > 0    # the fresh lake's shores
    limits = seasons_farming_limits(fields, radius_km=radius)
    assert limits["too_dry"][mid, 13].all() and limits["too_dry"][mid, 27].all()
    assert not limits["too_dry"][:, 4].any() and not limits["too_cold"].any()
    # A place reads what the map draws, and says whether it is watered.
    rows, cols = np.array([3, 3, 6, 9]), np.array([4, 13, 8, 27])
    at = growing_scores_at(fields, rows, cols, radius_km=radius, if_watered=True)
    np.testing.assert_array_equal((at["scores"] >= 0.55).sum(axis=0), windows[rows, cols])
    np.testing.assert_array_equal(at["irrigated"], irrigated[rows, cols])
    assert (at["scores_if_watered"].max(axis=0) >= 0.55).all()
    # The species ranges' paddy and date palm grow beside the very water the
    # calendar waters fields from, so a crop a market credits is one the
    # calendar ripens.
    fields["temp_annual"] = np.full(fields["land"].shape, 22.0)
    fields["temp_coldest"] = np.full(fields["land"].shape, 12.0)
    np.testing.assert_array_equal(Habitat(fields, radius_km=radius).water == 1.0, irrigated)
    # The line is the driest season's flow, whatever the catchment.
    weak = {**fields, "discharge_min_m3s": np.where(
        fields["is_river"], np.float32(RELIABLE_RIVER_MIN_M3S) - np.float32(0.01),
        np.float32(0.0)).astype(np.float32)}
    assert not reliable_water(weak)[:, 4].any()
    weak["discharge_min_m3s"][:, 4] = RELIABLE_RIVER_MIN_M3S
    assert reliable_water(weak)[:, 4].all()
    # Without channel regimes the dry-season flow alone decides (the seasonal
    # great river waters, the stream still does not); without that flow only
    # the fresh lakes do; without lake regimes every lake.
    del fields["channel_regime_id"]
    assert irrigated_cells(fields, radius_km=radius)[:, 27].all()
    assert not irrigated_cells(fields, radius_km=radius)[mid, 16].any()
    del fields["discharge_min_m3s"]
    assert not irrigated_cells(fields, radius_km=radius)[:, 4].any()
    assert irrigated_cells(fields, radius_km=radius)[6, 8]
    del fields["lake_regime_id"]
    assert irrigated_cells(fields, radius_km=radius)[6, 22]
    # The one-season-at-a-time reading agrees with the whole calendar.
    fields = _desert()
    best = growing_conditions(fields, radius_km=radius, best_only=True)["best"]
    np.testing.assert_array_equal(
        best, growing_conditions(fields, radius_km=radius)["scores"].max(axis=0))


def test_agricultural_recipe_is_explicitly_four_sample_not_monthly():
    recipe = derived_map_recipe("agricultural_calendar")
    assert recipe["composite"]["window_count"] \
        == "number of four seasonal samples meeting the threshold"
    assert recipe["provenance"]["temporal_resolution"] \
        == "four named seasonal samples per local year"
    assert any("not a monthly planting calendar" in row
               for row in recipe["limitations"])
    assert any("not crop yields" in row for row in recipe["limitations"])


def test_floodplain_exposure_uses_saved_assets_and_keeps_components(tmp_path):
    fields = _fields()
    shape = fields["land"].shape
    river = fields["is_river"]
    fields.update({
        "elevation": np.tile(np.linspace(50, 650, shape[1]), (shape[0], 1)),
        "floodplain_width_km": np.where(river, 18.0, 0.0),
        "discharge_peak_m3s": np.where(river, 4200.0, 0.0),
        "stream_order": np.where(river, 5, 0),
    })
    for season, value in (
            ("midwinter", 30.0), ("spring", 220.0),
            ("midsummer", 70.0), ("autumn", 50.0)):
        fields[f"runoff_{season}_mm"] = np.full(shape, value)
    (tmp_path / "world_summary.json").write_text(
        '{"cradles":[{"row":3,"col":2}],"towns":[],"secondary_centres":[]}',
        encoding="utf-8")
    (tmp_path / "world_features.geojson").write_text(
        '{"features":[{"geometry":{"type":"LineString","coordinates":[[-120,0],[120,0]]},"properties":{"type":"Road"}}]}',
        encoding="utf-8")
    (tmp_path / "overrides.json").write_text(
        '{"custom_pois":[{"name":"River Gate","lat":0,"lon":0}]}',
        encoding="utf-8")
    result = floodplain_exposure_fields(
        fields, world_dir=str(tmp_path), radius_km=1000.0)
    assert set(result) == {
        "floodplain_exposure_index", "flood_hazard_proxy",
        "floodplain_width_km_component", "peak_discharge_m3s_component",
        "local_relief_m", "runoff_seasonality",
        "surface_water_distance_km_flood", "story_asset_distance_km",
    }
    assert result["story_asset_distance_km"][3, 2] == 0.0
    assert np.nanmax(result["floodplain_exposure_index"]) <= 1.0
    assert np.nanmax(result["flood_hazard_proxy"]) <= 1.0
    assert np.nanmax(result["runoff_seasonality"]) <= 1.0


def test_floodplain_recipe_is_exposure_not_engineering_probability():
    recipe = derived_map_recipe("floodplain_exposure")
    assert recipe["classification"] \
        == "deterministic exposure authoring proxy"
    assert sum(recipe["composite"]["hazard_weights"].values()) == 1.0
    assert any("not an engineering flood-frequency model" in row
               for row in recipe["limitations"])
    assert "return-period probability" in recipe["uncertainty"]["status"]


def test_maritime_accessibility_separates_outbound_and_inbound_passages(tmp_path):
    shape = (12, 24)
    land = np.zeros(shape, dtype=bool)
    land[1:3, 8:16] = True
    elevation = np.where(land, 180.0, -900.0)
    fields = {
        "land": land,
        "elevation": elevation,
        "temp_annual": np.full(shape, 12.0),
        "wind_u": np.where(land, 0.0, 10.0),
        "wind_v": np.zeros(shape),
        "current_u": np.where(land, 0.0, 0.35),
        "current_v": np.zeros(shape),
        "ice_fraction": np.zeros(shape),
        "suitability": np.where(land, 0.7, 0.0),
        "resource_prospectivity": np.where(land, 0.8, 0.0),
    }
    (tmp_path / "world_summary.json").write_text(
        '{"names":{"cities":{"C1":"Westhaven","s1":"Eastbay"}},'
        '"cradles":[{"row":3,"col":8,"port":true,"coast_distance_km":0}],'
        '"secondary_centres":[{"row":3,"col":15,"port":true,"coast_distance_km":0}],'
        '"towns":[]}', encoding="utf-8")
    outbound = maritime_accessibility_fields(
        fields, world_dir=str(tmp_path), origin_id="C1",
        direction="outbound", radius_km=1000.0)
    inbound = maritime_accessibility_fields(
        fields, world_dir=str(tmp_path), origin_id="C1",
        direction="inbound", radius_km=1000.0)
    assert set(outbound) == {
        "maritime_catchment_index", "sailing_travel_days",
        "wind_route_assistance", "current_route_assistance",
        "sea_ice_navigation_constraint", "shelf_accessibility",
        "coastal_port_connection",
        "reachable_settlement_resource_opportunity",
    }
    for name, values in outbound.items():
        assert values.shape == shape, name
        assert np.isnan(values[land]).all(), name
    assert outbound["sailing_travel_days"][6, 17] \
        < inbound["sailing_travel_days"][6, 17]
    assert outbound["wind_route_assistance"][6, 17] > 0.0
    assert outbound["wind_route_assistance"][6, 17] != \
        inbound["wind_route_assistance"][6, 17]
    assert outbound["current_route_assistance"][6, 17] != \
        inbound["current_route_assistance"][6, 17]
    assert np.nanmax(outbound["maritime_catchment_index"]) <= 1.0
    assert np.nanmax(
        outbound["reachable_settlement_resource_opportunity"]) <= 1.0


def test_maritime_recipe_states_population_and_navigation_boundaries():
    recipe = derived_map_recipe("maritime_accessibility")
    assert recipe["classification"] == "directional travel authoring proxy"
    assert recipe["composite"]["direction"].startswith("outbound solves")
    assert recipe["provenance"]["temporal_resolution"].startswith(
        "annual conditions")
    assert any("not a nautical navigation chart" in row
               for row in recipe["limitations"])
    assert any("not population" in row for row in recipe["limitations"])


def test_border_trade_exposes_access_borders_resources_and_authored_state(tmp_path):
    shape = (8, 16)
    land = np.ones(shape, dtype=bool)
    columns = np.indices(shape)[1]
    fields = {
        "land": land,
        "elevation": np.tile(np.linspace(40, 900, shape[1]), (shape[0], 1)),
        "realm": np.where(columns < 8, 0, 1).astype(np.int16),
        "soil_rockiness": np.tile(np.linspace(0.1, 0.8, shape[1]),
                                  (shape[0], 1)),
        "aridity": np.full(shape, 1.1),
        "temp_coldest": np.full(shape, 2.0),
        "temp_warmest": np.full(shape, 29.0),
        "resource_primary_id": np.where(columns < 8, 1, 2).astype(np.int16),
        "resource_prospectivity": np.where(columns < 8, 0.25, 0.85),
    }
    (tmp_path / "world_summary.json").write_text(
        '{"names":{"cities":{"C1":"Westgate"}},'
        '"cradles":[{"row":4,"col":3,"port":true,"coast_distance_km":0}],'
        '"secondary_centres":[],"towns":[]}', encoding="utf-8")
    (tmp_path / "world_features.geojson").write_text(
        '{"features":[{"geometry":{"type":"LineString",'
        '"coordinates":[[-160,0],[160,0]]},'
        '"properties":{"type":"Road"}}]}', encoding="utf-8")
    (tmp_path / "overrides.json").write_text(
        '{"feature_removals":[{"enabled":true,"feature_type":"realm",'
        '"action":"expand","lat":0,"lon":0}]}', encoding="utf-8")
    result = border_trade_fields(
        fields, world_dir=str(tmp_path), radius_km=1000.0)
    assert set(result) == {
        "border_friction_index", "trade_dependence_index",
        "cross_border_trade_opportunity", "trade_network_access_days",
        "border_crossing_proximity", "road_port_connectivity",
        "resource_complementarity", "terrain_barrier_index",
        "climate_barrier_index", "authored_frontier_state",
    }
    assert result["border_crossing_proximity"][:, 7:9].min() > 0.9
    assert np.nanmax(result["resource_complementarity"]) > 0.0
    assert np.nanmax(result["authored_frontier_state"]) > 0.999
    assert np.isfinite(result["trade_network_access_days"]).all()
    for name in ("border_friction_index", "trade_dependence_index",
                 "cross_border_trade_opportunity", "road_port_connectivity"):
        assert np.nanmin(result[name]) >= 0.0
        assert np.nanmax(result[name]) <= 1.0


def test_border_trade_recipe_rejects_conflict_and_trade_volume_claims():
    recipe = derived_map_recipe("border_trade")
    assert recipe["classification"].endswith("authoring proxy")
    assert any("not a prediction of conflict" in row
               for row in recipe["limitations"])
    assert "population" in recipe["uncertainty"]["missing"]


def test_local_farming_verdict_only_scores_edited_sites(monkeypatch):
    from world import decision_maps as calendar

    fields = _desert()
    sites = np.zeros_like(fields["land"], dtype=bool)
    sites[::3, ::2] = True
    expected = calendar.seasons_farming_limits(fields, radius_km=60)
    scores = calendar.growing_season_scores
    sizes = []

    def count(**kwargs):
        sizes.append(kwargs["temperatures"].size)
        return scores(**kwargs)

    monkeypatch.setattr(calendar, "growing_season_scores", count)
    actual = calendar.seasons_farming_limits(
        fields, radius_km=60, sites=sites,
        irrigated=calendar.irrigation_credit(fields, radius_km=60))
    assert sizes == [sites.sum()] * 4
    for name, mask in expected.items():
        np.testing.assert_array_equal(actual[name], mask & sites)
