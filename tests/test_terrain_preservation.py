"""Saved elevations remain fixed before downstream flow and erosion decisions."""
from dataclasses import replace
import json
import numpy as np
import pytest
from world.override import apply_elevation_nudges, validate_sculpt_protection
from world.terrain_protection import TerrainProtection
from world.glaciation import Glaciation
from world.hydrology import Hydrology
from tests.test_glaciation import synthetic_glacial_world
from tests.test_sculpt_preview import _world, _fingerprints
from world.sculpt_preview import calculate_delta


def preserve(lat=0, lon=0):
    return dict(mode='protect', protection_scope='terrain', lat=lat, lon=lon,
                radius_km=800)


def test_preservation_overrides_even_earlier_brushes_and_new_base():
    grid, cfg, saved, land, climate, tectonics = synthetic_glacial_world()
    op = preserve()
    constraint = TerrainProtection.from_elevation(grid, saved, [op])
    brush = dict(mode='delta', lat=0, lon=0, radius_km=800, delta_m=2500)
    changed_base = saved + 1000
    out = apply_elevation_nudges(grid, changed_base, [brush, op], constraint)
    np.testing.assert_array_equal(out[constraint.mask], saved[constraint.mask])
    assert np.any(out[~constraint.mask] != saved[~constraint.mask])
    preview = apply_elevation_nudges(grid, saved, [brush, op])
    np.testing.assert_array_equal(preview[constraint.mask], saved[constraint.mask])
    assert TerrainProtection.from_elevation(grid, saved, [{**op, 'enabled': False}]) is None


def test_glacial_erosion_and_deposition_are_suppressed_before_summary():
    args = synthetic_glacial_world()
    grid, cfg, saved, land, climate, tectonics = args
    baseline = Glaciation(*args).run()
    row, col = np.unravel_index(np.argmax(baseline.erosion_m), saved.shape)
    assert baseline.erosion_m[row, col] > 0
    constraint = TerrainProtection.from_elevation(grid, saved,
        [preserve(float(grid.lat_deg[row]), float(grid.lon_deg[col]))])
    result = Glaciation(*args, terrain_protection=constraint).run()
    np.testing.assert_array_equal(result.elevation[constraint.mask], saved[constraint.mask])
    assert not result.erosion_m[constraint.mask].any()
    assert not result.deposition_m[constraint.mask].any()
    np.testing.assert_array_equal(result.elevation[~constraint.mask], baseline.elevation[~constraint.mask])


def test_each_erosion_pass_preserves_terrain_and_final_flow_matches_surface():
    grid, cfg, saved, land, climate, tectonics = synthetic_glacial_world(60, 30)
    constraint = TerrainProtection.from_elevation(grid, saved, [preserve()])
    hyd = Hydrology(grid, cfg, saved, land, climate.precip_annual,
                    climate.temp_annual, terrain_protection=constraint)
    hyd.run(erosion_passes=3)
    np.testing.assert_array_equal(hyd.elev[constraint.mask], saved[constraint.mask])
    assert np.any(hyd.elev[~constraint.mask] != saved[~constraint.mask])
    check = Hydrology(grid, cfg, hyd.elev, land, climate.precip_annual, climate.temp_annual)
    check.fill_depressions(); check.flow_directions(); check.accumulate()
    np.testing.assert_array_equal(check.max_slope, hyd.max_slope)
    np.testing.assert_array_equal(check.drainage_km2, hyd.drainage_km2)


def test_saved_baseline_loading_preview_and_fail_closed(tmp_path):
    world = _world(tmp_path)
    operations = [dict(mode='delta', lat=0, lon=0, radius_km=800, delta_m=1000), preserve()]
    before = _fingerprints(world)
    grid, saved, delta = calculate_delta(str(world), operations)
    constraint = TerrainProtection.from_world(grid, str(world), operations)
    assert constraint.mask.any()
    assert not delta[constraint.mask].any()
    assert _fingerprints(world) == before
    with pytest.raises(ValueError, match='scope'):
        validate_sculpt_protection({**preserve(), 'protection_scope': 'everything'})
    np.savez(world/'world_data.npz', elevation=np.zeros((2, 3)))
    with pytest.raises(ValueError, match='resolution'):
        TerrainProtection.from_world(grid, str(world), operations)
    (world/'world_data.npz').unlink()
    with pytest.raises(ValueError, match='saved numerical'):
        TerrainProtection.from_world(grid, str(world), operations)


def test_snapshot_survives_revision_restore_and_backup(tmp_path):
    import zipfile
    from world.manifest import record_revision, restore_revision_files
    from world.project_backup import export_project_backup
    world = _world(tmp_path)
    (world/'world_summary.json').write_text('{}')
    grid, original, _ = calculate_delta(str(world), [])
    op = preserve()
    constraint = TerrainProtection.from_world(grid, str(world), [op])
    constraint.save(str(world), grid)
    first = record_revision(str(world), kind='sculpt', label='Preserved heights')
    altered = original + 777
    np.savez_compressed(world/'world_data.npz', elevation=altered)
    constraint.values += 777
    constraint.save(str(world), grid)
    record_revision(str(world), kind='sculpt', label='Later heights')
    restore_revision_files(str(world), first['id'])
    restored = TerrainProtection.from_world(grid, str(world), [op])
    np.testing.assert_array_equal(restored.values, original[restored.mask])
    backup = export_project_backup(str(world))
    with zipfile.ZipFile(backup) as archive:
        assert any(name.endswith('/terrain_preservation.npz') or name == 'terrain_preservation.npz'
                   for name in archive.namelist())
    # Newly covered terrain takes its current saved height; existing coverage
    # keeps the captured height rather than adopting the altered archive.
    expanded = TerrainProtection.from_world(grid, str(world), [op, preserve(lon=12)])
    dense = expanded.restore(altered.copy())
    np.testing.assert_array_equal(dense[restored.mask], original[restored.mask])
    added = expanded.mask & ~restored.mask
    assert added.any()
    np.testing.assert_array_equal(dense[added], altered[added])
