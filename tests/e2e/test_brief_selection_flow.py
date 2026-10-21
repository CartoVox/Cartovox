"""Selective suggestion review and familiar units through the actual controls."""
import pytest

from e2e.test_create_expansion_flow import _describe

pytestmark=pytest.mark.e2e


def _selection(page,field):
    return page.locator('.thesis-cue').filter(has=page.locator(f'[data-thesis-apply="{field}"]')).locator('[data-thesis-select]')


@pytest.mark.parametrize('theme',['dark','light'])
def test_selected_suggestions_keep_background_readings_and_only_apply_the_chosen_controls(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-thesis').fill('day length 1800 minutes, soil depth 8 feet, air pressure 1 atm, '
        'ocean salinity 3.5%, global annual rainfall 40 inches/year, maximum wind speed 50 mph, '
        'tides off, disable city maps')
    page.wait_for_function('state.briefReading?.cues.length===8')
    _selection(page,'settings.day_length_hours').check()
    _selection(page,'settings.soil_profile_depth_m').check()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='2 selected'
    page.evaluate('worldBriefDomain.readThesis()')
    assert _selection(page,'settings.day_length_hours').is_checked()
    assert _selection(page,'settings.soil_profile_depth_m').is_checked()
    assert _selection(page,'settings.soil_profile_depth_m').evaluate('node=>node===document.activeElement')
    page.locator('[data-thesis-apply-selected]').click()
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30 && Math.abs(Number(state.settingsValues.soil_profile_depth_m)-2.4384)<1e-9')
    assert float(page.evaluate('state.settingsValues.surface_pressure_bar'))==1
    assert page.locator('#header-city-maps').is_checked()
    page.locator('[data-thesis-apply-status]').filter(has_text='2 of 2').wait_for()
    page.locator('[data-thesis-select-group="setting"]').click()
    expected=page.evaluate("state.briefReading.cues.filter(cue=>cue.kind==='setting' && !cue.agrees).length")
    assert page.locator('[data-thesis-selected-count]').inner_text()==f'{expected} selected'
    page.locator('[data-thesis-clear-selection]').click()
    assert page.locator('[data-thesis-apply-selected]').is_disabled()
    page.locator('[data-thesis-select-group="output"]').click()
    page.locator('[data-thesis-apply-selected]').click()
    page.wait_for_function('!document.getElementById("header-city-maps").checked')
    page.screenshot(path=str(tmp_path/'selected-brief-suggestions.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30')
    assert not page.locator('#header-city-maps').is_checked()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='0 selected'


def test_changed_suggestions_require_a_new_selection_and_mixed_unit_limits_are_measured(atlas_page):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('day length 1800 minutes, soil depth 8 feet')
    page.wait_for_function('state.briefReading?.cues.length===2')
    page.locator('[data-thesis-select-all]').click()
    page.locator('#brief-thesis').fill('day length 40 hours, soil depth 8 feet')
    page.wait_for_function('state.briefReading?.cues.some(cue=>cue.value?.day_length_hours===40)')
    assert page.locator('[data-thesis-selected-count]').inner_text()=='1 selected'
    assert not _selection(page,'settings.day_length_hours').is_checked()
    page.locator('[data-thesis-apply-selected]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.soil_profile_depth_m)-2.4384)<1e-9')
    assert float(page.evaluate('state.settingsValues.day_length_hours'))!=40
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-must-have').fill('highest peak 16000 ft to 6 km')
    page.wait_for_function("state.briefReading?.search_contract.checks.some(row=>row.metric==='highest_peak_m' && row.low===4876.8 && row.high===6000)")
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
