"""Saved canon edits reach atlas ink, metadata and fresh image addresses."""
import json
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from atlas_helpers import stamp_atlas
from professionalization_world import build_professionalization_world
from studio_routes.world_mutations import patch_lore_overrides, patch_name, patch_names_batch
from world.lore_override import lore_overrides_revision
from studio_routes.world_map_reads import get_plates
from world import atlas
from world.atlas_job_runners import AtlasVariantsSpec, run_atlas_variants
from world.manifest import read_json
from world.naming import names_revision


class Handle:
    def progress(self, *args):
        pass

    # Background plates report through the progress that also gives way to
    # a search or build (world/jobs.py JobHandle.yielding_progress).
    yielding_progress = progress

    def stop_requested(self):
        return False

    def log(self, *args):
        pass

    def complete(self, *args, **kwargs):
        self.completed = True

    def fail(self, exc, *args, **kwargs):
        raise exc


def test_atlas_redraw_preserves_unrelated_view_and_overlay_freshness(tmp_path):
    from world.regional_refinement import overlay_stamp
    from world.render_cache import view_revision
    from world.upsample import scaled_source_cache_key

    root = build_professionalization_world(tmp_path)
    world = str(root)
    stamp_atlas(world)
    before = (overlay_stamp(world), view_revision(world, 'relief'),
              scaled_source_cache_key(world, 'relief', 1))
    fields = (root / 'world_data.npz').read_bytes()
    handle = Handle()
    run_atlas_variants(handle, AtlasVariantsSpec(world, 'named', False, True, 'draft'))
    assert handle.completed
    assert (root / 'world_data.npz').read_bytes() == fields
    assert (overlay_stamp(world), view_revision(world, 'relief'),
            scaled_source_cache_key(world, 'relief', 1)) == before


def test_world_and_language_renames_redraw_saved_ink_without_simulation(tmp_path):
    root = build_professionalization_world(tmp_path)
    world = str(root)
    stamp_atlas(world)
    fields = (root / 'world_data.npz').read_bytes()
    original = (root / 'plates/00-world.png').read_bytes()
    before = get_plates('world_professionalization', world, {}, {}).body
    edited = patch_lore_overrides('world_professionalization', world,
        {'overrides': {'renames': {'world': 'The Renamed World'}},
         'revision': lore_overrides_revision(world)}, {})
    assert edited.status == 200
    # Renaming the world moves its folder to the new name (a9996f7c, named
    # world folders), so every later call addresses the moved folder.
    world_id = edited.body['folder']['world_id']
    assert world_id != 'world_professionalization'
    root = root.parent / world_id
    world = str(root)
    batch = patch_names_batch(world_id, world,
        {'selections': [{'entity_id': 'cities:C1', 'selected': 'Newhaven'}],
         'revision': names_revision(world)}, {})
    assert batch.status == 200
    assert get_plates(world_id, world, {}, {}).body['atlas_freshness']['status'] == 'older'
    handle = Handle()
    with patch.object(atlas, '_plate_heading', wraps=atlas._plate_heading) as heading:
        run_atlas_variants(handle, AtlasVariantsSpec(world, 'named', False, True, 'draft'))
    assert handle.completed
    # The actual renderer receives the new world title and canonical city name.
    assert heading.call_count >= 1
    assert 'The Renamed World' in str(heading.call_args)
    assert heading.call_args.args[1]['cities']['C1'] == 'Newhaven'
    # Redrawn sheets are stored as lossless WebP (a00d226a); the fixture's
    # PNG gives way to the redrawn sheet, whose pixels carry the new names.
    assert not (root / 'plates/00-world.png').exists()
    with Image.open(BytesIO(original)) as before_ink, \
            Image.open(root / 'plates/00-world.webp') as after_ink:
        assert before_ink.convert('RGBA').tobytes() != after_ink.convert('RGBA').tobytes()
    assert (root / 'world_data.npz').read_bytes() == fields
    summary = read_json(str(root / 'world_summary.json'))
    assert summary['names']['cities']['C1'] == 'Newhaven'
    assert summary['atlas_plates'][0]['title'] == 'The Renamed World'
    after = get_plates(world_id, world, {}, {}).body
    assert after['atlas_freshness']['status'] == 'current'
    old_named = next(row for row in before['plates'] if row['file'] == '00-world.png')
    new_named = next(row for row in after['plates'] if row['file'] == '00-world.webp')
    # The world id and the sheet's suffix in each address moved with the
    # folder and the redraw; what makes the image address fresh is its revision.
    rev = lambda url: url.rsplit('?rev=', 1)[1]
    assert rev(old_named['url']) != rev(new_named['url'])
    assert rev(old_named['preview_url']) != rev(new_named['preview_url'])
    # A later prose save must not mark freshly drawn labels stale again merely
    # because the persistent rename still differs from the generated base.
    patch_lore_overrides(world_id, world,
        {'overrides': {'renames': {'world': 'The Renamed World', 'cities': {'C1': 'Newhaven'}},
                       'notes': {'note': 'An ordinary prose edit'}},
         'revision': lore_overrides_revision(world)}, {})
    assert not read_json(str(root / 'world.json'))['health']['maps_stale']


