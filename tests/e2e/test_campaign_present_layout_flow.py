"""Present player view fills the window: the players' map is the screen.

The shell's section bar sits in its second grid column. Left showing while
presenting, it took that column and squeezed the whole player view into a
strip at the left edge with the map a thumbnail, at every desktop size.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_player_view_fills_the_window(atlas_page, viewport):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='attached')
    # At the minimum window the desk is a drawer over the stage: close it first.
    close = page.locator('#campaign-desk-close')
    if close.is_visible():
        close.click()
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('.context-nav-row')).to_be_hidden()
    expect(page.locator('#campaign-exit-present')).to_be_visible()
    width = viewport['width']
    stage = page.locator('#tab-campaign').bounding_box()
    board = page.locator('#campaign-map').bounding_box()
    assert stage['width'] >= width * .9, stage
    assert board['width'] >= width * .85, board
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('.context-nav-row')).to_be_visible()
