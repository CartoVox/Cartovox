"""Linked structure copies: place from the library, move and tint a copy, save a
new version, update copies here and in another saved map, undo both, detach,
and keep drawing when the saved structure is gone."""
import json
import shutil
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import open_structures, structure_file, read_recipe
from test_structure_library_flow import open_library
from test_standalone_scene_flow import navigating

from conftest import open_object_panel, reveal
pytestmark = pytest.mark.e2e


def confirm(page, label):
    page.locator('#scene-confirm').get_by_role('button', name=label, exact=True).click()


def saved(page):
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")


def open_links(page):
    reveal(page, '#structure-links-list')


def load_from_library(page):
    open_library(page)
    page.wait_for_function("document.querySelectorAll('#structure-library-list option').length===1")
    page.locator('#btn-library-load').click()
    page.locator('#structure-library-status').get_by_text('Loaded Tower courtyard', exact=False).wait_for()


def saved_scene_links(atlas_page, name):
    """A saved scene map's linked copies, read from its files on disk."""
    for folder in (atlas_page.server.data_root / 'scenes').glob('scene_*'):
        if json.loads((folder / 'scene.json').read_text())['name'] != name:
            continue
        for manifest in (folder / 'map_documents').glob('map-*.json'):
            raw = json.loads(manifest.read_text())
            snapshot = json.loads((folder / 'map_documents' / raw['history'][-1]['file']).read_text())
            return raw['revision'], snapshot['appearance']['structure_links']
    raise AssertionError(f'no saved scene named {name}')


