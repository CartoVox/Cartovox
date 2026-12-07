"""Reference positioning and coordinate vocabulary through the existing Create UI."""
import json
from pathlib import Path

import pytest

from e2e.test_create_expansion_flow import _describe, _exact
from world.brief_placement import resolve
from world.thesis_places import PLACEMENT_WORDS

from e2e.test_v082_flow import story_box

pytestmark=pytest.mark.e2e


def _add(page,name,lat,lon,shape='circular'):
    page.get_by_role('button',name=f'Add {shape} area',exact=True).click()
    area=page.locator('.thesis-place-row').last
    _exact(area)
    for field,value in [('name',name),('lat',str(lat)),('lon',str(lon))]:
        area.locator(f'[data-place-field="{field}"]').fill(value)
    area.locator('[data-place-field="name"]').click()
    return area


@pytest.mark.parametrize('theme',['dark','light'])
def test_reviewed_positioning_preserves_controls_and_requires_fresh_references(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    story_box(page)
    panel=page.locator('#brief-placed-features .thesis-places')
    if panel.get_attribute('open') is None: panel.locator('> summary').click()
    _add(page,'Ember',0,179);_add(page,'Frost',0,-179)
    area=_add(page,'Crossing',25,60,'rectangular')
    area.locator('[data-place-field="enabled"]').uncheck()
    area.locator('[data-place-field="lat_span_deg"]').fill('7')
    area.locator('[data-place-field="text"]').fill('rocky hills and old ruins')
    area.locator('.thesis-place-tuning > summary').click()
    area.locator('[data-place-field="terrain_strength"]').fill('40')
    area.locator('[data-place-field="terrain_amount_m"]').fill('750')
    area.locator('[data-place-field="name"]').click()
    page.wait_for_function('state.activeBrief.region_briefs[2].terrain_amount_m===750')
    before=page.evaluate('structuredClone(state.activeBrief.region_briefs[2])')
    ids=page.evaluate('state.activeBrief.region_briefs.map(r=>r.id)')
    area.locator('.thesis-place-position > summary').click()
    field=lambda name:area.locator(f'[data-position-field="{name}"]')
    field('origin').select_option(f'area:{ids[0]}')
    field('distance').fill('300');field('unit').select_option('miles');field('bearing').fill('90')
    assert field('target').is_disabled() and field('fraction').is_disabled()
    area.get_by_role('button',name='Calculate position',exact=True).click()
    area.locator('[data-position-status]').filter(has_text='Calculated position:').wait_for()
    assert page.evaluate('state.activeBrief.region_briefs[2]')==before
    expected=resolve(dict(origin=dict(lat=0,lon=179),distance=300,unit='miles',bearing=90),6100)
    area.get_by_role('button',name='Apply position',exact=True).click()
    page.wait_for_function('p=>state.activeBrief.region_briefs[2].lon===p',arg=expected['lon'])
    assert page.evaluate('state.activeBrief.region_briefs[2]')==dict(before,lat=expected['lat'],lon=expected['lon'])
    # Route fractions cross the date line using the short arc.
    field('mode').select_option('between');field('target').select_option(f'area:{ids[1]}')
    field('fraction').fill('25')
    assert field('distance').is_disabled() and field('bearing').is_disabled()
    area.get_by_role('button',name='Calculate position',exact=True).click()
    area.locator('[data-position-status]').filter(has_text='Calculated position:').wait_for()
    area.get_by_role('button',name='Apply position',exact=True).click()
    page.wait_for_function('state.activeBrief.region_briefs[2].lon===179.5')
    # Recalculate, then move a reference. The old point must be unavailable.
    area.get_by_role('button',name='Calculate position',exact=True).click()
    area.locator('[data-position-status]').filter(has_text='Calculated position:').wait_for()
    first=page.locator('.thesis-place-row').first
    _exact(first)
    first.locator('[data-place-field="lon"]').fill('170')
    first.locator('[data-place-field="name"]').click()
    page.wait_for_function('state.activeBrief.region_briefs[0].lon===170')
    assert area.get_by_role('button',name='Apply position',exact=True).is_disabled()
    assert page.evaluate('state.activeBrief.region_briefs[2].lon')==179.5
    # Invalid distances produce an error without moving the area.
    field('mode').select_option('offset');field('distance').fill('20000')
    area.get_by_role('button',name='Calculate position',exact=True).click()
    area.locator('[data-position-status]').filter(has_text='Distance must be at most').wait_for()
    expected_error='Failed to load resource: the server responded with a status of 400 (Bad Request)'
    assert atlas_page.failures.console_errors.count(expected_error)==1
    atlas_page.failures.console_errors.remove(expected_error)
    assert area.get_by_role('button',name='Apply position',exact=True).is_disabled()
    field('mode').select_option('at')
    area.get_by_role('button',name='Calculate position',exact=True).click()
    area.locator('[data-position-status]').filter(has_text='Calculated position:').wait_for()
    page.screenshot(path=str(tmp_path/'reviewed-positioning.png'),full_page=True)
    area.get_by_role('button',name='Apply position',exact=True).click()
    page.wait_for_function('state.activeBrief.region_briefs[2].lon===170')
    saved=page.evaluate('structuredClone(state.activeBrief.region_briefs)')
    assert saved[2]==dict(before,lat=0,lon=170)
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.activeBrief.region_briefs.length===3')
    assert page.evaluate('state.activeBrief.region_briefs')==saved
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')


def test_coordinate_and_bearing_vocabulary_remain_reviewed_local_features(atlas_page,tmp_path):
    page=_describe(atlas_page)
    story_box(page).fill('forests at 25 N, 60 W with radius 500 miles; day length 30 hours')
    page.wait_for_function('state.briefReading?.places?.proposals.length===1 && state.briefReading.cues.length===1')
    cue=page.locator('.thesis-chip.is-applied').filter(has_text='day length')
    cue.wait_for()
    assert cue.locator('[data-keyword-cue]').count()==0
    assert page.evaluate('Number(state.settingsValues.day_length_hours)') == 30
    assert page.evaluate('state.activeBrief.region_briefs.length')==0
    page.get_by_role('button',name='Apply area',exact=True).click()
    page.wait_for_function('state.activeBrief.region_briefs.length===1')
    region=page.evaluate('state.activeBrief.region_briefs[0]')
    assert (region['lat'],region['lon'],region['radius_km'])==(25,-60,804.672)
    page.locator('#btn-brief-vocabulary').click()
    page.locator('#brief-vocabulary-kind').select_option('places')
    page.locator('#brief-vocabulary-search').fill('bearing 75')
    assert page.locator('[data-vocabulary-row]:visible').count()==len(PLACEMENT_WORDS)
    assert '25% of the way from Ember to Frost' in page.locator('[data-vocabulary-row]:visible').first.inner_text()
    page.locator('[data-vocabulary-row]:visible').first.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'coordinate-vocabulary.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')


