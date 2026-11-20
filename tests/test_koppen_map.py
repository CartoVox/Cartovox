"""Conventional Köppen codes derived from CartoVox's saved climate contract."""

import numpy as np

from world.koppen import KOPPEN_CLASSES, classify_arrays


CODE_BY_VALUE = {index: row[0] for index, row in enumerate(KOPPEN_CLASSES)}


def classify_one(*, annual=15.0, hottest=25.0, coldest=5.0,
                 precipitation=800.0, aridity=1.5,
                 temperatures=(5.0, 15.0, 25.0, 15.0),
                 seasonal_rain=(1.0, 1.0, 1.0, 1.0)):
    shape = (1, 1)
    result = classify_arrays(
        land=np.ones(shape, dtype=bool),
        temp_annual=np.full(shape, annual),
        temp_warmest=np.full(shape, hottest),
        temp_coldest=np.full(shape, coldest),
        precip_annual=np.full(shape, precipitation),
        aridity=np.full(shape, aridity),
        seasonal_temperature=np.asarray(temperatures, dtype=float).reshape(4, 1, 1),
        seasonal_precip_raw=np.asarray(seasonal_rain, dtype=float).reshape(4, 1, 1),
        season_weights=np.full(4, 0.25),
    )
    return CODE_BY_VALUE[int(result[0, 0])]


def test_tropical_rain_monsoon_and_dry_season_codes():
    tropical = dict(annual=25.0, hottest=29.0, coldest=22.0,
                    temperatures=(22.0, 26.0, 29.0, 26.0), aridity=2.0)
    assert classify_one(
        **tropical, precipitation=2400.0,
        seasonal_rain=(1.0, 1.0, 1.0, 1.0)) == "Af"
    assert classify_one(
        **tropical, precipitation=1800.0,
        seasonal_rain=(0.2, 1.0, 1.0, 1.0)) == "Am"
    assert classify_one(
        **tropical, precipitation=900.0,
        seasonal_rain=(0.02, 1.0, 1.0, 1.0)) == "Aw"
    assert classify_one(
        **tropical, precipitation=900.0,
        seasonal_rain=(1.0, 1.0, 0.02, 1.0)) == "As"


def test_aridity_ratio_drives_the_four_dry_codes():
    assert classify_one(annual=25.0, aridity=0.3) == "BWh"
    assert classify_one(annual=10.0, aridity=0.3) == "BWk"
    assert classify_one(annual=25.0, aridity=0.7) == "BSh"
    assert classify_one(annual=10.0, aridity=0.7) == "BSk"


def test_temperate_and_continental_season_letters_follow_rain_timing():
    assert classify_one(
        seasonal_rain=(1.0, 1.0, 0.05, 1.0)) == "Csa"
    assert classify_one(
        seasonal_rain=(0.05, 1.0, 1.0, 1.0)) == "Cwa"
    assert classify_one(hottest=18.0, temperatures=(5.0, 12.0, 18.0, 12.0)) == "Cfb"
    assert classify_one(
        hottest=18.0, coldest=-10.0,
        temperatures=(-10.0, 8.0, 18.0, 8.0)) == "Dfb"
    assert classify_one(
        hottest=15.0, coldest=-40.0,
        temperatures=(-40.0, 5.0, 15.0, 5.0)) == "Dfd"


def test_close_koppen_neighbours_remain_distinct_in_the_default_map_key():
    from PIL import ImageColor
    from world.map_appearance import _to_oklab, categorical_hex

    displayed = {
        code: _to_oklab(ImageColor.getrgb(categorical_hex("#%02x%02x%02x" % rgb, "natural")))
        for code, _, rgb in KOPPEN_CLASSES
    }
    # These zones share edges and were liable to merge visually in Eofordal.
    # Use the renderer's OKLab conversion for a dependency-free smoke guard.
    pairs = (("Aw", "Cwb"), ("As", "Cwa"), ("Am", "Cfb"), ("Dwa", "Dwb"),
             ("Dfb", "Dfc"), ("ET", "EF"), ("BSh", "BSk"), ("Cwa", "Cwb"))
    for first, second in pairs:
        distance = np.linalg.norm(displayed[first] - displayed[second])
        assert distance >= 0.055, (first, second, distance)