def test_linked_copies_follow_the_library_with_undo_everywhere(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / 'structure-library', ignore_errors=True)
    page = open_scene(atlas_page)
    open_library(page)
    page.locator('#render-structure-import').set_input_files(structure_file(tmp_path))
    page.locator('#render-structure-status').get_by_text('Tower courtyard', exact=False).wait_for()
    page.locator('#btn-library-save-loaded').click()
    page.locator('#structure-library-status').get_by_text('Saved Tower courtyard', exact=False).wait_for()

    # A second saved scene holds a linked copy of its own.
    page.locator('#scene-back').click()
    page.locator('#scene-name').fill('Other keep')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    if not page.locator('#render-object-canvas').is_visible():
        open_object_panel(page)
    load_from_library(page)
    assert page.locator('#render-structure-link').is_checked()
    reveal(page, '#btn-structure-center'); page.locator('#btn-structure-center').click()
    page.locator('#render-structure-status').get_by_text('Placed a linked copy', exact=False).wait_for()
    saved(page)
    revision, other = saved_scene_links(atlas_page, 'Other keep')
    assert len(other) == 1

    # Back in the first scene: two linked copies.
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    page.get_by_role('button', name='Open My scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved')")
    if not page.locator('#render-object-canvas').is_visible():
        open_object_panel(page)
    load_from_library(page)
    reveal(page, '#btn-structure-center'); page.locator('#btn-structure-center').click()
    page.locator('#render-structure-scale').fill('50')
    reveal(page, '#btn-structure-center'); page.locator('#btn-structure-center').click()
    open_links(page)
    page.wait_for_function("document.querySelectorAll('#structure-links-list option').length===2")
    page.wait_for_function("[...document.querySelectorAll('#structure-links-list option')].every(o=>o.textContent.includes('up to date'))")
    placed = read_recipe(page, tmp_path, 'placed.json')
    assert len(placed['objects']) == 4 and len(placed['structure_links']) == 2

    # Turn, grow and tint the first copy through its fields.
    page.locator('#structure-links-list').select_option(index=0)
    page.locator('#structure-link-rotation').fill('30')
    page.locator('#structure-link-scale').fill('120')
    page.locator('#structure-link-tint').fill('#2050c0')
    page.locator('#structure-link-tint-strength').fill('40')
    page.locator('#btn-structure-link-apply').click()
    page.locator('#structure-links-status').get_by_text('keeps this place, turn, size and tint', exact=False).wait_for()
    moved = read_recipe(page, tmp_path, 'moved.json')
    first = moved['structure_links'][0]
    assert first['tint'] == '#2050c0' and first['tint_strength'] == pytest.approx(.4)
    parts = [o for o in moved['objects'] if o['id'] in {m['id'] for m in first['members']}]
    assert sorted(round(o['angle'], 6) for o in parts) == [30, 60]  # the structure's 0° and 30° parts, turned
    assert parts[0]['size'] == pytest.approx(placed['objects'][0]['size'] * 1.2)

    # A new version of the saved structure from a plain selection.
    page.locator('#btn-object-add').click()
    open_library(page)
    page.locator('#btn-library-replace').click()
    confirm(page, 'Save over the structure')
    page.locator('#scene-confirm').get_by_text('Update copies of', exact=False).wait_for()
    confirm(page, 'Update copies')
    page.locator('#structure-links-status').get_by_text('1 copy in 1 other saved map updated', exact=False).wait_for()
    updated = read_recipe(page, tmp_path, 'updated.json')
    assert [len(link['members']) for link in updated['structure_links']] == [1, 1]
    assert len(updated['objects']) == 3  # the new part in each copy, and the object it was saved from
    # The copy kept its turn and tint through the update.
    tinted = next(o for o in updated['objects'] if o['id'] == updated['structure_links'][0]['members'][0]['id'])
    assert abs(tinted['angle'] - 30) < 1e-6 and tinted['fill'] != '#eee0bb'
    after_revision, other = saved_scene_links(atlas_page, 'Other keep')
    assert after_revision == revision + 1 and len(other[0]['members']) == 1

    # Undo in other maps, then undo here.
    page.locator('#btn-structure-links-undo-remote').click()
    page.locator('#structure-links-status').get_by_text('Put back the earlier version in 1 saved map', exact=False).wait_for()
    assert len(saved_scene_links(atlas_page, 'Other keep')[1][0]['members']) == 2
    page.locator('#btn-object-undo').click()
    undone = read_recipe(page, tmp_path, 'undone.json')
    assert undone['structure_links'] == moved['structure_links'] and len(undone['objects']) == 5
    page.locator('#btn-object-redo').click()

    # Detach one copy; its parts stay.
    open_links(page)
    page.locator('#structure-links-list').select_option(index=1)
    page.locator('#btn-structure-link-detach').click()
    page.locator('#structure-links-status').get_by_text('Detached', exact=False).wait_for()
    detached = read_recipe(page, tmp_path, 'detached.json')
    assert len(detached['structure_links']) == 1 and detached['objects'] == updated['objects']

    # Save the remaining copy (turned and tinted) back as the next version:
    # it stays exactly where it is, and the other map is offered the update.
    open_links(page)
    page.locator('#structure-links-list').select_option(index=0)
    before = read_recipe(page, tmp_path, 'before-save.json')
    page.locator('#btn-structure-link-save').click()
    confirm(page, 'Save over the structure')
    page.locator('#scene-confirm').get_by_text('Update copies of', exact=False).wait_for()
    confirm(page, 'Cancel')
    page.locator('#structure-links-status').get_by_text('Other linked copies were left as they are', exact=False).wait_for()
    after = read_recipe(page, tmp_path, 'after-save.json')
    for old, new in zip(before['objects'], after['objects']):
        assert old['id'] == new['id'] and old['fill'] == new['fill']
        assert abs(old['x'] - new['x']) < 1e-6 and abs(old['y'] - new['y']) < 1e-6 and abs(old['angle'] - new['angle']) < 1e-6
    assert after['structure_links'][0]['digest'] != before['structure_links'][0]['digest']
    detached = after

    # The saved structure goes; the copy keeps drawing and says why.
    open_library(page)
    page.locator('#btn-library-trash').click()
    page.locator('#structure-library-status').get_by_text('Moved to library trash.', exact=False).wait_for()
    page.locator('#structure-library-filter').select_option('trash')
    page.locator('#btn-library-delete').click()
    confirm(page, 'Remove permanently')
    page.locator('#structure-library-status').get_by_text('Library entry permanently removed.', exact=False).wait_for()
    open_links(page)
    page.locator('#structure-links-info').get_by_text('no longer in the library', exact=False).wait_for()
    assert page.locator('#btn-structure-link-update').is_disabled()
    gone = read_recipe(page, tmp_path, 'gone.json')
    assert gone['objects'] == detached['objects']
    panel = page.locator('#structure-links-panel'); panel.scroll_into_view_if_needed()
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path / 'linked-copies.png'))
    if __import__('os').environ.get('C19_SHOT'):
        panel.screenshot(path=__import__('os').environ['C19_SHOT'])
