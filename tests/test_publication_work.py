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

    def products(root, plan, cache, cancelled, completed, **_):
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
        work.launch(target)
        assert work.status(target)["state"] == "writing"
        assert publication.last_completed_build_id(target) == key
    assert entered.wait(5)
    assert work.status(target)['state'] == 'writing'
    assert not publication.verify(target)['verified']
    assert work.needed('/api/worlds/named/file/codex/_generated/Overview.md')
    assert not work.needed('/api/worlds/named/file/06_temperature_annual.png')
    assert not work.needed('/api/worlds/named/file/previews/live-biomes.png')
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


def test_the_atlas_waits_for_its_own_sheets_only(tmp_path, monkeypatch):
    """Its city plans are listed in the summary long before the Compendium,
    the handbooks and the checks are written."""
    from world import publication, publication_work as work

    root = tmp_path/'world'
    map_files(root)
    publication.map_ready(root, {'seed': 123})
    drawn, release = threading.Event(), threading.Event()

    def products(directory, plan, cache, cancelled, completed, **_):
        assert drawn.wait(5)
        completed('cities')
        completed('summary')
        assert release.wait(5)
        return passed()

    monkeypatch.setattr(work, '_products', products)
    base = '/api/worlds/w'
    for path in ('plates', 'plate-preview/city_plans/a.webp', 'file/city_plans/a.png', 'file/plates/a.webp'):
        assert work.needed(f'{base}/{path}') and work.listed(f'{base}/{path}')
    for path in ('codex', 'file/WORLDBOOK.md', 'plate-zoom', 'town-plans', 'flags'):
        assert work.needed(f'{base}/{path}') and not work.listed(f'{base}/{path}')
    answers = []
    atlas = threading.Thread(target=lambda: answers.append(work.wait(root, only_listed=True)))
    atlas.start()
    atlas.join(.1)
    assert atlas.is_alive()
    drawn.set()
    atlas.join(5)
    assert answers == [True]
    assert work.status(root)['state'] == 'writing'
    release.set()
    assert work.wait(root) and work.wait(root, only_listed=True)

    # A library that stops before its sheets are drawn answers as before.
    other = tmp_path/'other'
    map_files(other)
    publication.map_ready(other, {'seed': 123})
    def broken(*_, **_options):
        raise ValueError('no')
    monkeypatch.setattr(work, '_products', broken)
    assert not work.wait(other, only_listed=True)


def test_resume_from_journal_after_process_exit_pause_and_retry(tmp_path, monkeypatch):
    from world import publication, publication_work as work

    root = tmp_path/'world'
    key = map_files(root)
    publication.map_ready(root, {'seed': 123})
    assert publication.recover(root) == {'verified': False, 'map_ready': True, 'build_id': key}
    entered, release = threading.Event(), threading.Event()

    def resume(directory, plan, cache, cancelled, completed, **_):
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


def test_failed_writer_reports_a_safe_reason_and_keeps_the_map(tmp_path, monkeypatch):
    from world import publication, publication_work as work

    root = tmp_path/'world'
    map_files(root)
    publication.map_ready(root, {'seed': 123})

    def denied(*args, **_):
        raise PermissionError(str(root))

    monkeypatch.setattr(work, '_products', denied)
    work.status(root)
    assert work._active[str(root)].done.wait(5)
    progress = work.status(root)
    assert progress['state'] == 'failed' and progress['error'] == 'access'
    assert str(root) not in str(progress)
    monkeypatch.setattr(work, '_products', lambda *args, **_: passed())
    assert work.wait(root)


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


def test_drawing_the_atlas_keeps_the_seal_but_changing_ground_breaks_it(tmp_path):
    from world import publication
    from world.manifest import atomic_write_json

    root = tmp_path/'build'
    key = map_files(root)
    publication.map_ready(root, {'seed': 42})
    publication.finish(root, continuation=key, validated=passed)
    (root/'plates').mkdir()
    (root/'plates'/'world.webp').write_bytes(b'map')
    path = str(root/'world_summary.json')
    atomic_write_json(path, {'seed': 42, 'atlas_render': {'complete': True}, 'atlas_plates': [{}]})
    assert publication.verify(root)['verified']
    atomic_write_json(path, {'seed': 41})
    assert not publication.verify(root)['verified']


