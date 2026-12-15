"""Create, export, reopen and restore a scene without opening any world."""
import shutil
from contextlib import contextmanager
import pytest
from playwright.sync_api import expect

from conftest import reveal
pytestmark=pytest.mark.e2e


@contextmanager
def navigating(atlas_page):
    atlas_page.failures.ignore_navigation_aborts = True
    try:
        yield
    finally:
        atlas_page.failures.ignore_navigation_aborts = False


def studio_frame(atlas_page, kind='scenes'):
    """Scenes or Settlement Studio as it runs inside the app window: a frame in
    its own tab (embedded-pages.js). The Frame survives the frame's own
    navigations, so one handle serves a whole journey."""
    page = atlas_page.page
    page.locator(f'#tab-{kind}.active').wait_for()
    frame = page.locator(f'#{kind}-frame').element_handle().content_frame()
    frame.wait_for_load_state('domcontentloaded')
    return frame


def open_scene_sections(page):
    """Expose controls used by legacy workflow regressions through real task navigation."""
    for task in ['Draw & arrange', 'Layers & style', 'Connect scenes', 'Export', 'Saved maps']:
        page.get_by_role('button', name=task, exact=True).click()
    panels = [('#scene-context', None), ('#scene-object-properties', 'Look'),
              ('#scene-object-effects', 'Look'), ('#scene-brush-settings', 'Tool'),
              ('#scene-selection-transform', 'Arrange'), ('.render-drawing-layers', 'Layers'),
              ('#scene-reusable-recipes', None)]
    for selector, inspector in panels:
        if inspector:
            page.get_by_role('tab', name=inspector, exact=True).click()
        panel = page.locator(selector)
        if not panel.evaluate('el => el.open'):
            panel.locator(':scope > summary').click()
    if page.locator('#scene-contextual-inspector').count():
        page.get_by_role('tab', name='Look', exact=True).click()


def open_empty_scene_library(atlas_page):
    """Leave the world Library for a fresh standalone Scene Studio."""
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    # WebKit reports navigating during the Library's warm fetch as an
    # access-control page error. Give it time to finish, as in the capacity
    # journeys. Polling can keep the tab busy, so bound this wait.
    if page.context.browser.browser_type.name == 'webkit':
        from playwright.sync_api import TimeoutError
        try:
            page.wait_for_load_state('networkidle', timeout=2500)
        except TimeoutError:
            pass
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    return page


def test_standalone_scene_library_and_backup(atlas_page,tmp_path):
    page = open_empty_scene_library(atlas_page)
    assert page.locator('#scene-library-count').inner_text() == '0'
    page.locator('#scene-templates [data-canvas="tall"]').click()
    expect(page.locator('#scene-templates [data-canvas="tall"]')).to_have_attribute('aria-checked', 'true')
    assert page.locator('#scene-canvas').input_value() == 'tall'
    assert page.locator('#scene-library-tabletop').is_visible()
    page.locator('#scene-name').fill('Quiet tower')
    page.locator('#scene-canvas').select_option('tall')
    page.get_by_role('button',name='Create scene',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    open_scene_sections(page)
    assert page.locator('#render-object-canvas').get_attribute('viewBox')=='0 0 1000 2000'
    # A local scene offers exactly the layers the server supports for one, and no
    # geographic layer may leak in. Naming them catches a wrong layer, which a bare
    # count cannot: captions belong here and render_studio.py says so explicitly,
    # and so do the scene's paper and the map furniture a flat scene can carry
    # (8e5811841).
    offered = set(page.locator('[data-render-layer]').evaluate_all(
        'boxes => boxes.map(box => box.dataset.renderLayer)'))
    assert offered == {'scene', 'scene_grid', 'objects', 'scene_relief', 'lighting', 'captions',
                       'paper', 'compass', 'scale_bar', 'cartouche', 'border'}, offered
    assert not page.locator('#render-palette').is_visible()
    # Layer moves must cross hidden geographic entries in the stored order.
    before = page.locator('[data-layer-id]').evaluate_all('rows => rows.map(row => row.dataset.layerId)')
    page.get_by_role('button',name='Move Scene paper up',exact=True).click()
    after = page.locator('[data-layer-id]').evaluate_all('rows => rows.map(row => row.dataset.layerId)')
    assert after.index('scene') == before.index('scene') - 1
    page.screenshot(path=str(tmp_path/'standalone-scene.png'),full_page=True)
    page.get_by_role('button', name='Stamp: Place the chosen stamp, shape or imported artwork', exact=True).click()
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    page.get_by_role('tab', name='Look', exact=True).click()
    page.locator('#render-object-y').fill('75')
    page.locator('#btn-object-apply').click()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as downloaded:page.locator('#scene-backup').click()
    backup=tmp_path/'tower.atlas-scene';downloaded.value.save_as(backup)
    page.locator('#btn-render-bundle').click()
    page.locator('#scene-output').wait_for(state='visible',timeout=60000)
    assert page.locator('#scene-output').evaluate('el=>el.naturalHeight/el.naturalWidth')==2
    scene_folder=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    assert not list(scene_folder.rglob('*.npz')) and not (scene_folder/'world.json').exists()
    page.locator('#scene-back').click()
    page.get_by_role('button',name='Open Quiet tower',exact=True).wait_for()
    assert page.locator('#scene-library-count').inner_text() == '1'
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Quiet tower',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#render-object-list option').count()==1
    page.locator('#scene-back').click()
    page.get_by_role('button',name='Move to trash',exact=True).click()
    page.locator('#scene-confirm').get_by_role('button',name='Move to trash').click()
    page.get_by_text('No scenes yet. Create a canvas above.',exact=True).wait_for()
    assert page.locator('#scene-library-count').inner_text() == '0'
    assert page.locator('#scene-trash-count').inner_text() == '1'
    page.get_by_text('Scene trash',exact=True).click()
    page.get_by_role('button',name='Restore Quiet tower',exact=True).click()
    page.get_by_role('button',name='Open Quiet tower',exact=True).wait_for()
    assert page.locator('#scene-library-count').inner_text() == '1'
    assert page.locator('#scene-trash-count').inner_text() == '0'
    page.locator('#scene-import-open').click()
    page.locator('#scene-import-popup').wait_for(state='visible')
    page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('Quiet tower (Imported)',exact=True).wait_for()
    assert not page.locator('#scene-import-popup').is_visible()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#render-object-list option').count()==1
    assert len(list((atlas_page.server.data_root/'scenes').glob('scene_*')))==2
    with navigating(atlas_page):
        page.locator('#scene-world-library').click()
        page.get_by_role('heading',name='World Library',exact=True).wait_for()
