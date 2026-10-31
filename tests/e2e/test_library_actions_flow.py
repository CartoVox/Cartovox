"""Library actions stay on one accessible row (wrapped on a phone) in both library arrangements."""
import pytest
from playwright.sync_api import expect

from test_standalone_scene_flow import navigating, studio_frame

pytestmark = pytest.mark.e2e


def check_row(atlas_page):
    page = atlas_page.page
    row = page.locator('#library-actions')
    buttons = row.locator(':scope > .btn')
    # Drawings & drafts joined the row with the drawings shelf (9f6c7d9e).
    expect(buttons).to_have_count(5)
    assert [text.strip() for text in buttons.all_text_contents()] == [
        'Scene maps and settlements', 'Tabletop', 'Map gallery', 'Drawings & drafts',
        'Import project backup']
    geometry = row.evaluate("""el => ({
      width: el.clientWidth, scrollWidth: el.scrollWidth,
      buttons: [...el.querySelectorAll(':scope > .btn')].map(button => {
        const box = button.getBoundingClientRect();
        const icon = button.querySelector('svg');
        return {top: box.top, height: box.height, icon: !!icon && icon.getBBox().width > 0};
      }),
      pageWidth: document.documentElement.scrollWidth,
      viewport: innerWidth,
    })""")
    boxes = geometry['buttons']
    if atlas_page.viewport['width'] > 620:
        assert max(box['top'] for box in boxes) - min(box['top'] for box in boxes) < 1
    else:
        # On a phone the actions wrap rather than scroll sideways (8a358385d),
        # so every action is whole without scrolling.
        assert geometry['scrollWidth'] <= geometry['width'] + 1
    assert max(box['height'] for box in boxes) - min(box['height'] for box in boxes) < 1
    assert all(box['icon'] for box in boxes)
    assert page.locator('#library-open-tabletop use').get_attribute('href') == '#i-dice'
    assert geometry['pageWidth'] <= geometry['viewport']
    if atlas_page.viewport['width'] >= 900:
        assert geometry['scrollWidth'] <= geometry['width'] + 1

    # Keyboard focus scrolls the same row to reveal each full action.
    buttons.first.focus()
    for index in range(5):
        if index:
            page.keyboard.press('Tab')
        expect(buttons.nth(index)).to_be_focused()
        assert buttons.nth(index).evaluate("""button => {
          const box = button.getBoundingClientRect();
          const row = button.parentElement.getBoundingClientRect();
          return box.left >= row.left - 1 && box.right <= row.right + 1;
        }""")


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_library_actions_have_icons_and_one_row_in_saved_and_empty_libraries(atlas_page, tmp_path, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    expect(page.locator('#library-continue-more > #library-actions')).to_be_visible()
    check_row(atlas_page)
    page.locator('#library-actions').evaluate('el => el.scrollLeft = 0')
    page.screenshot(path=str(tmp_path / 'saved-library-actions.png'), full_page=True)
    window_count = len(page.context.pages)
    page.locator('#library-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-empty')).to_be_visible()
    assert len(page.context.pages) == window_count
    # Returning Home re-reads the shelf, then update jobs, then the trash, one
    # after another. Let that finish: reloading mid-read aborts the fetch and
    # the Library rightly reports it ("Failed to load archive").
    with page.expect_response('**/api/trash'):
        page.locator('.workspace-btn[data-workspace="home"]').click()
    expect(page.locator('#tab-archive.active')).to_be_visible()

    # An empty Library puts the same controls under its heading; no user data
    # is deleted to exercise that arrangement.
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': []}))
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    expect(page.locator('#tab-archive[data-library-state="ready"] .page-head > #library-actions')).to_be_visible()
    check_row(atlas_page)
    page.locator('#library-actions').evaluate('el => el.scrollLeft = 0')
    page.screenshot(path=str(tmp_path / 'empty-library-actions.png'), full_page=True)
    page.locator('#library-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-empty')).to_be_visible()
    assert len(page.context.pages) == window_count


def test_a_cards_actions_stay_inside_the_card_however_narrow(atlas_page):
    """Open, Update, Rename, Folder and Delete did not fit one row of a narrow
    card (Delta V13), and Delete hung past the card's clipped edge. The row
    wraps instead, so every action stays whole inside its card."""
    page = atlas_page.page
    expect(page.locator('.world-card .card-actions').first).to_be_visible()
    outside = page.evaluate("""() => {
      const bad = [];
      for (const card of document.querySelectorAll('.world-card')) {
        // A narrow column, text a size up, and an Update button.
        card.style.width = card.style.maxWidth = '230px';
        card.style.fontSize = '19px';
        const row = card.querySelector('.card-actions');
        if (!row.querySelector('[data-ui-action="update-world-version"]')) {
          const extra = document.createElement('button');
          extra.className = 'btn btn-ghost';
          extra.textContent = 'Update';
          row.insertBefore(extra, row.children[1] || null);
        }
        const box = card.getBoundingClientRect();
        for (const button of row.children) {
          const own = button.getBoundingClientRect();
          if (own.left < box.left - 1 || own.right > box.right + 1
              || button.scrollWidth > button.clientWidth + 1) {
            bad.push(button.textContent.trim() || button.dataset.uiAction);
          }
        }
      }
      return bad;
    }""")
    assert outside == []
