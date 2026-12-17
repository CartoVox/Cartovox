"""SH1 uses the same supplied ground and references as an ordinary own-map build."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from studio_routes.actions import post_shape_preview
from tests.test_candidate_ground import _spec
from tests.test_import_candidates import _upload, _terrain_upload, INPUTS, ic
from tests.test_studio_job_routes import _dispatch
from world import job_runners, override, candidate_build
from world.candidate_ground import prepare_ground, ground_frame


@pytest.mark.parametrize('kind', ['drawn', 'placed', 'fixed', 'kept', 'outline'])
def test_native_copy_matches_import_build_through_protection(tmp_path, kind):
    upload = _upload(drawn=kind=='drawn', plates=kind=='fixed', heights=kind!='drawn')
    if kind == 'outline':
        from tests.test_recipe_coasts import _drawing
        upload = _upload(drawn=True)
        upload['drawn']['exact_coasts'] = _drawing()['exact_coasts']
    if kind == 'kept':
        from tests.test_import_outcomes import _heights, _tone, _png, _upload as height_upload
        upload = height_upload(_png(_tone(_heights()[0])), "high.png", kind="heightfield",
                               sea_level=.5, outcome="as_supplied")
    if kind == 'placed':
        upload['interpretation'].update(complete_world=True, coverage_fraction=.4)
    spec = replace(_spec(tmp_path/'worlds', terrain_import=upload), fit_grid=(120,60))
    folder = Path(spec.out_dir)
    preview = prepare_ground(spec)
    assert not folder.exists()
    folder.mkdir()
    cfg, *_ = job_runners.compose_config(spec, spec.out_dir)
    cfg, _ = job_runners.effective_grid(spec, cfg)
    job_runners.write_terrain_files(spec.out_dir, spec)
    with patch('world.stage_points.capture'), \
            patch.object(override, '_simulate_water', return_value=None) as water, \
            patch.object(override, '_simulate_world', side_effect=override._simulate_terrain), \
            patch.object(override, '_publish_world', return_value={}):
        override.generate_world(cfg, log_callback=lambda line: None)
    built = water.call_args.args[1]
    assert ground_frame(preview) == ground_frame(built)
    np.testing.assert_array_equal(preview.elev, built.elev)
    np.testing.assert_array_equal(preview.land, built.land)
    np.testing.assert_array_equal(preview.tec.plate_id, built.tec.plate_id)
    np.testing.assert_array_equal(preview.terrain_import.coverage, built.terrain_import.coverage)
    if kind == 'placed':
        assert 0 < preview.sheet['covered'] < preview.land.size
    if kind == 'outline':
        assert preview.sheet['protected'] == preview.held.sum() > 0
        assert len(preview.nudges) == len(built.nudges) == 1
        # The second Sculpt pass recognises an already replayed outline
        # by its digest, including the edit schema's explicit defaults.
        assert candidate_build.digest(preview.nudges) == candidate_build.digest(built.nudges)
    assert (preview.tec.plate_guide is not None) == (kind == 'fixed')
    assert preview.sheet['kept'] == (kind == 'kept')
    assert bool(preview.kept_ground) == bool(built.kept_ground)


def test_upload_once_reuse_only_in_session_and_recheck_at_build(tmp_path):
    import uuid
    upload = _upload(plates=True, heights=True)
    recipe = dict(seed=636, tier='sketch', preset='balanced', atlas=False, own_map='copy')
    first = dict(action='open', session=uuid.uuid4().hex, revision=1, recipe=recipe)
    def call(payload):
        return post_shape_preview(payload, {}, {'worlds_root': lambda: str(tmp_path)})

    assert call(first).status == 409
    terrain = _terrain_upload(upload, str(tmp_path))
    recipe['inputs_hash'] = ic.inputs_hash(INPUTS, terrain)
    response = call(dict(first, terrain_import=upload))
    assert response.status == 200, response.body
    view = response.body
    assert view['sheet']['plates']
    assert call(dict(first, session=uuid.uuid4().hex)).status == 409
    history = dict(version=1, source=view['source'], frame=view['frame'], operations=[
        dict(kind='add', id='island', points=[[156000000, 0]], radius_m=360000, height_m=450)])
    reviewed = call(dict(first, revision=2, history=history))
    assert reviewed.status == 200, reviewed.body
    shape = reviewed.body['candidate_shape']
    assert reviewed.body['plate_transport']['guide'] == 'fixed'
    assert call(dict(action='close', session=first['session'], revision=3)).status == 200
    assert call(dict(first, revision=4, history=history)).status == 409
    assert call(dict(first, revision=5, history=history, terrain_import=upload)).status == 200
    assert call(dict(action='close', session=first['session'], revision=6)).status == 200

    body = dict(recipe, terrain_import=upload, candidate_shape=shape)
    for change in (dict(terrain_import=_upload()), dict(terrain_import=None), dict(own_map=None)):
        result, launcher = _dispatch(tmp_path, '/api/generate', body | change)
        assert result.status == 400 and not launcher.launches
    spec = _spec(tmp_path/'worlds', **body)
    folder = Path(spec.out_dir)
    folder.mkdir()
    cfg, *_ = job_runners.compose_config(spec, spec.out_dir)
    cfg, _ = job_runners.effective_grid(spec, cfg)
    job_runners.write_terrain_files(spec.out_dir, spec)
    candidate_build.install(folder, shape, setup=spec.candidate_setup)
    with patch('world.stage_points.capture'), \
            patch.object(override, '_simulate_water', return_value=None) as water, \
            patch.object(override, '_simulate_world', side_effect=override._simulate_terrain), \
            patch.object(override, '_publish_world', return_value={}):
        override.generate_world(cfg, log_callback=lambda line: None)
    point = water.call_args.args[1]
    assert point.shape.report['plate_transport']['guide'] == 'fixed'
    assert point.shape.report['operations'] == reviewed.body['reports']
    assert point.land[cfg.height//2, 336]
    original = folder / spec.terrain_source_filename
    assert original.read_bytes() == terrain['source_bytes']
    from world.candidate_import import check_files
    from world.candidate_transforms import Conflict
    from world.world_recipe import build_recipe, normalise_recipe
    from world.manifest import ensure_manifest
    ensure_manifest(str(folder), seed=636, preset="balanced")
    recipe = build_recipe(str(folder))
    assert recipe['own_map'] == 'copy'
    checked = normalise_recipe(recipe)
    assert not checked['problems'], checked
    assert checked['recipe']['candidate_shape'] == shape
    exported = checked['recipe']
    exported['terrain_import']['interpretation']['confirmed'] = True
    restored = _spec(tmp_path/'restored', **exported)
    assert restored.candidate_setup['foundation'] == spec.candidate_setup['foundation']
    original.write_bytes(b'changed')
    with pytest.raises(Conflict):
        check_files(folder, spec.candidate_setup['foundation'])
    original.unlink()
    with pytest.raises(Conflict):
        check_files(folder, spec.candidate_setup['foundation'])


def test_ground_bound_fields_travel_with_the_sheet_but_climate_stays_put():
    from types import SimpleNamespace
    from world.candidate_import import carry
    mask = np.array([[True, True, False]])
    field = np.array([[4, 8, 255]], np.uint8)
    sheet = SimpleNamespace(coverage=mask, authored_land=mask, biome_author=field,
                            intent={'classes':field, 'temperature':field})
    ctx = SimpleNamespace()
    carry(ctx, SimpleNamespace(terrain_import=sheet), SimpleNamespace(origin=None))
    assert sheet.biome_author is field
    result = SimpleNamespace(origin=np.array([[-1, 1, 0]]), land=np.array([[False, True, True]]),
                             elevation=np.array([[-1, 7, 8]]))
    carry(ctx, SimpleNamespace(terrain_import=sheet), result)
    np.testing.assert_array_equal(ctx.import_coverage, result.land)
    np.testing.assert_array_equal(sheet.authored_land, result.land)
    np.testing.assert_array_equal(sheet.intent['temperature'], [[4, 8, 255]])
    for material in (sheet.biome_author, sheet.intent['classes']):
        np.testing.assert_array_equal(material, [[255, 8, 4]])


def test_rebuild_snapshots_and_real_earth_cannot_become_copies(tmp_path):
    from world.candidate_import import identify
    terrain = _terrain_upload(_upload(), str(tmp_path))
    for forbidden in ({'rebuild_snapshot':True}, {'shape_placement':object()},
                      {'report':{'real_earth':'observed'}}):
        with pytest.raises(ValueError, match='source'):
            identify(INPUTS, {**terrain, 'preparation':terrain['preparation'] | forbidden})


def test_an_upload_kept_on_disk_hashes_as_its_bytes(tmp_path):
    # IM-1 hands large maps over as the upload store's file Path; the copy's
    # card and its rebuild record must read it as they read the bytes.
    import hashlib
    from world.candidate_import import _feed
    data = bytes(range(256)) * 9000
    path = tmp_path / "map.png"
    path.write_bytes(data)
    assert _feed(hashlib.sha256(), path).hexdigest() == hashlib.sha256(data).hexdigest()
    assert _feed(hashlib.sha256(), str(path)).hexdigest() == hashlib.sha256(data).hexdigest()
