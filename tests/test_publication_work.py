"""A map is useful before the rest is written. It isn't a verified build yet."""
from concurrent.futures import CancelledError
import threading

import pytest


def test_independent_products_overlap_but_readers_wait_for_both():
    from world.publication_work import Product, run_products

    barrier = threading.Barrier(2)
    output = []

    def draw(name):
        barrier.wait(timeout=4)
        output.append(name)

    run_products([
        Product('book', ('goods', 'arms'), lambda: output.append('book')),
        Product('goods', ('rain',), lambda: draw('goods')),
        Product('arms', ('realms',), lambda: draw('arms')),
    ], inputs={'rain', 'realms'})
    assert sorted(output[:2]) == ['arms', 'goods']
    assert output[2] == 'book'


def test_bad_dependencies_fail_before_any_writer_runs():
    from world.publication_work import Product, run_products
    for fields in [('missing',), ('vault',)]:
        with pytest.raises(ValueError):
            run_products([Product('first', (), pytest.fail), Product('vault', fields, pytest.fail)])


def test_stop_between_products_does_not_publish_dependants():
    from world.publication_work import Product, run_products
    stop = threading.Event()
    with pytest.raises(CancelledError):
        run_products([Product('goods', (), stop.set), Product('vault', ('goods',), pytest.fail)],
                     cancelled=stop.is_set)


def map_files(root):
    from world import publication
    from world.manifest import atomic_write_json
    import numpy as np

    root.mkdir()
    for file in ('world_config', 'world_summary', 'world_lore', 'atlas_source', 'hydrology_graph'):
        atomic_write_json(str(root / (file + '.json')), {"seed": 42})
    np.savez(root / 'world_data.npz', land=np.ones((4, 8), dtype=bool))
    state = publication.begin(root)
    publication.writing(root)
    return state['build_id']


def passed():
    return dict(passed=True, schema_version=1, checks=[], counts={})


def test_open_map_follows_create_rename_waits_for_writer_and_seals(tmp_path, monkeypatch):
    from world import publication, publication_work as work

    source, target = tmp_path/'temporary', tmp_path/'named'
    key = map_files(source)
    entered, release = threading.Event(), threading.Event()

    def products(root, plan, cache, cancelled, completed):
        assert root == str(target)
        assert plan == {'seed': 42}
        cache(root)
        completed('arms')
        assert release.wait(5)
        return passed()

    monkeypatch.setattr(work, '_products', products)
    with work.map_first(source, lambda: target):
        work.open_map(source, {'seed': 42}, lambda _root: entered.set())
        source.rename(target)
        assert not entered.is_set()
        assert publication.last_completed_build_id(target) == key
    assert entered.wait(5)
    assert work.status(target)['state'] == 'writing'
    assert not publication.verify(target)['verified']
    assert work.needed('/api/worlds/named/file/codex/_generated/Overview.md')
    assert not work.needed('/api/worlds/named/file/06_temperature_annual.png')
    assert not work.needed('/api/worlds/named/cell')
    assert not work.needed('/api/worlds/named/map-tile')
    release.set()
    assert work.wait(target)
    assert work.status(target)['state'] == 'complete'
    assert publication.verify(target)['verified']
    (target / '06_temperature_annual.png').write_bytes(b'on demand')
    assert publication.verify(target)['verified']
    (target / 'world_data.npz').write_bytes(b'damaged')
    assert not publication.verify(target)['verified']


def test_resume_from_journal_after_process_exit_pause_and_retry(tmp_path, monkeypatch):
    from world import publication, publication_work as work

    root = tmp_path/'world'
    key = map_files(root)
    publication.map_ready(root, {'seed': 123})
    assert publication.recover(root) == {'verified': False, 'map_ready': True, 'build_id': key}
    entered, release = threading.Event(), threading.Event()

    def resume(directory, plan, cache, cancelled, completed):
        assert plan['seed'] == 123 and cache is None
        entered.set()
        assert release.wait(5)
        if cancelled():
            raise CancelledError()
        return passed()

    monkeypatch.setattr(work, '_products', resume)
    assert work.status(root)['state'] == 'writing'
    assert entered.wait(5)
    assert work.status(root, 'pause')['state'] == 'stopping'
    release.set()
    assert work._active[str(root)].done.wait(5)
    assert work.status(root)['state'] == 'paused'
    assert publication.recover(root)['map_ready']
    assert work.wait(root) and publication.verify(root)['verified']
    with pytest.raises(RuntimeError):
        publication.finish(root, continuation='other', validated=passed)


def test_demand_draw_is_single_flight_keyed_and_safe_after_eviction(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from world import data_sheets, stage_checkpoint
    from world.map_catalog import build_opening_map_catalog

    path = tmp_path / 'test'
    map_files(path)
    name = '01_relief.png'
    (path / 'world_summary.json').write_text(json.dumps(
        {'data_sheets': {'keys': {name: 'first', '../other': 'bad'}}}))
    rendered = []

    def draw(root, filename, meta, folder):
        assert filename == name
        rendered.append(filename)
        for relative in data_sheets.outputs(filename):
            (Path(folder) / relative).write_bytes(b'image')

    monkeypatch.setattr(data_sheets, '_draw', draw)
    assert build_opening_map_catalog('test', str(path))['views'][0]['available']
    assert not rendered
    stamps = stage_checkpoint._output_stats(str(path))
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda _: data_sheets.ensure(path, name), range(5)))
    assert rendered == [name]
    assert stage_checkpoint._output_stats(str(path)) == stamps
    (path / name).unlink()
    data_sheets.ensure(path, name)
    (path / name).write_bytes(b'corrupt')
    data_sheets.ensure(path, name)
    assert rendered == [name]*3
    data_sheets.ensure(path, '../other')
    assert not (tmp_path/'other').exists()
