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
