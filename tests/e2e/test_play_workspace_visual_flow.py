"""Compact play tools retain usable labels, editing, saved data and map room."""
import pytest
from playwright.sync_api import expect

from test_campaign_board_flow import add_card
from recent_ui_layout_helpers import appearance, fits_horizontally
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_campaign_actions_reveals_battle_and_board_fit(atlas_page, tmp_path, theme):
    app = atlas_page
    page = app.page
    appearance(app, theme)
    app.open_fixture_world()
    app.open_tab('campaign')
    expect(page.locator('#campaign-player-summary')).to_be_visible()
    header = page.locator('.campaign-head')
    header.screenshot(path=str(tmp_path / f'campaign-header-{theme}.png'))
    # Below 1100 px the head also carries the Campaign desk drawer's button
    # (b809ae3a9): one more row, 48 px at the largest text and density. The
    # War animator (f7c5c505a) is a third map tool beside the board and the
    # battle simulator; on a phone's two columns it adds one more row.
    assert header.bounding_box()['height'] < 230 + 48 + 48, header.evaluate('e=>[...e.children].map(n=>({id:n.id,height:n.getBoundingClientRect().height,gap:getComputedStyle(n).gap,children:[...n.children].map(c=>({id:c.id,height:c.getBoundingClientRect().height,margin:getComputedStyle(c).margin}))}))')
    head = header.bounding_box()
    for control in header.locator('button, select, summary').all():
        if control.is_visible():
            box = control.bounding_box()
            assert head['x'] <= box['x'] and box['x'] + box['width'] <= head['x'] + head['width'] + 1
    app.open_campaign_exports()
    exports = page.locator('#campaign-player-exports .campaign-export-options').bounding_box()
    assert 0 <= exports['x'] and exports['x'] + exports['width'] <= app.viewport['width']
    page.locator('#campaign-share-tab').click()
    page.locator('#campaign-player-exports > summary').click()
    if app.viewport['width'] < 621:
        # Two columns of map tools: the board beside the story canvas
        # (8bbd9689d), the battle simulator beside the war animator.
        for left, right in (('#campaign-board-open', '#campaign-story-canvas'),
                            ('#campaign-battle-open', '#campaign-war-open')):
            first = page.locator(left).bounding_box()
            second = page.locator(right).bounding_box()
            assert abs(first['y'] - second['y']) < 1, (left, first, right, second)
    else:
        title = page.locator('#campaign-title')
        # At minimum width the open desk sits beside the map (efb55745e).
        # At 125% text the name can break between words, without clipping.
        alongside = page.locator('#campaign-workspace.campaign-desk-open').count() and app.viewport['width'] < 1100
        lines = 2 if alongside and theme == 'light' else 1
        assert title.bounding_box()['height'] <= lines * title.evaluate('el => parseFloat(getComputedStyle(el).lineHeight)') + 1
        assert title.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1')
        select = page.locator('#campaign-select').bounding_box()
        create = page.locator('#campaign-new').bounding_box()
        if create['y'] >= select['y'] + select['height'] - 1:
            # The name keeps a readable width and New campaign wraps under it
            # (8a358385d); then the two line up on the left.
            assert abs(create['x'] - select['x']) < 2
        else:
            assert abs(select['y'] + select['height'] - create['y'] - create['height']) < 2
    checks = page.locator('#campaign-map-views input[type="checkbox"]')
    for check in checks.all():
        assert check.bounding_box()['height'] <= 20
        assert check.locator('..').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    checked = checks.nth(0)
    checked.check()
    page.locator('#campaign-save').click()
    expect(page.locator('#campaign-status')).to_contain_text('saved')
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-battle-open').click()
    sides = page.locator('#campaign-battle-sides')
    last = sides.locator('.campaign-battle-side').last.bounding_box()
    outer = sides.bounding_box()
    assert last['x'] + last['width'] == pytest.approx(outer['x'] + outer['width'], abs=1)
    assert fits_horizontally(page.locator('#campaign-battle')) == []
    page.locator('#campaign-battle').screenshot(path=str(tmp_path / f'battle-{theme}.png'))
    page.locator('#campaign-battle-close').click()
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    title = 'The lantern crossing'
    add_card(page, 'Ideas', title)
    editor = page.locator('#campaign-board-editor')
    editor.locator('[data-card-field="body"]').fill('Keep the ferry hidden until the party arrives.')
    editor.locator('[data-card-field="body"]').press('Tab')
    expect(page.locator('#campaign-board-status')).to_contain_text('Saved.')
    assert fits_horizontally(editor) == []
    editor.get_by_role('button', name='Done', exact=True).click()
    app.reload()
    app.open_fixture_world()
    app.open_tab('campaign')
    expect(page.locator('#campaign-map-views input[type="checkbox"]').first).to_be_checked()
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    page.locator('#campaign-board-lanes [data-card]').filter(has_text=title).click()
    expect(editor.locator('[data-card-field="body"]')).to_have_value('Keep the ferry hidden until the party arrives.')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_scene_settings_inspector_and_export_keep_the_canvas_usable(atlas_page, tmp_path, theme):
    app = atlas_page
    page = app.page
    appearance(app, theme)
    with navigating(app):
        page.goto(app.server.url.rstrip('/') + '/scene-studio.html')
    name = f'Visual scene {theme} {app.viewport["name"]}'
    page.locator('#scene-name').fill(name)
    page.locator('#scene-create-submit').click()
    expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    assert page.locator('#map-document-select').bounding_box()['width'] >= 140
    if app.viewport['width'] < 900:
        assert page.locator('#render-object-mode').bounding_box()['width'] >= 200
    tabs = page.locator('.scene-inspector-tabs')
    assert fits_horizontally(tabs) == []
    for button in tabs.get_by_role('tab').all():
        button.click()
        expect(button).to_have_attribute('aria-selected', 'true')
    page.get_by_role('button', name='Canvas & grid', exact=True).click()
    settings = page.locator('#scene-canvas-settings')
    assert fits_horizontally(settings) == []
    page.locator('#render-scene-columns').fill('32')
    page.locator('#render-scene-grid').select_option('hex')
    page.locator('#btn-scene-apply').click()
    expect(page.locator('#render-scene-status')).to_contain_text('32 columns')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    page.get_by_role('button', name='Export', exact=True).click()
    expect(page.locator('#scene-export .render-scope')).to_be_hidden()
    controls = page.locator('#render-object-view-controls')
    assert controls.locator('select').evaluate('el => getComputedStyle(el).colorScheme') == page.locator('html').evaluate('el => getComputedStyle(el).colorScheme')
    assert page.locator('#render-object-viewport').bounding_box()['height'] >= 260
    if app.viewport['width'] >= 900:
        assert page.locator('#btn-map-document-save').bounding_box()['y'] >= 0
        assert page.locator('#render-object-viewport').bounding_box()['y'] >= 0
    page.screenshot(path=str(tmp_path / f'scene-export-{theme}.png'), full_page=True)
    with page.expect_download() as download:
        page.locator('#scene-backup').click()
    assert download.value.path().stat().st_size > 100
    page.locator('#scene-back').click()
    page.get_by_role('button', name=f'Open {name}', exact=True).click()
    expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    page.get_by_role('button', name='Canvas & grid', exact=True).click()
    expect(page.locator('#render-scene-columns')).to_have_value('32')
    expect(page.locator('#render-scene-grid')).to_have_value('hex')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
