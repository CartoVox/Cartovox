"""A source height datum must not become a different climate/sculpt coastline."""
from dataclasses import replace, asdict
import hashlib

import numpy as np
import pytest

from world.config import CONFIG, load_saved_config, write_world_config
from world.sphere import Grid
from world.terrain_datum import generation_config, numeric_source_level
from world.terrain_import import import_heightfield


def source(tmp_path, offset, *, extension='.npy', complete=False):
    z = np.full((12, 24), -50., dtype=np.float64); z[3:9, 6:18] = 100.25
    path = tmp_path/('input'+extension)
    if extension == '.npz':
        coverage = np.ones(z.shape, bool)
        if complete:
            coverage[:, :4] = False; coverage[:, -4:] = False
        np.savez(path, elevation=z+offset, authored_land=z>0, coverage=coverage)
    else:
        np.save(path, z+offset)
    cfg = replace(CONFIG, width=24, height=12, terrain_heightmap_path=str(path),
        out_dir=str(tmp_path/'out'), terrain_ground='as_supplied',
        terrain_source_sea_level_m=offset, terrain_complete_world=complete)
    return cfg, z, path


@pytest.mark.parametrize('offset', [0., 1000., -1000., 1e9])
def test_numeric_offset_preserves_true_relief_land_and_source_bytes(tmp_path, offset):
    cfg,z,path = source(tmp_path,offset)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    result=import_heightfield(cfg,Grid(cfg.width,cfg.height,cfg.radius_km))
    np.testing.assert_array_equal(result.elevation,z)
    np.testing.assert_array_equal(result.land,z>0)
    assert result.report['mapping']['source_sea_level_m']==offset
    assert result.report['mapping']['sea_level_m']==0.
    assert result.report['mapping']['applied_vertical_offset_m']==-offset
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    assert hashlib.sha256((tmp_path/'out'/result.local_source).read_bytes()).hexdigest()==digest


@pytest.mark.parametrize('offset', [1000.,-1000.])
def test_source_datum_survives_save_and_reimport_without_double_translation(tmp_path,offset):
    cfg,z,_=source(tmp_path,offset)
    # Historical CLI field remains a fresh-build alias.
    cfg=replace(cfg,terrain_source_sea_level_m=0.,sea_level_m=offset)
    normalized=generation_config(cfg)
    assert cfg.sea_level_m==offset  # caller config is not mutated
    assert normalized.sea_level_m==0. and normalized.terrain_source_sea_level_m==offset
    first=import_heightfield(normalized,Grid(24,12,cfg.radius_km))
    saved=write_world_config(cfg.out_dir,normalized,terrain_heightmap_path=first.local_source)
    loaded,_=load_saved_config(saved)
    loaded=generation_config(loaded,saved_world=True)
    second=import_heightfield(loaded,Grid(24,12,cfg.radius_km))
    np.testing.assert_array_equal(second.elevation,first.elevation)
    np.testing.assert_array_equal(second.land,first.land)


def test_authored_mask_and_completion_blend_share_the_normalized_datum(tmp_path):
    cfg,z,_=source(tmp_path,1000.,extension='.npz',complete=True)
    g=Grid(24,12,cfg.radius_km)
    result=import_heightfield(cfg,g,reference_elevation=z)
    # The existing completion model shapes the exterior transition belt;
    # authored covered cells remain exact and an offset cannot change either.
    zero=tmp_path/'zero';zero.mkdir()
    zero_cfg,_,_=source(zero,0.,extension='.npz',complete=True)
    unshifted=import_heightfield(zero_cfg,g,reference_elevation=z)
    np.testing.assert_array_equal(result.elevation[result.coverage],z[result.coverage])
    np.testing.assert_array_equal(result.elevation,unshifted.elevation)
    np.testing.assert_array_equal(result.land,z>0)
    assert not result.coverage.all()


@pytest.mark.parametrize('bad', [np.nan,np.inf,-np.inf,None,True])
def test_invalid_datum_is_not_silently_applied(bad):
    with pytest.raises(ValueError,match='finite number'):
        generation_config(replace(CONFIG,terrain_heightmap_path='input.npy',terrain_source_sea_level_m=bad))


def test_conflicting_source_datums_need_an_unambiguous_value():
    with pytest.raises(ValueError,match='Conflicting'):
        numeric_source_level(replace(CONFIG,sea_level_m=1000.,terrain_source_sea_level_m=2000.))


@pytest.mark.parametrize('path', ['', 'input.png'])
def test_generated_or_image_worlds_do_not_silently_apply_numeric_source_offset(path):
    with pytest.raises(ValueError,match='only to numeric'):
        generation_config(replace(CONFIG,terrain_heightmap_path=path,sea_level_m=1000.))


def test_zero_datum_generated_config_is_unchanged():
    assert asdict(generation_config(CONFIG))==asdict(CONFIG)


@pytest.mark.parametrize('raw', [np.ones((12,24),dtype=complex)*(1+1j),np.full((12,24),1e39)])
def test_unsupported_numeric_range_or_complex_height_does_not_get_archived(tmp_path,raw):
    cfg,_,path=source(tmp_path,0.)
    np.save(path,raw)
    with pytest.raises(ValueError,match='finite'):
        import_heightfield(cfg,Grid(24,12,cfg.radius_km))
    assert not (tmp_path/'out').exists()


def test_old_config_load_is_read_only_and_rebuild_stops_before_cache_or_authored_mutation(tmp_path,monkeypatch):
    import world.override as override
    cfg,z,_=source(tmp_path,1000.)
    cfg=replace(cfg,sea_level_m=1000.,terrain_source_sea_level_m=0.)
    folder=tmp_path/'out'; folder.mkdir()
    write_world_config(str(folder),cfg)
    np.savez(folder/'world_data.npz',elevation=z+1000.,land=z>0)
    (folder/'overrides.json').write_text('{"elevation_nudges":[{"target_m":1100}]}')
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    loaded=override._resolved_config_for_world(str(folder),cfg.seed,'balanced')
    assert loaded.sea_level_m==1000.
    monkeypatch.setattr('world.upsample.invalidate_scaled_cache',lambda *_: pytest.fail('legacy guard must precede mutation'))
    monkeypatch.setattr('world.publication.begin',lambda *_: pytest.fail('legacy guard must precede publication'))
    with pytest.raises(ValueError,match='migration of its authored height targets'):
        override.resimulate_with_overrides('out',cfg.seed,'balanced',{},output_dir=str(folder),register=False)
    assert {p.name:p.read_bytes() for p in folder.iterdir()}==before