def test_first_view_keeps_only_matching_intact_plate_pairs(tmp_path, monkeypatch):
    from pathlib import Path
    from world import data_sheets, deferred_atlas
    from world.publication_reuse import PublicationReuse

    root = tmp_path/'world'
    (root/'plates').mkdir(parents=True)
    named, bare = (root/'plates'/f'{name}.webp' for name in ('world', 'bare'))
    draws = []

    def render(*args, companion_path, expected, **_):
        draws.append(expected)
        for path in (Path(args[7]), Path(companion_path)):
            path.write_bytes(path.name.encode())

    monkeypatch.setattr(deferred_atlas, '_render_published', render)

    def open_atlas(labels):
        cache = PublicationReuse(root, name='deferred-plates')
        deferred_atlas._cached_plate(*([None]*7), str(named), cache=cache,
                                     plate={'width_px': 1000}, quality='draft',
                                     expected={'labels': labels}, companion_path=str(bare))
        assert named.read_bytes() == b'world.webp' and bare.read_bytes() == b'bare.webp'
        data_sheets.retire_plates(root)
        assert not named.exists() and not bare.exists()

    open_atlas('north')
    open_atlas('north')
    assert len(draws) == 1
    (root/'plates'/'retired'/bare.name).write_bytes(b'damaged')
    open_atlas('north')
    open_atlas('south')
    assert len(draws) == 3


def test_first_analytical_view_requests_axes_but_catalogue_draws_nothing(tmp_path, monkeypatch):
    import json
    from studio_routes.world_reference_reads import get_maps
    from world import data_sheets, map_frame
    from world.map_catalog import _view_row

    root = tmp_path/'world'
    map_files(root)
    name = '16_tidal_range.png'
    (root/'world_summary.json').write_text(json.dumps({'data_sheets': {'keys': {name: 'one'}}}))
    requests = []
    monkeypatch.setattr(data_sheets, 'ensure', lambda _, file: requests.append(file))
    row = _view_row('world', str(root), {'id': 'tides', 'filename': name, 'framed': True})
    assert row['sheet_on_demand'] and row['frame_on_demand'] == name and not requests
    monkeypatch.setattr(map_frame, 'plate_frame', lambda *_: {'width': 0.95})
    response = get_maps('world', str(root), {'part': ['frame'], 'file': [name]}, {})
    assert response.body == {'geo_frame': {'width': 0.95}}
    assert requests == [name]
    assert get_maps('world', str(root), {'part': ['frame'], 'file': ['../other']}, {}).status == 400


def test_worker_inherits_thread_limit_and_world_context():
    from contextvars import ContextVar
    from world.generation_performance import current_limit, worker_limit
    from world.publication_work import Product, run_products

    biome = ContextVar("test_biome", default='unknown')
    biome.set('forest')
    values = []
    with worker_limit(1):
        run_products([Product('city', (), lambda: values.append((current_limit(), biome.get())))])
    assert values == [(1, 'forest')]


def test_journal_updates_preserve_on_demand_sheet_policy(tmp_path):
    from world import publication, publication_journal
    from world.manifest import atomic_write_json

    world, staged = tmp_path/'world', tmp_path/'copy'
    key = map_files(world)
    publication.map_ready(world, {'seed': 42})
    publication.finish(world, continuation=key, validated=passed)
    staged.mkdir()
    summary = staged/'world_summary.json'
    sheet = staged/'12_civilisation.png'
    atomic_write_json(str(summary), {'seed': 42, 'lore': {'goods': []}, 'atlas_plates': []})
    sheet.write_bytes(b'sheet')
    journal = publication_journal._reseal(
        world, staged, {summary.name: summary, sheet.name: sheet}, None, 'trade')
    for path in (summary, sheet, journal):
        path.replace(world/path.name)
    assert publication.verify(world)['verified']


def test_only_a_live_handoff_with_unchanged_evidence_reuses_checks(tmp_path, monkeypatch):
    from world import publication_work as work, scientific_validation
    from world.manifest import atomic_write_json

    root = tmp_path / 'map'
    map_files(root)
    monkeypatch.setattr(scientific_validation, 'publication_checks', lambda _: passed())
    from world.edit_session import FILENAME as lease
    atomic_write_json(root / lease, dict(updated=0))
    checked = work.LocalChecks.run(root)
    atomic_write_json(root / lease, dict(updated=30))
    assert checked.reusable(root)
    (root / lease).unlink()
    assert checked.reusable(root)
    atomic_write_json(root / 'world_summary.json',
                      dict(seed=42, arms=[{}], flags=[], city_plans=[{}], lore_presentation={}))
    assert checked.reusable(root)
    atomic_write_json(root / 'world_summary.json', dict(seed=42, cradles=[{}]))
    assert not checked.reusable(root)
    atomic_write_json(root / 'world_summary.json', dict(seed=42))
    assert checked.reusable(root)
    (root / 'hydrology_graph.json').write_text('{}')
    assert not checked.reusable(root)
    checked = work.LocalChecks.run(root)
    (root / 'world_data.npz').unlink()
    assert not checked.reusable(root)


