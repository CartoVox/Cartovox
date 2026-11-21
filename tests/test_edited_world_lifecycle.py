"""Edited map features survive storage moves and repeated world recreation."""
import shutil

import numpy as np
import pytest

from test_world_collection import saved
from test_world_reproduction import original, signature
from world import map_views, terrain_snapshot, world_collection as cards
from world import world_reproduction as reproduction
from world.manifest import atomic_write_json, load_manifest, read_json, record_revision, update_manifest


def save_view(directory):
    return map_views.change(str(directory), dict(action='create', revision=0, view=dict(
        name='Edited coast', layer='realms', layer_title='Realms', turn=20,
        camera=dict(x=.62, y=.37, zoom=2.5),
        presentation=dict(projection='equal-earth', map_style='natural', shallows='glow'),
        filters=None, landmarks=dict(enabled=True, categories=['capitals'], realm='',
            lettering=dict(text=False, icons=True, fixedSize=True, textSize=1.4, iconSize=.8)),
        grid=dict(mode='hex', size=dict(square='10', hex='500')))))


@pytest.mark.parametrize('saved_snapshot', [False, True])
def test_saved_plate_fragments_are_retained_but_authored_guides_stay_strict(saved_snapshot):
    from dataclasses import replace
    from world.config import CONFIG
    from world.sphere import Grid
    from world.tectonics import Tectonics
    grid = Grid(96, 48, CONFIG.radius_km)
    ids = np.zeros((48, 96), np.int16)
    ids[:, 48:] = 1
    ids[24, 72] = 0
    guide = dict(plate_id=ids, authored_land=np.indices(ids.shape)[0] > 20,
                 report=dict(rebuild_snapshot=saved_snapshot))
    tectonics = Tectonics(grid, replace(CONFIG, width=96, height=48),
                         np.random.default_rng(991), plate_guide=guide)
    if saved_snapshot:
        tectonics.build_plates()
        np.testing.assert_array_equal(tectonics.plate_id, ids)
    else:
        with pytest.raises(ValueError, match='disconnected plates'):
            tectonics.build_plates()


def test_rebuild_map_carries_saved_views_and_retired_atlas_companions(original, tmp_path):
    from generate import build_world
    saved = tmp_path/'saved'
    shutil.copytree(original[0], saved)
    save_view(saved)
    retired = saved/'plates/retired/custom-0123456789ab-unlabelled.webp'
    retired.parent.mkdir(parents=True, exist_ok=True)
    retired.write_bytes((saved/'01_relief.png').read_bytes())
    records = reproduction.unpack(reproduction.pack(str(saved)))
    for path in (saved/'map_views.json', retired):
        assert records[path.relative_to(saved).as_posix()] == path.read_bytes()
    target = tmp_path/'recreated'
    target.mkdir()
    cfg = reproduction.restore(str(target), reproduction.pack(str(saved)), terrain_filename='local.npz')
    build_world(cfg, atlas_enabled=False)
    assert map_views.read(str(target)) == map_views.read(str(saved))
    assert (target/retired.relative_to(saved)).read_bytes() == retired.read_bytes()


@pytest.mark.parametrize('external', [False, True])
@pytest.mark.parametrize('stale', [False, True])
def test_archive_and_restore_keep_a_held_world_and_its_input_in_place(saved, tmp_path, external, stale):
    from world.config import load_saved_config
    from world.override import get_world_overrides
    source = (tmp_path if external else saved)/'original-heightmap.png'
    source.write_bytes((saved/'01_relief.png').read_bytes())
    config = read_json(str(saved/'world_config.json'))
    config['terrain_heightmap_path'] = str(source)
    atomic_write_json(str(saved/'world_config.json'), config)
    reproduction.enable(str(saved))
    before = read_json(str(saved/reproduction.MARKER))
    if stale:
        config['axial_tilt_deg'] += 1
        atomic_write_json(str(saved/'world_config.json'), config)
    card = cards.ensure(saved)
    cards.archive(card['id'])
    cards.restore(card['id'])
    # The world returns to its own folder, so its input reference still reads.
    assert read_json(str(saved/'world_config.json'))['terrain_heightmap_path'] == str(source)
    cfg, _ = load_saved_config(read_json(str(saved/'world_config.json')))
    if stale:
        with pytest.raises(ValueError, match='preserving its rivers'):
            reproduction.check_edits(str(saved), cfg, get_world_overrides(str(saved)))
    else:
        reproduction.check_edits(str(saved), cfg, get_world_overrides(str(saved)))
    after = read_json(str(saved/reproduction.MARKER))
    assert after['author_edits'] == before['author_edits'] and after['enabled'] is True
    assert (saved/cfg.terrain_heightmap_path).is_file()
    # Relocation must not hide unrelated changes to held simulation settings.
    from dataclasses import replace
    with pytest.raises(ValueError, match='preserving its rivers'):
        reproduction.check_edits(str(saved), replace(cfg, axial_tilt_deg=cfg.axial_tilt_deg+1),
                                 get_world_overrides(str(saved)))


