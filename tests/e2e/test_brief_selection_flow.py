"""Applied words change their controls and can be taken back independently."""
import pytest
from playwright.sync_api import expect

from e2e.test_create_expansion_flow import _describe

from e2e.test_v082_flow import story_box


pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_mixed_units_apply_as_typed_and_one_word_can_be_removed(atlas_page, theme, tmp_path):
    page = _describe(atlas_page)
    atlas_page.set_theme(theme)
    original = page.evaluate('Number(state.settingsValues.day_length_hours)')
    story_box(page).fill('day length 1800 minutes, mountain height 26,000 ft, air pressure 1 atm, '
        'ocean salinity 3.5%, global annual rainfall 40 inches/year, moon distance 250,000 miles, '
        'tides off, disable city maps')
    expect(page.locator('.thesis-chip.is-applied')).to_have_count(8)
    assert page.evaluate('Number(state.settingsValues.day_length_hours)') == 30
    assert page.evaluate('Number(state.settingsValues.max_orogeny_m)') == pytest.approx(7924.8)
    expect(page.locator('#header-city-maps')).not_to_be_checked()
    day = page.locator('.thesis-chip').filter(has_text='day length')
    day.locator('[data-thesis-chip-remove]').click()
    expect(day).to_have_class('thesis-chip is-dismissed')
    assert page.evaluate('Number(state.settingsValues.day_length_hours)') == original
    expect(page.locator('.thesis-chip.is-applied')).to_have_count(7)
    page.screenshot(path=str(tmp_path / 'brief-live-chips.png'))
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload()
    story_box(_describe(atlas_page))
    expect(day.get_by_role('button', name='Offer again')).to_be_visible()
    expect(page.locator('#header-city-maps')).not_to_be_checked()


def test_replacing_a_clause_updates_only_its_setting_and_keeps_mixed_unit_limits(atlas_page):
    page = _describe(atlas_page)
    thesis = story_box(page)
    thesis.fill('day length 1800 minutes, mountain height 26,000 ft')
    expect(page.locator('.thesis-chip.is-applied')).to_have_count(2)
    thesis.fill('day length 40 hours, mountain height 26,000 ft')
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===40')
    assert page.evaluate('Number(state.settingsValues.max_orogeny_m)') == pytest.approx(7924.8)
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-must-have').fill('highest peak 16000 ft to 6 km')
    page.wait_for_function("state.briefReading?.search_contract.checks.some(row=>row.metric==='highest_peak_m' && row.low===4876.8 && row.high===6000)")
