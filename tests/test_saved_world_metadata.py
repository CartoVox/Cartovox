"""Shared metadata must preserve seed authority and invalidate derived views."""

import os

import numpy as np
import pytest

from world import koppen, sea_ice
from world.manager import saved_world_seed
from world.manifest import atomic_write_json


@pytest.mark.parametrize("manifest, config, expected", [
    ({"seed": 0}, {"seed": 991}, 0),
    ({"seed": "7"}, {"seed": 991}, 7),
    ({"seed": "bad"}, {"seed": 991}, None),
    ({"seed": None}, {"seed": 991}, 991),
    ({}, {"seed": 991}, 991),
    ({}, {"seed": "bad"}, None),
    ({}, [], None),
    ({}, None, None),
])
def test_saved_seed_prefers_manifest_without_guessing(tmp_path, manifest, config, expected):
    atomic_write_json(str(tmp_path / "world.json"), manifest)
    if config is not None:
        atomic_write_json(str(tmp_path / "world_config.json"), config)
    assert saved_world_seed(str(tmp_path)) == expected


@pytest.mark.parametrize("classifier", [koppen, sea_ice])
def test_saved_classifications_refresh_after_config_and_array_changes(tmp_path, classifier):
    shape = (2, 4)
    fields = {name: np.full(shape, 20.0) for name in koppen.REQUIRED_FIELDS}
    fields.update(land=np.zeros(shape, dtype=bool), ice_fraction=np.full(shape, 0.7),
                  aridity=np.full(shape, 2.0), precip_annual=np.full(shape, 1200.0))
    data = tmp_path / "world_data.npz"
    config = tmp_path / "world_config.json"
    np.savez(data, **fields)
    first = classifier.classify_saved_world(str(tmp_path))
    assert classifier.classify_saved_world(str(tmp_path)) is first

    config.write_text('{"seed":1}')
    created = classifier.classify_saved_world(str(tmp_path))
    assert created is not first
    previous = config.stat()
    config.write_text('{"seed":2}')  # Same length: nanosecond mtime must matter.
    os.utime(config, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000))
    updated = classifier.classify_saved_world(str(tmp_path))
    assert updated is not created

    previous = data.stat()
    fields["land"][:] = True
    np.savez(data, **fields)
    os.utime(data, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000))
    revised = classifier.classify_saved_world(str(tmp_path))
    assert not np.array_equal(revised, updated)
    config.unlink()
    assert classifier.classify_saved_world(str(tmp_path)) is not revised
