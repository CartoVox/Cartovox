"""Optional native Shape stage in Create, including the minimum desktop window."""
import pytest
from playwright.sync_api import expect
from e2e.candidate_helpers import candidate_grid, choose_fourth  # noqa: F401

pytestmark = pytest.mark.e2e


def test_shape_can_close_during_preparation_and_continue(atlas_page, candidate_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    opener = page.locator('#btn-candidate-shape')
    expect(opener).to_be_visible(timeout=1500)
    dialog = page.locator('#candidate-shape')
    opener.click()
    expect(dialog).to_be_visible()
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    expect(dialog).to_be_hidden()
    opener.click()
    expect(dialog.locator('#shape-accept')).to_be_enabled(timeout=90000)
    assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight")
    dialog.locator('#shape-accept').click()
    expect(page.locator('#btn-generate-full')).to_be_visible()
    page.locator('#btn-build-shape').click()
    dialog.locator('#shape-back').click()
    expect(opener).to_be_visible()