def test_a_vector_bundle_is_only_packed_for_changed_inputs_or_damage(tmp_path, monkeypatch):
    import zipfile
    from world.export import _package_vectors

    svg, features = tmp_path / 'map.svg', tmp_path / 'features.geojson'
    svg.write_bytes(b'<svg/>')
    features.write_bytes(b'{}')
    bundle = tmp_path / 'vectors_bundle.zip'
    _package_vectors(tmp_path, svg, features)
    with monkeypatch.context() as patch:
        patch.setattr(zipfile, 'ZipFile', lambda *a, **kw: pytest.fail('repacked an unchanged bundle'))
        _package_vectors(tmp_path, svg, features)
    features.write_bytes(b'{"new":true}')
    _package_vectors(tmp_path, svg, features)
    with zipfile.ZipFile(bundle) as archive:
        assert archive.read(features.name) == features.read_bytes()
    bundle.write_bytes(b'damaged')
    _package_vectors(tmp_path, svg, features)
    with zipfile.ZipFile(bundle) as archive:
        assert archive.read(svg.name) == svg.read_bytes()


def test_a_resumed_library_waits_for_the_map_but_not_for_a_reader(monkeypatch):
    import time
    from world import publication_work as work, server_activity
    monkeypatch.setattr(server_activity, 'quiet_for', lambda besides=0: 0.0)
    run = work._Run('build')
    waiting = threading.Thread(target=work._give_way, args=(run,))
    waiting.start()
    waiting.join(0.4)
    assert waiting.is_alive()
    run.wanted.set()
    waiting.join(5)
    assert not waiting.is_alive()
    # An author who never pauses still gets the library, and a quiet one at once.
    run = work._Run('build', started=time.monotonic() - work.QUIET_LIMIT_SECONDS)
    work._give_way(run)
    monkeypatch.setattr(server_activity, 'quiet_for', lambda besides=0: 60.0)
    work._give_way(work._Run('build'))


def test_a_child_with_only_the_library_left_gives_way():
    import os
    import subprocess
    import sys
    if os.name == 'nt':
        pytest.skip('priority classes are read differently there')
    code = ('import os, threading\n'
            'from world.performance import BACKGROUND_NICE, give_way\n'
            'stop = threading.Event(); t = threading.Thread(target=stop.wait); t.start()\n'
            'assert give_way()\n'
            'ids = [0] + ([t.native_id] if os.path.isdir("/proc/self/task") else [])\n'
            'assert all(os.getpriority(os.PRIO_PROCESS, i) >= BACKGROUND_NICE for i in ids)\n'
            'stop.set()\n')
    subprocess.run([sys.executable, '-c', code], check=True, timeout=60)


def test_the_simulation_is_let_go_once_its_checkpoint_is_written():
    import weakref
    from world.publication_work import _Once

    class Simulation:
        pass
    sim, wrote = Simulation(), []
    alive = weakref.ref(sim)

    def write(root, held=sim):
        wrote.append((root, held is not None))
    once = _Once(write)
    assert once
    del sim, write
    once('world')
    once('world')
    assert wrote == [('world', True)] and alive() is None


def test_a_world_whose_library_cannot_be_written_can_still_be_deleted(tmp_path, monkeypatch):
    """A full disk stopped the library, and every try to delete the world and
    make room was refused until the library was written."""
    import errno
    import http.client
    from pathlib import Path
    import studio
    from world import publication, publication_work as work

    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    root = Path(studio.worlds_dir()) / 'full-disk'
    assert tmp_path in root.parents
    root.parent.mkdir(parents=True)
    map_files(root)
    publication.map_ready(root, {'seed': 123})

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, 'No space left on device')

    monkeypatch.setattr(work, '_products', full)
    server, port = studio.create_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert not work.wait(root)
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
        client.request('DELETE', '/api/worlds/full-disk', headers={
            studio.SESSION_HEADER: server.atlas_session_token, 'Origin': f'http://127.0.0.1:{port}'})
        answer = client.getresponse()
        assert answer.status == 200, answer.read()
        assert not root.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
