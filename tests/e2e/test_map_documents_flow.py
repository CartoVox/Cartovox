"""Project documents persist through browser storage loss and version changes."""
from tests.e2e.map_shell import open_world_export_formats
import json
from pathlib import Path

import pytest
from test_cartography_flow import _open_render, reach

from conftest import open_object_panel, open_section
pytestmark = pytest.mark.e2e


def test_legacy_art_migrates_and_copies_start_fresh_undo_history(atlas_page):
    from test_map_documents import composition
    page = atlas_page.page
    settings = composition()
    # This fixture injects legacy storage before the normal Render first use.
    page.evaluate("() => workspaceAssets.ensure('render')")
    page.evaluate("""settings => {
      const legacy = AtlasRenderRecipes.packStore({recipes: [], recent: [{
        world: 'world_professionalization', recipe: {
          format: AtlasRenderRecipes.FORMAT, version: 1, settings
        }
      }]});
      localStorage.setItem(AtlasRenderRecipes.STORAGE_KEY, JSON.stringify(legacy.store));
      localStorage.setItem(AtlasRenderRecipes.ART_KEY, JSON.stringify(legacy.art));
    }""", settings)
    page = _open_render(atlas_page)
    assert page.locator('#render-object-list option').count() == 1
    assert len(list((atlas_page.server.world_dir / 'map_documents').glob('art-*.png'))) == 1
    assert page.evaluate("JSON.parse(localStorage.getItem(AtlasRenderRecipes.STORAGE_KEY)).recent.length") == 1
    page.evaluate("localStorage.removeItem(AtlasRenderRecipes.STORAGE_KEY);localStorage.removeItem(AtlasRenderRecipes.ART_KEY)")
    atlas_page.reload(); page = _open_render(atlas_page)
    assert page.locator('#render-object-list option').count() == 1
    open_object_panel(page)
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    assert page.locator('#btn-object-undo').is_enabled()
    # Save a copy sits in the "Map document & saved versions" disclosure.
    reach(page, '#btn-map-document-copy').click()
    page.wait_for_function("document.querySelector('#map-document-name').value.endsWith('(copy)')")
    assert page.locator('#render-object-list option').count() == 2
    assert page.locator('#btn-object-undo').is_disabled()


def test_map_documents_reopen_copy_restore_and_backup(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    status = page.locator('#map-document-status')
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    # Name, copy and versions sit in the "Map document & saved versions" disclosure;
    # Save, Undo and Redo stay in sight above the tasks.
    reach(page, '#map-document-name').fill('Northern campaign')
    page.locator('#render-recipe').select_option('political')
    page.locator('#render-filter').select_option('sepia')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    manifest = atlas_page.server.world_dir / 'map_documents/map-composition.json'
    initial = json.loads(manifest.read_text())['revision']
    # Clear recipe/local persistence to prove the project owns this map.
    page.evaluate("localStorage.removeItem('atlas.renderRecipes.v1');localStorage.removeItem('atlas.renderArt.v1')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#map-document-name').input_value() == 'Northern campaign'
    assert page.locator('#render-filter').input_value() == 'sepia'
    page.locator('#render-filter').select_option('none')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    open_section(page, page.get_by_text('Saved versions', exact=True))
    page.locator('#map-document-history').select_option(str(initial))
    page.locator('#btn-map-document-restore').click()
    page.wait_for_function("document.querySelector('#render-filter').value === 'sepia' && document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert json.loads(manifest.read_text())['revision'] > initial
    page.locator('#btn-map-document-copy').click()
    page.wait_for_function("document.querySelector('#map-document-name').value.endsWith('(copy)')")
    copy_id = page.locator('#map-document-select').input_value()
    assert copy_id != 'composition'
    assert page.locator('#map-document-select option').count() == 2
    page.locator('#map-document-select').select_option('composition')
    page.wait_for_function("document.querySelector('#map-document-name').value === 'Northern campaign'")
    # Export goes through the normal download UI and waits for the latest edits.
    page.locator('#map-document-name').fill('Ready for backup')
    page.locator('#render-studio > summary').click()
    open_world_export_formats(page)
    atlas_page.failures.ignore_navigation_aborts = True  # attachment downloads cancel their navigation
    with page.expect_download() as download:
        page.locator('#btn-dl-project-backup').click()
    target = tmp_path / 'project.atlas'; download.value.save_as(target)
    atlas_page.failures.ignore_navigation_aborts = False
    import zipfile
    with zipfile.ZipFile(target) as archive:
        backed = json.loads(archive.read('project/map_documents/map-composition.json'))
        assert backed['name'] == 'Ready for backup'
        assert f'project/map_documents/map-{copy_id}.json' in archive.namelist()
    atlas_page.open_world_tool('#btn-open-render')
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    output = Path('out/test-artifacts/map-documents') / atlas_page.viewport['name']
    output.mkdir(parents=True, exist_ok=True)
    reach(page, '.map-document-controls').evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    page.locator('.map-document-controls').screenshot(path=str(output / 'documents.png'))
    assert status.inner_text().startswith('Saved with')
