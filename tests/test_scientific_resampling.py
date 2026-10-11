"""Drawing density must not invent values, classes or known ground."""
import numpy as np
import pytest
from world.upsample import upsample_scientific, upsample_categorical, SCALED_VIEW_REGISTRY
from world.dynamic_map_fields import _resampled_fields
from world.dynamic_map_types import _FieldBundle, _REQUIRED_FIELDS


@pytest.mark.parametrize('scale', [1, 2, 3, 4])
def test_scalar_steps_are_bounded_and_unknown_footprints_stay_unknown(scale):
    native = np.tile([0., 0., 1., 1., np.nan, np.nan, 1., 0.], (4, 1))
    result = upsample_scientific(native, scale)
    assert np.nanmin(result) >= 0 and np.nanmax(result) <= 1
    np.testing.assert_array_equal(np.isfinite(result), upsample_categorical(np.isfinite(native), scale))
    if scale == 1:
        np.testing.assert_array_equal(result, native)
    else:
        assert ((result > 0) & (result < 1)).any()


@pytest.mark.parametrize('shape', [(1, 1), (1, 3), (4, 8)])
def test_missing_samples_do_not_dilute_a_constant_and_all_missing_is_not_zero(shape):
    source = np.full(shape, .8)
    if source.size > 1:
        source.flat[0] = np.nan
    result = upsample_scientific(source, 4)
    np.testing.assert_allclose(result[np.isfinite(result)], .8, atol=1e-8)
    assert np.isnan(upsample_scientific(np.full(shape, np.nan), 4)).all()
    np.testing.assert_array_equal(upsample_scientific(np.zeros(shape), 4), 0.)


def test_domain_mask_excludes_other_surface_and_preserves_native_shape():
    land = np.zeros((4, 8), bool);land[:, 3:6] = True
    values = np.where(land, .8, 0.)
    values[1, 4] = np.nan
    result = upsample_scientific(values, 4, valid=land)
    known = land & np.isfinite(values)
    np.testing.assert_array_equal(np.isfinite(result), upsample_categorical(known, 4))
    np.testing.assert_allclose(result[np.isfinite(result)], .8, atol=1e-8)
    with pytest.raises(ValueError, match='domain'):
        upsample_scientific(values, 4, valid=np.zeros((1, 1)))


def test_longitude_wraps_but_poles_do_not_join_and_native_input_is_unchanged():
    field = np.zeros((8, 16));field[:, 0] = 1.;field[-1, 8] = 1.
    before = field.copy(); result = upsample_scientific(field, 4)
    assert result[12, -1] > 0
    assert result[0, 8*4] == 0
    np.testing.assert_array_equal(field, before)
    np.testing.assert_allclose(upsample_scientific(np.roll(field, 3, 1), 4), np.roll(result, 12, 1))


def test_scientific_land_and_water_footprints_are_never_inferred_from_height():
    land = np.zeros((4, 8), bool);land[:, 2:6] = True
    river = np.eye(4, 8, dtype=bool);lake = np.fliplr(river)
    fields = _FieldBundle(dict(elevation=np.full(land.shape, -10.), land=land,
        soil_id=np.ones(land.shape, np.int16), is_river=river, lake=lake))
    for scale in (1, 2, 4):
        out = _resampled_fields(fields, 'soils', scale)
        for key in ('land', 'lake', 'is_river'):
            np.testing.assert_array_equal(out[key], upsample_categorical(fields[key], scale))


@pytest.mark.parametrize('delta', [-100, 0, 100])
def test_scenario_classification_uses_native_terrain_at_every_density(delta):
    from world.sea_level_scenario import scenario_fields
    elevation = np.tile([-200., -40., 10., 300.], (2, 1))
    land = np.tile([False, False, True, True], (2, 1))
    fields = _FieldBundle(dict(elevation=elevation, land=land))
    expected = scenario_fields(elevation, land, delta)
    for scale in (1, 2, 4):
        out = _resampled_fields(fields, 'sea_level_scenario', scale,
            variant_key='scenario_coastline', sea_level_delta_key=str(delta))
        np.testing.assert_array_equal(out['sea_level_surface_state'], upsample_categorical(expected['sea_level_surface_state'], scale))
        np.testing.assert_array_equal(out['land'], upsample_categorical(expected['scenario_land'], scale))


@pytest.mark.parametrize('view,key', [('precipitation', 'precip_annual'),
    ('domestication', 'farming_potential'), ('resources', 'resource_iron')])
