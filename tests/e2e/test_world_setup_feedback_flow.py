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


def map_point(page, selector, horizontal, vertical):
    """Click the requested fraction of the live map's viewport box."""
    # Centering keeps the exact point clear of the sticky compact controls.
    page.locator(selector).evaluate("""map => map.scrollIntoView({
      block: 'center', inline: 'nearest', behavior: 'instant'
    })""")
    point = page.wait_for_function("""async args => {
      const [selector, horizontal, vertical] = args;
      const map = document.querySelector(selector);
      if (!map) return false;
      const bounds = () => map.getBoundingClientRect();
      const same = (a, b) => a.x === b.x && a.y === b.y
        && a.width === b.width && a.height === b.height;
      const frame = () => new Promise(requestAnimationFrame);
      const before = bounds();
      await frame();
      const next = bounds();
      await frame();
      const rect = bounds();
      if (!map.isConnected || !same(before, next) || !same(next, rect)) return false;
      const x = rect.left + rect.width * horizontal;
      const y = rect.top + rect.height * vertical;
      return rect.width && rect.height
        && document.elementFromPoint(x, y)?.closest(selector) === map
        && {x, y};
    }""", arg=[selector, horizontal, vertical]).json_value()
    # Keep the coordinate space used by the click handler. A locator offset
    # separately scrolls the SVG and resolves its protocol box.
    page.mouse.click(point['x'], point['y'])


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
    map_point(page, '#permanent-light-map', .75, .25)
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

    page.locator('#brief-tab-story').click()
    with page.expect_response('**/api/brief/reading', timeout=30000):
        page.locator('#brief-thesis').fill('mountains in northwest, desert to the east, forests to the south')
    host = page.locator('#brief-placed-features')
    expect(host.locator('[data-place-apply]')).to_have_count(3)
    assert page.evaluate('(collectWorldRecipe().brief.region_briefs || []).length') == 0
    row = host.locator('[data-place-id]').first
    region_id = row.get_attribute('data-place-id')
    row.locator('.thesis-place-exact > summary').click()
    # A new radius is read again after a pause. Its answer redraws the
    # reading above the map and the map itself, so it is let land before
    # the pick: on a loaded machine it landed between measuring the map
    # and clicking it, and the click fell on the panel instead.
    with page.expect_response('**/api/brief/reading', timeout=30000):
        change_number(row.locator('[data-place-field="radius_km"]'), 640)
    row = host.locator(f'[data-place-id="{region_id}"]')
    row.locator('[data-place-pick]').click()
    # 45 N 72 W, away from the proposal's 45 N 90 W: a click that missed the
    # map would otherwise leave the proposal standing and still pass.
    map_point(page, '#brief-placed-features [data-place-map]', .3, .25)
    row = host.locator(f'[data-place-id="{region_id}"]')
    assert abs(float(row.locator('[data-place-field="lat"]').input_value()) - 45) <= 1
    assert abs(float(row.locator('[data-place-field="lon"]').input_value()) + 72) <= 1
    change_number(row.locator('[data-place-field="lat"]'), 45)
    change_number(row.locator('[data-place-field="lon"]'), -90)
    assert page.evaluate('(collectWorldRecipe().brief.region_briefs || []).length') == 0
    host.locator('.thesis-places > summary').scroll_into_view_if_needed()
    page.screenshot(path=str(ARTIFACTS / f'placed-features-review-{name}.png'))
    row.locator('[data-place-apply]').click()
    expect(host.locator('[data-place-remove]')).to_have_count(1)
    # Apply the remaining reviewed regions through the same controls.
    host.locator('[data-place-apply]').first.click()
    host.locator('[data-place-apply]').first.click()
    recipe = page.evaluate('collectWorldRecipe()')
    assert len(recipe['brief']['region_briefs']) == 3
    moved = next(item for item in recipe['brief']['region_briefs'] if item['id'] == region_id)
    assert (moved['lat'], moved['lon'], moved['radius_km']) == (45, -90, 640)
    host.scroll_into_view_if_needed()
    page.screenshot(path=str(ARTIFACTS / f'placed-features-{name}.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')

    # Clear a visible area and lighting, then restore via the actual recipe file UI.
    host.locator('[data-place-remove]').first.click()
    page.locator('#brief-tab-planet').click()
    page.locator('#permanent-light-toggle').uncheck()
    load_recipe(page, recipe, tmp_path)
    page.wait_for_function('state.settingsValues.illumination_mode === "fixed"')
    page.locator('#brief-tab-story').click()
    expect(page.locator('#brief-placed-features [data-place-remove]')).to_have_count(3)
    assert page.evaluate('collectWorldRecipe().brief.region_briefs') == recipe['brief']['region_briefs']
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-planet').click()
    expect(page.locator('#permanent-light-toggle')).to_be_checked()
    expect(page.locator('#permanent-light-lat')).to_have_value('45')
    expect(page.locator('#permanent-light-lon')).to_have_value('90')
    assert page.evaluate('collectWorldRecipe().brief.region_briefs') == recipe['brief']['region_briefs']

    # The area cap (32, world/thesis_places.MAX_PLACES) also holds when
    # existing areas came from a recipe.
    capped = json.loads(json.dumps(recipe))
    template = capped['brief']['region_briefs'][0]
    extra = 32 - len(capped['brief']['region_briefs'])
    capped['brief']['region_briefs'].extend({**template, 'id': f'extra-{index}', 'name': f'Extra area {index}'}
                                           for index in range(extra))
    load_recipe(page, capped, tmp_path)
    page.locator('#brief-tab-story').click()
    expect(page.locator('#brief-placed-features [data-place-remove]')).to_have_count(32)
    with page.expect_response('**/api/brief/reading', timeout=30000):
        page.locator('#brief-thesis').fill('mountains in northeast')
    pending = page.locator('#brief-placed-features [data-place-apply]')
    expect(pending).to_have_count(1)
    expect(pending).to_be_disabled()
    page.locator('#brief-placed-features [data-place-remove]').first.click()
    expect(pending).to_be_enabled()
    pending.click()
    assert len(page.evaluate('collectWorldRecipe().brief.region_briefs')) == 32
