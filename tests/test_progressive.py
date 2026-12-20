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
