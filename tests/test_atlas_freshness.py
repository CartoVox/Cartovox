"""An edition never silently mixes old ink with current reference data."""
import json
from pathlib import Path
import shutil

import pytest
from PIL import Image

from atlas_helpers import stamp_atlas
from test_pdf_atlas import _atlas_world as _book_world, _world
from world.atlas_freshness import AtlasNeedsReview, AtlasSourceChanged, sources
from world.pdf_atlas import atlas_plan, export_pdf_atlas
from world.jobs import GenerationCancelled


def rewrite(root, file, change):
    path = Path(root) / file
    value = json.loads(path.read_text())
    change(value)
    path.write_text(json.dumps(value))


def test_unverified_legacy_sheets_need_explicit_review(tmp_path):
    world = _world(tmp_path)
    (Path(world) / 'atlas-provenance.json').unlink()
    plan = atlas_plan(world)
    assert plan['available'] and not plan['ready']
    assert plan['freshness']['status'] == 'unknown'
    with pytest.raises(AtlasNeedsReview):
        export_pdf_atlas(world)
    assert atlas_plan(world, allow_older=True)['ready']


def test_rename_blocks_named_sheets_but_not_an_unlettered_sheet(tmp_path):
    world = _book_world(tmp_path)
    rewrite(world, 'world_summary.json', lambda row: row['names']['cities'].update(C1='New Tonoshima'))
    rewrite(world, 'world.json', lambda row: row.update(health={'maps_stale': True}))
    named = atlas_plan(world)
    assert not named['ready'] and named['freshness']['status'] == 'older'
    assert all(row['status'] == 'older' for row in named['freshness']['plates'])
    assert atlas_plan(world, labelled=False)['ready']
    with pytest.raises(AtlasNeedsReview):
        export_pdf_atlas(world)


def test_only_lettered_names_and_title_sources_make_their_sheets_older(tmp_path):
    from studio_routes.jobs import refresh_labels_after_edit
    from world.atlas_freshness import freshness, label_refresh_plates, stamp_plates
    from world.manifest import update_manifest
    from world.pdf_atlas import plate_sequence

    world = _world(tmp_path)
    plates = plate_sequence(world)
    refs = (['cities:C1'], ['rivers:R1'], ['lands:land_2'])
    records = [
        {'file': Path(plate['file']).stem, 'path': f"plates/{plate['file']}",
         'title': plate['title'], 'title_ref': ('realms:C2' if index == 2 else None),
         'label_audit': {'name_refs': keys}}
        for index, (plate, keys) in enumerate(zip(plates, refs))
    ]
    rewrite(world, 'world_summary.json', lambda row: row.update(
        atlas_plates=records, names={'world': 'Hanahara', 'cities': {'C1': 'Seat', 't1': 'Unseen'},
                                    'rivers': {'R1': 'Flow'}, 'realms': {'C2': 'Reach'}}))
    Path(world, 'physiography.json').write_text(
        json.dumps({'regions': [{'id': 'land_2', 'name': 'Meadow'}]}))
    assert stamp_plates(world, records)

    def statuses():
        return [row['status'] for row in freshness(world, plates)['plates']]

    def change(bucket, key, name):
        rewrite(world, 'world_summary.json', lambda row: row['names'][bucket].update({key: name}))
        update_manifest(world, {'health': {'maps_stale': True, 'labels_changed': 12.5}})

    change('cities', 't1', 'Unseen with a longer name')
    assert statuses() == ['current', 'current', 'current']
    assert refresh_labels_after_edit('world_book', world, None, {}) is None
    health = json.loads(Path(world, 'world.json').read_text())['health']
    assert not health['maps_stale'] and health['atlas_label_notice']['key'].startswith("The changed names")

    change('rivers', 'R1', 'Flowing through the ancient valley')
    assert statuses() == ['current', 'older', 'current']
    assert label_refresh_plates(world) == (records[1]['file'],)
    assert stamp_plates(world, records[1:2])

    rewrite(world, 'physiography.json', lambda row: row['regions'][0].update(name='Long Meadow'))
    assert statuses() == ['current', 'current', 'older']
    assert label_refresh_plates(world) == (records[2]['file'],)
    assert stamp_plates(world, records[2:])

    change('realms', 'C2', 'A new title')
    assert statuses() == ['current', 'current', 'older']
    assert stamp_plates(world, records[2:])

    rewrite(world, 'world_summary.json', lambda row: row['names'].update(world='Another world'))
    assert statuses() == ['older', 'older', 'older']
    assert stamp_plates(world, records)
    rewrite(world, 'world_config.json', lambda row: row.update(palette='portolan'))
    assert label_refresh_plates(world) == tuple(row['file'] for row in records)


