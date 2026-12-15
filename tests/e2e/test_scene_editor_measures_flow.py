"""A scene is made, viewed and searched in its own terms (R13, R14, R15, U07).

From the hands-on report: a new scene showed an empty canvas, "Open a world"
and Wide 2:1 settings until it had loaded; a square scene fitted to the
window's width ran below it, Zoom out was disabled, and a shape added at
the centre landed out of view; sizes were percentages of the sheet; and the
scene's own search gave two identical results and landed on a field whose
label was above the visible edge.
"""
from __future__ import annotations

import shutil

import pytest
from canvas_desk import scene_inspector
from playwright.sync_api import expect

from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def _library(atlas_page):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    expect(page.locator('#scene-create-submit')).to_be_enabled()
    return page


def _chamber(atlas_page):
    """A 60 ft chamber on a 5 ft grid, made from the library's own form."""
    page = _library(atlas_page)
    page.locator('#scene-name').fill('Upper chamber')
    page.locator('#scene-width').fill('60')
    page.locator('#scene-cell').fill('5')
    expect(page.locator('#scene-size-note')).to_have_text('12 cells of 5 ft · 60 ft across')
    # Every class the editor wears on the way in, and what it said meanwhile.
    page.evaluate("""() => {
      window.__opening = [];
      const editor = document.getElementById('scene-editor');
      new MutationObserver(() => window.__opening.push([editor.className, editor.getAttribute('aria-busy'),
        document.getElementById('scene-loading').hidden, document.getElementById('scene-loading').textContent]))
        .observe(editor, {attributes: true, attributeFilter: ['class', 'aria-busy']});
    }""")
    page.locator('#scene-create-submit').click()
    expect(page.locator('#scene-status')).to_have_text('Upper chamber is ready to edit.', timeout=60_000)
    return page


def test_a_scene_is_made_in_feet_and_says_when_it_is_ready(atlas_page):
    page = _chamber(atlas_page)
    opening = page.evaluate('window.__opening')
    assert any('is-loading' in row[0] and row[1] == 'true' and row[2] is False
               and row[3] == 'Opening Upper chamber…' for row in opening), opening
    expect(page.locator('#scene-editor')).not_to_have_class('is-loading')
    assert page.locator('#scene-loading').is_hidden()
    for field, value in [('columns', '12'), ('cell_size', '5'), ('unit', 'ft')]:
        expect(page.locator(f'#render-scene-{field}')).to_have_value(value)


def test_a_scene_too_small_for_its_grid_says_so_before_it_is_made(atlas_page):
    page = _library(atlas_page)
    page.locator('#scene-width').fill('30')
    page.locator('#scene-cell').fill('5')
    note = page.locator('#scene-size-note')
    expect(note).to_have_text('A scene needs at least 10 cells across: make it 50 ft wide or use a smaller cell.')
    assert not page.locator('#scene-width').evaluate('el => el.checkValidity()')
    # Metres keep the scene's size and offer a metre grid.
    page.locator('#scene-width').fill('200')
    page.locator('#scene-unit').select_option('m')
    expect(page.locator('#scene-width')).to_have_value('61')
    expect(page.locator('#scene-cell')).to_have_value('1.5')
    expect(note).to_have_text('41 cells of 1.5 m · 61.5 m across')
    assert page.locator('.scene-create-size').evaluate('''box => [...box.querySelectorAll('label, legend, p')]
        .every(part => part.scrollWidth <= part.clientWidth + 1)''')


def test_the_whole_scene_and_a_new_object_are_in_view(atlas_page):
    page = _chamber(atlas_page)
    port = page.locator('#render-object-viewport')
    zoom = page.locator('#render-object-zoom')
    tall = port.evaluate('el => el.scrollHeight > el.clientHeight + 4')
    whole = zoom.locator('option[data-whole-sheet]')
    if tall:
        # A sheet taller than its window can be seen whole, and Zoom out gets there.
        expect(whole).to_have_count(1)
        expect(page.locator('#btn-object-zoom-out')).to_be_enabled()
    page.locator('#btn-object-add').click()
    page.wait_for_function("document.getElementById('render-object-x').value === '50'")
    page.wait_for_function('''() => {
      const port = document.getElementById('render-object-viewport').getBoundingClientRect();
      const sheet = document.getElementById('render-object-canvas').getBoundingClientRect();
      const x = sheet.left + sheet.width / 2, y = sheet.top + sheet.height / 2;
      return x > port.left && x < port.right && y > port.top && y < port.bottom;
    }''')
    if tall:
        page.locator('#btn-object-zoom-out').click()
        expect(zoom).to_have_value(whole.get_attribute('value'))
        page.wait_for_function("(el => el.scrollHeight <= el.clientHeight + 1)(document.getElementById('render-object-viewport'))")
        page.locator('#btn-object-zoom-fit').click()
        expect(zoom).to_have_value('1')


def test_an_object_is_sized_in_the_scene_units(atlas_page):
    page = _chamber(atlas_page)
    page.locator('#btn-object-add').click()
    scene_inspector(page)
    page.get_by_role('tab', name='Look', exact=True).click()
    properties = page.locator('#scene-object-properties')
    if not properties.evaluate('el => el.open'):
        properties.locator(':scope > summary').click()
    across, down = page.locator('#render-object-across'), page.locator('#render-object-down')
    expect(across).to_be_visible()
    expect(across.locator('xpath=..')).to_contain_text('Width (ft)')
    expect(down.locator('xpath=..')).to_contain_text('Depth (ft)')
    expect(page.locator('#render-object-height').locator('xpath=..')).to_contain_text('Height in scene units (ft)')
    # An eighteen-foot wall, five feet deep, on a sixty-foot sheet.
    down.fill('5')
    across.fill('18')
    # Size keeps its exact share of the sheet (411322dde), 25/3 %.
    page.wait_for_function("Math.abs(Number(document.getElementById('render-object-size').value) - 25 / 3) < 1e-9")
    expect(page.locator('#render-object-aspect')).to_have_value('3.6')
    page.locator('#btn-object-apply').click()
    page.get_by_role('tab', name='Objects', exact=True).click()
    page.get_by_role('tab', name='Look', exact=True).click()
    expect(across).to_have_value('18')
    expect(down).to_have_value('5')


def test_scene_search_tells_alike_results_apart_and_lands_on_the_field(atlas_page):
    page = _chamber(atlas_page)
    page.locator('#btn-object-add').click()
    page.locator('#scene-tool-search').fill('height')
    results = page.locator('#scene-search-results button')
    expect(results.first).to_be_visible()
    texts = results.all_inner_texts()
    assert len(texts) == len(set(texts)), texts
    assert 'Canvas, grid and starting layout → Height and shadow (section)' in texts
    assert 'Canvas, grid and starting layout → Height and shadow (switch)' in texts
    results.filter(has_text='Height in scene units').click()
    field = page.locator('#render-object-height')
    expect(field).to_be_focused()
    # The field's label and value, and the object it edits, are seen together.
    label = field.locator('xpath=..')
    head = page.locator('.scene-inspector-top')
    for part in (label, field, head):
        expect(part).to_be_in_viewport()
    assert head.bounding_box()['y'] + head.bounding_box()['height'] <= label.bounding_box()['y'] + 1
    expect(head.locator('#scene-inspector-summary')).to_contain_text('Active:')
    expect(head.get_by_role('tab', name='Look', exact=True)).to_have_attribute('aria-selected', 'true')
