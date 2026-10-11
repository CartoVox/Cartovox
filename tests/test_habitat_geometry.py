"""Analytical spherical locality and agreement between habitats and goods."""
import json
import math
import os

import numpy as np
import pytest

from world import goods, markets, species_ranges as sr
from world.measurements import cells_within_km, nearest_mask_distance_km, spherical_distance_km


@pytest.fixture(autouse=True)
def clear_catalogue_sampling_caches():
    # A few tests deliberately restrict the catalogue to one species.
    goods._sample.cache_clear()
    markets._staple_sources.cache_clear()
    yield
    goods._sample.cache_clear()
    markets._staple_sources.cache_clear()


def point(shape, r, c):
    return 90 - (r + .5) * 180 / shape[0], -180 + (c + .5) * 360 / shape[1]


def fields(shape=(18, 36)):
    return {"elevation": np.full(shape, 100., np.float32), "land": np.ones(shape, bool),
            "temp_annual": np.full(shape, 16., np.float32),
            "temp_warmest": np.full(shape, 26., np.float32), "temp_coldest": np.full(shape, 6., np.float32),
            "precip_annual": np.full(shape, 700., np.float32), "canopy": np.full(shape, .3, np.float32),
            "soil_fertility": np.ones(shape, np.float32), "soil_drainage": np.ones(shape, np.float32),
            "biome_id": np.full(shape, 12, np.int16), "is_river": np.zeros(shape, bool),
            "lake": np.zeros(shape, bool), "discharge_min_m3s": np.zeros(shape, np.float32),
            "ice_fraction": np.zeros(shape, np.float32)}


@pytest.mark.parametrize("shape,centre,radius,reach", [
    ((7, 16), (0, 0), 3200., 1500.), ((7, 16), (6, 15), 6371., 2500.),
    ((7, 16), (3, 0), 1000., 500.), ((1, 1), (0, 0), 3200., 0.),
    ((8, 8), (4, 4), 3200., math.pi * 3200), ((180, 360), (1, 0), 3200., 100.),
])
def test_spherical_cap_matches_exhaustive_arcs(shape, centre, radius, reach):
    rr, cc, distances = cells_within_km(shape, *centre, radius, reach)
    actual = dict(zip(zip(rr, cc), distances))
    expected = {(r, c): spherical_distance_km(point(shape, *centre), point(shape, r, c), radius)
                for r in range(shape[0]) for c in range(shape[1])}
    expected = {cell: value for cell, value in expected.items() if value <= reach + 1e-8}
    assert actual.keys() == expected.keys()
    for cell, value in expected.items():
        assert actual[cell] == pytest.approx(value, abs=1e-7)


@pytest.mark.parametrize("radius,reach", [(3200., 70.), (3200., 1500.), (900., 750.), (6371., 22000.)])
def test_bounded_water_distance_matches_every_source_without_polar_or_seam_distortion(radius, reach):
    shape = (12, 24)
    mask = np.zeros(shape, bool)
    sources = [(0, 0), (5, 23), (10, 7)]
    for cell in sources:
        mask[cell] = True
    actual = nearest_mask_distance_km(mask, radius, max_distance_km=reach)
    for r, c in np.ndindex(shape):
        expected = min(spherical_distance_km(point(shape, r, c), point(shape, *source), radius) for source in sources)
        if expected <= reach + 1e-8:
            assert actual[r, c] == pytest.approx(expected, rel=2e-6, abs=1e-3)
        else:
            assert np.isinf(actual[r, c])
    assert np.isinf(nearest_mask_distance_km(np.zeros(shape, bool), radius)).all()
    assert not nearest_mask_distance_km(np.ones(shape, bool), radius).any()


def test_habitat_water_uses_recorded_radius_and_longitude_wrap():
    f = fields((180, 360))
    f["is_river"][89, 0] = True
    f["discharge_min_m3s"][89, 0] = 1e6
    small = sr.Habitat(f, radius_km=1000)
    large = sr.Habitat(f, radius_km=4000)
    assert small.water[89, 359] == 1  # ~17.45 km across the date line
    assert large.water[89, 359] == .4  # ~69.8 km
    assert small.water[89, 2] == 1 and large.water[89, 2] == 0
    # The same arc radius covers more longitude near a pole, without reaching
    # the opposite pole through an array roll.
    f["is_river"][:] = False
    f["is_river"][1, 0], f["discharge_min_m3s"][1, 0] = True, 1e6
    polar = sr.Habitat(f, radius_km=3200)
    assert polar.water[1, 20] == 1 and not polar.water[-1].any()


