"""Generation naming evidence and chosen-name prose regression coverage."""
import ast
import zipfile
from pathlib import Path

import pytest

from world import name_baseline as baseline
from world.lore_override import (save_generated_names, save_generated_lore,
                                 save_lore_overrides, reapply_to_world)
from world.manifest import atomic_write_json, read_json, record_revision, restore_revision_files
from world.naming import apply_name_choices
from world.rebuild_name_review import capture
from world.project_backup import export_project_backup, import_project_backup


def saved(directory):
    raw = {'world': 'Test', 'cities': {'C1': 'Copper', 's1': 'Birchrest'}}
    chosen = apply_name_choices(raw, {'entities': {'cities:s1': {'selected': 'My Haven'}}})
    lore = {'world_name': 'Test', 'story_hooks': [{'title': 'Visit', 'synopsis': 'Visit My Haven.'}]}
    save_generated_names(str(directory), raw)
    save_generated_lore(str(directory), lore, generated_names=raw, names_used=chosen)
    return raw, chosen, lore


def test_baseline_captures_raw_and_lore_input_names_without_mutating(tmp_path):
    raw, chosen, lore = saved(tmp_path)
    result = baseline.inspect(tmp_path)
    assert result['status'] == 'verified'
    assert set(result['files']) == {baseline.FILE, baseline.NAMES, baseline.LORE}
    assert all(len(value) == 64 for value in result['files'].values())
    assert result['generated_names']['cities']['s1'] == 'Birchrest'
    assert result['lore_names']['cities']['s1'] == 'My Haven'
    chosen['cities']['s1'] = 'Later edit'
    assert baseline.inspect(tmp_path)['lore_names']['cities']['s1'] == 'My Haven'
    assert read_json(str(tmp_path / baseline.LORE)) == lore


@pytest.mark.parametrize('filename', [baseline.NAMES, baseline.LORE])
def test_changed_inputs_invalidate_evidence(tmp_path, filename):
    saved(tmp_path)
    (tmp_path / filename).write_text('{}')
    assert baseline.inspect(tmp_path)['status'] == 'invalid'
    assert 'generated_names' not in baseline.inspect(tmp_path)


@pytest.mark.parametrize('writer,value', [(save_generated_names, {'cities': {}}), (save_generated_lore, {})])
def test_new_or_legacy_write_removes_previous_receipt(tmp_path, writer, value):
    saved(tmp_path)
    writer(str(tmp_path), value)
    assert baseline.inspect(tmp_path)['status'] == 'missing'