def test_the_pale_and_cold_class_pairs_stay_distinct_across_map_looks():
    from PIL import ImageColor
    from world.map_appearance import _to_oklab, categorical_hex

    pairs = (("As", "Cwb"), ("Csb", "Cwa"), ("Dwa", "ET"), ("Dfc", "Dfd"))
    for style, minimum in (("natural", 0.047), ("parchment", 0.029), ("night", 0.031)):
        displayed = {
            code: _to_oklab(ImageColor.getrgb(categorical_hex("#%02x%02x%02x" % rgb, style)))
            for code, _, rgb in KOPPEN_CLASSES
        }
        for first, second in pairs:
            distance = np.linalg.norm(displayed[first] - displayed[second])
            assert distance >= minimum, (style, first, second, distance)


def test_a_wet_summer_with_one_dry_warm_shoulder_is_not_mediterranean():
    # Seasons midwinter, spring, midsummer, autumn; the two warmest are
    # midsummer (wettest of the year) and spring/autumn (a dry shoulder).
    # The summer's driest season is not drier than winter's, so this is not
    # Cs (Kottek et al. 2006 compare the minima).
    monsoon_summer = dict(temperatures=(5.0, 18.0, 25.0, 15.0),
                          seasonal_rain=(0.3, 0.08, 2.0, 0.6))
    assert classify_one(**monsoon_summer)[1] != "s"
    # A genuine dry summer still is.
    assert classify_one(seasonal_rain=(1.2, 0.6, 0.05, 0.3)) == "Csa"
    # And one dry shoulder in an otherwise wet year is neither letter.
    assert classify_one(seasonal_rain=(1.0, 0.25, 1.0, 1.0))[1] == "f"


def test_polar_codes_take_precedence_over_dryness():
    assert classify_one(hottest=5.0, coldest=-20.0, aridity=0.2) == "ET"
    assert classify_one(hottest=0.0, coldest=-25.0, aridity=0.2) == "ET"
    assert classify_one(hottest=-2.0, coldest=-30.0, aridity=0.2) == "EF"


def test_water_remains_unclassified():
    result = classify_arrays(
        land=np.zeros((1, 1), dtype=bool),
        temp_annual=np.zeros((1, 1)), temp_warmest=np.zeros((1, 1)),
        temp_coldest=np.zeros((1, 1)), precip_annual=np.zeros((1, 1)),
        aridity=np.zeros((1, 1)),
        seasonal_temperature=np.zeros((4, 1, 1)),
        seasonal_precip_raw=np.zeros((4, 1, 1)),
        season_weights=np.full(4, 0.25),
    )
    assert int(result[0, 0]) == -1