def test_saved_sheets_have_no_current_gazetteer_and_state_provenance_in_pdf(tmp_path):
    from pypdf import PdfReader
    world = _book_world(tmp_path)
    rewrite(world, 'world_summary.json', lambda row: row['names']['cities'].update(C1='New Tonoshima'))
    result = export_pdf_atlas(world, allow_older=True)
    assert result['edition'] == 'saved_sheets' and result['gazetteer']['pages'] == 0
    assert result['legend']['pages'] == 0
    text = ' '.join(' '.join(page.extract_text().split()) for page in PdfReader(result['path']).pages)
    assert 'New Tonoshima' not in text and 'current gazetteer' in text
    assert 'not certified current' in text


def test_terrain_change_also_invalidates_unlettered_sheets(tmp_path):
    world = _world(tmp_path)
    rewrite(world, 'world_config.json', lambda row: row.update(radius_km=4200))
    assert not atlas_plan(world, labelled=False)['ready']
    assert atlas_plan(world, labelled=False)['freshness']['status'] == 'older'


def test_provenance_survives_copy_or_backup_and_ignores_display_cache(tmp_path):
    world = _world(tmp_path)
    copy = tmp_path / 'preserved'
    shutil.copytree(world, copy)
    assert atlas_plan(str(copy))['ready']
    (copy / 'geological_sites.json').write_text('{"cache":true}')
    (copy / 'map-display.png').write_bytes(b'cache')
    rewrite(str(copy), 'world.json', lambda row: row.update(active_revision='r999', updated_at='later'))
    assert atlas_plan(str(copy))['ready']


def test_a_replaced_png_loses_its_provenance_until_it_is_redrawn(tmp_path):
    world = _world(tmp_path)
    Image.new('RGB', (90, 45), 'red').save(Path(world) / 'plates' / '00-world.png')
    assert atlas_plan(world)['freshness']['status'] == 'unknown'
    stamp_atlas(world)
    assert atlas_plan(world)['ready']


def test_missing_requested_sheet_is_listed_and_current_export_waits(tmp_path):
    world = _world(tmp_path)
    rewrite(world, 'world_summary.json', lambda row: row.update(atlas_render={
        'deferred':[{'file':'13-unfinished','kind':'region','title':'Unfinished realm'}]}))
    plan = atlas_plan(world)
    assert not plan['ready'] and plan['freshness']['not_drawn'] == 1
    assert plan['freshness']['plates'][-1]['status'] == 'not_drawn'
    assert atlas_plan(world, allow_older=True)['ready']


def test_a_deleted_recorded_sheet_is_not_silently_left_out(tmp_path):
    world = _book_world(tmp_path)
    (Path(world) / 'plates' / '01-karesato.png').unlink()
    plan = atlas_plan(world)
    assert not plan['ready'] and plan['freshness']['not_drawn'] == 1
    missing, = [row for row in plan['freshness']['plates'] if row['status'] == 'not_drawn']
    # A missing sheet is named as it would be drawn again.
    assert missing['file'] == '01-karesato.webp'


