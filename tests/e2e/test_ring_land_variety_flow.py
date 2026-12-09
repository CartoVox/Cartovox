"""A single ring can compare fixed settings or carry a varied preview into Build."""
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def test_landform_help_and_candidate_choice(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    ring_step(dialog, 'terrain')
    landform = dialog.locator('[name=ring_landform]')
    explanations = []
    for key in ('many', 'belt', 'isles', 'inland'):
        landform.select_option(key)
        tip = landform.get_attribute('data-tip')
        assert tip and tip == landform.get_attribute('aria-description')
        expect(landform.locator('..').locator('.planar-hint')).to_have_text(tip)
        explanations.append(tip)
    assert len(set(explanations)) == 4

    ring_step(dialog, 'candidates')
    vary = dialog.get_by_role('checkbox', name='Vary the land', exact=True)
    expect(vary).to_be_checked()
    vary.uncheck()
    dialog.locator('[name=seed]').fill('19')
    cards = dialog.locator('.ringworld-cards article')
    find = dialog.get_by_role('button', name='Find candidates', exact=True)
    with page.expect_response(lambda r: r.url.endswith('/api/ringworld/candidate')) as response:
        find.click()
    assert 'land_settings' not in response.value.json()
    expect(cards).to_have_count(3, timeout=90_000)
    assert all('Inland seas' in text for text in cards.all_inner_texts())
    vary.check()
    expect(cards).to_have_count(0)
    with page.expect_response(lambda r: r.url.endswith('/api/ringworld/candidate')) as response:
        find.click()
    row = response.value.json()
    settings = row['land_settings']
    expect(cards).to_have_count(3, timeout=90_000)
    expect(cards.first).to_contain_text(row['land']['label'])
    expect(cards.first).to_contain_text(f"{row['land']['continents']} continent")
    assert len(set(cards.locator('p').all_inner_texts())) == 3
    clipped = scan(page, '.ringworld-cards')
    assert not clipped, format_rows(clipped)
    cards.first.get_by_role('button', name='Select', exact=True).press('Enter')
    ring_step(dialog, 'terrain')
    expect(landform).to_have_value(settings['ring_landform'])
    ring_step(dialog, 'build')
    # Read the normal submit request; the real two-ring journey opens the finished build.
    page.route('**/api/flat-world/build', lambda route: route.fulfill(json={}))
    with page.expect_request(lambda r: r.url.endswith('/api/flat-world/build')) as build:
        dialog.get_by_role('button', name='Build ringworld', exact=True).click()
    body = build.value.post_data_json
    assert body['seed'] == row['seed']
    assert {key: body['settings'][key] for key in settings} == settings


@pytest.mark.viewports('compact', reason='check the longest translated hints on the narrowest screen')
def test_translated_land_choices_fit_and_explain_themselves(atlas_page):
    page = atlas_page.page
    for index, language in enumerate(('en', 'de', 'es', 'fr', 'pl', 'pt')):
        page.evaluate("""([language, theme, surface]) => atlasAppSettings.set({
            appearance: {language, theme, motion: 'reduced'}, workspace: {surface}})""",
                      [language, 'atlas-light' if index % 2 else 'atlas-dark',
                       'everything' if index % 2 else 'essentials'])
        atlas_page.reload()
        expect(page.locator('html')).to_have_attribute('lang', language)
        open_library_shape(page, 'ringworld')
        dialog = page.locator('#ringworld-dialog')
        ring_step(dialog, 'terrain')
        landform = dialog.locator('[name=ring_landform]')
        for key in ('many', 'isles', 'belt', 'inland'):
            landform.select_option(key)
            option = landform.locator('option:checked')
            tip = option.get_attribute('title')
            assert tip and tip == landform.get_attribute('aria-description')
            expect(landform.locator('..').locator('.planar-hint')).to_have_text(tip)
        ring_step(dialog, 'candidates')
        vary = dialog.locator('[name=vary_land]')
        expect(vary).to_be_checked()
        assert vary.get_attribute('aria-description')
        assert dialog.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
        clipped = scan(page, '.ringworld-brief .planar-hint')
        assert not clipped, format_rows(clipped)
        dialog.locator('[data-panel-close]').click()
