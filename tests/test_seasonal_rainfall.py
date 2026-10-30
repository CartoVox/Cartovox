"""Annual rain must not depend on the arbitrary magnitude of solver samples."""
import numpy as np
import pytest

from world.seasonal_rainfall import precip_rates, season_weights


@pytest.mark.parametrize("magnitude", [1e-320, 1e-12, 1., 1e300])
def test_relative_units_preserve_annual_total_and_season_pattern(magnitude):
    raw = np.array([1., 3., 2., 4.])[:, None, None] * magnitude
    annual = np.full((2, 3), 1000.)
    raw = np.broadcast_to(raw, (4, 2, 3))
    weights = np.array([2., 1., 1., 1.])
    rates = precip_rates(raw, annual, weights)
    np.testing.assert_allclose(rates[:, 0, 0], np.array([1., 3., 2., 4.]) * 1000 / 2.2,
                               rtol=1e-12)
    np.testing.assert_allclose(np.tensordot(weights / 5, rates, axes=(0, 0)), annual,
                               rtol=1e-14)
    np.testing.assert_array_equal(weights, [2., 1., 1., 1.])


@pytest.mark.parametrize("shape", [(), (3,), (2, 3)])
def test_grid_and_point_readings_obey_same_budget(shape):
    annual = np.full(shape, 750.)
    np.testing.assert_allclose(precip_rates(np.ones((4,) + shape), annual), 750.)


def test_dry_cells_are_zero_but_wet_cells_without_samples_are_not_invented():
    np.testing.assert_array_equal(precip_rates(np.zeros((4, 2)), np.zeros(2)), 0.)
    with pytest.raises(ValueError, match="no rainfall pattern at 1 cell"):
        precip_rates(np.zeros((4, 2)), np.array([0., 1000.]))
    with pytest.raises(ValueError, match="no rainfall pattern"):
        precip_rates(np.array([1., 0., 0., 0.]), np.array(1000.), [0., 1., 1., 1.])


@pytest.mark.parametrize("bad", [[0.] * 4, [1., -1., 1., 1.], [1., 1.],
                                [np.nan, 1., 1., 1.], [np.inf] * 4])
def test_invalid_durations_are_not_replaced_with_equal_seasons(bad):
    with pytest.raises(ValueError, match="durations"):
        precip_rates(np.ones((4, 2)), np.ones(2), bad)


def test_large_duration_units_do_not_overflow():
    np.testing.assert_allclose(season_weights(np.array([1., 2., 3., 4.]) * 1e307),
                               [.1, .2, .3, .4])


def test_invalid_samples_and_unrepresentable_rates_fail_explicitly():
    with pytest.raises(ValueError, match="shape"):
        precip_rates(np.ones((3, 2)), np.ones(2))
    with pytest.raises(ValueError, match="finite"):
        precip_rates(np.full((4, 2), np.nan), np.ones(2))
    with pytest.raises(ValueError, match="finite"):
        precip_rates(np.array([1., 0., 0., 0.]), np.array(1e308))


@pytest.mark.parametrize("bad", [np.ones((4, 2), complex), np.ones((4, 2), bool),
                                np.full((4, 2), "1")])
def test_non_numeric_or_complex_rain_is_not_silently_coerced(bad):
    with pytest.raises(ValueError, match="real numeric"):
        precip_rates(bad, np.ones(2))


def test_decision_and_hazard_readers_use_identical_weighted_rates(monkeypatch):
    from world import decision_maps, hazard_maps, koppen
    weights = np.array([2., 1., 1., 1.])
    monkeypatch.setattr(koppen, "_season_weights", lambda _: weights)
    raw = np.array([1., 3., 2., 4.])[:, None, None] * 1e-12
    annual = np.full((1, 1), 1000.)
    fields = {"precip_annual": annual}
    for i, season in enumerate(decision_maps.SEASONS):
        fields[f"season_{season}_precip_raw"] = raw[i]
        fields[f"season_{season}_temperature"] = np.full((1, 1), 20.)
    _, hazard, normalized = hazard_maps._season_rates(fields, "unused", (1, 1))
    decision = decision_maps.seasonal_precip_rates(raw, annual, weights)
    np.testing.assert_allclose(hazard, decision, rtol=1e-14)
    np.testing.assert_allclose(np.tensordot(normalized, hazard, axes=(0, 0)), annual)


def test_koppen_does_not_turn_tiny_uniform_wet_samples_into_dry_season():
    from world.koppen import classify_arrays, KOPPEN_INDEX
    one = np.ones((1, 1))
    result = classify_arrays(land=one.astype(bool), temp_annual=one * 25,
        temp_warmest=one * 28, temp_coldest=one * 22, precip_annual=one * 1800,
        aridity=one * 2, seasonal_temperature=np.ones((4, 1, 1)) * 25,
        seasonal_precip_raw=np.ones((4, 1, 1)) * 1e-12, season_weights=None)
    assert result.item() == KOPPEN_INDEX["Af"]


