"""Actual generation, metadata rename and repeat rebuild agree on world title."""
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from generate import build_world
from world.config import CONFIG
from world import manager, publication
from world.manifest import load_manifest, read_json, update_manifest
from world.lore_override import get_lore_overrides, save_lore_overrides
from world.override import resimulate_with_overrides


@pytest.mark.parametrize("height", [90, 91])
def test_canonical_and_legacy_library_names_survive_actual_rebuilds(tmp_path,monkeypatch,height):
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path))
    world=Path(manager.worlds_dir())/'world_named'
    cfg=replace(CONFIG,seed=7,width=180,height=height,out_dir=str(world),
        moisture_iterations=20,current_iterations=40,erosion_passes=1,
        n_cradles=4,n_secondary=6,n_towns=40)
    save_lore_overrides(str(world),{'renames':{'world':'First chosen name'}})
    build_world(cfg,atlas_enabled=False)
    assert 'First chosen name' in (world/'WORLDBOOK.md').read_text()
    # Complete real numerical outputs, not a mocked naming-stage call.
    with np.load(world/'world_data.npz') as d:physical={key:d[key].copy() for key in d.files}
    from world.climate import SEASONAL_FRAME_VERSION
    assert physical['seasonal_frame_version'].item() == SEASONAL_FRAME_VERSION
    result=manager.update_world(world.name,{'name':'The Silver Sea'})
    assert result['name']=='The Silver Sea' and not result.get('incomplete')
    resimulate_with_overrides(world.name,7,'balanced',{},name_continuity=True)
    assert_names(world,'The Silver Sea')
    with np.load(world/'world_data.npz') as d:
        assert set(d.files)==set(physical)
        for key in d.files:np.testing.assert_array_equal(d[key],physical[key],err_msg=key)
    # Simulate an older metadata-only rename; migration runs in the real
    # ordinary rebuild before newly generated names can overwrite its title.
    overrides=get_lore_overrides(str(world));overrides['renames'].pop('world')
    save_lore_overrides(str(world),overrides)
    update_manifest(str(world),{'name':'Older Library choice'})
    resimulate_with_overrides(world.name,7,'balanced',{},name_continuity=True)
    assert_names(world,'Older Library choice')
    assert get_lore_overrides(str(world))['renames']['world']=='Older Library choice'
    assert publication.verify(world)['verified']


def assert_names(world,name):
    assert load_manifest(str(world))['name']==name
    summary=read_json(str(world/'world_summary.json'))
    assert summary['names']['world']==summary['lore']['world_name']==name
    assert read_json(str(world/'world_lore.json'))['world_name']==name
    assert name in (world/'WORLDBOOK.md').read_text()
    pages=list((world/'codex').rglob('*.md'))
    assert any(name in page.read_text() for page in pages)
