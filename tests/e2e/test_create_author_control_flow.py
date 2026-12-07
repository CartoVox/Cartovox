"""Edit existing intent and discover the expanded vocabulary through the real UI."""
import pytest

from e2e.test_create_expansion_flow import _describe

from e2e.test_v082_flow import story_box

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_editing_a_range_preserves_importance_and_survives_background_reading(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-limit-metric').select_option('land_fraction')
    page.locator('#brief-limit-min').fill('20');page.locator('#brief-limit-max').fill('40')
    page.locator('#brief-limit-range-weight').select_option('3')
    page.locator('#brief-limit-add-range').click()
    editor=page.locator('[data-limit-editor]').first
    editor.locator('summary').click()
    editor.locator('[data-limit-edit-field="min"]').fill('25')
    editor.locator('[data-limit-edit-field="max"]').fill('35')
    page.wait_for_function("state.briefReading?.search_contract?.checks.some(r=>r.metric==='land_fraction' && r.weight===3)")
    assert editor.locator('[data-limit-edit-field="min"]').input_value()=='25'
    assert editor.locator('[data-limit-edit-field="max"]').input_value()=='35'
    editor.locator('[data-limit-edit-field="max"]').fill('20')
    editor.locator('[data-limit-save]').click()
    assert editor.locator('[data-limit-edit-error]').is_visible()
    assert page.evaluate('state.activeBrief.prefer[0].min')==.2
    editor.locator('[data-limit-edit-field="max"]').fill('35')
    editor.locator('[data-limit-save]').click()
    page.wait_for_function('state.activeBrief.prefer[0].min===.25 && state.activeBrief.prefer[0].max===.35')
    assert page.evaluate('state.activeBrief.prefer[0].weight')==3
    assert '25–35' in page.evaluate('state.activeBrief.prefer[0].rule')
    editor.locator('summary').click()
    editor.locator('[data-limit-edit-field="label"]').fill('Inner sea, coast and islands')
    editor.locator('[data-limit-save]').click()
    page.wait_for_function("state.activeBrief.prefer[0].label==='Inner sea, coast and islands'")
    editor.locator('summary').click()
    editor.locator('[data-limit-edit-field="min"]').fill('80')
    page.screenshot(path=str(tmp_path/'range-editor.png'),full_page=True)
    editor.locator('[data-limit-cancel]').click()
    assert page.evaluate('state.activeBrief.prefer[0].min')==.25
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function("state.activeBrief.prefer[0].label==='Inner sea, coast and islands'")
    assert page.evaluate('state.activeBrief.prefer[0].weight')==3
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')


def test_local_features_and_vocabulary_search_work_together(atlas_page,tmp_path):
    page=_describe(atlas_page)
    thesis = story_box(page)
    panel=page.locator('#brief-placed-features .thesis-places')
    if panel.get_attribute('open') is None: panel.locator('summary').click()
    page.get_by_role('button',name='Add circular area',exact=True).click()
    page.locator('[data-place-field="name"]').first.fill('Ember')
    thesis.fill('salt marsh in the northeast, cave system 500 km east of Ember')
    page.wait_for_function('state.briefReading?.places?.proposals.length===2')
    assert page.evaluate('state.briefReading.cues')==[]
    page.get_by_role('button',name='Apply area',exact=True).first.click()
    page.get_by_role('button',name='Apply area',exact=True).click()
    page.wait_for_function('state.activeBrief.region_briefs.length===3')
    saved=page.evaluate('structuredClone(state.activeBrief.region_briefs)')
    page.locator('#btn-brief-vocabulary').click()
    query=page.locator('#brief-vocabulary-search')
    query.fill('ice coverage')
    page.locator('#brief-vocabulary-kind').select_option('numbers')
    assert page.locator('[data-vocabulary-row]:visible').count()==1
    assert 'ice coverage 20%' in page.locator('[data-vocabulary-row]:visible').inner_text()
    # An engine setting is not a phrase family: the one row that mentions
    # one says such numbers are reported with where they live in Advanced.
    query.fill('hadley cell edge')
    assert 'Reported, not read' in page.locator('[data-vocabulary-row]:visible').inner_text()
    query.fill('tidal marsh')
    page.locator('#brief-vocabulary-kind').select_option('places')
    assert page.locator('[data-vocabulary-row]:visible').count()==1
    query.fill('word-that-is-not-present')
    assert page.locator('[data-vocabulary-row]:visible').count()==0
    assert page.locator('#brief-vocabulary-matches').inner_text()=='0 matching phrase families'
    query.fill('');page.locator('#brief-vocabulary-kind').select_option('all')
    assert page.locator('[data-vocabulary-section]:visible').count()==8
    assert not page.locator('[data-vocabulary-section][open]').count()
    page.screenshot(path=str(tmp_path/'vocabulary-search.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.activeBrief.region_briefs.length===3')
    assert page.evaluate('state.activeBrief.region_briefs')==saved


@pytest.mark.parametrize('theme',['dark','light'])
def test_area_tuning_reordering_and_reset_keep_the_authored_work(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme)
    story_box(page)
    panel=page.locator('#brief-placed-features .thesis-places')
    if panel.get_attribute('open') is None: panel.locator('> summary').click()
    page.get_by_role('button',name='Add circular area',exact=True).click()
    first=page.locator('.thesis-place-row').first
    first.locator('[data-place-field="name"]').fill('Ember')
    first.locator('[data-place-field="text"]').fill('strait north to south')
    first.locator('.thesis-place-tuning > summary').click()
    for field,value in [('terrain_strength','55'),('terrain_amount_m','700'),
            ('terrain_hardness','20'),('terrain_bearing_deg','90'),('protection_blend_km','150')]:
        first.locator(f'[data-place-field="{field}"]').fill(value)
    first.locator('[data-place-field="name"]').click()
    page.wait_for_function('state.activeBrief.region_briefs[0].terrain_strength===.55 && state.activeBrief.region_briefs[0].terrain_hardness===.2')
    # A reading returned in the background must not close the tuning sheet.
    assert first.locator('.thesis-place-tuning').get_attribute('open') is not None
    assert first.locator('[data-place-field="terrain_bearing_deg"]').input_value()=='90'
    page.get_by_role('button',name='Duplicate area',exact=True).click()
    second=page.locator('.thesis-place-row').nth(1)
    second.locator('[data-place-field="name"]').fill('Frost')
    second.get_by_role('button',name='Move area earlier',exact=True).click()
    page.wait_for_function("state.activeBrief.region_briefs[0].name==='Frost'")
    assert page.locator('.thesis-place-row').first.get_by_role('button',name='Move area earlier',exact=True).is_disabled()
    assert page.locator('.thesis-place-row').nth(1).get_by_role('button',name='Move area later',exact=True).is_disabled()
    saved=page.evaluate('structuredClone(state.activeBrief.region_briefs)')
    assert saved[0]['terrain_bearing_deg']==saved[1]['terrain_bearing_deg']==90
    atlas_page.reload()
    story_box(_describe(atlas_page))
    page.wait_for_function("state.activeBrief.region_briefs[0].name==='Frost'")
    assert page.evaluate('state.activeBrief.region_briefs')==saved
    first=page.locator('.thesis-place-row').first
    first.locator('.thesis-place-tuning > summary').click()
    assert first.locator('[data-place-field="terrain_strength"]').input_value()=='55'
    first.locator('[data-place-field="terrain_bearing_deg"]').fill('')
    first.locator('[data-place-field="terrain_amount_m"]').click()
    page.wait_for_function("!('terrain_bearing_deg' in state.activeBrief.region_briefs[0])")
    page.screenshot(path=str(tmp_path/'area-ground-controls.png'),full_page=True)
    first.get_by_role('button',name='Follow description again',exact=True).click()
    assert page.evaluate("Object.keys(state.activeBrief.region_briefs[0]).filter(key=>key.startsWith('terrain_') || key==='protection_blend_km')")==[]
    assert page.evaluate('state.activeBrief.region_briefs[1]')==saved[1]
    assert page.evaluate("state.activeBrief.region_briefs[0].text")==saved[0]['text']
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
