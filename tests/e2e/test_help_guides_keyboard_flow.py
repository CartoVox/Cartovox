"""A guide opened from Help takes the keyboard, closes on Escape and gives it back."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('name, card, first', [
    ('For novelists', '#guided-tutorial', '#guided-tutorial-show'),
    ('Take the tool tour', '#capability-tour', '#capability-tour-go'),
])
def test_a_guide_from_help_takes_and_returns_the_keyboard(atlas_page, name, card, first):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    help_button = page.locator('#app [data-open-manual]').first
    help_button.focus()
    page.keyboard.press('Enter')
    page.locator('#manual-modal').get_by_role('button', name=name).focus()
    page.keyboard.press('Enter')
    expect(page.locator(first)).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator(card)).to_be_hidden()
    expect(help_button).to_be_focused()
