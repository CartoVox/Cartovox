"""Saved finer water follows native feature anchors across world edits."""
import hashlib
import re
import shutil

import numpy as np
import pytest

from tests.test_continent_hydrology import _saved_world
from tests.test_region_maps import small_levels, _room  # noqa: F401
from world import continent_generation as cg, continents as cn
from world import region_generation as rg, region_maps as rm


def _archives(folder):
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(),
                                         p.stat().st_mtime_ns)
            for p in folder.rglob('*.npz')
            if 'inputs' not in p.parts and re.fullmatch(r'\d+-\d+', p.stem)}


@pytest.mark.parametrize('kind', ['continent', 'region'])
def test_a_distant_new_lake_keeps_saved_water_but_a_changed_local_anchor_refreshes_it(
        tmp_path, small_levels, kind):  # noqa: F811
    world, grid, arrays = _saved_world(tmp_path)
    anchor = 34 * grid.w + 5
    arrays['lake_id'][arrays['lake']] = anchor
    np.savez_compressed(world / 'world_data.npz', **arrays)
    if kind == 'continent':
        generate = lambda: cg.generate(str(world), 1, workers=1)
        folder = world / cn.CACHE_DIR
    else:
        extent = {'kind': 'centre', 'lat': 3.75, 'lon': -165., 'width': 140, 'height': 120}
        rid = rm.create_region(str(world), extent, 'Lake shore', room=_room())['id']
        generate = lambda: rg.generate(str(world), rid, 'standard', workers=1, room=_room())
        folder = world / 'regions' / rid / 'standard'
    generate()
    held = _archives(folder)
    assert held
    # Add a lake on the far side of the planet without renumbering this one.
    arrays['lake'][60, 70] = True
    arrays['lake_id'][60, 70] = 60 * grid.w + 70
    arrays['lake_depth_m'][60, 70] = 10.
    np.savez_compressed(world / 'world_data.npz', **arrays)
    cn._ANALYSES.clear()
    generate()
    assert _archives(folder) == held
    # A different anchor in the same footprint is a different identity, even
    # though geometry and grouping are unchanged. It cannot reuse the old ID.
    arrays['lake_id'][34, 5:7] = anchor + 1
    np.savez_compressed(world / 'world_data.npz', **arrays)
    cn._ANALYSES.clear()
    generate()
    refreshed = _archives(folder)
    assert refreshed != held
    lakes = []
    for name in refreshed:
        with np.load(folder / name) as data:
            if 'lake_id' in data:
                lakes.extend(np.unique(data['lake_id']).tolist())
    assert anchor not in lakes
    assert anchor + 1 in lakes
    if kind == 'region':
        fresh = tmp_path / 'fresh'
        shutil.copytree(world, fresh, ignore=shutil.ignore_patterns('standard'))
        rg.generate(str(fresh), rid, 'standard', workers=1, room=_room())
        other = fresh / folder.relative_to(world)
        for pattern in ('step-*/*.npz', 'step-*/water/*.npz', 'step-*/surface/*.npz'):
            paths = sorted(p.relative_to(folder) for p in folder.glob(pattern))
            assert paths and paths == sorted(p.relative_to(other) for p in other.glob(pattern))
            for path in paths:
                assert (folder / path).read_bytes() == (other / path).read_bytes(), path
        generate()
        assert _archives(folder) == refreshed
