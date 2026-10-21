"""Edit existing intent and discover the expanded vocabulary through the real UI."""
import pytest

from e2e.test_create_expansion_flow import _describe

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
    panel=page.locator('#brief-placed-features .thesis-places')
    if panel.get_attribute('open') is None: panel.locator('summary').click()
    page.get_by_role('button',name='Add circular area',exact=True).click()
    page.locator('[data-place-field="name"]').first.fill('Ember')
    page.locator('#brief-thesis').fill('salt marsh in the northeast, cave system 500 km east of Ember')
    page.wait_for_function('state.briefReading?.places?.proposals.length===2')
    assert page.evaluate('state.briefReading.cues')==[]
    page.get_by_role('button',name='Apply area',exact=True).first.click()
    page.get_by_role('button',name='Apply area',exact=True).click()
    page.wait_for_function('state.activeBrief.region_briefs.length===3')
    saved=page.evaluate('structuredClone(state.activeBrief.region_briefs)')
    page.locator('#btn-brief-vocabulary').click()
    query=page.locator('#brief-vocabulary-search')
    query.fill('canopy interception')
    page.locator('#brief-vocabulary-kind').select_option('numbers')
    assert page.locator('[data-vocabulary-row]:visible').count()==1
    assert 'canopy interception 20%' in page.locator('[data-vocabulary-row]:visible').inner_text()
    query.fill('tidal marsh')
    page.locator('#brief-vocabulary-kind').select_option('places')
    assert page.locator('[data-vocabulary-row]:visible').count()==1
    query.fill('word-that-is-not-present')
    assert page.locator('[data-vocabulary-row]:visible').count()==0
    assert page.locator('#brief-vocabulary-matches').inner_text()=='0 matching phrase families'
    query.fill('');page.locator('#brief-vocabulary-kind').select_option('all')
    assert page.locator('[data-vocabulary-section]:visible').count()==7
    assert not page.locator('[data-vocabulary-section][open]').count()
    page.screenshot(path=str(tmp_path/'vocabulary-search.png'),full_page=True)
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('state.activeBrief.region_briefs.length===3')
    assert page.evaluate('state.activeBrief.region_briefs')==saved
