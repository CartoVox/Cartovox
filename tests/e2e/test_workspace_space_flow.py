"""Space-saving controls keep their working forms, keyboard access and maps."""
import pytest
from playwright.sync_api import expect
from world import scene_projects
from test_standalone_scene_flow import navigating
from test_tabletop_flow import ready, player_window

pytestmark = pytest.mark.e2e


def test_scene_and_tabletop_sidebars_return_the_canvas_without_losing_edits(atlas_page, tmp_path):
    page = atlas_page.page
    identifier = scene_projects.create('Workspace space check')['id']
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html?scene=' + identifier)
    expect(page.locator('#scene-inspector-toggle')).to_be_visible()
    drawing = page.locator('#render-object-viewport')
    before = drawing.bounding_box()['width']
    toggle = page.locator('#scene-inspector-toggle')
    toggle.focus(); toggle.press('Enter')
    expect(page.locator('#scene-task-sidebar')).to_be_hidden()
    expect(toggle).to_be_focused()
    if atlas_page.viewport['width'] >= 900:
        assert drawing.bounding_box()['width'] > before + 250
    page.get_by_role('button', name='Canvas & grid', exact=True).click()
    expect(page.locator('#scene-task-sidebar')).to_be_visible()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    page.locator('#render-scene-columns').fill('36')
    page.locator('#render-scene-columns').press('Tab')
    toggle.click(); toggle.click()
    expect(page.locator('#render-scene-columns')).to_have_value('36')
    page.screenshot(path=str(tmp_path / 'scene-inspector.png'))
    with navigating(atlas_page):
        page.locator('#scene-open-tabletop').click()
    ready(page)
    page.locator('#tabletop-new-token').click()
    page.locator('#tabletop-token-name').fill('Unpublished token draft')
    before = page.locator('#tabletop-board').bounding_box()['width']
    controls = page.locator('#tabletop-controls-toggle')
    controls.click()
    expect(page.locator('#tabletop-inspector')).to_be_hidden()
    if atlas_page.viewport['width'] >= 900:
        assert page.locator('#tabletop-board').bounding_box()['width'] > before + 250
    controls.click()
    expect(page.locator('#tabletop-token-name')).to_have_value('Unpublished token draft')
    page.locator('#tabletop-token-cancel').click()
    players, errors = player_window(page)
    try:
        expect(players.locator('#tabletop-controls-toggle')).to_be_hidden()
        expect(players.locator('#tabletop-inspector')).to_be_hidden()
        assert 'Unpublished token draft' not in players.locator('body').inner_text()
        assert not errors
    finally:
        players.close()