def test_a_new_meaning_for_the_same_name_leaves_the_labels_current(tmp_path):
    root = build_professionalization_world(tmp_path)
    world = str(root)
    stamp_atlas(world)
    renamed = patch_name('world_professionalization', world, {
        'entity_id': 'cities:C1', 'selected': 'Saltmere', 'meaning': 'the salt lake',
        'revision': names_revision(world)}, {})
    assert renamed.status == 200
    assert read_json(str(root / 'world.json'))['health']['maps_stale']
    handle = Handle()
    run_atlas_variants(handle, AtlasVariantsSpec(world, 'named', False, True, 'draft'))
    assert not read_json(str(root / 'world.json'))['health']['maps_stale']
    # The meaning is not drawn on the map, so the redrawn labels stay current
    # and no "Derived maps are stale" notice asks for another redraw.
    meaning = patch_name('world_professionalization', world, {
        'entity_id': 'cities:C1', 'selected': 'Saltmere', 'meaning': 'salt water',
        'revision': names_revision(world)}, {})
    assert meaning.status == 200
    assert meaning.body['choice']['meaning'] == 'salt water'
    assert not read_json(str(root / 'world.json'))['health']['maps_stale']


def test_atlas_list_uses_redrawn_title_instead_of_original_filename(tmp_path):
    root = build_professionalization_world(tmp_path)
    old = root / 'plates/01-original-name.png'
    old.write_bytes((root / 'plates/00-world.png').read_bytes())
    summary = read_json(str(root / 'world_summary.json'))
    summary['atlas_plates'].append({'kind': 'continent', 'file': '01-original-name',
                                   'title': 'Current Canon Title'})
    (root / 'world_summary.json').write_text(json.dumps(summary))
    records = get_plates('world_professionalization', str(root), {}, {}).body
    plate = next(row for row in records['plates'] if row['file'] == old.name)
    assert plate['title'] == 'Current Canon Title — labeled'


