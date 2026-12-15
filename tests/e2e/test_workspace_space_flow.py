"""Space-saving controls keep their working forms, keyboard access and maps."""
import pytest
from canvas_desk import scene_inspector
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
    scene_inspector(page)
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
