"""Checkpoint reuse is based on real code bytes and current execution policy."""
import os
from pathlib import Path

import pytest

from world import gpu_acceleration, paths, stage_checkpoint as checkpoint


@pytest.fixture
def code_tree(tmp_path, monkeypatch):
    root = tmp_path / 'source'
    (root / 'world' / 'shared').mkdir(parents=True)
    (root / 'world' / 'physics.py').write_text('VALUE = 1\n')
    (root / 'world' / 'shared' / 'helper.py').write_text('VALUE = 2\n')
    (root / 'worldbook.py').write_text('VALUE = 3\n')
    real_choice = gpu_acceleration.choice
    monkeypatch.setattr(paths, 'project_root', lambda: root)
    monkeypatch.setattr(checkpoint.sys, 'frozen', False, raising=False)
    monkeypatch.setattr(gpu_acceleration, 'choice', lambda: 'cpu')
    monkeypatch.setattr(checkpoint, '_native_execution_identity', lambda: (True, 'kernel'))
    checkpoint._code_fingerprint.cache_clear()
    yield root, real_choice
    checkpoint._code_fingerprint.cache_clear()


def fresh_identity():
    # A new application process rereads its complete loaded-code boundary.
    checkpoint._code_fingerprint.cache_clear()
    return checkpoint._code_fingerprint()


def test_touch_only_copies_keep_content_identity(code_tree):
    root, _ = code_tree
    before = fresh_identity()
    for path in root.rglob('*.py'):
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert fresh_identity() == before
    assert before.startswith('source-bytes-v2:')


@pytest.mark.parametrize('name', ['world/physics.py', 'world/shared/helper.py', 'worldbook.py'])
def test_same_size_same_mtime_real_changes_miss_including_shared_helpers(code_tree, name):
    root, _ = code_tree
    before = fresh_identity()
    path = root / name
    stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b'VALUE', b'OTHER'))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert fresh_identity() != before


def test_added_removed_renamed_source_modules_change_identity(code_tree):
    root, _ = code_tree
    before = fresh_identity()
    added = root / 'world' / 'late_dependency.py'
    added.write_text('VALUE = 4\n')
    assert fresh_identity() != before
    added.unlink()
    assert fresh_identity() == before
    existing = root / 'world' / 'shared' / 'helper.py'
    existing.rename(existing.with_name('renamed.py'))
    assert fresh_identity() != before


def test_process_source_snapshot_does_not_change_under_running_imports(code_tree):
    root, _ = code_tree
    before = checkpoint._code_fingerprint()
    (root / 'world' / 'physics.py').write_text('VALUE = 9\n')
    assert checkpoint._code_fingerprint() == before
    assert fresh_identity() != before


@pytest.mark.parametrize('failure', ['unreadable', 'missing_world'])
def test_unknown_source_never_qualifies_reuse(code_tree, monkeypatch, failure):
    root, _ = code_tree
    if failure == 'unreadable':
        original = checkpoint._content_sha256
        def read(path):
            if path.endswith('helper.py'):
                raise PermissionError(path)
            return original(path)
        monkeypatch.setattr(checkpoint, '_content_sha256', read)
    else:
        import shutil
        shutil.rmtree(root / 'world')
    first = fresh_identity()
    second = checkpoint._code_fingerprint()
    assert first.startswith('unqualified-bytes-v2:')
    assert first != second


def test_frozen_identity_survives_an_update_and_follows_the_story_epoch(code_tree, monkeypatch):
    from world import build_stamp
    root, _ = code_tree
    executable = root / 'cartovox.exe'
    executable.write_bytes(b'compiled-first')
    monkeypatch.setattr(checkpoint.sys, 'frozen', True)
    monkeypatch.setattr(checkpoint.sys, 'executable', str(executable))
    monkeypatch.setattr(build_stamp, 'release_line', lambda version=None: '1.3')
    monkeypatch.setattr(checkpoint, '_native_execution_identity',
                        lambda: (True, 'kernel', True, 'allocator'))
    first = fresh_identity()
    assert first.startswith(f'story-epoch-v1:{build_stamp.GENERATOR_EPOCH}.{build_stamp.STORY_EPOCH}@1.3:')
    # A patch: new executable bytes, same epochs and line.
    executable.write_bytes(b'compiled-other, a patch release')
    assert fresh_identity() == first
    monkeypatch.setattr(build_stamp, 'STORY_EPOCH', build_stamp.STORY_EPOCH + 1)
    assert fresh_identity() != first
    monkeypatch.setattr(build_stamp, 'STORY_EPOCH', build_stamp.STORY_EPOCH - 1)
    monkeypatch.setattr(build_stamp, 'GENERATOR_EPOCH', build_stamp.GENERATOR_EPOCH + 1)
    assert fresh_identity() != first
    monkeypatch.setattr(build_stamp, 'GENERATOR_EPOCH', build_stamp.GENERATOR_EPOCH - 1)
    monkeypatch.setattr(build_stamp, 'release_line', lambda version=None: '1.4')
    assert fresh_identity() != first


def test_release_line_keeps_patches_together():
    from world.build_stamp import release_line
    assert release_line('1.3') == release_line('1.3.1') == release_line('1.3.12') == '1.3'
    assert release_line('1.4') != '1.3'
    assert release_line('source checkout') == 'source checkout'