def test_a_rename_during_the_redraw_is_drawn_by_it(tmp_path):
    """The Studio starts the label redraw itself after a rename; a second
    rename while it draws changed the names under it, and the redraw
    failed with the plates stale. It draws again with the latest names."""
    from world.atlas_freshness import AtlasSourceChanged
    from world import deferred_atlas
    calls = []

    def redraw(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise AtlasSourceChanged('names changed')
        return {"completed_plate_count": 1, "requested_plate_count": 1, "skipped": [],
                "stopped": False, "atlas_render": {}}

    root = build_professionalization_world(tmp_path)
    handle = Handle()
    with patch.object(deferred_atlas, 'render_saved_atlas_variants', side_effect=redraw):
        run_atlas_variants(handle, AtlasVariantsSpec(str(root), 'named', False, True, 'draft'))
    assert handle.completed and len(calls) == 2
    assert read_json(str(root / 'world.json'))['health']['maps_stale'] is False


def test_a_second_rename_reselects_its_plates_during_an_automatic_redraw(tmp_path, monkeypatch):
    from world import atlas_freshness, deferred_atlas

    root = build_professionalization_world(tmp_path)
    handle = Handle()
    pending = [("00-world",), ("00-world", "01-continent")]
    monkeypatch.setattr(atlas_freshness, "label_refresh_plates", lambda _root: pending.pop(0))
    calls = []

    def draw(_root, *, only, **_options):
        calls.append(only)
        if len(calls) == 1:
            raise atlas_freshness.AtlasSourceChanged("names changed")
        return {"completed_plate_count": len(only), "requested_plate_count": len(only)}

    monkeypatch.setattr(deferred_atlas, "render_saved_atlas_variants", draw)
    run_atlas_variants(handle, AtlasVariantsSpec(
        str(root), "named", False, True, "draft", plates=("00-world",), select_changed_labels=True))
    assert handle.completed
    assert calls == [("00-world",), ("00-world", "01-continent")]


def test_failed_redraw_keeps_stale_state_and_previous_plate(tmp_path):
    root = build_professionalization_world(tmp_path)
    world = str(root)
    stamp_atlas(world)
    original = (root / 'plates/00-world.png').read_bytes()
    edited = patch_lore_overrides('world_professionalization', world,
        {'overrides': {'renames': {'world': 'New World'}},
         'revision': lore_overrides_revision(world)}, {})
    # The folder follows the new name (a9996f7c).
    world_id = edited.body['folder']['world_id']
    root = root.parent / world_id
    world = str(root)
    class Failed(Handle):
        def fail(self, exc, *args, **kwargs):
            self.error = str(exc)
    handle = Failed()
    with patch.object(atlas, 'render_atlas', side_effect=MemoryError('Drawing ran out of memory')):
        run_atlas_variants(handle, AtlasVariantsSpec(world, 'named', False, True, ''))
    assert 'memory' in handle.error
    assert (root / 'plates/00-world.png').read_bytes() == original
    assert read_json(str(root / 'world_summary.json'))['names']['world'] == 'New World'
    assert read_json(str(root / 'world.json'))['health']['maps_stale']
    assert get_plates(world_id, world, {}, {}).body['atlas_freshness']['can_refresh']


def test_plate_list_attaches_individual_proof_for_both_letterings(tmp_path):
    root = build_professionalization_world(tmp_path)
    world = str(root)
    stamp_atlas(world)
    (root / 'plates/01-unverified.png').write_bytes((root / 'plates/00-world.png').read_bytes())
    summary_path = root / 'world_summary.json'
    summary = json.loads(summary_path.read_text())
    summary['names']['cities']['C1'] = 'Newhaven'
    summary_path.write_text(json.dumps(summary))
    records = get_plates(root.name, world, {}, {}).body
    by_file = {row['file']: row for row in records['plates']}
    assert by_file['00-world.png']['freshness']['status'] == 'older'
    assert 'names have changed' in by_file['00-world.png']['freshness']['reason']
    assert by_file['00-world-unlabelled.png']['freshness']['status'] == 'current'
    assert by_file['01-unverified.png']['freshness']['status'] == 'unknown'
    assert records['atlas_freshness_by_lettering']['unlabelled']['current']
    costs = records['atlas_sheet_costs']
    for kind in ('world', 'continents', 'regions'):
        assert 0 < costs['draft'][kind] <= costs['publication'][kind]
    assert all('freshness' not in row for row in records['plates'] if row['kind'] == 'city')

    config_path = root / 'world_config.json'
    config = json.loads(config_path.read_text())
    config['radius_km'] = 4200
    config_path.write_text(json.dumps(config))
    changed = get_plates(root.name, world, {}, {}).body
    clean = next(row for row in changed['plates'] if row['file'] == '00-world-unlabelled.png')
    assert clean['freshness']['status'] == 'older'
    assert 'ground or drawing inputs' in clean['freshness']['reason']
