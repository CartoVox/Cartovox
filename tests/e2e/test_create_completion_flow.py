"""The final Create phases retain visible planet controls and reviewed choices."""
import json
from pathlib import Path
import pytest

from e2e.test_create_expansion_flow import _describe

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_star_orbit_moon_controls_are_always_visible_and_keep_values(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-tab-planet').click()
    day=page.locator('[data-celestial-setting="day_length_hours"]')
    assert day.is_visible(), 'Planet controls must be visible without expanding a disclosure'
    assert page.locator('#celestial-designer').evaluate('node=>node.tagName')=='SECTION'
    assert page.locator('#celestial-controls [data-celestial-setting]').count()==13
    day.fill('30');day.press('Tab')
    moon=page.locator('[data-celestial-setting="moon_distance_km"]');moon.fill('450000');moon.press('Tab')
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30 && Number(state.settingsValues.moon_distance_km)===450000')
    page.locator('[data-celestial-setting="rotation_direction"]').select_option('retrograde')
    page.locator('#brief-tab-land').click();page.locator('#brief-tab-planet').click()
    assert day.is_visible() and day.input_value()=='30' and moon.input_value()=='450000'
    page.locator('#celestial-designer').scroll_into_view_if_needed();page.mouse.move(2,2)
    page.screenshot(path=str(tmp_path/'planet-visible.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page);page.locator('#brief-tab-planet').click()
    assert day.is_visible() and day.input_value()=='30' and moon.input_value()=='450000'
    assert page.locator('[data-celestial-setting="rotation_direction"]').input_value()=='retrograde'


def test_last_climate_instructions_apply_reviewed_native_values(atlas_page):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('climate samples per year 8, degree day snowmelt rate 0.32 cm/°C/day, background rainout rate 0.008')
    page.wait_for_function('state.briefReading?.cues.length===3')
    assert int(page.evaluate('state.settingsValues.climate_samples_per_year'))==4
    page.locator('[data-thesis-apply-all]').click()
    page.wait_for_function('Number(state.settingsValues.climate_samples_per_year)===8')
    assert float(page.evaluate('state.settingsValues.snowmelt_factor_mm_c_day'))==pytest.approx(3.2)
    assert float(page.evaluate('state.settingsValues.rainout_base'))==pytest.approx(.008)
    atlas_page.reload();_describe(atlas_page)
    assert int(page.evaluate('state.settingsValues.climate_samples_per_year'))==8


@pytest.mark.parametrize('theme',['dark','light'])
def test_setup_checks_distinguish_pending_current_and_repaired_settings(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-thesis').fill('minimum plate motion rate 5 degrees/Myr, maximum plate motion rate 1 degrees/Myr, '
        'foundation water threshold 45%, foundation guidance strength 70%')
    motion=page.locator('[data-setup-check="plate_motion_order"]')
    motion.filter(has_text='With pending Advanced suggestions').wait_for()
    assert page.locator('[data-setup-check="automatic_waterline"]').is_visible()
    assert page.locator('[data-setup-check="foundation_guide_mode"]').is_visible()
    assert float(page.evaluate('state.settingsValues.plate_speed_min'))!=5
    page.locator('[data-thesis-apply-all]').click()
    motion.filter(has_text='Current setup').wait_for()
    motion.locator('[data-setup-review-setting]').click()
    page.locator('#brief-section-advanced:not([hidden])').wait_for()
    page.locator('[data-setting-row="plate_speed_min"]').wait_for(state='visible')
    assert float(page.locator('[data-setting="plate_speed_min"]').input_value())==5
    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill('minimum plate motion rate 0.5 degrees/Myr, maximum plate motion rate 1 degrees/Myr, '
        'foundation water threshold 45%, foundation guidance strength 70%, automatic foundation waterline off, foundation land heights guide')
    motion.filter(has_text='Pending Advanced suggestions address this check.').wait_for()
    assert page.locator('[data-setup-check="automatic_waterline"]').filter(has_text='address this check').is_visible()
    motion.scroll_into_view_if_needed();page.mouse.move(2,2)
    page.screenshot(path=str(tmp_path/'setup-check-review.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    page.locator('[data-thesis-apply-all]').click()
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    assert float(page.evaluate('state.settingsValues.plate_speed_min'))==.5


@pytest.mark.parametrize('theme',['dark','light'])
def test_matching_review_actions_preserve_hidden_selections_and_original_apply(atlas_page,theme,tmp_path):
    from e2e.test_brief_selection_flow import _selection
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-thesis').fill('day length 30 hours, maximum road link distance 2000 miles, soil depth 8 feet, tides off, disable city maps')
    page.wait_for_function('state.briefReading?.cues.length===5')
    _selection(page,'settings.day_length_hours').check()
    search=page.locator('#brief-suggestion-search');search.fill('road')
    assert page.locator('.thesis-cue').count()==1
    assert page.locator('[data-thesis-hidden-selected]').inner_text()=='1 selected outside this filter.'
    page.locator('[data-thesis-select-matching]').click()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='2 selected'
    page.locator('[data-thesis-clear-matching]').click()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='1 selected'
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.road_max_link_km)-3218.688)<1e-8')
    assert float(page.evaluate('state.settingsValues.day_length_hours'))!=30
    assert page.locator('[data-thesis-hidden-selected]').is_visible()
    page.locator('#brief-suggestion-status').select_option('applied')
    page.locator('.thesis-cue.agrees').wait_for()
    assert page.locator('.thesis-cue.agrees').count()==1
    assert page.locator('[data-thesis-apply-matching]').is_disabled()
    page.locator('#brief-suggestion-kind').select_option('output')
    assert page.locator('.thesis-cue').count()==0
    page.get_by_text('No suggestions match these filters.',exact=True).wait_for()
    page.locator('[data-review-filter-reset]').click()
    assert page.locator('.thesis-cue').count()==5
    page.locator('[data-thesis-apply-selected]').click()
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30')
    assert page.locator('#header-city-maps').is_checked()
    page.locator('#brief-suggestion-kind').select_option('output')
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('document.getElementById("header-city-maps").checked===false')
    search.scroll_into_view_if_needed();page.mouse.move(2,2)
    page.screenshot(path=str(tmp_path/'filtered-review.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page)
    assert search.input_value()==''
    assert float(page.evaluate('state.settingsValues.day_length_hours'))==30
    assert not page.locator('#header-city-maps').is_checked()


def test_matching_filters_survive_readings_and_include_previously_folded_suggestions(atlas_page):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('day length 30 hours, soil depth 3 m, air pressure 1.5 bar, ocean salinity 40 ppt, '
        'maximum road link distance 2000 miles, global annual rainfall 1300 mm/year')
    page.wait_for_function('state.briefReading?.cues.length===6')
    search=page.locator('#brief-suggestion-search');search.click();search.press_sequentially('road')
    assert search.input_value()=='road'
    assert search.evaluate('node=>node===document.activeElement && node.selectionStart===4')
    assert page.locator('[data-thesis-apply="settings.road_max_link_km"]').is_visible()
    page.evaluate('worldBriefDomain.readThesis()')
    assert search.input_value()=='road'
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.road_max_link_km)-3218.688)<1e-8')
    assert float(page.evaluate('state.settingsValues.surface_pressure_bar'))!=1.5


@pytest.mark.viewports('desktop',reason='All viewports share review filtering and the language runtime.')
def test_completion_review_translates_filter_controls_and_setup_guidance(atlas_page,tmp_path):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('minimum plate motion rate 5 degrees/Myr, maximum plate motion rate 1 degrees/Myr')
    page.locator('[data-setup-check="plate_motion_order"]').wait_for()
    messages=json.loads((Path(__file__).parents[2]/'web/locales/de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click();page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"');page.locator('[data-app-settings-close]').click()
    assert page.locator('label').filter(has=page.locator('#brief-suggestion-search')).inner_text()==messages['Search suggestions']
    assert messages['Setup checks'] in page.locator('.thesis-setup-checks').inner_text()
    assert messages['With pending Advanced suggestions'] in page.locator('.thesis-setup-checks').inner_text()
    page.locator('.thesis-setup-checks').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'translated-setup-review.png'),full_page=True)