@pytest.mark.merge_on_demand
def test_sculpted_world_archive_portable_restore_and_repeated_regeneration(original, tmp_path, monkeypatch):
    from world.deferred_atlas import render_saved_atlas_variants, render_deferred_atlas
    from world.override import resimulate_with_overrides, get_world_overrides
    from world.project_backup import import_project_backup
    source, cfg = original
    library = tmp_path/'library'
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(library))
    directory = library/'worlds/world-edited-lifecycle'
    directory.parent.mkdir(parents=True)
    shutil.copytree(source, directory)
    manifest = load_manifest(str(directory)) or {}
    atomic_write_json(str(directory/'world.json'), dict(manifest, id=directory.name, seed=cfg.seed))
    config = read_json(str(directory/'world_config.json'))
    config.update(out_dir=str(directory), plate_width_world=600, plate_width_continent=600, plate_width_region=600)
    atomic_write_json(str(directory/'world_config.json'), config)
    with np.load(directory/'world_data.npz', allow_pickle=False) as fields:
        heights = fields['elevation'].copy()
    resimulate_with_overrides(directory.name, cfg.seed, 'balanced', dict(elevation_nudges=[
        dict(lat=0, lon=20, radius_km=2000, delta_m=125)]), output_dir=str(directory),
        register=False, name_continuity=True, reuse_checkpoint=False, log_callback=lambda *_: None)
    with np.load(directory/'world_data.npz', allow_pickle=False) as fields:
        assert np.any(fields['elevation'] != heights)
        sculpted = {key: fields[key].copy() for key in ('elevation', 'land', 'plate_id')}
    assert get_world_overrides(str(directory))['elevation_nudges']
    record_revision(str(directory), kind='generation', label='Edited world lifecycle')
    update_manifest(str(directory), {'collection_discovery': cards.issue_ticket(cfg.seed)})
    draws = []
    monkeypatch.setattr(cards.secrets, 'randbelow', lambda size: draws.append(size) or 0)
    card = cards.ensure(directory)
    terrain_snapshot.install(str(directory), terrain_snapshot.capture(str(directory), preserve_world=False))
    cards.archive(card['id'])
    cards.restore(card['id'])
    for _ in range(2):
        resimulate_with_overrides(directory.name, cfg.seed, 'balanced', {}, output_dir=str(directory),
            register=False, name_continuity=True, reuse_checkpoint=False, log_callback=lambda *_: None)
        with np.load(directory/'world_data.npz', allow_pickle=False) as fields:
            for key, values in sculpted.items():
                np.testing.assert_array_equal(fields[key], values)
    for index, bounds in enumerate(([-20, 20, 170, -170], [-10, 30, 10, 90])):
        render_saved_atlas_variants(str(directory), label_output='both', atlas_options=dict(
            include_world=False, include_continents=False, include_regions=True,
            region_plates='rectangle', region_bounds=bounds, region_title=f'Edited coast {index}'))
    paused = render_saved_atlas_variants(str(directory), label_output='both',
        atlas_options=dict(include_world=False, include_continents=False, include_regions=True,
                           region_plates='realms'), stop_callback=lambda: True)
    assert paused['atlas_render']['deferred']
    views = save_view(directory)
    authored = ['codex/author-lifecycle.md', 'writing/edited-manuscript.json', 'unknown/keep.data']
    for name in authored:
        path = directory/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('Keep this authored file: '+name)
    terrain_snapshot.install(str(directory),terrain_snapshot.capture(str(directory)),hold=True)
    # Exercise an absolute local foundation as well as a portable new folder ID.
    config = read_json(str(directory/'world_config.json'))
    config['terrain_heightmap_path'] = str(directory/terrain_snapshot.FILENAME)
    atomic_write_json(str(directory/'world_config.json'), config)
    reproduction.enable(str(directory))
    assert cards.ensure(directory)['id'] == card['id']
    expected = {name: (directory/name).read_bytes() for name in [
        *signature(directory), *authored, 'map_views.json', 'physiography.json', 'overrides.json']}
    atlas = read_json(str(directory/'world_summary.json'))
    expected.update({row['path']: (directory/row['path']).read_bytes() for row in atlas['atlas_plates']})
    cards.archive(card['id'])
    package = cards.archive_file(cards.read(card['id']))
    imported_root = tmp_path/'portable/worlds'
    imported_root.mkdir(parents=True)
    imported = imported_root/import_project_backup(str(package), str(imported_root))['world_id']
    cards.restore(card['id'])
    for target in (directory, imported):
        assert all((target/name).read_bytes() == data for name, data in expected.items())
        for _ in range(2):
            resimulate_with_overrides(target.name, cfg.seed, 'balanced', {}, output_dir=str(target),
                register=False, reuse_checkpoint=False, log_callback=lambda *_: None)
            assert all((target/name).read_bytes() == data for name, data in expected.items())
            assert map_views.read(str(target)) == views
        result = render_deferred_atlas(str(target), region_outline=False)
        assert not result['deferred']
        assert all((target/row['path']).is_file() for row in result['completed'])
        assert all((target/row['path']).read_bytes() == expected[row['path']] for row in atlas['atlas_plates'])
    cards.archive(card['id'])
    cards.restore(card['id'])
    assert cards.ensure(directory)['id'] == card['id']
    assert cards.read(card['id'])['edition'] == 'mythic' and draws == [10000]
