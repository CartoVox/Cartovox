"""Concurrent publication retains prior data and reports manuscript conflicts."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading

import numpy as np
import pytest
from test_gazetteer import build_world
from test_scene_handoff import command

from test_regional_refinement import parent, _project
from world import (
    regional_refinement as rr,
    regional_projects as rp,
    atlas_freshness as af,
)
from world import regional_refinement_settings
from world.manuscript import (
    create_book,
    create_chapter,
    read_chapter,
    save_chapter,
    update_manuscript,
)
from world.manuscript.base import ManuscriptConflict


def test_refinement_array_writers_use_distinct_temporary_files(tmp_path, monkeypatch):
    both = threading.Barrier(2)
    names = []
    real = rr.np.savez_compressed
    def write(path, **arrays):
        names.append(str(path))
        real(path, **arrays)
        both.wait(timeout=5)
    monkeypatch.setattr(rr.np, 'savez_compressed', write)
    result = {'elevation': np.zeros((2, 2)), 'window': dict(row0=0,row1=2,col0=0,col1=2,factor=2,dlat=1,dlon=1),
              'dy_km': 1, 'sea_level': 0}
    with ThreadPoolExecutor(2) as pool:
        tasks = [pool.submit(rr._save_arrays, str(tmp_path), result, 'same') for _ in range(2)]
        for task in tasks:
            task.result(timeout=10)
    assert len(set(names)) == 2
    assert sorted(path.name for path in tmp_path.iterdir()) == ['refinement.npz']


def test_failed_refinement_record_keeps_previous_arrays_and_sheets(parent, tmp_path, monkeypatch):
    import shutil
    source, fields, town = parent
    root = tmp_path / 'world'
    shutil.copytree(source, root, ignore=shutil.ignore_patterns('regional_projects.json', regional_refinement_settings.CACHE_DIR))
    project = _project(root, town['lat'], town['lon'], 600)
    request = dict(action='refine', project_id=project['id'], factor=2)
    rp.update_regional_projects(str(root), request)
    previous = rp.load_regional_projects(str(root))['projects'][0]
    sheet = rr.refined_sheet(str(root), previous, 'relief')
    before = {str(p.relative_to(root)): p.read_bytes() for p in (root / regional_refinement_settings.CACHE_DIR).rglob('*') if p.is_file()}
    metadata = (root / rp.PROJECT_FILE).read_bytes()
    def fail(*args):
        raise OSError('record publication failed')
    monkeypatch.setattr(rp, '_write_projects', fail)
    with pytest.raises(OSError, match='record publication'):
        rp.update_regional_projects(str(root), {**request, 'factor':4})
    assert (root / rp.PROJECT_FILE).read_bytes() == metadata
    assert all((root / path).read_bytes() == body for path, body in before.items())
    assert rr.refined_sheet(str(root), previous, 'relief') == sheet
    monkeypatch.undo()
    current = rp.update_regional_projects(str(root), {**request, 'factor':4})['projects'][0]
    folder = Path(rr.refinement_dir(str(root), current['id']))
    assert [p.name for p in folder.iterdir()] == ['generation-' + current['refinement']['input_digest']]


def test_plate_stamps_merge_concurrent_records(tmp_path, monkeypatch):
    for name in ('one.png', 'two.png'):
        (tmp_path / name).write_bytes(name.encode())
    monkeypatch.setattr(af, 'sources', lambda root: {'ground':'g','labels':'l'})
    from world import pdf_atlas
    monkeypatch.setattr(pdf_atlas, '_world_facts', lambda root: {})
    entered, release, second_read = threading.Event(), threading.Event(), threading.Event()
    real = af._json
    reads = []
    def read(root, name):
        value = real(root, name)
        if name == af.PROVENANCE_FILE:
            reads.append(1)
            if len(reads) == 1:
                entered.set()
                assert release.wait(5)
            else:
                second_read.set()
        return value
    monkeypatch.setattr(af, '_json', read)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(af.stamp_plates, str(tmp_path), [{'path':'one.png'}])
        assert entered.wait(5)
        second = pool.submit(af.stamp_plates, str(tmp_path), [{'path':'two.png'}])
        second_read.wait(.2)
        release.set()
        assert first.result(timeout=5) and second.result(timeout=5)
    assert set(json.loads((tmp_path / af.PROVENANCE_FILE).read_text())['plates']) == {'one.png','two.png'}


def test_scene_start_and_stale_prose_save_cannot_overwrite_each_other(tmp_path, monkeypatch):
    root = build_world(tmp_path)
    create_book(str(root), 'Journey')
    create_chapter(str(root), 'Journey', 'One', markdown='The original prose stays.\n')
    request = command(root)
    from world.manuscript import handoff
    entered, release, writer_started = threading.Event(), threading.Event(), threading.Event()
    original = handoff.os.replace
    target = root / 'codex' / 'novels' / 'Journey' / 'One.md'
    def replace(source, destination):
        if '.scene-start-' in str(source) and Path(destination) == target:
            entered.set()
            assert release.wait(5)
        return original(source, destination)
    monkeypatch.setattr(handoff.os, 'replace', replace)
    def save():
        writer_started.set()
        return save_chapter(str(root), 'Journey', 'One', 'Another draft\n', base_version=request['base_version'])
    with ThreadPoolExecutor(2) as pool:
        scene = pool.submit(update_manuscript, str(root), request)
        assert entered.wait(5)
        prose = pool.submit(save)
        assert writer_started.wait(5)
        # Let an unprotected writer reach publication; protected writers wait.
        try:
            prose.result(timeout=.2)
        except TimeoutError:
            pass
        finally:
            release.set()
        assert scene.result(timeout=5)['handoff']['scene'] == 's1'
        with pytest.raises(ManuscriptConflict):
            prose.result(timeout=5)
    assert read_chapter(str(root), 'Journey', 'One')['markdown'].startswith('The original prose stays.')
