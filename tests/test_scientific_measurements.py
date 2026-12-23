"""Scientific download summaries agree with spherical world measurements."""
import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from world.measurements import area_mean
from world.scientific_export import build_data_dictionary, export_scientific_bundle, _save_numeric_tiff
from world.sphere import Grid


def test_polar_values_are_area_weighted_like_other_world_readers():
    grid = Grid(8, 4, 3200)
    field = np.array([[100] * 8, [0] * 8, [0] * 8, [100] * 8], dtype=float)
    summary = build_data_dictionary({'elevation': field}, radius_km=3200)['fields']['elevation']['summary']
    assert summary['mean'] == pytest.approx(area_mean(field, grid.cell_area_km2))
    assert summary['mean'] == pytest.approx(100 * (1-1/np.sqrt(2)))
    assert summary['mean'] != field.mean()
    assert summary['finite_area_fraction'] == 1
    assert 'no land-only mask' in summary['scope']


def test_empty_and_missing_readings_report_coverage_instead_of_zero():
    field = np.full((4, 8), np.nan)
    summary = build_data_dictionary({'elevation': field}, radius_km=3200)['fields']['elevation']['summary']
    assert summary['mean'] is None and summary['finite_cells'] == 0 and summary['missing_cells'] == 32
    field[0] = 12
    summary = build_data_dictionary({'elevation': field}, radius_km=3200)['fields']['elevation']['summary']
    assert summary['mean'] == pytest.approx(12)
    assert summary['finite_cells'] == 8 and summary['missing_cells'] == 24
    assert summary['finite_area_fraction'] == pytest.approx((1-1/np.sqrt(2))/2)


def test_categories_and_bearings_are_not_averaged_but_counts_are():
    field = np.tile([-1, 1, 2, 3], (4, 2))
    dictionary = build_data_dictionary({name: field for name in (
        'biome_id', 'realm', 'flow_receiver_a', 'flow_angle_rad', 'resource_diversity', 'stream_order')}, radius_km=3200)
    for name in ('biome_id', 'realm', 'flow_receiver_a', 'flow_angle_rad'):
        assert 'mean' not in dictionary['fields'][name]['summary']
    for name in ('resource_diversity', 'stream_order'):
        assert dictionary['fields'][name]['summary']['mean'] == pytest.approx(1.25)


@pytest.mark.parametrize('dtype', [bool, np.uint8])
def test_boolean_shares_distinguish_area_from_cell_counts(dtype):
    land = np.zeros((4, 8), dtype=dtype)
    land[0] = 1
    dictionary = build_data_dictionary({'land': land}, radius_km=3200)
    summary = dictionary['fields']['land']['summary']
    assert summary['true_cells'] == 8 and summary['false_cells'] == 24
    assert summary['true_area_fraction'] == pytest.approx((1-1/np.sqrt(2))/2)


@pytest.mark.parametrize('radius', [0, -1, float('nan'), float('inf')])
def test_export_cannot_report_an_invalid_planet_radius(radius):
    with pytest.raises(ValueError, match='radius'):
        build_data_dictionary({'elevation': np.zeros((4, 8))}, radius_km=radius)


def test_scientific_bundle_keeps_receiver_indices_exact_and_uses_the_same_summary(tmp_path):
    field = np.tile([2**24 + 1, 2**24 + 3], (4, 4)).astype(np.int64)
    elevation = np.tile(np.array([10, 20, 40, 80])[:, None], (1, 8)).astype(np.float32)
    np.savez(tmp_path/'world_data.npz', elevation=elevation, flow_receiver_a=field)
    (tmp_path/'world_config.json').write_text(json.dumps({'radius_km': 3200}))
    before = (tmp_path/'world_data.npz').read_bytes()
    with zipfile.ZipFile(export_scientific_bundle(str(tmp_path))) as bundle:
        saved = np.array(Image.open(io.BytesIO(bundle.read('rasters/flow_receiver_a.tif'))))
        assert np.array_equal(saved, field)
        dictionary = json.loads(bundle.read('data_dictionary.json'))
        assert dictionary['schema_version'] == 11
        assert dictionary['fields']['flow_receiver_a']['storage_dtype'] == 'int32'
        assert 'mean' not in dictionary['fields']['flow_receiver_a']['summary']
        assert dictionary['fields']['elevation']['summary']['mean'] == pytest.approx(
            area_mean(elevation, Grid(8, 4, 3200).cell_area_km2))
        assert bundle.read('native/world_data.npz') == before
    assert (tmp_path/'world_data.npz').read_bytes() == before


def test_tiff_identifiers_cannot_silently_overflow(tmp_path):
    with pytest.raises(ValueError, match='integer range'):
        _save_numeric_tiff(str(tmp_path/'index.tif'), 'flow_receiver_a', np.array([[2**32]], np.int64), 6100.0)


@pytest.mark.parametrize('value', [1.5, float('nan'), float('inf'), 1+2j])
def test_tiff_identifiers_cannot_silently_truncate_or_drop_invalid_data(tmp_path, value):
    with pytest.raises(ValueError, match='finite integers'):
        _save_numeric_tiff(str(tmp_path/'index.tif'), 'flow_receiver_a', np.array([[value]]), 6100.0)


def test_exported_current_rasters_keep_values_but_explain_relative_units(tmp_path):
    currents = np.tile(np.array([-.3, 0., .3, .4], np.float32), (4, 2))
    np.savez(tmp_path/'world_data.npz', current_u=currents, current_v=-currents)
    (tmp_path/'world_config.json').write_text(json.dumps({'radius_km': 3200}))
    before = (tmp_path/'world_data.npz').read_bytes()
    with zipfile.ZipFile(export_scientific_bundle(str(tmp_path))) as bundle:
        dictionary = json.loads(bundle.read('data_dictionary.json'))
        for name, expected in (('current_u', currents), ('current_v', -currents)):
            metadata = dictionary['fields'][name]
            assert metadata['units'] == 'relative vector'
            assert 'not calibrated' in metadata['basis']
            raster = np.asarray(Image.open(io.BytesIO(bundle.read(f'rasters/{name}.tif'))))
            np.testing.assert_array_equal(raster, expected)
        assert bundle.read('native/world_data.npz') == before
    assert (tmp_path/'world_data.npz').read_bytes() == before


def test_a_raster_carries_its_place_and_its_planet_in_its_own_tags(tmp_path):
    """GDAL and QGIS do not read a .prj beside a TIFF: the rasters opened with
    no coordinate system. Read back here by the import's own GeoTIFF reader."""
    from PIL import Image
    from world.crs import from_geokeys
    path = tmp_path / "elevation.tif"
    _save_numeric_tiff(str(path), "elevation", np.zeros((18, 36), np.float32), 6100.0)
    with Image.open(path) as image:
        tags = image.tag_v2
        assert tuple(tags[33550])[:2] == (10.0, 10.0) and tuple(tags[33922])[3:5] == (-180.0, 90.0)
        keys = tuple(tags[34735])
        assert keys[:4] == (1, 1, 0, (len(keys) - 4) // 4)
        assert tuple(tags[34736]) == (6100000.0, 6100000.0)
        system = from_geokeys(tags)
    assert (system.kind, system.a, system.f, system.name) == ("geographic", 6100000.0, 0.0, "Fantasy Planet")