def test_campaign_sections_and_export_menu_keep_profile_drafts(atlas_page, tmp_path):
    page = atlas_page.page
    if atlas_page.viewport['name'] == 'compact':
        page.evaluate("atlasAppSettings.set({appearance:{theme:'parchment-light',textScale:1.25,motion:'reduced'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'campaign')
    page.locator('.campaign-section-nav a[href="#campaign-table-panel"]').click()
    expect(page.locator('#campaign-table-panel')).to_have_attribute('open', '')
    expect(page.locator('#campaign-table-panel > summary')).to_be_focused()
    page.locator('.campaign-section-nav a[href="#campaign-name"]').click()
    expect(page.locator('#campaign-name')).to_be_focused()
    page.locator('#campaign-name').fill('A retained profile draft')
    atlas_page.open_campaign_exports()
    menu_box = page.locator('#campaign-player-exports .campaign-export-options').bounding_box()
    assert 0 <= menu_box['x'] and menu_box['x'] + menu_box['width'] <= page.viewport_size['width']
    page.screenshot(path=str(tmp_path / 'campaign-exports.png'))
    page.locator('#campaign-handout').focus()
    page.keyboard.press('Escape')
    expect(page.locator('#campaign-player-exports')).not_to_have_attribute('open', '')
    expect(page.locator('#campaign-player-exports > summary')).to_be_focused()
    expect(page.locator('#campaign-name')).to_have_value('A retained profile draft')
    invitation = page.locator('#campaign-invitation')
    invitation.locator(':scope > summary').click()
    expect(invitation).to_have_attribute('open', '')
    for width in (390, 1280):
        page.set_viewport_size({'width':width,'height':720})
        page.wait_for_function('()=>{const r=document.querySelector("#campaign-invitation .campaign-invite-options").getBoundingClientRect();return r.left>=0 && r.right<=innerWidth;}')
    page.set_viewport_size({'width':atlas_page.viewport['width'],'height':atlas_page.viewport['height']})
    page.keyboard.press('Escape')
    expect(invitation).not_to_have_attribute('open', '')
    expect(invitation.locator(':scope > summary')).to_be_focused()
    atlas_page.open_campaign_exports()
    invitation.locator(':scope > summary').click()
    expect(page.locator('#campaign-player-exports')).not_to_have_attribute('open', '')
    page.locator('#campaign-name').click()
    expect(invitation).not_to_have_attribute('open', '')
    atlas_page.open_campaign_exports()
    with page.expect_download() as download:
        page.locator('#campaign-handout').click()
    assert 'The Known Meridian' in download.value.path().read_text(encoding='utf-8')
    page.locator('#campaign-present').click()
    expect(page.locator('#campaign-player-exports')).to_be_hidden()
    page.locator('#campaign-exit-present').click()
    page.screenshot(path=str(tmp_path / 'campaign.png'))


@pytest.mark.parametrize('theme,scale', [('cartovox-dark', 1), ('parchment-light', 1.25)])
def test_layout_preview_and_filtered_panels_remain_reachable(atlas_page, theme, scale, tmp_path):
    page = atlas_page.page
    page.evaluate('([theme,textScale]) => atlasAppSettings.set({appearance:{theme,textScale}})', [theme, scale])
    page.evaluate('atlasLayout.open()')
    page.locator('#layout-drawer').wait_for(state='visible')
    page.locator('[data-layout-preset="writer"]').click()
    apply = page.locator('[data-layout-preset-apply="writer"]')
    apply.scroll_into_view_if_needed()
    bounds = apply.bounding_box()
    assert bounds['y'] >= 0 and bounds['y'] + bounds['height'] <= page.viewport_size['height']
    page.locator('#layout-search').fill('Manuscript')
    expect(page.locator('#layout-groups')).to_contain_text('Manuscript')
    rows = page.locator('#layout-groups [data-layout-row-key]:visible')
    assert rows.count() > 0
    rows.first.scroll_into_view_if_needed()
    search = page.locator('#layout-search')
    pane = page.locator('.app-settings-panels').bounding_box()
    search_bounds = search.bounding_box()
    row_bounds = rows.first.bounding_box()
    assert pane['y'] <= search_bounds['y']
    assert search_bounds['y'] + search_bounds['height'] <= row_bounds['y']
    assert row_bounds['y'] + row_bounds['height'] <= pane['y'] + pane['height']
    assert page.locator('#layout-drawer').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.screenshot(path=str(tmp_path / 'layout-preview-search.png'))
    page.keyboard.press('Escape')
    expect(page.locator('#layout-drawer')).to_be_hidden()


def test_campaign_open_tabletop_keeps_its_height_while_the_form_scrolls(atlas_page):
    """The campaign form scrolls between the panel's head and Open tabletop.
    Shrinking from its full height, it took every row down with it in
    proportion, and Open tabletop lost a third of its height (28 to 21.5 px)
    at 1440 x 1000 and 1280 x 720. Only the form gives way now."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'campaign')
    button = page.locator('#campaign-open-tabletop')
    expect(button).to_be_visible()
    heights = button.evaluate("""button => {
      const free = button.cloneNode(true);
      free.removeAttribute('id');
      free.style.flex = 'none';
      button.parentElement.appendChild(free);
      const natural = free.getBoundingClientRect().height;
      free.remove();
      return [button.getBoundingClientRect().height, natural];
    }""")
    assert abs(heights[0] - heights[1]) < 0.5, heights


def test_two_campaign_windows_keep_both_edits_until_the_author_chooses(atlas_page):
    from dataclasses import replace
    first = atlas_page
    other = first.context.new_page()
    second = replace(first, page=other)
    try:
        other.goto(first.server.url, wait_until="domcontentloaded")
        for window in (first, second):
            window.open_fixture_world()
            window.open_workspace('world', 'campaign')
            window.page.locator('.campaign-section-nav a[href="#campaign-name"]').click()
        other.locator('#campaign-name').fill('Draft from the second window')
        first.page.locator('#campaign-name').fill('Saved in the first window')
        with first.page.expect_response(lambda response: response.url.endswith('/campaigns')
                                        and response.request.method == 'PATCH') as saved:
            first.page.locator('#campaign-save').click()
        assert saved.value.status == 200
        with other.expect_response(lambda response: response.url.endswith('/campaigns')
                                   and response.request.method == 'PATCH') as stale:
            other.locator('#campaign-save').click()
        assert stale.value.status == 409
        modal = other.get_by_role('dialog').filter(has_text='Load the saved profile?')
        modal.get_by_text('Cancel', exact=True).click()
        expect(other.locator('#campaign-name')).to_have_value('Draft from the second window')
        other.locator('#campaign-save').click()
        modal.get_by_role('button', name='Load saved profile', exact=True).click()
        expect(other.locator('#campaign-name')).to_have_value('Saved in the first window')
        first.page.locator('#campaign-name').fill('Another saved name')
        first.page.locator('#campaign-save').click()
        expect(first.page.locator('#campaign-status')).to_contain_text('Campaign profile saved')
        other.locator('#campaign-name').fill('Reviewed draft')
        other.locator('#campaign-save').click()
        review = other.get_by_role('dialog').filter(has_text='Load the saved profile?')
        review.get_by_role('button', name='Review my draft').click()
        expect(other.locator('#campaign-name')).to_have_value('Reviewed draft')
        other.locator('#campaign-save').click()
        expect(other.locator('#campaign-status')).to_contain_text('Campaign profile saved')
    finally:
        other.close()
