"""Saved sculpting is a portable metre foundation, never applied twice."""
import dataclasses
import io
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from world import terrain_snapshot as snapshot
from world.config import CONFIG
from world.import_workshop import read_source, prepare_generation
from world.manifest import ensure_manifest, load_manifest, record_revision
from world.override import apply_elevation_nudges, save_world_overrides
from world.region_briefs import terrain_operations
from world.sphere import Grid


def saved(directory):
    directory.mkdir(exist_ok=True)
    elevation = np.tile(np.linspace(-3000, 4200, 96, dtype=np.float32), (48, 1))
    land = elevation > 0
    # Below-sea-level dry basin: land is a categorical fact, not a sign test.
    elevation[20:25, 70:75] = -20
    plates = np.zeros((48, 96), np.int16)
    plates[:, 48:] = 1
    np.savez_compressed(directory / 'world_data.npz', elevation=elevation, land=land, plate_id=plates)
    cfg = dataclasses.replace(CONFIG, seed=991, width=96, height=48, out_dir=str(directory))
    (directory / 'world_config.json').write_text(json.dumps(dataclasses.asdict(cfg)))
    save_world_overrides(str(directory), {
        'elevation_nudges': [{'lat': 0, 'lon': 80, 'radius_km': 500, 'delta_m': 500}],
        'region_briefs': [{'id': 'edit_region_test', 'shape': 'circle', 'lat': 0, 'lon': 80,
                           'radius_km': 400, 'text': 'mountains with silver deposits'}],
        'custom_pois': [{'lat': 5, 'lon': 40, 'name': 'Silver Gate', 'type': 'ruins'}]})
    ensure_manifest(str(directory), world_id='world_snapshot', seed=991, name='Snapshot', project_status='completed')
    return elevation, land, cfg


def test_export_import_preserves_metres_mask_plates_and_author_features(tmp_path):
    elevation, land, cfg = saved(tmp_path)
    data = snapshot.capture(str(tmp_path))
    source = read_source(data, 'rebuild.npz')
    np.testing.assert_array_equal(source['field'], elevation)
    np.testing.assert_array_equal(source['authored_land'], land)
    prepared = prepare_generation(data, 'rebuild.npz', sea_level=0, import_rivers='generated')
    assert prepared['report']['outcome']['ground'] == 'as_supplied'
    assert prepared['rebuild_snapshot']['author_edits']['custom_pois'][0]['name'] == 'Silver Gate'
    assert prepared['tectonic_guide']['report']['plate_count'] == 2
    path = tmp_path / 'prepared.npz'
    path.write_bytes(prepared['data'])
    from world.terrain_import import import_heightfield
    imported = import_heightfield(dataclasses.replace(cfg,
        terrain_heightmap_path=str(path), terrain_ground='as_supplied'), Grid(96, 48, cfg.radius_km))
    np.testing.assert_array_equal(imported.elevation, elevation)
    np.testing.assert_array_equal(imported.land, land)
    edits = prepared['rebuild_snapshot']['author_edits']
    np.testing.assert_array_equal(apply_elevation_nudges(Grid(96, 48, cfg.radius_km), elevation,
        edits['elevation_nudges']), elevation)
    assert terrain_operations(edits['region_briefs']) == []
    assert 'silver' in edits['region_briefs'][0]['text']
    edits['elevation_nudges'].append({'lat':0, 'lon':80, 'radius_km':500, 'delta_m':100})
    assert np.any(apply_elevation_nudges(Grid(96,48,cfg.radius_km), elevation, edits['elevation_nudges']) != elevation)


def test_plates_an_imported_coast_left_without_ground_do_not_stop_the_rebuild_map(tmp_path):
    """Fitting the plates to an imported coast can leave some with no ground,
    and the saved world then skips their numbers. The rebuild map, Recreate
    and a finer copy all read the plates, and all refused such a world."""
    saved(tmp_path)
    with np.load(tmp_path / 'world_data.npz') as archive:
        arrays = {name: archive[name] for name in archive.files}
    plates = arrays['plate_id']
    plates[plates == 1] = 5
    plates[:10] = 11
    np.savez_compressed(tmp_path / 'world_data.npz', **arrays)
    prepared = prepare_generation(snapshot.capture(str(tmp_path)), 'rebuild.npz', sea_level=0,
                                  import_rivers='generated')
    assert prepared['tectonic_guide']['report']['plate_count'] == 3
    held = prepared['tectonic_guide']['plate_id']
    np.testing.assert_array_equal(held, np.searchsorted([0, 5, 11], plates))
    with pytest.raises(ValueError, match='consecutive'):
        snapshot.saved_plates(np.zeros((4, 8), np.int16))