def test_slope_scales_with_radius_and_is_periodic_at_the_seam():
    f = fields((36, 72))
    longitude = np.arange(72) * 2 * np.pi / 72
    f["elevation"] = np.broadcast_to(1000 + 500 * np.sin(longitude), (36, 72)).copy()
    a, b = sr.Habitat(f, radius_km=1000), sr.Habitat(f, radius_km=2000)
    np.testing.assert_allclose(a.slope, b.slope * 2, rtol=1e-6)
    assert a.slope[18, 0] == pytest.approx(a.slope[18, 36])
    shifted = {**f, "elevation": np.roll(f["elevation"], 13, axis=1)}
    np.testing.assert_allclose(sr.Habitat(shifted, radius_km=1000).slope, np.roll(a.slope, 13, axis=1))


def test_a_changed_habitat_recipe_invalidates_drawings_without_altering_other_views(tmp_path, monkeypatch):
    from world.upsample import SCALED_VIEW_REGISTRY, scaled_source_cache_key
    np.savez(tmp_path / "world_data.npz", **fields())
    before = scaled_source_cache_key(str(tmp_path), "species_ranges", 1)
    relief = scaled_source_cache_key(str(tmp_path), "relief", 1)
    recipe = SCALED_VIEW_REGISTRY["species_ranges"]
    monkeypatch.setitem(recipe, "recipe_version", recipe["recipe_version"] + 1)
    assert before != scaled_source_cache_key(str(tmp_path), "species_ranges", 1)
    assert relief == scaled_source_cache_key(str(tmp_path), "relief", 1)


def test_a_below_sea_level_lake_is_not_marine_habitat():
    f = fields()
    f["land"][:] = False
    f["elevation"][:] = -20
    f["temp_annual"][:] = 26
    f["temp_coldest"][:] = 23
    f["lake"][4, 5] = True
    habitat = sr.Habitat(f)
    fit = habitat.suitability(sr.species_by_id("pearl_oyster"))
    assert fit[4, 4] >= .5 and fit[4, 5] == 0
    assert not habitat.ocean[4, 5]


def test_preserved_file_timestamps_do_not_keep_old_deposits_or_market_minerals(tmp_path, monkeypatch):
    from world import deposits
    path = tmp_path / "world_data.npz"
    path.write_bytes(b"iron")
    stamp = path.stat()

    def build(where):
        return {"schema_version": deposits.SCHEMA_VERSION, "deposits": [
            {"mineral": path.read_text(), "worked": True, "nearest_settlement": {"id": "C1"}}]}

    monkeypatch.setattr(deposits, "build", build)
    first = goods._minerals(str(tmp_path), strict=True)
    assert first["C1"][0]["mineral"] == "iron"
    path.write_bytes(b"gold")
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    fresh = goods._minerals(str(tmp_path), strict=True)
    assert fresh["C1"][0]["mineral"] == "gold"
    assert first["C1"][0]["mineral"] == "iron"