def test_history_capacity_and_identity_follow_rainfall_recipe(monkeypatch):
    from tests.test_history_capacity import agrarian_world
    from world import history_capacity
    from world.history_ground import fingerprint
    from world.decision_maps import SEASONS
    state = agrarian_world()
    expected, _ = history_capacity.food_density(state["arrays"], 3200.)
    for season in SEASONS:
        state["arrays"][f"season_{season}_precip_raw"] *= 1e-12
    actual, evidence = history_capacity.food_density(state["arrays"], 3200.)
    np.testing.assert_allclose(actual, expected, rtol=1e-14)
    assert evidence["version"] == history_capacity.VERSION
    identity = fingerprint(state)
    monkeypatch.setattr(history_capacity, "VERSION", history_capacity.VERSION + 1)
    assert fingerprint(state) != identity


def test_rainfall_sampling_cannot_invent_zero_seasons_between_positive_samples(monkeypatch):
    from world import hazard_maps, koppen
    from world.decision_maps import SEASONS
    monkeypatch.setattr(koppen, "_season_weights", lambda _: np.full(4, .25))
    raw = np.tile([1., 1., 100., 1.], (4, 1))
    assert (koppen._resize_continuous(raw, (8, 8)) < 0).any()
    # An even year: the seasons' temperatures take the annual mean's detail.
    fields = {"precip_annual": np.full((8, 8), 1000.), "temp_annual": np.full((8, 8), 20.)}
    for s in SEASONS:
        fields[f"season_{s}_temperature"] = np.full((4, 4), 20.)
        fields[f"season_{s}_precip_raw"] = raw
    _, rates, _ = hazard_maps._season_rates(fields, "unused", (8, 8))
    np.testing.assert_allclose(rates, 1000., rtol=1e-14)


def test_continent_and_region_climate_carries_a_desert_cells_rain_beside_a_wet_one():
    """Continent and region maps read the world's half-resolution rain frames
    onto its land grid. A bicubic resize dips below zero in every season on
    a desert beside a wet belt, leaving positive annual rain with no seasons
    to carry it ("Build the region" failed on 4 of 21 Sketch hosts)."""
    from world.continent_climate import SEASONS, world_aids
    half = np.full((8, 16), 0.002)
    half[:, 6:8] = 1.0
    shape = (16, 32)
    weights = np.array([2., 1., 1., 1.])
    fields = {"temp_annual": np.full(shape, 15., dtype=np.float32),
              "precip_annual": np.full(shape, 50., dtype=np.float32)}
    for k, season in enumerate(SEASONS):
        fields[f"season_{season}_temperature"] = np.full((8, 16), 5. + 5 * k, np.float16)
        fields[f"season_{season}_precip_raw"] = (half * (1 + k)).astype(np.float16)
    from world.koppen import _resize_continuous
    bicubic = np.stack([_resize_continuous(fields[f"season_{s}_precip_raw"].astype(float), shape)
                        for s in SEASONS])
    assert (bicubic.max(axis=0) <= 0).any()

    aids = world_aids(fields, weights)
    rain = np.stack([aids[f"_season_{s}_precip"].astype(float) for s in SEASONS])
    assert (rain > 0).all()
    np.testing.assert_allclose(np.tensordot(weights / 5, rain, axes=(0, 0)),
                               fields["precip_annual"], rtol=1e-6)


def test_climate_lab_preserves_tiny_sample_annual_total(tmp_path):
    from tests.test_dynamic_maps import _saved_world
    from tests.test_seasonal_reader_guards import rewrite
    from world import climate_lab, koppen
    _saved_world(str(tmp_path))
    for s in koppen.SEASONS:
        rewrite(tmp_path, f"season_{s}_precip_raw", np.full((6, 12), 1e-12))
    rewrite(tmp_path, "precip_annual", np.full((12, 24), 1000.))
    with np.load(tmp_path / "world_data.npz") as data:
        rates, _, annual = climate_lab._seasonal_rain_rates(str(tmp_path), data, koppen.SEASONS)
    np.testing.assert_allclose(list(rates.values()), 1000., rtol=1e-14)
    np.testing.assert_array_equal(annual, 1000.)


@pytest.mark.parametrize("view", ["koppen", "snow_depth", "snow_season", "monsoon",
                                  "storm_climate", "agricultural_calendar"])
def test_rainfall_recipe_changes_invalidate_both_render_cache_keys(tmp_path, monkeypatch, view):
    from tests.test_dynamic_maps import _saved_world
    from world import upsample
    from world.render_cache import view_revision
    _saved_world(str(tmp_path))
    prior_versions = dict(koppen=0, snow_depth=1, snow_season=1, monsoon=2,
                          storm_climate=1, agricultural_calendar=3)
    before = upsample.scaled_source_cache_key(str(tmp_path), view, 2)
    revision = view_revision(str(tmp_path), view)
    changed = dict(upsample.SCALED_VIEW_REGISTRY)
    changed[view] = {**changed[view], "recipe_version": prior_versions[view]}
    monkeypatch.setattr(upsample, "SCALED_VIEW_REGISTRY", changed)
    assert upsample.scaled_source_cache_key(str(tmp_path), view, 2) != before
    assert view_revision(str(tmp_path), view) != revision
