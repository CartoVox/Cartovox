"""The terrain handoff keeps native heights and categorical coast separate."""
import hashlib
import io
import json
import zipfile
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from world import terrain_kit
from studio_routes.world_exports import dispatch_world_export_route
from studio_routes.parsers import FileResponse


def saved(tmp_path, **extra):
    root = tmp_path / 'world_kit'
    root.mkdir()
    elevation = np.linspace(-5000, 2300, 200, dtype=np.float32).reshape(10, 20)
    land = elevation > 0
    land[2, 4] = True  # a below-datum inland basin: never infer ocean from height
    arrays = dict(elevation=elevation, land=land, biome_id=np.full(land.shape, 12, np.int16),
                  is_river=land & (np.indices(land.shape)[1] == 4), lake=np.zeros_like(land))
    arrays.update(extra)
    np.savez(root / 'world_data.npz', **arrays)
    (root / 'world.json').write_text(json.dumps({'id': root.name, 'active_revision': 'r1'}))
    (root / 'world_config.json').write_text(json.dumps({'radius_km': 6300, 'secret_path': '/private/user/file'}))
    (root / 'world_features.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {'type': 'River Reach'}, 'geometry': {'type': 'LineString', 'coordinates': [[0, 1], [2, 3]]}},
        {'type': 'Feature', 'properties': {'type': 'Capital City', 'name': 'private lore'}, 'geometry': None},
    ]}))
    return root, arrays


def test_kit_round_trip_has_native_heights_exact_coast_and_no_project_secrets(tmp_path):
    root, arrays = saved(tmp_path)
    before = (root / 'world_data.npz').read_bytes()
    path = terrain_kit.export(str(root))
    with zipfile.ZipFile(path) as bundle:
        assert bundle.testzip() is None
        assert np.array_equal(np.load(io.BytesIO(bundle.read('elevation_m.npy')), allow_pickle=False), arrays['elevation'])
        with Image.open(io.BytesIO(bundle.read('land_mask.png'))) as image:
            assert image.size == (20, 10)
            assert np.array_equal(np.asarray(image) > 0, arrays['land'])
            assert np.asarray(image)[2, 4] == 255
        with Image.open(io.BytesIO(bundle.read('heightmap_16bit.png'))) as image:
            scale = json.loads(image.text['cartovox:heightmap'])
            decoded = scale['low_m'] + np.asarray(image, float) * scale['metres_per_step']
            assert np.max(np.abs(decoded - arrays['elevation'])) <= scale['metres_per_step'] / 2 + 1e-8
            assert scale['ground'] == 'bed'
        metadata = json.loads(bundle.read('terrain_kit.json'))
        assert metadata['sea_level_m'] == 0 and metadata['source_revision'] == 'r1'
        assert metadata['radius_km'] == 6300
        assert metadata['heightmap_scale']['sea_level_grey'] != 32768
        assert 'climate_koppen.png' not in bundle.namelist()
        assert 'natural_colour.png' in bundle.namelist()
        water = json.loads(bundle.read('water_features.geojson'))
        assert len(water['features']) == 1
        for name, record in metadata['files'].items():
            assert record['sha256'] == hashlib.sha256(bundle.read(name)).hexdigest()
        assert b'/private/user/file' not in bundle.read('terrain_kit.json')
        assert b'private lore' not in bundle.read('water_features.geojson')
    assert (root / 'world_data.npz').read_bytes() == before
    assert terrain_kit.export(str(root)) != path


def test_optional_missing_fields_are_explained(tmp_path):
    root, arrays = saved(tmp_path)
    np.savez(root / 'world_data.npz', elevation=arrays['elevation'], land=arrays['land'])
    (root / 'world_features.geojson').unlink()
    with zipfile.ZipFile(terrain_kit.export(str(root))) as bundle:
        notes = json.loads(bundle.read('terrain_kit.json'))['notes']
        assert len(notes) == 5
        assert set(bundle.namelist()) == {'elevation_m.npy', 'heightmap_16bit.png', 'land_mask.png', 'terrain_kit.json', 'README.txt'}


def test_ground_under_ice_matches_lossless_grid(tmp_path):
    root, arrays = saved(tmp_path, ice_thickness_m=np.ones((10, 20)) * 400)
    with zipfile.ZipFile(terrain_kit.export(str(root))) as bundle:
        with Image.open(io.BytesIO(bundle.read('heightmap_16bit.png'))) as image:
            scale = json.loads(image.text['cartovox:heightmap'])
            assert scale['high_m'] == float(arrays['elevation'].max())
        assert 'rock under ice' in bundle.read('README.txt').decode()


