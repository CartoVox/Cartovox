"""Tree view controls and record cards preserve drafts and saved canon."""
import json

import pytest
from playwright.sync_api import expect
from test_world_authoring_flow import prepare, open_tool, reopen

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_tree_view_and_record_cards_keep_drafts_and_follow_undo(atlas_page, theme):
    page = atlas_page.page
    religions = [{'id': f'faith_{i}', 'name': f'Faith {i}', 'kind': 'Folk',
                  'canon_status': 'author_canon', 'parent_ids': []} for i in range(6)]
    world = prepare(atlas_page, religions=religions)
    atlas_page.set_theme(theme)
    open_tool(page, 'lineages')
    diagram = page.locator('#le-tree-diagram')
    expect(diagram.locator('[data-tree-node]')).to_have_count(6)
    assert diagram.evaluate('el=>el.scrollWidth <= el.clientWidth')
    page.locator('#le-tree-new').click()
    page.locator('#le-tree-name').fill('A branch still in draft')
    for i in range(4):
        page.locator(f'[data-tree-parent="faith_{i}"]').check()
    expect(page.locator('[data-tree-parent="faith_4"]')).to_be_disabled()
    page.locator('[data-tree-parent="faith_0"]').uncheck()
    expect(page.locator('[data-tree-parent="faith_4"]')).to_be_enabled()
    page.locator('[data-tree-parent="faith_4"]').check()
    expect(page.locator('[data-tree-parent="faith_5"]')).to_be_disabled()
    before = diagram.locator('svg').get_attribute('width')
    page.get_by_role('button', name='Zoom into tree').click()
    assert float(diagram.locator('svg').get_attribute('width')) > float(before)
    page.get_by_role('button', name='Fit tree', exact=True).click()
    assert diagram.evaluate('el=>el.scrollWidth <= el.clientWidth')
    expect(page.locator('#le-tree-name')).to_have_value('A branch still in draft')
    page.locator('#le-lineages > summary').click()
    with page.expect_response('**/lineages'):
        page.locator('#le-lineages > summary').click()
    expect(page.locator('#le-tree-name')).to_have_value('A branch still in draft')
    expect(page.locator('[data-tree-parent="faith_1"]')).to_be_checked()

    jump = page.get_by_role('combobox', name='Jump to a Lore editor section')
    desk = page.locator('#lore-editor-body')
    jump.select_option(label='Timeline events')
    desk.get_by_label('Year or date', exact=True).fill('First Frost')
    desk.get_by_label('What happened', exact=True).fill('The harbour froze.\nThe pilots kept watch.')
    jump.select_option(label='Story hooks')
    page.locator('#le-hook-title').fill('The missing bell <kept as text>')
    desk.get_by_label('Category', exact=True).fill('Mystery')
    desk.get_by_label('Synopsis', exact=True).fill('The bell disappeared.\nA tide mark remains.')
    jump.select_option(label='Timeline events')
    expect(page.locator('#le-event-year')).to_have_value('First Frost')
    page.get_by_role('button', name='Add event', exact=True).click()
    events = page.locator('#le-events-list')
    expect(events).to_contain_text('The harbour froze.')
    expect(events).to_contain_text('First Frost')
    saved = json.loads((world / 'lore_overrides.json').read_text())
    assert saved['timeline']['append'][-1]['year'] == 'First Frost'
    # Added, the form is empty for the next event, and the author's own
    # event can be taken out again.
    expect(page.locator('#le-event-year')).to_have_value('')
    expect(events.locator('[data-le-remove-event]')).to_have_count(1)
    jump.select_option(label='Religion & language trees')
    expect(page.locator('#le-tree-name')).to_have_value('A branch still in draft')
    expect(page.locator('[data-tree-parent="faith_5"]')).to_be_disabled()
    jump.select_option(label='Story hooks')
    expect(page.locator('#le-hook-title')).to_have_value('The missing bell <kept as text>')
    page.get_by_role('button', name='Add hook', exact=True).click()
    hooks = page.locator('#le-hooks-list')
    expect(hooks).to_contain_text('The missing bell <kept as text>')
    expect(hooks).to_contain_text('Mystery')
    assert hooks.locator('kept').count() == 0
    page.locator('#le-undo').click()
    expect(hooks).not_to_contain_text('The missing bell')
    expect(events).to_contain_text('The harbour froze.')
    page.locator('#le-redo').click()
    expect(hooks).to_contain_text('The missing bell')
    reopen(atlas_page)
    page.locator('#lore-editor > summary').click()
    jump.select_option(label='Story hooks')
    expect(hooks).to_contain_text('The missing bell')
    jump.select_option(label='Timeline events')
    expect(events).to_contain_text('The harbour froze.')
    assert page.locator('#lore-editor-body').evaluate('el=>el.scrollWidth<=el.clientWidth')
