"""Seed recipes and stage keys carry the accepted workshop, never the live draft."""
from unittest.mock import patch
import json

import pytest

from tests.test_stage_checkpoint_terrain import _ctx
from tests.test_studio_job_routes import _dispatch
from tests.test_workshop_shape import paint
from world import disc_worlds, job_runners, region_worlds, stage_checkpoint, workshop_shape, world_recipe
from world.build_stamp import GENERATOR_EPOCH
from world.manifest import ensure_manifest, update_manifest, record_revision
from world.recipe_code import encode, decode


def accepted(kind, revision=3):
    face = 'back' if kind == 'disc' else None
    frame = dict(seed=611, geometry=kind, epoch=GENERATOR_EPOCH, face=face, band=None)
    source = 'e'*64
    history = dict(version=1, source=source, frame=frame, operations=[paint([[0, 0]])])
    return {face or 'sheet': workshop_shape.accept(history, source, revision)}


@pytest.mark.parametrize('kind', ['flat', 'torus', 'ringworld', 'disc'])
def test_saved_workshop_receipt_and_sharing_code_reach_generation(tmp_path, kind):
    folder = str(tmp_path / 'saved')
    ensure_manifest(folder, seed=611, preset='balanced')
    if kind == 'disc':
        disc = disc_worlds.clean_disc(dict(diameter_km=6000, faces='two'))
        home = region_worlds.host_record(disc_worlds.region_size(disc), 'standard', '', None, disc=disc)
        overrides = disc_worlds.host_overrides(disc)
        update_manifest(folder, {region_worlds.MANIFEST_KEY: home})
    else:
        edge = {'flat':'wrap', 'ringworld':'ring', 'torus':'torus'}[kind]
        overrides = dict(world_shape='flat', flat_edge=edge)
    records = accepted(kind)
    workshop_shape.install(folder, records)
    record_revision(folder, kind='generation', extra=dict(overrides=overrides, atlas=False, tier='sketch'))
    portable = world_recipe.build_recipe(folder)

    assert portable['workshop_shape']['edits'] == records
    restored = decode(encode(portable)['code'])['recipe']
    assert restored['workshop_shape'] == portable['workshop_shape']
    response, queue = _dispatch(tmp_path, '/api/generate', restored)
    assert response.status == 200, response
    with patch.object(job_runners, 'run_generation') as run:
        queue.launches[0].runner('handle')
    spec = run.call_args.args[1]
    assert spec.workshop_shapes == records
    assert spec.restore_faces == (kind == 'disc')
    assert world_recipe.normalise_recipe(dict(restored, seed=14))['recipe'] is None
    forged = json.loads(json.dumps(restored))
    next(iter(forged['workshop_shape']['edits'].values()))['frame']['seed'] = 14
    assert _dispatch(tmp_path, '/api/generate', forged)[0].status == 400


def test_home_checkpoint_digest_only_appears_when_shaped(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.grid, ctx.story_cfg = object(), ctx.cfg
    assert 'workshop_shape' not in stage_checkpoint.terrain_inputs(ctx)
    records = accepted('disc')
    workshop_shape.install(tmp_path, records)
    key = stage_checkpoint.terrain_inputs(ctx)
    assert key['workshop_shape'] == workshop_shape.digest(records)
    assert stage_checkpoint.head_inputs(ctx)['workshop_shape'] == key['workshop_shape']
    workshop_shape.install(tmp_path, accepted('disc', revision=4))
    assert stage_checkpoint.terrain_inputs(ctx) != key
