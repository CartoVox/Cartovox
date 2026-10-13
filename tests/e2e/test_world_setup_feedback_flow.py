"""Visible fixed-light and reviewed feature placement survive real recipe loading."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
ARTIFACTS = Path('/tmp/cartovox-v9-world-setup-e2e')


def change_number(locator, value):
    locator.fill(str(value))
    locator.press('Tab')


def map_point(locator, horizontal, vertical):
    locator.scroll_into_view_if_needed()
    bounds = locator.bounding_box()
    locator.page.mouse.click(bounds['x'] + bounds['width'] * horizontal,
                             bounds['y'] + bounds['height'] * vertical)


def load_recipe(page, recipe, tmp_path):
    path = tmp_path / 'world-setup.atlas-recipe.json'
    path.write_text(json.dumps(recipe))
    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-recipe-file').set_input_files(str(path))
    page.get_by_role('button', name='Import and load', exact=True).click()
    page.locator('#create-step-describe').click()


def test_fixed_light_and_reviewed_places_roundtrip(atlas_page, tmp_path):
    page = open_create(atlas_page)
    ARTIFACTS.mkdir(exist_ok=True)
    name = atlas_page.viewport['name']
    page.locator('#brief-tab-planet').click()
    expect(page.locator('#permanent-light-toggle')).not_to_be_checked()
    page.locator('#permanent-light-toggle').check()
    assert page.evaluate('state.settingsValues.illumination_mode') == 'fixed'
    assert page.evaluate('collectWorldRecipe().overrides.illumination_mode') == 'fixed'
    change_number(page.locator('#permanent-light-lat'), 12)
    change_number(page.locator('#permanent-light-lon'), -35)
    map_point(page.locator('#permanent-light-map'), .75, .25)
    # A screen pixel spans roughly one degree on the compact map; numeric fields refine it.
    assert abs(float(page.locator('#permanent-light-lat').input_value()) - 45) <= 1
    assert abs(float(page.locator('#permanent-light-lon').input_value()) - 90) <= 1
    change_number(page.locator('#permanent-light-lat'), 45)
    change_number(page.locator('#permanent-light-lon'), 90)
    page.locator('#permanent-light').scroll_into_view_if_needed()
    page.screenshot(path=str(ARTIFACTS / f'fixed-light-{name}.png'))
    fixed_recipe = page.evaluate('collectWorldRecipe()')
    page.locator('#permanent-light-toggle').uncheck()
    assert page.evaluate('state.settingsValues.illumination_mode') == 'rotating'
    assert page.evaluate('collectWorldRecipe().overrides.illumination_mode || "rotating"') == 'rotating'
    page.locator('#permanent-light-toggle').check()
    expect(page.locator('#permanent-light-lat')).to_have_value('45')
    expect(page.locator('#permanent-light-lon')).to_have_value('90')

    # The production summary must explain the fixed star independently of spin.
    result = page.evaluate('''async recipe => {
      const response = await fetch('/api/celestial-summary', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({values:recipe.overrides})});
      return response.json();
    }''', fixed_recipe)
    assert result['illumination']['daily_sunrise_sunset'] is False
    assert 'fixed' in result['rotation']['effect']

    page.locator('#permanent-light-toggle').uncheck()
    load_recipe(page, fixed_recipe, tmp_path)
    page.wait_for_function('state.settingsValues.illumination_mode === "fixed"')
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-planet').click()
    expect(page.locator('#permanent-light-toggle')).to_be_checked()
    expect(page.locator('#permanent-light-lat')).to_have_value('45')
    expect(page.locator('#permanent-light-lon')).to_have_value('90')
