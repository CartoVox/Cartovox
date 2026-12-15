"""Shared city looks on the actual tile pool and the saved city."""
import pytest
from playwright.sync_api import expect

from clipped_text import scan, format_rows
from test_city_builder_flow import BUILDER, tiles_settled
from test_city_builder_tools import generate, open_builder
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_city_look_previews_and_saved_season(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 4000, water='river')
    page.evaluate("()=>window.__atlasInterfaceLanguage.set('de')")
    opener = page.locator('#city-looks')
    expect(opener).to_be_visible()
    opener.click()
    dialog = page.locator('#city-look-picker')
    cards = dialog.locator('[data-look]')
    expect(cards).to_have_count(10)
    expect(cards.locator('canvas[data-ready]')).to_have_count(10, timeout=30000)
    assert cards.evaluate_all("""els=>new Set(els.map(el=>{
      const c=el.querySelector('canvas');
      return c.width===160 && c.height===100 ? c.toDataURL() : '';
    })).size""") == 10
    assert dialog.evaluate('e=>e.scrollHeight<=e.clientHeight+1 && e.scrollWidth<=e.clientWidth+1')
    assert not scan(page), format_rows(scan(page))
    cards.nth(2).click()
    page.keyboard.press('Escape')
    expect(opener).to_be_focused()
    assert page.evaluate(f'{BUILDER}.view.style') == 'plan'
    opener.click()
    page.locator('#city-tint').select_option('old-map')
    expect(page.locator('#city-style')).to_have_value('old-map')
    page.locator('#look-season').select_option('winter')
    page.locator('#city-look-apply').click()
    page.wait_for_function(f"{BUILDER}.state.doc.header.style.palette==='old-map@winter'")
    tiles_settled(page)
    page.locator('#city-save').click()
    page.wait_for_function(f"{BUILDER}.state.saved")
    city = page.evaluate(f'{BUILDER}.state.doc.header.id')
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html?city=' + city)
    page.wait_for_function("window.CartoVoxCityBuilder?.view.style==='old-map@winter'")
    tiles_settled(page)
    opener.click()
    expect(page.locator('#city-tint')).to_have_value('old-map')
    expect(page.locator('#look-season')).to_have_value('winter')
    page.keyboard.press('Escape')
