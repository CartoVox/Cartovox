"""Star, orbit & moon folds under the planet types and keeps its values;
numbers the description cannot use are reported with where they live."""
import json
from pathlib import Path
import pytest

from e2e.test_create_expansion_flow import _describe
from world.brief import normalize_brief

pytestmark=pytest.mark.e2e


def _open_tuning(page):
    designer=page.locator('#celestial-designer')
    if designer.get_attribute('open') is None: designer.locator('> summary').click()


@pytest.mark.parametrize('theme',['dark','light'])
def test_star_orbit_moon_folds_away_and_keeps_its_values(atlas_page,theme,tmp_path):
    # A tester asked for the row back as a fold under the planet types.
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-tab-planet').click()
    day=page.locator('[data-celestial-setting="day_length_hours"]')
    assert page.locator('#celestial-designer').evaluate('node=>node.tagName')=='DETAILS'
    _open_tuning(page)
    assert day.is_visible()
    # The orbit's settings (with the closest approach, precession and, since
    # the V16 orbit options round, the tilt's swing, spin-orbit locks and
    # the moon's turning node) plus the giant host's nine (world/exomoon.py).
    assert page.locator('#celestial-controls [data-celestial-setting]').count()==30
    spin=page.locator('[data-celestial-setting="rotation_direction"]')
    assert spin.evaluate('node=>node.scrollWidth<=node.clientWidth+1'), 'the spin direction is never cut off'
    day.fill('30');day.press('Tab')
    moon=page.locator('[data-celestial-setting="moon_distance_km"]');moon.fill('450000');moon.press('Tab')
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30 && Number(state.settingsValues.moon_distance_km)===450000')
    page.locator('[data-celestial-setting="rotation_direction"]').select_option('retrograde')
    page.locator('#brief-tab-land').click();page.locator('#brief-tab-planet').click();_open_tuning(page)
    assert day.input_value()=='30' and moon.input_value()=='450000'
    page.locator('#celestial-designer').scroll_into_view_if_needed();page.mouse.move(2,2)
    page.screenshot(path=str(tmp_path/'planet-tuning.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page);page.locator('#brief-tab-planet').click();_open_tuning(page)
    assert day.input_value()=='30' and moon.input_value()=='450000'
    assert page.locator('[data-celestial-setting="rotation_direction"]').input_value()=='retrograde'


def test_numbers_the_description_cannot_use_are_reported_beside_the_ones_it_offers(atlas_page):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('An island of radius 1200 km. Erosion passes 3, plate count 24.5, '
        'land coverage 40%.')
    page.wait_for_function('state.briefReading?.unsupported.length===3')
    assert page.evaluate("state.briefReading.cues.map(cue=>cue.field)")==['settings.target_land_fraction']
    notes=page.locator('.thesis-unsupported li')
    assert notes.count()==3
    assert 'planet radius 1200 km' in notes.nth(0).inner_text()
    assert 'Advanced has this one: Erosion passes' in notes.nth(1).inner_text()
    assert 'takes a whole number' in notes.nth(2).inner_text()
    assert float(page.evaluate('state.settingsValues.radius_km'))!=1200


def test_biome_thresholds_named_in_prose_point_at_advanced_which_sets_and_keeps_them(atlas_page):
    # The description once read these engine thresholds; now each is named
    # back with the Advanced control that holds it, and that control sets it.
    page=_describe(atlas_page);climate=normalize_brief(page.evaluate('state.activeBrief'))['climate']
    before=page.evaluate('structuredClone(state.settingsValues)')
    page.locator('#brief-thesis').fill('treeline latitude falloff 200 feet per degree, minimum reef temperature 77 °F, '
        'tropical wetness floor 30 inches/year, coastal plain height 300 feet')
    page.wait_for_function('state.briefReading?.unsupported.length===4')
    assert page.evaluate('state.briefReading.cues')==[]
    notes=page.locator('.thesis-unsupported li')
    for index,where in enumerate(['Treeline fall, under Biomes','Reef minimum temperature, under Biomes',
            'Rainforest line, under Rules of the world','Coastal plain, under Tectonics — relief']):
        assert f'Advanced has this one: {where}' in notes.nth(index).inner_text()
    assert page.evaluate('structuredClone(state.settingsValues)')==before
    assert normalize_brief(page.evaluate('state.activeBrief'))['climate']==climate
    page.locator('#brief-tab-advanced').click()
    for label,field,value in [('Treeline fall','treeline_fall_m_per_deg',60.96),
            ('Reef minimum temperature','reef_min_temp_c',25)]:
        page.locator('#settings-search').fill(label)
        control=page.locator(f'#settings-body input[data-setting="{field}"]')
        control.fill(str(value));control.dispatch_event('change')
        page.wait_for_function('([field,value])=>Number(state.settingsValues[field])===value',arg=[field,value])
    atlas_page.reload();_describe(atlas_page)
    assert float(page.evaluate('state.settingsValues.treeline_fall_m_per_deg'))==pytest.approx(60.96)
    assert float(page.evaluate('state.settingsValues.reef_min_temp_c'))==pytest.approx(25)
    assert normalize_brief(page.evaluate('state.activeBrief'))['climate']==climate


@pytest.mark.parametrize('theme',['dark','light'])
def test_setup_checks_distinguish_pending_current_and_repaired_settings(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-thesis').fill('tides off, moon mass 2 lunar masses')
    tides=page.locator('[data-setup-check="tides_disabled"]')
    tides.filter(has_text='With pending Advanced suggestions').wait_for()
    assert float(page.evaluate('state.settingsValues.moon_mass_lunar'))!=2
    page.locator('[data-thesis-apply-all]').click()
    tides.filter(has_text='Current setup').wait_for()
    tides.locator('[data-setup-review-setting]').click()
    page.locator('#brief-section-advanced:not([hidden])').wait_for()
    page.locator('[data-setting-row="tides_enabled"]').wait_for(state='visible')
    assert float(page.evaluate('state.settingsValues.moon_mass_lunar'))==2
    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill('tides on, moon mass 2 lunar masses')
    tides.filter(has_text='Pending Advanced suggestions address this check.').wait_for()
    tides.scroll_into_view_if_needed();page.mouse.move(2,2)
    page.screenshot(path=str(tmp_path/'setup-check-review.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    page.locator('[data-thesis-apply="settings.tides_enabled"]').click()
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.briefReading?.setup_checks.length===0')
    assert page.evaluate('state.settingsValues.tides_enabled') is True


@pytest.mark.parametrize('theme',['dark','light'])
def test_matching_review_actions_preserve_hidden_selections_and_original_apply(atlas_page,theme,tmp_path):
    from e2e.test_brief_selection_flow import _selection
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-thesis').fill('day length 30 hours, town spacing 100 miles, mountain height 26,000 ft, tides off, disable city maps')
    page.wait_for_function('state.briefReading?.cues.length===5')
    _selection(page,'settings.day_length_hours').check()
    search=page.locator('#brief-suggestion-search');search.fill('spacing')
    assert page.locator('.thesis-cue').count()==1
    assert page.locator('[data-thesis-hidden-selected]').inner_text()=='1 selected outside this filter.'
    page.locator('[data-thesis-select-matching]').click()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='2 selected'
    page.locator('[data-thesis-clear-matching]').click()
    assert page.locator('[data-thesis-selected-count]').inner_text()=='1 selected'
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.town_min_separation_km)-160.9344)<1e-8')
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
    page.locator('#brief-thesis').fill('day length 30 hours, plate count 24, air pressure 1.5 bar, ocean salinity 40 ppt, '
        'town spacing 100 miles, global annual rainfall 1300 mm/year')
    page.wait_for_function('state.briefReading?.cues.length===6')
    search=page.locator('#brief-suggestion-search');search.click();search.press_sequentially('spacing')
    assert search.input_value()=='spacing'
    assert search.evaluate('node=>node===document.activeElement && node.selectionStart===7')
    assert page.locator('[data-thesis-apply="settings.town_min_separation_km"]').is_visible()
    page.evaluate('worldBriefDomain.readThesis()')
    assert search.input_value()=='spacing'
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.town_min_separation_km)-160.9344)<1e-8')
    assert float(page.evaluate('state.settingsValues.surface_pressure_bar'))!=1.5


@pytest.mark.viewports('desktop',reason='All viewports share review filtering and the language runtime.')
def test_completion_review_translates_filter_controls_and_setup_guidance(atlas_page,tmp_path):
    page=_describe(atlas_page)
    # The filters show once the reading holds more ideas than it shows at once
    # (2f40a13b1), so this reading has five.
    page.locator('#brief-thesis').fill('tides off, moon mass 2 lunar masses, day length 30 hours, '
                                       'town spacing 100 miles, mountain height 26,000 ft')
    page.locator('[data-setup-check="tides_disabled"]').wait_for()
    page.locator('#brief-suggestion-search').wait_for()
    messages=json.loads((Path(__file__).parents[2]/'web/locales/de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click();page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"');page.locator('[data-app-settings-close]').click()
    assert page.locator('label').filter(has=page.locator('#brief-suggestion-search')).inner_text()==messages['Search suggestions']
    assert messages['Setup checks'] in page.locator('.thesis-setup-checks').inner_text()
    assert messages['With pending Advanced suggestions'] in page.locator('.thesis-setup-checks').inner_text()
    page.locator('.thesis-setup-checks').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'translated-setup-review.png'),full_page=True)