def test_deferred_proof_uses_requested_lettering_and_deduplicates_missing_files(tmp_path):
    from world.atlas_freshness import freshness
    from world.pdf_atlas import plate_sequence
    world = _world(tmp_path)
    rewrite(world, 'world_summary.json', lambda row: row.update(
        atlas_plates=[{'file': '13-waiting-unlabelled', 'variant': 'unlabelled',
                       'title': 'Waiting', 'path': 'plates/13-waiting-unlabelled.png'}],
        atlas_render={'deferred': [{'file': '13-waiting', 'title': 'Waiting',
                                   'label_output': 'unlabelled'}]}))
    named = freshness(world, plate_sequence(world))
    clean = freshness(world, plate_sequence(world, labelled=False), labelled=False)
    assert named['not_drawn'] == 0
    assert clean['not_drawn'] == 1
    assert clean['plates'][-1]['file'] == '13-waiting-unlabelled.png'


@pytest.mark.parametrize('change', ['names', 'image', 'config'])
def test_source_change_during_binding_keeps_previous_pdf(tmp_path, change):
    world = _world(tmp_path)
    target = Path(world) / 'exports' / 'atlas-a4.pdf'
    target.parent.mkdir()
    target.write_bytes(b'previous edition')
    def changed(fraction, message):
        if change == 'names':
            rewrite(world, 'world_summary.json', lambda row: row['names'].update(world='Changed while binding'))
        elif change == 'config':
            rewrite(world, 'world_config.json', lambda row: row.update(radius_km=1000))
        else:
            Image.new('RGB', (90, 45), 'red').save(Path(world) / 'plates' / '00-world.png')
    with pytest.raises(AtlasSourceChanged):
        export_pdf_atlas(world, progress=changed)
    assert target.read_bytes() == b'previous edition'
    assert sorted(path.name for path in target.parent.iterdir()) == ['atlas-a4.pdf']


def test_cancel_during_binding_keeps_previous_pdf(tmp_path):
    world = _world(tmp_path)
    target = Path(world) / 'exports' / 'atlas-a4.pdf'
    target.parent.mkdir()
    target.write_bytes(b'previous edition')
    stopped = False
    def progress(*args):
        nonlocal stopped
        stopped = True
    def stop():
        if stopped:
            raise GenerationCancelled('Stopped')
    with pytest.raises(GenerationCancelled):
        export_pdf_atlas(world, progress=progress, stop=stop)
    assert target.read_bytes() == b'previous edition'


def test_a_saved_edition_shows_a_later_edit_and_guarded_download_does_not_rebind(tmp_path):
    from studio_routes.world_exports import get_pdf_atlas
    world = _world(tmp_path)
    result = export_pdf_atlas(world)
    assert atlas_plan(world)['saved_editions'][0]['status'] == 'current'
    rewrite(world, 'world_summary.json', lambda row: row['names'].update(world='Later world'))
    assert atlas_plan(world)['saved_editions'][0]['status'] == 'older'
    response = get_pdf_atlas('world_book', world, {'saved':['1'], 'source_fingerprint':[result['source_fingerprint']]}, {})
    assert response.path == result['path']
    wrong = get_pdf_atlas('world_book', world, {'saved':['1'], 'source_fingerprint':['wrong']}, {})
    assert wrong.status == 409


def test_server_quick_export_and_job_enforce_the_freshness_review(tmp_path):
    from studio_routes.world_exports import get_pdf_atlas
    from studio_routes.jobs import post_pdf_atlas
    world = _world(tmp_path)
    rewrite(world, 'world.json', lambda row: row.update(health={'maps_stale':True}))
    assert get_pdf_atlas('world_book', world, {}, {}).status == 409
    launched = []
    context = {'launch': lambda spec: (launched.append(spec) or {'world_id':'world_book'}, 202)}
    assert post_pdf_atlas('world_book', world, {}, context).status == 409
    assert launched == []
    assert post_pdf_atlas('world_book', world, {'allow_older':True}, context).status == 202
    assert launched[0].kind == 'atlas_pdf' and launched[0].cancellable