@pytest.mark.viewports('desktop',reason='Dynamic localization shares one runtime at every viewport.')
def test_positioning_translates_without_resetting_the_authored_values(atlas_page):
    page=_describe(atlas_page)
    story_box(page)
    panel=page.locator('#brief-placed-features .thesis-places')
    if panel.get_attribute('open') is None: panel.locator('> summary').click()
    _add(page,'Ember',0,179);area=_add(page,'Frost',25,60)
    area.locator('.thesis-place-position > summary').click()
    area.locator('[data-position-field="distance"]').fill('300')
    area.locator('[data-position-field="unit"]').select_option('miles')
    messages=json.loads((Path(__file__).parents[2]/'web/locales/de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"')
    page.locator('[data-app-settings-close]').click()
    assert area.locator('.thesis-place-position > summary').inner_text()==messages['Position from reference places']
    assert area.locator('[data-position-field="mode"] option[value="offset"]').inner_text()==messages['Distance and bearing']
    assert area.locator('[data-position-field="origin"] option:checked').inner_text()=='Gebiet 1: Ember'
    assert area.locator('[data-position-field="distance"]').input_value()=='300'
    assert area.locator('[data-position-field="unit"]').input_value()=='miles'
    area.locator('[data-position-calculate]').click()
    area.locator('[data-position-status]').filter(has_text='Berechnete Position:').wait_for()
    assert page.evaluate('state.activeBrief.region_briefs[1].lon')==60
    area.locator('[data-position-apply]').click()
    area.locator('[data-position-status]').filter(has_text=messages['Position applied.']).wait_for()
    assert page.evaluate('state.activeBrief.region_briefs[1].lon')<0
