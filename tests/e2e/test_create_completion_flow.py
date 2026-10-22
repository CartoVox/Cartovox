"""The final Create phases retain visible planet controls and reviewed choices."""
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
    page.screenshot(path=str(tmp_path/'setup-check-review.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    page.locator('[data-thesis-apply-all]').click()
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    assert float(page.evaluate('state.settingsValues.plate_speed_min'))==.5