def test_threshold_or_resource_winner_inputs_are_not_reclassified_at_high_density(view, key):
    land = np.ones((4, 8), bool)
    fields = {name:np.ones(land.shape) for name in _REQUIRED_FIELDS[view]}
    fields.update(elevation=np.ones(land.shape), land=land)
    fields[key] = np.tile([0., 0., 0., 1., 1., 1., 1., 0.], (4, 1))
    out = _resampled_fields(_FieldBundle(fields), view, 4)
    np.testing.assert_array_equal(out[key], upsample_categorical(fields[key], 4))


@pytest.mark.parametrize('computed', ['environment', 'hazard', 'karst', 'species_ranges',
    'biodiversity', 'uv_exposure', 'water_security', 'agricultural_calendar',
    'floodplain_exposure', 'maritime_accessibility', 'border_trade',
    'moisture_provenance', 'ridge_systems', 'fisheries'])
def test_all_computed_scalar_branches_preserve_known_samples_and_bounds(monkeypatch, tmp_path, computed):
    from world import environment_maps, hazard_maps, geosite_maps, species_ranges
    from world import biodiversity, uv_exposure, decision_maps, dynamic_map_fields
    view, spec = next((key, spec) for key, spec in SCALED_VIEW_REGISTRY.items()
        if spec.get('computed') == computed and (spec.get('variants') or computed == 'fisheries'))
    variant = (spec.get('variants') or [{}])[0]
    component = variant.get('field', spec['primary_field'])
    land = np.zeros((4, 8), bool);land[:, :4] = True
    fields = {name:np.ones(land.shape) for name in _REQUIRED_FIELDS[view]}
    fields.update(elevation=np.ones(land.shape), land=land)
    values = np.full(land.shape, .8);values[1, 2] = values[1, 6] = np.nan
    calculated = {component: values}
    monkeypatch.setattr(environment_maps, 'calculate', lambda *a, **kw: calculated)
    monkeypatch.setattr(hazard_maps, 'native_scalar', lambda *a, **kw: values)
    monkeypatch.setattr(geosite_maps, 'karst_native', lambda *a, **kw: calculated)
    monkeypatch.setattr(species_ranges, 'saved_fields', lambda *a, **kw: fields)
    monkeypatch.setattr(species_ranges, 'suitability_fields', lambda *a, **kw: calculated)
    monkeypatch.setattr(species_ranges, 'species', lambda *a, **kw: {})
    monkeypatch.setattr(species_ranges, 'is_sea_species', lambda *a: False)
    monkeypatch.setattr(biodiversity, 'biodiversity_saved_world', lambda *a: calculated)
    monkeypatch.setattr(uv_exposure, 'uv_saved_world', lambda *a: calculated)
    monkeypatch.setattr(decision_maps, 'calculate_derived_map_fields', lambda *a, **kw: calculated)
    monkeypatch.setattr(dynamic_map_fields, '_fisheries_native', lambda *a: values)
    scalar = (variant or spec).get('scalar', {})
    domain = land if scalar.get('mask_ocean') else ~land if scalar.get('mask_land') else np.ones_like(land)
    if computed in ('karst', 'species_ranges'):
        domain = land
    known = np.isfinite(values) & domain
    out = _resampled_fields(_FieldBundle(fields), view, 4, world_dir=str(tmp_path), variant_key=variant.get('key'))
    np.testing.assert_array_equal(np.isfinite(out[component]), upsample_categorical(known, 4))
    np.testing.assert_allclose(out[component][np.isfinite(out[component])], .8, atol=1e-8)
    np.testing.assert_array_equal(out['land'], upsample_categorical(land, 4))


def test_actual_soil_field_does_not_mix_ocean_zero_into_coastal_fertility():
    land = np.zeros((4, 8), bool);land[:, 2:6] = True
    fields = _FieldBundle(dict(elevation=np.where(land, 100, -100),land=land,
        soil_fertility=np.where(land, .8, 0.)))
    out = _resampled_fields(fields, 'soil_properties', 4, variant_key='fertility')
    np.testing.assert_allclose(out['soil_fertility'][out['land']], .8, atol=1e-8)
    assert np.isnan(out['soil_fertility'][~out['land']]).all()


def test_seasonal_range_interpolates_only_paired_native_observations():
    warm = np.tile([np.nan, 10., 100., 10.], (2, 1))
    cold = np.tile([100., 0., np.nan, 0.], (2, 1))
    fields = _FieldBundle(dict(elevation=np.ones(warm.shape),
        land=np.ones(warm.shape, bool), temp_warmest=warm, temp_coldest=cold))
    out = _resampled_fields(fields, 'seasonal_range', 4)['seasonal_range']
    np.testing.assert_array_equal(np.isfinite(out),
        upsample_categorical(np.isfinite(warm) & np.isfinite(cold), 4))
    np.testing.assert_allclose(out[np.isfinite(out)], 10.)