@pytest.mark.parametrize("factor", [1, 3])
def test_goods_locality_has_the_same_km_limit_at_two_resolutions(tmp_path, factor, monkeypatch):
    shape = (180 * factor, 360 * factor)
    centre = (89 * factor + (factor - 1)//2, (factor - 1)//2)
    near = (centre[0], 2 * factor + centre[1])
    far = (centre[0], 8 * factor + centre[1])
    f = fields(shape)
    f["temp_annual"][:] = 100
    f["temp_annual"][near], f["temp_annual"][far] = 16, 16
    monkeypatch.setattr(sr, "SPECIES", (sr.species_by_id("grape"),))
    path = tmp_path / f"world-{factor}.npz"
    np.savez(path, **f)
    result = goods._sample(str(path), (1,), (centre,), frozenset(), 1000.)[centre]
    assert result["species"]["grape"] >= .5
    assert result["species_evidence"]["grape"] == {"row": near[0], "col": near[1], "distance_km": 34.905}
    assert goods._sample(str(path), (1,), (centre,), frozenset(), 4000.)[centre]["species"] == {}


@pytest.mark.parametrize("centre,spot,radius,expected", [
    ((1, 0), (1, 20), 3200., True),  # close across a polar parallel, outside the old square
    ((89, 0), (91, 2), 6100., False),  # diagonal exceeds 250 km, inside the old square
    ((89, 0), (89, 359), 6100., True),  # longitude seam
])
def test_port_goods_use_a_spherical_marine_radius(tmp_path, monkeypatch, centre, spot, radius, expected):
    f = fields((180, 360))
    f["land"][:] = False
    f["land"][centre] = True
    f["elevation"][:] = -6000
    f["elevation"][centre], f["elevation"][spot] = 100, -20
    f["temp_annual"][:], f["temp_coldest"][:] = 26, 23
    monkeypatch.setattr(sr, "SPECIES", (sr.species_by_id("pearl_oyster"),))
    path = tmp_path / "world.npz"
    np.savez(path, **f)
    result = goods._sample(str(path), (1,), (centre,), frozenset({centre}), radius)[centre]
    assert ("pearl_oyster" in result["sea"]) == expected
    if expected:
        assert result["sea_evidence"]["pearl_oyster"]["distance_km"] <= goods.SEA_REACH_KM


def test_rounding_cannot_promote_marginal_habitat_to_a_market_good(tmp_path, monkeypatch):
    f = fields()
    monkeypatch.setattr(sr, "SPECIES", (sr.species_by_id("grape"),))
    monkeypatch.setattr(sr.Habitat, "suitability", lambda self, species: np.full(self.shape, .4996, np.float32))
    path = tmp_path / "world.npz"
    np.savez(path, **f)
    result = goods._sample(str(path), (1,), ((8, 0),), frozenset(), 6100.)[(8, 0)]
    assert result["species"]["grape"] < .5
    assert "wine" not in markets.goods_at({"biome": "Mediterranean woodland"}, result)[0]


def test_staple_and_mineral_words_cannot_override_available_evidence():
    place = {"biome": "Temperate grassland", "kind": "highland basin", "port": True}
    made, why = markets.goods_at(place, {"species": {}, "sea": {}, "minerals": []})
    assert not {"grain", "wool", "livestock", "iron", "fish"} & set(made)
    made, why = markets.goods_at(place, {"species": {"wheat": .8, "goat": .7}, "sea": {"cod": .9},
                                       "minerals": [{"mineral": "iron", "grade": "rich"}]})
    assert {"grain", "wool", "livestock", "dairy", "hides", "iron", "fish"} <= set(made)
    assert why["grain"]["method"] == why["fish"]["method"] == "habitat_potential"
    assert "deposit" in why["iron"]
    legacy, _ = markets.goods_at(place, {}, species_known=False, deposits_known=False, sea_known=False)
    assert {"grain", "wool", "livestock", "iron", "fish"} <= set(legacy)


def test_timber_supports_charcoal_and_removing_it_recalculates_the_chain():
    from tests.test_economic_facts import market
    lore = {"markets": [market("C1", {"timber": 3, "iron": 1, "potash": 1}, {})]}
    markets.apply(lore, {})
    assert {"charcoal", "steel", "cellulose", "paper"} <= lore["markets"][0]["supply"].keys()
    markets.apply(lore, {"edits": {"market_C1": {"removed": ["timber"]}}})
    assert not {"charcoal", "steel", "paper", "cellulose"} & lore["markets"][0]["supply"].keys()


def test_radius_change_invalidates_picker_and_agrees_with_the_drawn_field(tmp_path):
    from world.dynamic_map_fields import _resampled_fields
    f = fields((90, 180))
    f["temp_annual"][:] = 25
    f["temp_warmest"][:] = 30
    f["temp_coldest"][:] = 20
    f["precip_annual"][:] = 100
    f["is_river"][:, 0] = True
    f["discharge_min_m3s"][:, 0] = 1e6
    path = tmp_path / "world_data.npz"
    np.savez(path, **f)
    readings = []
    for radius in (800., 6400.):
        (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": radius}))
        readings.append(sr.world_summary(str(tmp_path))["rice"]["thrives"])
        with np.load(path) as data:
            rendered = _resampled_fields(data, "species_ranges", 1, str(tmp_path), "suitability", species_key="rice")
        expected = sr.Habitat(f, radius_km=radius).suitability(sr.species_by_id("rice"))
        np.testing.assert_allclose(rendered["species_suitability"], expected)
    assert readings[0] > readings[1]


def test_source_replacement_with_preserved_mtime_invalidates_habitat_reads(tmp_path):
    path = tmp_path / "world_data.npz"
    f = fields()
    np.savez(path, **f)
    before = sr.world_summary(str(tmp_path))
    stamp = path.stat()
    f["temp_annual"][:] = 100
    np.savez(path, **f)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    after = sr.world_summary(str(tmp_path))
    assert before["wheat"]["thrives"] > 0 and after["wheat"]["thrives"] == 0