def test_failed_redraw_or_changed_source_never_overwrites_finished_sheet(tmp_path, monkeypatch):
    from world import atlas, deferred_atlas
    world = _world(tmp_path)
    target = str(Path(world) / 'plates' / '00-world.png')
    original = Path(target).read_bytes()
    def failed(*args, **kwargs):
        Path(args[7]).write_bytes(b'partial')
        raise MemoryError('Cannot complete')
    monkeypatch.setattr(atlas, 'render_atlas', failed)
    with pytest.raises(MemoryError):
        deferred_atlas._render_published(*([None]*7 + [target]), world_dir=world, expected=sources(world))
    assert Path(target).read_bytes() == original
    before = sources(world)
    def changed(*args, **kwargs):
        Image.new('RGB', (90,45), 'red').save(args[7])
        rewrite(world, 'world_summary.json', lambda row: row['names'].update(world='Concurrent rename'))
    monkeypatch.setattr(atlas, 'render_atlas', changed)
    with pytest.raises(AtlasSourceChanged):
        deferred_atlas._render_published(*([None]*7 + [target]), world_dir=world, expected=before)
    assert Path(target).read_bytes() == original


def test_cancelled_pdf_runner_reaches_a_terminal_state(tmp_path):
    from world.atlas_job_runners import PdfAtlasSpec, run_pdf_atlas
    world = _world(tmp_path)
    class Handle:
        outcome = None
        def cancel(self):
            raise GenerationCancelled('Requested stop')
        def cancelled(self, error, message, log_line):
            self.outcome = ('cancelled', message)
        def fail(self, *args):
            self.outcome = ('failed', str(args))
    handle = Handle()
    run_pdf_atlas(handle, PdfAtlasSpec(world, 'a4', True, 'margins'))
    assert handle.outcome[0] == 'cancelled' and 'previous PDF' in handle.outcome[1]


def test_binding_preserves_unrelated_view_freshness(tmp_path):
    from world.regional_refinement import overlay_stamp
    from world.render_cache import view_revision

    world = _world(tmp_path)
    before = (overlay_stamp(world), view_revision(world, 'relief'))
    export_pdf_atlas(world)
    assert (overlay_stamp(world), view_revision(world, 'relief')) == before


def test_provenance_publication_failure_restores_previous_edition(tmp_path, monkeypatch):
    from world import pdf_atlas
    world = _world(tmp_path)
    first = export_pdf_atlas(world)
    target = Path(first['path'])
    pdf, record = target.read_bytes(), Path(str(target) + '.json').read_bytes()
    replace = pdf_atlas.os.replace
    failed = False
    def interrupted(source, destination):
        nonlocal failed
        if str(destination) == str(target) + '.json' and not failed:
            failed = True
            raise OSError('Disk write failed')
        return replace(source, destination)
    monkeypatch.setattr(pdf_atlas.os, 'replace', interrupted)
    with pytest.raises(OSError, match='Disk write'):
        export_pdf_atlas(world)
    assert target.read_bytes() == pdf and Path(str(target) + '.json').read_bytes() == record


def test_moving_the_world_folder_keeps_its_plates_current(tmp_path):
    # A new world is renamed after its name once its plates are stamped,
    # which rewrites the saved config's out_dir; that is where the world is
    # kept, not what its plates were drawn from.
    world = _world(tmp_path)
    rewrite(world, 'world_config.json', lambda row: row.update(out_dir=str(tmp_path / 'old-folder')))
    stamp_atlas(world)
    assert atlas_plan(world)['ready']
    moved = tmp_path / 'renamed-world'
    shutil.move(world, moved)
    rewrite(str(moved), 'world_config.json', lambda row: row.update(out_dir=str(moved)))
    plan = atlas_plan(str(moved))
    assert plan['ready'] and plan['freshness']['status'] == 'current'
    assert all(row['status'] == 'current' for row in plan['freshness']['plates'])