def test_install_restore_and_current_recipe(tmp_path):
    elevation, land, cfg = saved(tmp_path)
    record_revision(str(tmp_path), kind='generation', resolved_config=dataclasses.asdict(cfg))
    before = snapshot.remember_files(str(tmp_path))
    data = snapshot.capture(str(tmp_path))
    snapshot.install(str(tmp_path), data)
    assert json.loads((tmp_path / 'world_config.json').read_text())['terrain_ground'] == 'as_supplied'
    assert (tmp_path / (snapshot.FILENAME + '.tectonics.npz')).exists()
    from world.world_recipe import build_recipe, normalise_recipe
    recipe = build_recipe(str(tmp_path), current_terrain=True, preserve_world=False)
    normal = normalise_recipe(recipe)
    assert not normal['problems']
    assert normal['recipe']['terrain_import']['interpretation']['sea_level'] == 0
    assert normal['recipe']['terrain_import']['interpretation']['outcome'] == 'as_supplied'
    assert recipe['overrides']['width'] == 96
    snapshot.restore_files(str(tmp_path), before)
    assert snapshot.remember_files(str(tmp_path)) == before


class _Exit(BaseException):
    """A process exit, as far as the code under test can tell."""


def test_an_install_is_one_change_whatever_moment_it_stops(tmp_path):
    saved(tmp_path)
    (tmp_path / (snapshot.FILENAME + '.tectonics.npz')).write_bytes(b'an older plate sidecar')
    before = snapshot.remember_files(str(tmp_path))
    data = snapshot.capture(str(tmp_path))
    clean = tmp_path / 'clean'
    clean.mkdir()
    for name, value in before.items():
        if value is not None:
            (clean / name).write_bytes(value)
    snapshot.install(str(clean), data)
    installed = snapshot.remember_files(str(clean))
    # Stopped while staging: nothing in the world changed, nothing is left.
    real_write = snapshot.atomic_write_json
    def stop_at_plan(path, value):
        if path.endswith(snapshot.PLAN):
            raise _Exit()
        real_write(path, value)
    with patch.object(snapshot, 'atomic_write_json', stop_at_plan), pytest.raises(_Exit):
        snapshot.install(str(tmp_path), data)
    assert snapshot.remember_files(str(tmp_path)) == before
    assert not (tmp_path / snapshot.STAGE).exists()
    # Stopped after the plan, part way through the moves: finished later.
    real_replace, moves = snapshot.replace_file, []
    def stop_after_one(source, target):
        if moves:
            raise _Exit()
        moves.append(target)
        real_replace(source, target)
    with patch.object(snapshot, 'replace_file', stop_after_one), pytest.raises(_Exit):
        snapshot.install(str(tmp_path), data)
    assert snapshot.remember_files(str(tmp_path)) not in (before, installed)
    snapshot.recover(str(tmp_path))
    assert snapshot.remember_files(str(tmp_path)) == installed
    assert not (tmp_path / snapshot.STAGE).exists()
    # Putting the previous foundation back supersedes an unfinished install.
    with patch.object(snapshot, 'replace_file', stop_after_one), pytest.raises(_Exit):
        moves.clear()
        snapshot.install(str(tmp_path), data)
    snapshot.restore_files(str(tmp_path), before)
    snapshot.recover(str(tmp_path))
    assert snapshot.remember_files(str(tmp_path)) == before


@pytest.mark.parametrize('bits', [8, 16])
def test_cartovox_png_scale_is_automatically_read_in_metres(tmp_path, bits):
    elevation, _, _ = saved(tmp_path)
    from world.heightmap import export_heightmap
    exported = export_heightmap(str(tmp_path), bits, 'bed')
    source = read_source(Path(exported['path']).read_bytes(), 'height.png')
    assert source['kind'] == 'elevation-metres'
    np.testing.assert_allclose(source['field'], elevation,
                               atol=exported['scale']['metres_per_step'] / 2 + .001)


def test_rebuild_map_cannot_silently_move_author_features(tmp_path):
    saved(tmp_path)
    data = snapshot.capture(str(tmp_path))
    with pytest.raises(ValueError, match='original frame'):
        prepare_generation(data, 'rebuild.npz', [{'op':'flip-horizontal'}])
    output = io.BytesIO()
    np.savez_compressed(output, elevation=np.zeros((8,16)), cartovox_rebuild=np.array('{"kind":"bad"}'))
    with pytest.raises(ValueError, match='Unsupported'):
        read_source(output.getvalue(), 'bad.npz')