def test_native_file_change_cannot_relabel_already_loaded_process(code_tree, monkeypatch):
    current = [True, 'first-kernel']
    monkeypatch.setattr(checkpoint, '_native_execution_identity', lambda: tuple(current))
    before = fresh_identity()
    current[1] = 'other-kernel'
    first = checkpoint._code_fingerprint()
    assert first.startswith('unqualified-bytes-v2:')
    assert checkpoint._code_fingerprint() != first
    assert fresh_identity() != before


def test_native_byte_reader_observes_same_size_and_timestamp_change(tmp_path, monkeypatch):
    from world import transport_kernel
    path = tmp_path / 'transport.bin'
    path.write_bytes(b'first-kernel')
    monkeypatch.setattr(transport_kernel, 'library_path', lambda: path)
    before = checkpoint._native_execution_identity()
    stat = path.stat()
    path.write_bytes(b'other-kernel')
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert checkpoint._native_execution_identity() != before
    path.unlink()
    assert checkpoint._native_execution_identity()[1] == 'absent'


def test_backend_changes_are_checked_on_every_use_and_metal_is_its_own_key(code_tree, monkeypatch):
    backend = ['cpu']
    monkeypatch.setattr(gpu_acceleration, 'choice', lambda: backend[0])
    before = fresh_identity()
    backend[0] = 'metal'
    first = checkpoint._code_fingerprint()
    assert first != before and ':processor-v1:metal:' in first
    # Stable: a Metal rebuild can reuse what a Metal rebuild kept.
    assert checkpoint._code_fingerprint() == first
    backend[0] = 'cpu'
    assert checkpoint._code_fingerprint() == before


def test_saved_backend_setting_is_not_frozen_in_code_cache(code_tree, monkeypatch, tmp_path):
    from world import performance
    _, real_choice = code_tree
    monkeypatch.delenv(gpu_acceleration.ENV, raising=False)
    setting = tmp_path / 'performance.json'
    monkeypatch.setattr(performance, '_path', lambda: setting)
    monkeypatch.setattr(gpu_acceleration, 'choice', real_choice)
    before = fresh_identity()
    setting.write_text('{"gpu_backend":"metal"}')
    metal = checkpoint._code_fingerprint()
    assert metal != before and ':processor-v1:metal:' in metal
    setting.write_text('{"gpu_backend":"cpu"}')
    assert checkpoint._code_fingerprint() == before


def test_publication_keys_do_not_freeze_mutable_backend_policy(code_tree, monkeypatch, tmp_path):
    from world.publication_reuse import PublicationReuse
    backend = ['cpu']
    monkeypatch.setattr(gpu_acceleration, 'choice', lambda: backend[0])
    reuse = PublicationReuse(tmp_path)
    (tmp_path / 'map.png').write_bytes(b'verified pixels')
    cpu_key = reuse.key({'ground': [1, 2]})
    reuse.record('map', cpu_key, ['map.png'])
    reuse.save()
    reopened = PublicationReuse(tmp_path)
    assert reopened.can_keep('map', reopened.key({'ground': [1, 2]}), ['map.png'])
    backend[0] = 'metal'
    first = reopened.key({'ground': [1, 2]})
    assert first != cpu_key
    assert reopened.key({'ground': [1, 2]}) == first
    assert not reopened.can_keep('map', first, ['map.png'])
    backend[0] = 'cpu'
    assert reopened.key({'ground': [1, 2]}) == cpu_key


def test_grid_keeps_metal_results_apart_after_machine_setting_returns_to_cpu(code_tree):
    from types import SimpleNamespace
    from tests.test_stage_checkpoint_terrain import _ctx
    root, _ = code_tree
    ctx = _ctx(root)
    ctx.grid = SimpleNamespace(gpu_backend='metal')
    # code_tree's current machine choice is CPU; the running grid predates it.
    assert checkpoint._code_fingerprint().startswith('source-bytes-v2:')
    cpu = checkpoint._code_fingerprint('simulation')
    assert checkpoint.head_inputs(ctx)['code'] != cpu
    assert ':processor-v1:metal:' in checkpoint.head_inputs(ctx)['code']
    assert ':processor-v1:metal:' in checkpoint.terrain_inputs(ctx)['code']
    assert checkpoint._grid_code_fingerprint(ctx.grid) == checkpoint._grid_code_fingerprint(ctx.grid)


def test_native_allocator_bytes_and_selection_are_part_of_execution_identity(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from world import allocator
    path = tmp_path / 'atlas_alloc.bin'
    path.write_bytes(b'first-allocator')
    monkeypatch.setattr(allocator, '_extension', lambda: SimpleNamespace(__file__=str(path)))
    monkeypatch.setattr(allocator, 'wanted', lambda: True)
    before = checkpoint._native_execution_identity()
    stat = path.stat()
    path.write_bytes(b'other-allocator')
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert checkpoint._native_execution_identity() != before
    after = checkpoint._native_execution_identity()
    monkeypatch.setattr(allocator, 'wanted', lambda: False)
    assert checkpoint._native_execution_identity() != after


def test_linked_unknown_source_subtree_cannot_be_silently_omitted(code_tree):
    root, _ = code_tree
    external = root.parent / 'external-code'
    external.mkdir()
    (external / 'helper.py').write_text('VALUE = 4\n')
    (root / 'world' / 'linked').symlink_to(external, target_is_directory=True)
    first = fresh_identity()
    assert first.startswith('unqualified-bytes-v2:')
    assert checkpoint._code_fingerprint() != first