def test_a_saved_world_reads_each_season_with_the_annual_means_detail(tmp_path):
    """The saved seasons are half-resolution box means, so a valley beside a
    range read the box's average height: on the compact and Dim Star 576601
    worlds 120 and 127 land cells took a different code than the solved
    full-resolution seasons give, 29 and 28 read at the cell's height by the
    lapse rate. Köppen reads the seasons' one shared reading, as the
    Agricultural calendar does: each season's departure from the annual mean
    at the frame's scale, with the annual mean's own fine detail."""
    import json
    from world.decision_maps import growing_season_temperatures
    from world.grid_sampling import box_grid
    from world.koppen import (SEASONS, _resize_continuous, _season_weights,
                              classify_saved_world)
    shape = (12, 24)
    elevation = np.full(shape, 40.0)
    elevation[:, 10:12] = 2400.0                    # a range down the middle
    local = -6.5 * elevation / 1000.0
    local[:, 20] -= 1.2                             # a frost hollow
    fields = {"elevation": elevation.astype(np.float32), "land": np.ones(shape, dtype=bool),
              "precip_annual": np.full(shape, 900.0, dtype=np.float32),
              "aridity": np.full(shape, 1.6, dtype=np.float32)}
    solved = {}
    for season, base in zip(SEASONS, (4.0, 10.6, 17.0, 10.6)):
        solved[season] = base + local
        fields[f"season_{season}_temperature"] = box_grid(solved[season], (6, 12)).astype(np.float16)
        fields[f"season_{season}_precip_raw"] = np.ones((6, 12), dtype=np.float32)
    fields["temp_annual"] = np.mean([solved[s] for s in SEASONS], axis=0).astype(np.float32)
    fields["temp_warmest"] = (solved["midsummer"] + 0.5).astype(np.float32)
    fields["temp_coldest"] = (solved["midwinter"] - 0.5).astype(np.float32)
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    (tmp_path / "world_config.json").write_text(json.dumps(
        {"width": 24, "height": 12, "radius_km": 3000.0}))
    saved = classify_saved_world(str(tmp_path))

    def classify(seasonal):
        return classify_arrays(
            land=fields["land"], temp_annual=fields["temp_annual"],
            temp_warmest=fields["temp_warmest"], temp_coldest=fields["temp_coldest"],
            precip_annual=fields["precip_annual"], aridity=fields["aridity"],
            seasonal_temperature=np.stack(seasonal),
            seasonal_precip_raw=np.stack([np.ones(shape)] * 4),
            season_weights=_season_weights(str(tmp_path)))

    shared = growing_season_temperatures(fields, shape)
    np.testing.assert_array_equal(saved, classify(shared))
    np.testing.assert_array_equal(saved, classify([solved[s] for s in SEASONS]))
    frame_only = classify([_resize_continuous(np.asarray(fields[f"season_{s}_temperature"], float), shape)
                           for s in SEASONS])
    assert (frame_only != saved).any()


def test_saved_season_weights_follow_a_deep_time_eras_orbit(tmp_path):
    """A deep-time era runs the climate under its own orbit (eccentricity,
    precession) that world_config.json does not carry. Read from the config
    alone the saved weights were a circular orbit's quarters, so a world built
    on an era disagreed with its own population reference and every Deep Time
    start failed publication validation (lore.military_evidence)."""
    import json
    from world.config import load_saved_config
    from world.koppen import SEASONS, _season_weights
    from world.orbit import fixed_orbital_state, orbital_time_weights
    saved_config = {"width": 24, "height": 12, "radius_km": 3000.0}
    (tmp_path / "world_config.json").write_text(json.dumps(saved_config))
    cfg, _ = load_saved_config(dict(saved_config))
    era = fixed_orbital_state(cfg, {"age_myr": 80.0, "obliquity_deg": 21.67,
                                    "eccentricity": 0.02, "precession_deg": 133.9,
                                    "milankovitch_enabled": True})
    (tmp_path / "orbital_forcing.json").write_text(json.dumps(
        {"schema_version": 1, "orbital_state": era.to_dict()}))
    phases = np.linspace(0.0, 1.0, len(SEASONS), endpoint=False)
    expected = orbital_time_weights(era, phases)
    assert np.ptp(expected) > 0.01
    np.testing.assert_array_equal(_season_weights(str(tmp_path)), expected)


def test_the_ice_cap_climate_and_the_ice_cap_biome_share_one_line():
    """A disc's cold hub read "EF Ice cap" at -14.6 °C over green tundra:
    the biomes drew ice only below a -2 °C summer on the lowlands, Köppen
    (and the biomes above the tree line) below 0 °C. One line now."""
    from tests.test_wetlands import _SEA, _classify, _world
    from world.biomes import BIOME_INDEX, ICE_CAP_WARMEST_C
    assert ICE_CAP_WARMEST_C == 0.0
    for hot in (-3.0, -1.0, -0.2, 0.2, 1.0):
        code = classify_one(annual=hot - 14.0, hottest=hot, coldest=hot - 28.0,
                            precipitation=250.0, aridity=1.2,
                            temperatures=(hot - 28.0, hot - 14.0, hot, hot - 14.0))
        biome, _, _ = _classify(_world(t_ann=hot - 14.0, t_hot=hot, t_cold=hot - 28.0,
                                       precip=250.0, slope=0.01, latitudes=(70.0, 90.0)))
        land = biome[~np.isin(biome, _SEA)]
        iced = bool(np.all(land == BIOME_INDEX["ice_cap"]))
        assert iced == (code == "EF"), (hot, code, sorted(set(land.tolist())))