def test_plate_route_reviews_before_mutation_and_rejects_stale_world(tmp_path):
    from tests.test_studio_job_routes import _dispatch, WORLD_ID
    world = tmp_path / WORLD_ID
    saved(world)
    with Image.new('RGB', (96,48), 'red') as image:
        image.paste('blue',(48,0,96,48))
        output = io.BytesIO(); image.save(output,'PNG')
    import base64
    body = {'action':'inspect','active_revision':'legacy','format':'plate-colors',
            'data_url':'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()}
    before = snapshot.remember_files(str(world))
    response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/terrain-foundation', body)
    assert response.status == 200, response.body
    assert response.body['report']['plate_count'] == 2
    assert response.body['preview_data_url'].startswith('data:image/png')
    assert not launcher.launches and snapshot.remember_files(str(world)) == before
    response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/terrain-foundation', {**body, 'action':'apply','active_revision':'old'})
    assert response.status == 409 and not launcher.launches
    response, launcher = _dispatch(tmp_path, f'/api/worlds/{WORLD_ID}/terrain-foundation', {**body, 'action':'apply'})
    assert response.status == 200 and len(launcher.launches) == 1
    assert snapshot.remember_files(str(world)) == before


def test_actual_sculpted_world_rebuild_and_import_hold_saved_terrain(tmp_path, monkeypatch):
    from generate import build_world
    from world.override import resimulate_with_overrides
    from world.tectonic_guide import read as read_plates
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world = tmp_path / 'built'
    cfg = dataclasses.replace(CONFIG, seed=991, width=180, height=90, out_dir=str(world),
        moisture_iterations=40, current_iterations=60, erosion_passes=1,
        n_cradles=4, n_secondary=6, n_towns=24)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    resimulate_with_overrides('probe', 991, 'balanced', {'elevation_nudges':[
        {'lat':10,'lon':30,'radius_km':600,'delta_m':750}]}, output_dir=str(world),
        register=False, name_continuity=True, local=False, log_callback=lambda *_: None)
    with np.load(world / 'world_data.npz') as original:
        heights, coast = original['elevation'].copy(), original['land'].copy()
    with np.load(io.BytesIO(snapshot.capture(str(world)))) as archive:
        assert 'plate_id' in archive.files
    image = Image.new('RGB', (180,90), 'red'); image.paste('blue',(90,0,180,90))
    output = io.BytesIO(); image.save(output, 'PNG')
    guide = read_plates(output.getvalue(), 'plates.png', {'field':heights}, format='plate-colors')
    snapshot.install(str(world), snapshot.capture(str(world), guide))
    for run in range(2):
        resimulate_with_overrides('probe', 991, 'balanced', {}, output_dir=str(world),
            register=False, name_continuity=True, local=False, reuse_checkpoint=False,
            log_callback=lambda *_: None)
        with np.load(world / 'world_data.npz') as rebuilt:
            np.testing.assert_array_equal(rebuilt['elevation'], heights)
            np.testing.assert_array_equal(rebuilt['land'], coast)
            np.testing.assert_array_equal(rebuilt['plate_id'], guide['plate_id'])
    prepared = prepare_generation(snapshot.capture(str(world)), 'rebuilt.npz', sea_level=0)
    imported = tmp_path / 'imported'; imported.mkdir()
    (imported / 'terrain.npz').write_bytes(prepared['data'])
    from world.tectonic_guide import write_sidecar
    write_sidecar(str(imported / 'terrain.npz.tectonics.npz'), prepared['tectonic_guide'])
    (imported / 'overrides.json').write_text(json.dumps(prepared['rebuild_snapshot']['author_edits']))
    build_world(dataclasses.replace(cfg, out_dir=str(imported), terrain_heightmap_path='terrain.npz',
        terrain_ground='as_supplied', terrain_sea_level_auto=False),
        atlas_enabled=False, prepare_deferred_atlas=False)
    with np.load(imported / 'world_data.npz') as rebuilt:
        np.testing.assert_array_equal(rebuilt['elevation'], heights)
        np.testing.assert_array_equal(rebuilt['land'], coast)
        np.testing.assert_array_equal(rebuilt['plate_id'], guide['plate_id'])


def test_large_rebuild_uses_native_samples_after_bounded_preview(tmp_path):
    saved(tmp_path)
    with np.load(io.BytesIO(snapshot.capture(str(tmp_path)))) as small:
        arrays = {key: small[key].copy() for key in small.files}
    heights = np.tile(np.linspace(-3000,4000,2304,dtype=np.float32), (1152,1))
    arrays.update(elevation=heights, authored_land=(heights>0).astype(np.uint8),
                  plate_id=np.tile(np.repeat([0,1],1152).astype(np.int16),(1152,1)))
    output=io.BytesIO(); np.savez_compressed(output,**arrays)
    prepared=prepare_generation(output.getvalue(),'large.npz',sea_level=0)
    with np.load(io.BytesIO(prepared['data'])) as result:
        np.testing.assert_array_equal(result['elevation'], heights)
    assert prepared['tectonic_guide']['plate_id'].shape == heights.shape


@pytest.mark.parametrize('cancelled', [False,True])
def test_failed_or_cancelled_foundation_rebuild_restores_inputs(tmp_path, cancelled):
    from types import SimpleNamespace
    from world.jobs import GenerationCancelled
    from world.world_update_job_runners import ResimulateSpec, run_resimulate
    saved(tmp_path)
    before = snapshot.remember_files(str(tmp_path))
    outcomes=[]
    handle=SimpleNamespace(log=lambda *_:None,progress=lambda *_:None,cancel=lambda:None,
        protect=lambda *_:None,fail=lambda *_:outcomes.append('failed'),
        cancelled=lambda *_:outcomes.append('cancelled'))
    error = GenerationCancelled('stopped') if cancelled else ValueError('simulation failed')
    with patch('world.override.resimulate_with_overrides', side_effect=error):
        run_resimulate(handle,ResimulateSpec('world_snapshot',str(tmp_path),991,'balanced',{},'append',
            terrain_foundation={'active_revision':'legacy','guide':None}))
    assert outcomes == ['cancelled' if cancelled else 'failed']
    assert snapshot.remember_files(str(tmp_path)) == before
    assert load_manifest(str(tmp_path))['project_status'] == 'completed'


def test_snapshot_keeps_drawn_geometry_and_does_not_readopt_removed_roads(tmp_path):
    saved(tmp_path)
    (tmp_path/'terrain_import_recipe.json').write_text(json.dumps({'drawn_canvas':{
        'source':'geojson', 'roads_adopted':True, 'rivers_adopted':True,
        'roads':[{'points':[[0,10],[10,10]],'name':'Old road','road_class':'spur'}],
        'cities':[{'name':'Silver Gate','lat':10,'lon':0,'kind':'town'}]}}))
    prepared=prepare_generation(snapshot.capture(str(tmp_path)),'rebuild.npz',sea_level=0)
    drawn=prepared['report']['drawn_canvas']
    assert drawn['cities'][0]['name']=='Silver Gate'
    assert drawn['source']=='geojson' and drawn['roads_adopted']
    (tmp_path/'terrain_import_recipe.json').write_text(json.dumps(prepared['report']))
    from world.recipe_roads import pending
    assert pending(str(tmp_path)) == []


def test_revision_restore_returns_to_pre_snapshot_foundation(tmp_path):
    from world.manifest import restore_revision_files
    saved(tmp_path)
    before=snapshot.remember_files(str(tmp_path))
    revision=record_revision(str(tmp_path),kind='pre_terrain_foundation',label='Before keeping terrain')
    snapshot.install(str(tmp_path),snapshot.capture(str(tmp_path)))
    record_revision(str(tmp_path),kind='terrain_foundation',label='Kept terrain')
    restore_revision_files(str(tmp_path),revision['id'])
    assert snapshot.remember_files(str(tmp_path)) == before


@pytest.mark.parametrize('text', ['silver deposits', 'keep this ground'])
def test_non_height_regions_keep_their_original_behaviour_when_captured(text):
    region={'id':'edit_keep_region', 'shape':'circle', 'lat':0, 'lon':20,
            'radius_km':200, 'text':text}
    expected=terrain_operations([region])
    edits=snapshot.bake_edits({'region_briefs':[region]})
    assert 'baked_terrain' not in edits['region_briefs'][0]
    assert terrain_operations(edits['region_briefs']) == expected



@pytest.mark.parametrize('scale', [1, 2])
def test_snapshot_coastline_resampling_keeps_own_side_heights_and_dry_basin(tmp_path, scale):
    from world.terrain_import import import_heightfield
    from world.manifest import atomic_write_json
    cfg = dataclasses.replace(CONFIG, width=180, height=90, out_dir=str(tmp_path))
    heights = np.full((90, 180), -.25, np.float32)
    land = np.zeros(heights.shape, bool); land[:, 90:] = True
    heights[land] = .4
    # Explicitly below-sea inland ground survives without a sign clamp.
    heights[40:50, 140:150] = -25.
    np.savez_compressed(tmp_path / 'world_data.npz', elevation=heights, land=land)
    atomic_write_json(str(tmp_path / 'world_config.json'), dataclasses.asdict(cfg))
    snapshot.install(str(tmp_path), snapshot.capture(str(tmp_path)))
    cfg = dataclasses.replace(cfg, width=180*scale, height=90*scale,
        terrain_heightmap_path=snapshot.FILENAME, terrain_ground='as_supplied')
    imported = import_heightfield(cfg, Grid(cfg.width, cfg.height, cfg.radius_km))
    np.testing.assert_array_equal(imported.land, land.repeat(scale, axis=0).repeat(scale, axis=1))
    if scale == 1:
        np.testing.assert_array_equal(imported.elevation, heights)
    else:
        np.testing.assert_array_equal(imported.elevation[:, 179], -.25)
        np.testing.assert_array_equal(imported.elevation[:, 180], np.float32(.4))
        np.testing.assert_array_equal(imported.elevation[84:96, 284:296], -25.)
    assert imported.report['mapping']['coastline']['height_reconciled_cells'] == 0


def test_recreate_names_the_world_and_the_studio_reads_its_ground(tmp_path, monkeypatch):
    """Replicate this world sends a name, not the ground: carried through the
    browser, even a Sketch world's ground passed the 36 MB request limit."""
    import world.world_reproduction as reproduction
    from studio_routes.actions import post_import_workshop_inspect, referenced_world_source
    from studio_routes.jobs import _terrain_upload
    from world.world_recipe import build_recipe, normalise_recipe
    library = tmp_path / 'worlds'
    library.mkdir()
    folder = library / 'world_snapshot'
    elevation, land, cfg = saved(folder)
    record_revision(str(folder), kind='generation', resolved_config=dataclasses.asdict(cfg))
    # A synthetic world has no rivers or lore to keep; the packing itself is
    # tests/test_world_reproduction.py's.
    packs = []
    monkeypatch.setattr(reproduction, 'pack', lambda world_dir: packs.append(world_dir) or b'kept-world')
    recipe = build_recipe(str(folder), current_terrain=True, embed_terrain=False)
    upload = recipe['terrain_import']
    assert upload['data_url'] == '' and upload['source_world'] == 'world_snapshot'
    assert len(json.dumps(recipe)) < 1024 * 1024
    checked = normalise_recipe(json.loads(json.dumps(recipe)))
    assert not checked['problems']
    assert checked['summary']['has_terrain']
    upload = checked['recipe']['terrain_import']
    assert upload['source_world'] == 'world_snapshot'
    assert upload['interpretation']['preserve_world'] is True
    # The studio reads the ground once, for the recipe, the coastline check
    # and the build.
    data = referenced_world_source(upload, str(library))
    assert referenced_world_source(upload, str(library)) is data and len(packs) == 1
    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        np.testing.assert_array_equal(archive['elevation'], elevation)
        assert archive[reproduction.MEMBER].tobytes() == b'kept-world'
    response = post_import_workshop_inspect(
        {'data_url': '', 'source_world': 'world_snapshot', 'preserve_world': True,
         'filename': 'rebuild-map.npz'}, {}, {'worlds_root': lambda: str(library)})
    assert response.status == 200, response.body
    assert len(packs) == 1
    # The build reads it the same way; a terrain-only build leaves the kept
    # records out.
    upload['interpretation'] = dict(upload['interpretation'], confirmed=True, preserve_world=False)
    prepared = _terrain_upload(upload, str(library))
    with np.load(io.BytesIO(prepared['source_bytes']), allow_pickle=False) as archive:
        assert reproduction.MEMBER not in archive.files
        np.testing.assert_array_equal(archive['elevation'], elevation)
    # A world whose records cannot be kept is still copied, terrain only,
    # and the recipe says so.
    monkeypatch.setattr(reproduction, 'pack', lambda world_dir: (_ for _ in ()).throw(
        ValueError('This world lacks saved river, settlement or lore records.')))
    (folder / 'notes.txt').write_text('changed')
    bare = build_recipe(str(folder), current_terrain=True, embed_terrain=False)
    assert bare['terrain_import']['interpretation']['preserve_world'] is False
    assert any('simulates its rivers, settlements and lore again' in note for note in bare['notes'])
    # A name is a name: no paths, and only worlds in this library.
    escaped = normalise_recipe(dict(recipe, terrain_import=dict(
        recipe['terrain_import'], source_world='../elsewhere')))
    assert escaped['recipe']['terrain_import'] is None
    with pytest.raises(ValueError, match='no longer in the Library'):
        referenced_world_source({'source_world': 'gone'}, str(library))
