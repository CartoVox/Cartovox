"""Sculpt's settings and history stay usable while the map remains reachable."""
import pytest
from test_sculpt_protection_flow import raise_sculptor, place

pytestmark = pytest.mark.e2e


def controls_in_view(page):
    seen = page.evaluate("""() => {
      const panel = document.querySelector('#editor-toolbar').getBoundingClientRect();
      return ['sculpt-tool-select','sculpt-browse-tools','sculpt-open-settings',
        'sculpt-open-preview','btn-undo-edit','btn-redo-edit','btn-apply-resimulate',
        'btn-close-sculptor'].map(id => {
          const element = document.getElementById(id), r = element.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return {id, bounds: r.toJSON(), hit: hit?.id || hit?.className,
            visible: r.width > 0 && r.top >= panel.top && r.bottom <= panel.bottom + 1
            && r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth
            && !!hit && (element === hit || element.contains(hit))};
        });
    }""")
    assert all(row['visible'] for row in seen), seen
    assert page.locator('#btn-apply-resimulate').evaluate("""el => {
      const range = document.createRange(); range.selectNodeContents(el);
      const box = el.getBoundingClientRect();
      return [...range.getClientRects()].every(r => r.left >= box.left && r.right <= box.right
        && r.top >= box.top && r.bottom <= box.bottom);
    }"""), 'The complete review label fits inside its button at enlarged text sizes'
    content = page.locator('.sculpt-scroll-content').bounding_box()
    actions = page.locator('.sculpt-document-actions').bounding_box()
    assert content['height'] >= 60
    assert content['y'] + content['height'] <= actions['y']
    if page.viewport_size['width'] < 900:
        # All latitudes fit the reserved drawing band, including with enlarged
        # text; checking only its centre misses a plate hidden under the desk.
        drawing = page.locator('#active-map-img').bounding_box()
        panel = page.locator('#editor-toolbar').bounding_box()
        assert drawing['y'] + drawing['height'] <= panel['y'], (drawing, panel)
    if page.viewport_size['width'] <= 620:
        # The band is the plate's alone: Saved views and Find places step aside
        # while the Sculptor is open (their row once left the world 50 px tall).
        assert page.locator('#btn-map-views').is_hidden()
        assert drawing['height'] >= 80, drawing


@pytest.mark.parametrize('density', ['compact', 'comfortable'])
def test_tool_discovery_and_persistent_actions(atlas_page, tmp_path, density):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme('light')
    page.evaluate("density => atlasAppSettings.set({appearance:{density,textScale:1.25}})", density)
    raise_sculptor(page)
    palette = page.locator('.sculpt-palette')
    assert palette.locator('[data-tool]').count() == 31
    assert palette.locator('[data-tool] svg').count() == 31
    palette.get_by_role('button', name='Raise', exact=True).click()
    assert page.evaluate('window.mapEditor.activeTool') == 'raise'
    assert page.locator('.sculpt-selected-icon svg').is_visible()
    assert page.locator('#sculpt-tool-catalogue').is_hidden()
    picker = page.get_by_label('Sculpt tool', exact=True)
    for tool, title in [('raise','Raise'), ('land','Add island'), ('ridge','Draw a range'),
                        ('protect','Protect'), ('region','Describe a region'), ('road','Draw a road')]:
        picker.select_option(tool)
        assert page.evaluate('window.mapEditor.activeTool') == tool
        assert page.locator('#sculpt-tool-name').inner_text().startswith(title)
        controls_in_view(page)
        assert page.locator('.sculpt-scroll-content').evaluate('el => el.scrollWidth <= el.clientWidth + 1'), tool
    # Every original tool's form must fit beside the illustrated palette.
    for tool in picker.locator('option').evaluate_all('options => options.map(option => option.value)'):
        picker.select_option(tool)
        assert page.locator('.sculpt-scroll-content').evaluate('el => el.scrollWidth <= el.clientWidth + 1'), tool
    picker.select_option('raise')
    assert page.locator('#editor-radius-slider').is_visible()
    controls_in_view(page)
    page.screenshot(path=str(tmp_path / 'sculpt-settings.png'))

    # Catalogue and native selector both reach the same original tool actions.
    page.get_by_role('button', name='Browse tools', exact=True).click()
    search = page.get_by_role('searchbox', name='Find a Sculpt tool', exact=True)
    search.fill('no-such-terrain-tool')
    assert page.locator('.sculpt-catalogue-head strong').inner_text() == '0 matching tools'
    search.fill('forest')
    catalogue = page.get_by_role('region', name='Browse Sculpt tools', exact=True)
    catalogue.get_by_role('button', name='Clearing', exact=True).click()
    assert picker.input_value() == 'clearing'
    assert catalogue.is_hidden()
    assert palette.locator('[data-tool]').count() == 31
    assert palette.locator('[data-tool="clearing"]').evaluate('''button => {
      const tool = button.getBoundingClientRect(), pane = button.closest('.sculpt-palette').getBoundingClientRect();
      return tool.top >= pane.top && tool.bottom <= pane.bottom;
    }''')
    page.get_by_role('button', name='Browse tools', exact=True).click()
    search.press('Escape')
    assert catalogue.is_hidden()
    assert page.locator('#editor-toolbar').evaluate('el => el.open')
    assert picker.evaluate('el => el === document.activeElement')

    for task in ['Preview','Edits','Compare','Help','Settings']:
        page.get_by_role('navigation', name='Sculpt tasks').get_by_role('button', name=task, exact=True).click()
        controls_in_view(page)
    assert page.locator('#sculpt-quick-look').evaluate('el => el.open')
    assert page.locator('#rebuild-drafts-panel').evaluate('el => el.open')
    assert page.locator('#sculpt-shortcuts').evaluate('el => el.open')
    page.locator('#btn-minimize-sculptor').click()
    assert picker.is_hidden()
    page.locator('#btn-minimize-sculptor').click()
    controls_in_view(page)
    page.locator('#btn-close-sculptor').click()
    assert page.evaluate('window.mapEditor.activeTool') == 'view'


def test_pending_edit_can_be_previewed_and_undone_without_losing_controls(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    page.locator('#editor-radius-slider').fill('800')
    place(page)
    assert page.evaluate('document.activeElement.id') == 'map-container'
    page.keyboard.press('ControlOrMeta+z')
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    assert page.locator('#btn-undo-edit').is_disabled()
    page.keyboard.press('ControlOrMeta+Shift+z')
    page.wait_for_function("window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    assert page.locator('#sculpt-pending-list li').count() == 1
    page.locator('#sculpt-open-preview').click()
    controls_in_view(page)
    page.locator('#sculpt-view-change').click()
    assert page.locator('#sculpt-view-change').get_attribute('aria-pressed') == 'true'
    assert 'changed' in page.locator('#sculpt-preview-summary').inner_text()
    controls_in_view(page)
    page.screenshot(path=str(tmp_path / 'sculpt-preview.png'))
    page.locator('#sculpt-open-edits').click()
    assert page.locator('#sculpt-pending-list').inner_text()
    controls_in_view(page)
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    assert page.locator('#btn-undo-edit').is_disabled()
    assert page.locator('#btn-redo-edit').is_enabled()
    page.locator('#btn-redo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    assert page.locator('#sculpt-pending-list li').count() == 1
    controls_in_view(page)
