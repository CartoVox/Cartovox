"""Place-label hierarchy, collision controls and direct positioning stay usable."""
import json

import pytest

from conftest import open_section
from test_cartography_flow import reach

pytestmark = pytest.mark.e2e


def open_render(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    page.locator('#render-recipe option[value="physical"]').wait_for(state='attached')
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    return page


def open_label_editor(page):
    # Place label editing is in Render Studio's Artwork task.
    summary = open_section(page, 'Place label editing')
    panel = summary.locator('..')
    page.locator('#render-place-select option').first.wait_for(state='attached')
    return panel


def test_label_hierarchy_density_direct_position_history_and_reopen(atlas_page, tmp_path):
    page = open_render(atlas_page)
    page.locator('#render-recipe').select_option('physical')
    panel = open_label_editor(page)

    page.locator('#render-place-density').select_option('detailed')
    page.locator('#render-place-status').get_by_text('detailed density', exact=False).wait_for()
    page.locator('#render-place-filter').select_option('placed')
    page.locator('#render-place-select option').first.wait_for(state='attached')
    selected = page.locator('#render-place-select').input_value()
    canonical = page.locator('#render-place-text').input_value()

    page.locator('#render-place-priority').select_option('primary')
    page.locator('#render-place-side').select_option('w')
    page.locator('#render-place-force').check()
    page.locator('#render-place-leader').check()
    page.locator('#btn-render-place-apply').click()
    page.locator('#render-place-status').get_by_text('placed', exact=False).wait_for()
    option = page.locator(f'#render-place-select option[value="{selected}"]')
    assert option.inner_text().startswith('primary ·')

    page.locator('#btn-render-place-preview-position').click()
    preview = page.locator('#render-preview-img')
    preview.wait_for(state='visible', timeout=60000)
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth > 0")
    # Render measures from the bounding box. Locator.click would add the
    # border again, more than one percentage point on a small preview.
    preview.scroll_into_view_if_needed()
    box = preview.bounding_box(); assert box
    page.mouse.click(round(box['x'] + box['width'] * .62), round(box['y'] + box['height'] * .35))
    assert page.locator('#render-place-position').input_value() == 'manual'
    assert abs(float(page.locator('#render-place-x').input_value()) - 62) < 1
    assert abs(float(page.locator('#render-place-y').input_value()) - 35) < 1
    undo = reach(page, '#btn-object-undo')
    assert 'move place label' in undo.get_attribute('aria-label').lower()
    undo.click()
    assert page.locator('#render-place-position').input_value() == 'auto'
    page.locator('#btn-object-redo').click()
    assert page.locator('#render-place-position').input_value() == 'manual'

    reach(page, '#render-recipe-name').fill('Readable coastal labels')
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    recipe_path = tmp_path / 'readable-labels.json'
    downloaded.value.save_as(recipe_path)
    recipe = json.loads(recipe_path.read_text())
    assert recipe['settings']['appearance']['label_layout'] == {'density': 'detailed'}
    edit = next(item for item in recipe['settings']['appearance']['label_edits']['items'] if item['id'] == selected)
    assert edit['priority'] == 'primary' and edit['placement'] == 'w'
    assert edit['force'] and edit['leader']
    assert edit['x'] == pytest.approx(62, abs=1) and edit['y'] == pytest.approx(35, abs=1)

    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'place-label-hierarchy.png'), full_page=True)

    atlas_page.reload()
    page = open_render(atlas_page)
    open_label_editor(page)
    page.locator('#render-place-filter').select_option('edited')
    page.locator(f'#render-place-select option[value="{selected}"]').wait_for(state='attached')
    page.locator('#render-place-select').select_option(selected)
    assert page.locator('#render-place-text').input_value() == canonical
    assert page.locator('#render-place-density').input_value() == 'detailed'
    assert page.locator('#render-place-priority').input_value() == 'primary'
    assert page.locator('#render-place-position').input_value() == 'manual'
    assert page.locator('#render-place-force').is_checked()
    assert page.locator('#render-place-leader').is_checked()
