"""Large edited-world rebuild maps retain the same validated round trip."""
import base64
import hashlib
import io
import json
import os
import zipfile

import numpy as np
import pytest

from world import import_limits, terrain_snapshot, world_reproduction
from test_terrain_snapshot import saved


def _world(root):
    heights, coast, _ = saved(root)
    for name in ('world_lore.json', 'world_summary.json', 'hydrology_graph.json'):
        (root / name).write_text(json.dumps({'authored': 'Silver Gate river treaty'}))
    return heights, coast


def test_import_allowance_only_grows_for_valid_bounded_rebuild_metadata(tmp_path):
    _world(tmp_path)
    payload = terrain_snapshot.capture(str(tmp_path), preserve_world=True)
    report = {'source_bytes': 100, 'rebuild_source_bytes': len(payload) + 100}
    assert import_limits.source_limit(report, 'world.NPZ', payload) == report['rebuild_source_bytes']
    assert import_limits.source_limit(report, 'picture.png', payload) == 100
    ordinary = io.BytesIO()
    np.savez_compressed(ordinary, elevation=np.ones((48, 96)))
    assert import_limits.source_limit(report, 'height.npz', ordinary.getvalue()) == 100
    assert import_limits.source_limit(report, 'fake.npz', b'x' * 200) == 100
    forged = io.BytesIO()
    with zipfile.ZipFile(forged, 'w') as archive:
        archive.writestr('cartovox_rebuild.npy', b'x' * (terrain_snapshot.MAX_METADATA + 65537))
    report['rebuild_source_bytes'] = len(forged.getvalue()) + 1
    assert import_limits.source_limit(report, 'forged.npz', forged.getvalue()) == 100


def test_inspection_and_generation_both_accept_the_rebuild_allowance(tmp_path, monkeypatch):
    from studio_routes.actions import post_import_workshop_inspect
    from studio_routes.jobs import _terrain_upload
    _world(tmp_path)
    payload = terrain_snapshot.capture(str(tmp_path), preserve_world=True)
    limits = {'source_bytes': 100, 'source_mb': 0, 'rebuild_source_bytes': len(payload) + 100}
    monkeypatch.setattr(import_limits, 'import_limit', lambda _: limits)
    data_url = 'data:application/octet-stream;base64,' + base64.b64encode(payload).decode()
    response = post_import_workshop_inspect(
        {'data_url': data_url, 'filename': 'world.npz'}, {}, {'worlds_root': lambda: str(tmp_path)})
    assert response.status == 200, response.body
    assert response.body['preserved_world'] is True
    prepared = _terrain_upload({'name': 'world.npz', 'data_url': data_url,
        'interpretation': {'confirmed': True, 'kind': 'elevation-metres', 'sea_level': 0,
                           'preserve_world': True}}, str(tmp_path))
    assert prepared['preparation']['world_reproduction']
    # The extension alone never grants a larger allowance to ordinary data.
    response = post_import_workshop_inspect(
        {'data_url': data_url, 'filename': 'fake.png'}, {}, {'worlds_root': lambda: str(tmp_path)})
    assert response.status == 400


def test_bundle_limits_still_reject_oversize_before_installing(tmp_path, monkeypatch):
    _world(tmp_path)
    payload = world_reproduction.pack(str(tmp_path))
    monkeypatch.setattr(world_reproduction, 'MAX_BUNDLE', len(payload) - 1)
    with pytest.raises(ValueError, match='exceeds'):
        world_reproduction.pack(str(tmp_path))
    with pytest.raises(ValueError, match='exceeds'):
        world_reproduction.unpack(payload)
    monkeypatch.setattr(world_reproduction, 'MAX_BUNDLE', 1024**3)
    monkeypatch.setattr(world_reproduction, 'MAX_EXPANDED', 1)
    with pytest.raises(ValueError, match='limit'):
        world_reproduction.pack(str(tmp_path))
    with pytest.raises(ValueError, match='inventory'):
        world_reproduction.unpack(payload)


def test_terrain_only_preservation_does_not_pack_the_world(tmp_path, monkeypatch):
    heights, coast = _world(tmp_path)
    def forbidden(_):
        raise AssertionError('Terrain-only preservation must not pack maps or lore')
    monkeypatch.setattr(world_reproduction, 'pack', forbidden)
    payload = terrain_snapshot.capture(str(tmp_path), preserve_world=False)
    terrain_snapshot.install(str(tmp_path), payload)
    assert not world_reproduction.enabled(str(tmp_path))
    with np.load(tmp_path / terrain_snapshot.FILENAME, allow_pickle=False) as fields:
        np.testing.assert_array_equal(fields['elevation'], heights)
        np.testing.assert_array_equal(fields['authored_land'], coast)


def test_streamed_world_records_accept_legacy_file_timestamps(tmp_path):
    _world(tmp_path)
    os.utime(tmp_path / 'world_data.npz', (0, 0))
    restored = world_reproduction.unpack(world_reproduction.pack(str(tmp_path)))
    assert restored['world_data.npz'] == (tmp_path / 'world_data.npz').read_bytes()


@pytest.mark.capacity
@pytest.mark.skipif(os.environ.get('CARTOVOX_LARGE_REBUILD_TEST') != '1',
                    reason='opt in to the real 257 MiB archive round trip')
def test_real_world_bundle_above_the_old_256_mib_limit_round_trips(tmp_path):
    from world.import_workshop import prepare_generation
    source = tmp_path / 'source'
    heights, coast = _world(source)
    # Opaque map bytes are preserved verbatim; no renderer runs in this capacity
    # test. A block larger than deflate's window remains incompressible on repeat.
    block = os.urandom(1024**2)
    expected = hashlib.sha256()
    with (source / '02_biomes.png').open('wb') as stream:
        for _ in range(257):
            stream.write(block)
            expected.update(block)
    payload = terrain_snapshot.capture(str(source), preserve_world=True)
    assert len(payload) > 256 * 1024**2
    report = {'source_bytes': 256 * 1024**2,
              'rebuild_source_bytes': import_limits.MAX_REBUILD_SOURCE_BYTES}
    limit = import_limits.source_limit(report, 'world.npz', payload)
    prepared = prepare_generation(payload, 'world.npz', sea_level=0, max_source_bytes=limit,
                                  preserve_world=True)
    target = tmp_path / 'restored'
    target.mkdir()
    world_reproduction.restore(str(target), prepared['world_reproduction'], terrain_filename='source.npz')
    with (target / '02_biomes.png').open('rb') as restored:
        assert hashlib.file_digest(restored, 'sha256').digest() == expected.digest()
    assert (target / 'overrides.json').read_bytes() == (source / 'overrides.json').read_bytes()
    assert (target / 'world_lore.json').read_bytes() == (source / 'world_lore.json').read_bytes()
    with np.load(target / 'world_data.npz', allow_pickle=False) as fields:
        np.testing.assert_array_equal(fields['elevation'], heights)
        np.testing.assert_array_equal(fields['land'], coast)