@pytest.mark.parametrize('writer,filename', [
    (save_generated_names, baseline.NAMES), (save_generated_lore, baseline.LORE),
])
def test_generated_snapshots_retain_only_exact_writer_bytes(tmp_path, writer, filename):
    value = {'z': 'Élan', 'a': {'invalid': float('nan')}}
    expected = tmp_path / 'expected.json'
    atomic_write_json(str(expected), value)
    path = Path(writer(str(tmp_path), value))
    assert path.name == filename
    original = path.stat()
    writer(str(tmp_path), value)
    assert path.stat().st_ino == original.st_ino
    assert path.stat().st_mtime_ns == original.st_mtime_ns
    assert path.read_bytes() == expected.read_bytes()

    atomic_write_json(str(path), dict(reversed(list(value.items()))))
    assert path.read_bytes() != expected.read_bytes()
    writer(str(tmp_path), value)
    assert path.read_bytes() == expected.read_bytes()
    alternate = b'\r\n' if b'\r\n' not in expected.read_bytes() else b'\n'
    path.write_bytes(expected.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', alternate))
    assert path.read_bytes() != expected.read_bytes()
    writer(str(tmp_path), value)
    assert path.read_bytes() == expected.read_bytes()
    assert not list(tmp_path.glob('.tmp-*.json'))


def test_generated_snapshot_replace_failure_leaves_baseline_invalidated(tmp_path, monkeypatch):
    _, _, _ = saved(tmp_path)
    path = tmp_path / baseline.LORE
    original = path.read_bytes()

    def fail(*args):
        assert baseline.inspect(tmp_path)['status'] == 'missing'
        raise OSError('disk full')

    monkeypatch.setattr('world.manifest.replace_file', fail)
    with pytest.raises(OSError, match='disk full'):
        save_generated_lore(str(tmp_path), {'world_name': 'New'})
    assert path.read_bytes() == original
    assert baseline.inspect(tmp_path)['status'] == 'missing'
    assert not list(tmp_path.glob('.tmp-*.json'))


def test_interrupted_publication_never_certifies_partial_files(tmp_path, monkeypatch):
    raw, chosen, lore = saved(tmp_path)
    def fail(*args, **kwargs): raise OSError('disk full')
    monkeypatch.setattr(baseline, 'atomic_write_json', fail)
    with pytest.raises(OSError, match='disk full'):
        save_generated_lore(str(tmp_path), lore, generated_names=raw, names_used=chosen)
    assert baseline.inspect(tmp_path)['status'] == 'missing'


def test_generation_input_mismatch_rejects_stale_copied_baseline(tmp_path):
    raw, chosen, lore = saved(tmp_path)
    with pytest.raises(ValueError, match='inputs changed'):
        save_generated_lore(str(tmp_path), lore, generated_names={'cities': {'C1': 'New run'}}, names_used=chosen)
    assert baseline.inspect(tmp_path)['status'] == 'missing'


@pytest.mark.parametrize('payload', ['[]', '{broken', '{"version":2}', '{"version":1,"lore_names":[]}'])
def test_malformed_receipts_are_not_verified(tmp_path, payload):
    saved(tmp_path)
    (tmp_path / baseline.FILE).write_text(payload)
    assert baseline.inspect(tmp_path)['status'] == 'invalid'


def test_missing_symlinked_and_oversized_evidence(tmp_path, monkeypatch):
    assert baseline.inspect(tmp_path)['status'] == 'missing'
    saved(tmp_path)
    raw = (tmp_path / baseline.NAMES).read_bytes()
    (tmp_path / baseline.NAMES).unlink()
    (tmp_path / 'linked.json').write_bytes(raw)
    (tmp_path / baseline.NAMES).symlink_to(tmp_path / 'linked.json')
    assert baseline.inspect(tmp_path)['status'] == 'invalid'
    (tmp_path / baseline.NAMES).unlink(); (tmp_path / baseline.NAMES).write_bytes(raw)
    monkeypatch.setattr(baseline, 'LIMIT', 5)
    assert baseline.inspect(tmp_path)['status'] == 'invalid'


def test_review_prefers_verified_generated_names_over_edited_registry(tmp_path):
    raw, chosen, _ = saved(tmp_path)
    atomic_write_json(str(tmp_path/'world_summary.json'), {'names': chosen})
    atomic_write_json(str(tmp_path/'name_registry.json'), {'records': [{'type':'cities','feature_id':'s1','generated':'Later registry edit'}]})
    evidence = capture(tmp_path)
    assert evidence['generated']['s1'] == 'Birchrest'
    assert evidence['lore_names']['s1'] == 'My Haven'
    assert evidence['generation_baseline']['status'] == 'verified'
    (tmp_path / baseline.LORE).write_text('{}')
    evidence = capture(tmp_path)
    assert evidence['generation_baseline']['status'] == 'invalid'
    assert not evidence['generated'] and evidence['warnings']


def test_chosen_minor_town_renames_refresh_lore_and_repeated_exports(tmp_path, monkeypatch):
    raw, chosen, lore = saved(tmp_path)
    atomic_write_json(str(tmp_path/'world_summary.json'), {'names': chosen, 'lore': lore})
    (tmp_path/'WORLDBOOK.md').write_text('Visit My Haven.')
    (tmp_path/'vectors').mkdir()
    (tmp_path/'vectors/world_map.svg').write_text('<svg><text>My Haven</text></svg>')
    atomic_write_json(str(tmp_path/'world_features.geojson'), {'type':'FeatureCollection','features':[{'properties':{'name':'My Haven'}}]})
    monkeypatch.setattr('world.codex.build_codex_vault', lambda *args: None)
    monkeypatch.setattr('world.handbook.build_handbooks', lambda *args: None)
    original = {file:(tmp_path/file).read_bytes() for file in [baseline.FILE, baseline.NAMES, baseline.LORE]}
    for label in ['My Haven II', 'My Haven III']:
        save_lore_overrides(str(tmp_path), {'renames': {'cities': {'s1': label}}})
        result = reapply_to_world(str(tmp_path))
        assert result['story_hooks'][0]['synopsis'] == f'Visit {label}.'
        assert reapply_to_world(str(tmp_path)) == result
        assert (tmp_path/'WORLDBOOK.md').read_text() == f'Visit {label}.'
        assert label in (tmp_path/'vectors/world_map.svg').read_text()
        assert read_json(str(tmp_path/'world_features.geojson'))['features'][0]['properties']['name'] == label
        assert read_json(str(tmp_path/'world_summary.json'))['names']['cities']['s1'] == label
    assert all((tmp_path/file).read_bytes() == value for file, value in original.items())
    assert baseline.inspect(tmp_path)['status'] == 'verified'


def test_baseline_revision_and_backup_recovery_including_old_absence(tmp_path):
    import numpy as np
    np.savez_compressed(tmp_path/'world_data.npz', elevation=np.zeros((4, 8)))
    atomic_write_json(str(tmp_path/'world_summary.json'), {'names': {'world': 'Test'}})
    old = record_revision(str(tmp_path), kind='generated')
    saved(tmp_path)
    revision = record_revision(str(tmp_path), kind='sculpt')
    originals = {file:(tmp_path/file).read_bytes() for file in [baseline.FILE, baseline.NAMES, baseline.LORE]}
    archive_path = export_project_backup(str(tmp_path))
    with zipfile.ZipFile(archive_path) as archive:
        assert all(archive.read('project/'+file) == value for file,value in originals.items())
    (tmp_path/'imported').mkdir()
    imported = import_project_backup(archive_path, str(tmp_path/'imported'))
    recovered = tmp_path/'imported'/imported['world_id']
    assert baseline.inspect(recovered)['status'] == 'verified'
    restore_revision_files(str(tmp_path), old['id'])
    assert not (tmp_path/baseline.FILE).exists() and not (tmp_path/baseline.NAMES).exists()
    restore_revision_files(str(tmp_path), revision['id'])
    assert baseline.inspect(tmp_path)['status'] == 'verified'
    assert all((tmp_path/file).read_bytes() == value for file,value in originals.items())


# A new world is built by the rebuild's pipeline, so there is one naming stage.
@pytest.mark.parametrize('filename', ['world/override.py'])
def test_both_pipeline_naming_stages_replace_copied_labels_before_choices(tmp_path, filename):
    # Execute the actual pipeline naming statements with a stale copied file;
    # the expensive physical simulation is independent of this regression.
    from types import SimpleNamespace
    from world.naming import write_name_registry, load_name_choices
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root/filename).read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and any(isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
                            and child.func.id == 'write_name_registry' for child in ast.walk(node)))
    start = next(i for i,node in enumerate(function.body) if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == 'name_registry' for target in node.targets))
    end = next(i for i,node in enumerate(function.body[start:], start) if isinstance(node, ast.Assign)
               and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
               and node.value.func.id == 'apply_name_choices')
    save_generated_names(str(tmp_path), {'cities': {'C1': 'Stale copied label'}})
    atomic_write_json(str(tmp_path/'name_choices.json'), {'entities': {'cities:C1': {'selected':'Authored'}}})
    environment = dict(__name__='world.override', __package__='world', cfg=SimpleNamespace(out_dir=str(tmp_path)),
                       out_dir=str(tmp_path), story_seed=123, named={'world':'Test','cities':{'C1':'Fresh generated'}},
                       write_name_registry=write_name_registry, load_name_choices=load_name_choices, apply_name_choices=apply_name_choices)
    exec(compile(ast.Module(body=function.body[start:end+1], type_ignores=[]), filename, 'exec'), environment)
    assert read_json(str(tmp_path/baseline.NAMES))['cities']['C1'] == 'Fresh generated'
    assert environment['generated_names']['cities']['C1'] == 'Fresh generated'
    assert environment['named']['cities']['C1'] == 'Authored'
    save = next(node for node in ast.walk(function) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name) and node.func.id == 'save_generated_lore')
    assert {arg.arg for arg in save.keywords} >= {'generated_names', 'names_used'}


def test_dropping_reader_caches_does_not_delete_sealed_naming_evidence(tmp_path):
    from world.publication_journal import invalidate
    saved(tmp_path)
    receipt = tmp_path / baseline.FILE
    original = receipt.read_bytes()
    invalidate(str(tmp_path))
    assert receipt.read_bytes() == original
    assert baseline.inspect(tmp_path)["status"] == "verified"
