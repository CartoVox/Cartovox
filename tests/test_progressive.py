"""Sketch stays authoritative until a complete, same-recipe map replaces it."""
import pytest

from world import manifest, progressive, publication, publication_work


def _world(folder, width, build):
    folder.mkdir(parents=True)
    cfg = dict(seed=11, width=width, height=width // 2)
    manifest.ensure_manifest(str(folder), world_id=folder.name, name='A', seed=11,
                             resolved_config=cfg, project_status='completed')
    manifest.atomic_write_json(str(folder / 'world_config.json'), cfg)
    manifest.atomic_write_json(str(folder / publication.FILENAME),
                               dict(phase='complete', build_id=build, schema_version=publication.SCHEMA_VERSION))
    from world.diff import snapshot_world
    manifest.atomic_write_json(str(folder / 'world_summary.json'), cfg)
    snapshot_world(str(folder), label='generation')
    manifest.record_revision(str(folder), kind='generation', label='Test', resolved_config=cfg,
                             extra={'tier': 'sketch' if width == 360 else 'quick'})
    return folder


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    root = _world(tmp_path / 'worlds' / 'isle', 360, 'a' * 32)
    target = _world(root.parent / '.refining-test' / 'isle', 720, 'b' * 32)
    run = progressive._Refinement('quick')
    run.opened(root, 'a' * 32, None)
    try:
        yield run, target, progressive._snapshot(root)
    finally:
        progressive._active.pop(root, None)


def test_stop_leaves_sketch_writable_and_rejects_a_late_finish(pair):
    run, target, before = pair
    run.progress(.51, 'climate')
    status = publication_work.status(run.root)
    assert status['state'] == 'refining'
    assert status['refining'] == 'quick' and status['percent'] == 51
    assert publication_work.wait(run.root)
    assert publication_work.status(run.root, 'stop-refining')['stopping']
    assert run.job()['cancel_requested']
    progressive._publish(run, target, before)
    assert publication.last_completed_build_id(run.root) == 'a' * 32


def test_latest_notes_revisions_presentation_and_documents_survive(pair):
    run, target, before = pair
    root = run.root
    manifest.update_manifest(str(root), {'notes': 'During the build', 'is_favorite': True})
    for name in ('writing/a.md', 'codex/Pages/a.md', 'map_sketches.json', 'presentation.json'):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text('{}')
    old = manifest.load_manifest(str(root))['active_revision']
    progressive._publish(run, target, before)
    assert publication.last_completed_build_id(root) == 'b' * 32
    current = manifest.load_manifest(str(root))
    assert current['resolved_config']['width'] == 720
    assert current['revisions'][-1]['parent'] == old
    # The finer world is told apart from the Sketch it replaced.
    assert current['revisions'][-1]['label'] == 'Refined to Quick'
    assert current['revisions'][-1]['i18n']['label'] == {
        'key': 'Refined to {tier}', 'values': {'tier': {'key': 'Quick', 'values': {}}}}
    assert current['notes'] == 'During the build' and current['is_favorite']
    manifest.check_revision(str(root), old)
    snapshots = manifest.read_json(str(root / 'snapshots/meta.json'))
    assert len(snapshots) == 2
    for row, width in zip(snapshots, (360, 720)):
        assert manifest.read_json(manifest.object_path(str(root), row['object']))['width'] == width
    for name in ('writing/a.md', 'codex/Pages/a.md', 'map_sketches.json', 'presentation.json'):
        assert (root / name).read_text() == '{}'


def test_new_simulation_wins_over_refinement(pair):
    run, target, before = pair
    (run.root / 'world_config.json').write_text('{"seed":33}')
    progressive._publish(run, target, before)
    assert (run.root / 'world_config.json').read_text() == '{"seed":33}'


def test_failed_swap_restores_the_open_world(pair, monkeypatch):
    run, target, before = pair
    rename = progressive.rename_path

    def blocked(src, dst):
        if src == target:
            raise PermissionError('busy')
        return rename(src, dst)

    monkeypatch.setattr(progressive, 'rename_path', blocked)
    with pytest.raises(PermissionError):
        progressive._publish(run, target, before)
    assert publication.last_completed_build_id(run.root) == 'a' * 32


def test_startup_recovers_only_a_missing_world_from_an_interrupted_swap(pair, monkeypatch):
    run, _, _ = pair
    stage = run.root.parent / '.refining-1234-local'
    stage.mkdir()
    previous = stage / 'previous'
    run.root.rename(previous)
    monkeypatch.setattr(progressive, 'process_alive', lambda pid: True)
    progressive.recover(run.root.parent)
    assert previous.exists()
    monkeypatch.setattr(progressive, 'process_alive', lambda pid: False)
    run.root.mkdir()
    progressive.recover(run.root.parent)
    assert previous.exists()
    run.root.rmdir()
    progressive.recover(run.root.parent)
    assert publication.last_completed_build_id(run.root) == run.build


def test_pending_brush_survives_the_handoff(pair):
    run, target, before = pair
    for path in (run.root, target):
        manifest.atomic_write_json(str(path / 'overrides.json'), {'elevation_nudges': []})
    before = progressive._snapshot(run.root)
    brush = {'elevation_nudges': [{'lat': 12, 'lon': 99, 'delta_m': 1600}]}
    manifest.atomic_write_json(str(run.root / 'overrides.json'), brush)
    progressive._publish(run, target, before)
    assert publication.last_completed_build_id(run.root) == 'b' * 32
    assert manifest.read_json(str(run.root / 'overrides.json')) == brush


def test_create_uses_the_pre_grid_recipe_only_for_the_live_studio_client(tmp_path):
    from studio_routes.jobs import post_generate
    from world.job_runners import compose_config, effective_grid
    from world.stage_checkpoint import RecipePoint, CheckpointMiss

    def capture(request):
        jobs = []

        def launch(task):
            jobs.append(task)
            return {}, 200

        assert post_generate(dict(atlas=False, seed=7, **request), {
            'worlds_root': lambda: str(tmp_path), 'launch': launch}).status == 200
        return jobs[0]

    assert capture({'tier': 'quick'}).refinement is None
    assert capture({'tier': 'sketch', 'progressive': True}).refinement is None
    for tier, width in [('quick', 720), ('full', 1440)]:
        task = capture({'tier': tier, 'progressive': True})
        sketch = task.runner.args[0]
        assert sketch.refine_to == tier and not sketch.atlas
        cfg, brief, _, preset = compose_config(sketch, str(tmp_path))
        point = RecipePoint(cfg, brief, preset)
        assert effective_grid(sketch, cfg)[0].width == 360
        target = task.refinement
        restored = point.resume(str(tmp_path), 7)[0]
        assert effective_grid(target, restored)[0].width == width
        assert restored == compose_config(target, str(tmp_path))[0]
        with pytest.raises(CheckpointMiss):
            point.resume(str(tmp_path), 8)