@pytest.mark.parametrize('magnitude', [1e-100, 1e100, 1e308])
def test_finite_native_magnitudes_survive_the_float32_drawing_backend(magnitude):
    values = np.tile([0., magnitude, magnitude, 0.], (2, 1))
    result = upsample_scientific(values, 4)
    assert np.isfinite(result).all()
    assert result.min() >= 0 and result.max() <= magnitude
    assert result.max() > .8 * magnitude


def test_scalar_painter_uses_the_native_legend_bounds(monkeypatch):
    from matplotlib import colormaps
    from world import map_appearance
    from world.dynamic_map_paint import _paint_scalar
    monkeypatch.setattr(map_appearance, 'grade_colors', lambda colors, style: colors)
    values = np.array([[10., 100.]])
    out = _paint_scalar(np.zeros((1, 2, 3)), _FieldBundle({'drainage_km2': values}),
        'drainage', np.ones(values.shape, bool), value_scale={'minimum': 1., 'maximum': 1000.})
    expected = colormaps['plasma'](np.array([[1/3, 2/3]]))[..., :3] * 255
    np.testing.assert_allclose(out, expected)


def test_missing_rainfall_is_not_painted_as_the_wettest_band():
    from world.dynamic_map_paint import _paint_precipitation
    from world.dynamic_map_controls import _precipitation_categories
    data = _FieldBundle({'precip_annual': np.array([[np.nan, 1e5]])})
    base = np.full((1, 2, 3), 127.)
    categories = _precipitation_categories()
    out = _paint_precipitation(base.copy(), data, categories,
                              {row['key'] for row in categories}, np.ones((1, 2), bool))
    np.testing.assert_array_equal(out[0, 0], base[0, 0])
    assert not np.array_equal(out[0, 1], base[0, 1])


def test_missing_resource_does_not_hide_another_known_prospect():
    from world.dynamic_map_paint import _paint_resources
    data = _FieldBundle({'resource_iron': np.array([[np.nan, np.nan]]),
                        'resource_copper': np.array([[.8, np.nan]])})
    base = np.full((1, 2, 3), 127.)
    categories = [{'key': 'iron', 'color': '#ff0000'}, {'key': 'copper', 'color': '#00ff00'}]
    out = _paint_resources(base.copy(), np.ones((1, 2)), data, categories,
                           {'iron', 'copper'}, np.ones((1, 2), bool))
    assert out[0, 0, 1] > out[0, 0, 0]
    np.testing.assert_array_equal(out[0, 1], base[0, 1])


def test_unknown_aquifer_measurements_keep_base_geography(monkeypatch):
    from world import dynamic_map_paint as paint
    monkeypatch.setattr(paint, '_read_aquifers', lambda _: {'aquifers': [{}]})
    monkeypatch.setattr(paint, '_aquifer_status_key', lambda _: 'fresh')
    fields = _FieldBundle({'aquifer_id': np.zeros((2, 3), int),
        'depth_to_water_m': np.array([[np.nan, 20., 20.]] * 2),
        'aquifer_thickness_m': np.array([[100., np.nan, 100.]] * 2)})
    base = np.full((2, 3, 3), 127.)
    result = paint._paint_groundwater(base.copy(), np.ones((2, 3)), fields,
        [{'key': 'fresh', 'color': '#0055ff'}], {'fresh'},
        np.ones((2, 3), bool), 'unused', arid_support=False)
    assert np.isfinite(result).all()
    np.testing.assert_array_equal(result[:, :2], base[:, :2])
    assert not np.array_equal(result[:, 2], base[:, 2])


@pytest.mark.parametrize('source,target', [((3, 7), (8, 15)), ((6, 12), (12, 24)),
                                           ((5, 9), (5, 9)), ((4, 8), (11, 23))])
def test_a_place_reads_exactly_what_the_linear_grid_draws(source, target):
    """A town's season table reads one cell; the Agricultural calendar the
    whole grid. Both must be the same number, not nearly the same."""
    from world.grid_sampling import linear_at, linear_grid
    field = np.random.default_rng(11).normal(5.0, 40.0, source)
    rows, cols = np.indices(target).reshape(2, -1)
    np.testing.assert_array_equal(linear_at(field, target, rows, cols),
                                  linear_grid(field, target)[rows, cols])
    assert linear_at(field, target, 0, target[1] + 2) == linear_grid(field, target)[0, 2]
