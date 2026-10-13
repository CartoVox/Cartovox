"""Two saved-world habitat envelopes compared without treating occurrences as data."""
import io
import numpy as np
import pytest
from PIL import Image
from test_species_ranges import _fields
from world import species_ranges as sr
from world.dynamic_maps import render_dynamic_map
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_map_fields import _resampled_fields
from world.map_key import describe


def test_difference_sign_shared_minimum_and_masks():
    fields = _fields()
    before = {key: value.copy() for key, value in fields.items()}
    habitat = sr.Habitat(fields)
    a = habitat.suitability(sr.species('coffee'))
    b = habitat.suitability(sr.species('reindeer'))
    out = sr.comparison_fields(fields, 'coffee', 'reindeer')
    reverse = sr.comparison_fields(fields, 'reindeer', 'coffee')
    np.testing.assert_allclose(out['species_difference'][habitat.land], (a-b)[habitat.land])
    np.testing.assert_allclose(out['species_overlap'][habitat.land], np.minimum(a,b)[habitat.land])
    np.testing.assert_allclose(out['species_difference'], -reverse['species_difference'], equal_nan=True)
    assert np.isnan(out['species_difference'][~habitat.land]).all()
    for key in fields:
        np.testing.assert_array_equal(fields[key], before[key])
    same = sr.comparison_fields(fields, 'coffee', 'coffee')
    assert np.all(same['species_difference'][habitat.land] == 0)
    np.testing.assert_allclose(same['species_overlap'][habitat.land], a[habitat.land])


def test_mixed_domains_have_no_comparable_cells():
    sea = next(row['id'] for row in sr.SPECIES if sr.is_sea_species(row))
    for value in sr.comparison_fields(_fields(), 'coffee', sea).values():
        assert np.isnan(value).all()


def test_render_parameters_cache_key_key_and_hover(tmp_path):
    path = tmp_path / 'world_data.npz'
    np.savez_compressed(path, **_fields())
    before = path.read_bytes()
    kwargs = dict(species='coffee', compare_species='reindeer')
    a = render_dynamic_map(str(tmp_path), 'species_ranges', variant='difference', **kwargs)
    b = render_dynamic_map(str(tmp_path), 'species_ranges', variant='difference',
                           species='reindeer', compare_species='coffee')
    assert a != b
    assert a == render_dynamic_map(str(tmp_path), 'species_ranges', variant='difference', **kwargs)
    assert Image.open(io.BytesIO(a)).size == (72,36)
    with pytest.raises(ValueError, match='second species'):
        render_dynamic_map(str(tmp_path), 'species_ranges', variant='difference')
    with pytest.raises(ValueError, match='compare_species must'):
        render_dynamic_map(str(tmp_path), 'species_ranges', compare_species='dragon')
    spec = dynamic_map_spec(str(tmp_path), 'species_ranges')
    key = describe(spec, 'Species', variant='difference', parameters=kwargs)
    assert key['choices'] == ['Species: Coffee', 'Compare with: Reindeer', 'Suitability difference']
    assert 'first minus second' in key['note'] and 'not observed' in key['note']
    reading = sr.envelope_reading(str(tmp_path), 0, 0, 'coffee', 'reindeer', 'difference')
    assert 'Coffee:' in reading['species']['line'] and 'first − second' in reading['species']['line']
    sea = next(row['id'] for row in sr.SPECIES if sr.is_sea_species(row))
    assert 'incomparable' in sr.envelope_reading(str(tmp_path), 0, 0, 'coffee', sea, 'overlap')['species']['line']
    with np.load(path) as data:
        dense = _resampled_fields(data, 'species_ranges', 3, str(tmp_path), 'overlap',
                                  species_key='coffee', compare_species_key='reindeer')
    assert dense['species_overlap'].shape == (108,216)
    assert path.read_bytes() == before


def test_lake_surfaces_and_missing_marine_data_are_not_zero_overlap(tmp_path):
    fields = _fields()
    fields['lake'][0,0] = True
    fields['ice_fraction'] = np.zeros(fields['land'].shape, np.float32)
    marine = sr.comparison_fields(fields, 'cod', 'cod')
    assert np.isnan(marine['species_overlap'][0,0])
    assert np.isfinite(marine['species_overlap'][0,1])
    del fields['ice_fraction']
    assert np.isnan(sr.comparison_fields(fields, 'cod', 'cod')['species_overlap']).all()
    np.savez_compressed(tmp_path / 'world_data.npz', **fields)
    assert 'unavailable' in sr.envelope_reading(str(tmp_path), 89, -175, 'cod', 'cod', 'overlap')['species']['line']
    key = describe(dynamic_map_spec(str(tmp_path), 'species_ranges'), 'Species', variant='overlap',
                   parameters={'species': 'cod', 'compare_species': 'cod'})
    assert 'inputs are unavailable' in key['note'] and 'Lake surfaces' in key['note']


def test_hover_cache_guards_source_world_and_both_selections(tmp_path):
    one, two = tmp_path/'one', tmp_path/'two'
    one.mkdir(); two.mkdir()
    fields = _fields()
    np.savez_compressed(one/'world_data.npz', **fields)
    altered = {key: value.copy() for key,value in fields.items()}
    altered['temp_annual'][:] = -50
    np.savez_compressed(two/'world_data.npz', **altered)
    a = sr.envelope_reading(str(one), 0, 0, 'coffee', 'reindeer', 'difference')
    b = sr.envelope_reading(str(one), 0, 0, 'coffee', 'tea', 'difference')
    c = sr.envelope_reading(str(two), 0, 0, 'coffee', 'tea', 'difference')
    assert 'Reindeer:' in a['species']['line'] and 'Tea:' in b['species']['line']
    assert b != c
    np.savez_compressed(one/'world_data.npz', **altered)
    assert sr.envelope_reading(str(one), 0, 0, 'coffee', 'tea', 'difference') == c