def test_climate_picture_reuses_saved_classifier_with_a_categorical_legend(tmp_path):
    from world.koppen import KOPPEN_CLASSES, SEASONS, classify_saved_world
    shape = (10, 20)
    fields = {name: np.full(shape, value, np.float32) for name, value in (
        ('temp_annual', 18), ('temp_coldest', 8), ('temp_warmest', 27),
        ('precip_annual', 1000), ('aridity', 2))}
    for season in SEASONS:
        fields[f'season_{season}_temperature'] = np.full((5, 10), 18, np.float32)
        fields[f'season_{season}_precip_raw'] = np.full((5, 10), 250, np.float32)
    root, arrays = saved(tmp_path, **fields)
    classes = classify_saved_world(str(root))
    with zipfile.ZipFile(terrain_kit.export(str(root))) as bundle:
        with Image.open(io.BytesIO(bundle.read('climate_koppen.png'))) as image:
            rgb = np.asarray(image)
        row, col = np.argwhere(arrays['land'])[0]
        assert tuple(rgb[row, col]) == KOPPEN_CLASSES[classes[row, col]][2]
        assert tuple(rgb[0, 0]) == (24, 52, 98)
        metadata = json.loads(bundle.read('terrain_kit.json'))
        assert len(metadata['climate_legend']) == len(KOPPEN_CLASSES)


@pytest.mark.parametrize('change', ['missing_land', 'wrong_shape', 'nan', 'bad_mask'])
def test_invalid_required_or_water_fields_are_refused(tmp_path, change):
    root, arrays = saved(tmp_path)
    if change == 'missing_land':
        arrays.pop('land')
    elif change == 'wrong_shape':
        arrays['land'] = np.ones((3, 4))
    elif change == 'nan':
        arrays['elevation'][0, 0] = np.nan
    else:
        arrays['is_river'] = np.ones((2, 4))
    np.savez(root / 'world_data.npz', **arrays)
    with pytest.raises(ValueError):
        terrain_kit.export(str(root))
    assert not (root / '.export-cache').exists()


def test_busy_or_changing_world_cannot_produce_mixed_revision_bundle(tmp_path):
    root, _ = saved(tmp_path)
    with patch('world.jobs.REGISTRY.status_snapshot', return_value={'status': 'running'}):
        with pytest.raises(terrain_kit.NotReady, match='running job'):
            terrain_kit.export(str(root))
    original = terrain_kit._stamp
    calls = []
    def changed(folder):
        calls.append(True)
        return original(folder) + (('changed',),) if len(calls) > 1 else original(folder)
    with patch.object(terrain_kit, '_stamp', side_effect=changed):
        with pytest.raises(terrain_kit.NotReady, match='changed during export'):
            terrain_kit.export(str(root))
    assert not list(root.glob('.export-cache/*.zip'))


def test_incomplete_real_manifest_blocks_export(tmp_path):
    root, _ = saved(tmp_path)
    (root / 'world.json').write_text(json.dumps({'id': root.name, 'project_status': 'running'}))
    with pytest.raises(terrain_kit.NotReady, match='Finish saving'):
        terrain_kit.export(str(root))


def test_legacy_nonzero_sea_datum_is_never_silently_relabelled(tmp_path):
    root, _ = saved(tmp_path)
    (root / 'world_config.json').write_text(json.dumps({'sea_level_m': 100}))
    before = (root / 'world_data.npz').read_bytes()
    with pytest.raises(ValueError, match='Update to this version'):
        terrain_kit.export(str(root))
    assert (root / 'world_data.npz').read_bytes() == before
    assert not (root / '.export-cache').exists()


def test_terrain_kit_route_returns_download_and_useful_errors(tmp_path):
    root, _ = saved(tmp_path)
    path = f'/api/worlds/{root.name}/export/terrain-kit'
    response = dispatch_world_export_route(path, query={}, worlds_root=str(tmp_path))
    assert isinstance(response, FileResponse)
    assert response.download_name == 'world_kit_terrain_kit.zip'
    assert response.content_type == 'application/zip'
    assert response.remove_after is True
    with patch('world.jobs.REGISTRY.status_snapshot', return_value={'status': 'queued'}):
        response = dispatch_world_export_route(path, query={}, worlds_root=str(tmp_path))
        assert response.status == 409
    (root / 'world_data.npz').unlink()
    response = dispatch_world_export_route(path, query={}, worlds_root=str(tmp_path))
    assert response.status == 404


def test_source_symlinks_are_not_followed(tmp_path):
    root, _ = saved(tmp_path)
    source = root / 'world_config.json'
    external = tmp_path / 'outside.json'
    source.rename(external)
    source.symlink_to(external)
    with pytest.raises(ValueError, match='inside this world'):
        terrain_kit.export(str(root))
