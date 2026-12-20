"""Plan directly from the blank sheet without entering an editor or a wizard."""
from time import monotonic

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, tiles_settled
from test_city_builder_tools import open_builder

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_site_size_look_draw_a_town_in_three_clicks(atlas_page):
    page = open_builder(atlas_page, settings=False)
    page.evaluate("()=>window.__atlasInterfaceLanguage.set('de')")
    quick = page.locator('#city-quick')
    expect(quick).to_be_visible()
    assert quick.evaluate('e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1')
    assert not scan(page), format_rows(scan(page))
    start = monotonic()
    # The Ground step offers the town sites (cartovox-city-sites.js), not only the form's water.
    assert quick.locator('[data-site]').count() == 22
    expect(quick.locator('h2')).to_have_text('Stadt in 3 Schritten')
    quick.locator('[data-site=fjord]').click()
    expect(quick.locator('[data-site=fjord]')).to_have_attribute('aria-pressed', 'true')
    expect(quick.locator('[data-site=none]')).to_have_attribute('aria-pressed', 'false')
    quick.locator('[data-people="8000"]').click()
    quick.locator('[data-palette=verdigris]').click()
    tiles_settled(page)
    seconds = monotonic() - start
    assert seconds < 30, seconds
    print(f'Quick town in {seconds:.2f} s')
    expect(quick).to_be_hidden()
    header = f'{BUILDER}.state.doc.header'
    first = page.evaluate(header)
    # The fjord is the town's own editable ground, planned as a port and housing everyone.
    site_edits = [e['id'] for e in first['intent']['terrainEdits'] if e['id'].startswith('site.')]
    assert site_edits and all(e.startswith('site.fjord.') for e in site_edits), site_edits
    assert 'waterSystem' not in first['recipe'] and first['recipe']['settlement']['port']
    assert first['population']['target'] == 8000
    assert first['population']['placed'] == 8000
    assert first['style']['palette'] == 'verdigris'
    assert page.evaluate(f'{BUILDER}.view.style') == 'verdigris'
    page.locator('#city-another').click()
    page.locator('#city-replan [value=replace]').click()
    page.wait_for_function(f'{header}.seed!=={first["seed"]} && !{BUILDER}.state.busy')
    tiles_settled(page)
    another = page.evaluate(header)
    assert another['style'] == first['style']
    # Another one lays the same site again from its new seed.
    again = [e for e in another['intent']['terrainEdits'] if e['id'].startswith('site.')]
    assert [e['id'] for e in again] == site_edits
    assert again != [e for e in first['intent']['terrainEdits'] if e['id'].startswith('site.')]
    assert another['population']['target'] == 8000
    page.locator('#city-undo').click()
    page.wait_for_function(f'{header}.seed==={first["seed"]}')
    tiles_settled(page)


@pytest.mark.viewports('desktop')
def test_quick_town_site_gives_way_to_the_forms_water(atlas_page):
    page = open_builder(atlas_page, settings=False)
    quick = page.locator('#city-quick')
    quick.locator('[data-site=volcano]').click()
    expect(page.locator('#city-water')).to_have_value('none')
    # Water chosen in the settings is the author's: no town site is laid under it.
    page.locator('#city-settings-toggle').click()
    page.locator('#city-water').select_option('river')
    expect(quick.locator('[aria-pressed=true][data-site]')).to_have_count(0)
    quick.locator('[data-site=salt]').click()
    expect(page.locator('#city-water')).to_have_value('salt')
    quick.locator('[data-palette=verdigris]').click()
    tiles_settled(page)
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert not [e for e in header['intent'].get('terrainEdits', []) if e['id'].startswith('site.')]
    assert header['recipe']['waterSystem']['surface'] == 'lake'


@pytest.mark.viewports('desktop', 'minimum')
def test_quick_town_can_be_skipped_for_more_settings(atlas_page):
    atlas_page.page.evaluate("() => atlasAppSettings.set({appearance:{theme:'cartovox-dark'}})")
    page = open_builder(atlas_page, settings=False)
    expect(page.locator('#city-settings-panel')).to_be_hidden()
    expect(page.locator('#city-farming')).to_be_hidden()
    page.locator('#city-quick-close').click()
    expect(page.locator('#city-quick')).to_be_hidden()
    expect(page.locator('#city-plan-style')).to_be_visible()
    expect(page.locator('#city-name')).to_be_focused()
    page.locator('#city-quick-return').click()
    expect(page.locator('[data-site=none]')).to_be_focused()
    for language in ('pl', 'pt', 'fr', 'es', 'en'):
        page.evaluate('lang=>window.__atlasInterfaceLanguage.set(lang)', language)
        assert not scan(page), format_rows(scan(page))
    page.keyboard.press('Escape')
    expect(page.locator('#city-name')).to_be_focused()
    page.locator('#city-expert summary').click()
    page.locator('#city-plan-style').select_option('walled-medina')
    page.locator('#city-generate').click()
    tiles_settled(page)
    assert page.evaluate(f'{BUILDER}.state.doc.header.recipe.cityStyle') == 'walled-medina'


@pytest.mark.viewports('desktop', 'minimum')
def test_the_first_save_can_be_retried_and_a_replan_can_be_cancelled(atlas_page):
    page = open_builder(atlas_page, settings=False)
    page.locator('[data-site=none]').click()
    page.locator('[data-people="8000"]').click()
    page.locator('[data-palette=verdigris]').click()
    tiles_settled(page)
    badge = page.locator('header #city-save-state')
    expect(badge).to_contain_text('Unsaved city')
    page.evaluate("""() => {
      const send = window.fetch;
      window.fetch = (url, opts) => {
        if (String(url).includes('/api/cities') && opts?.method === 'POST') {
          window.fetch = send;
          return Promise.reject(new Error('Offline'));
        }
        return send(url, opts);
      };
    }""")
    page.locator('header #city-save.btn-primary').click()
    expect(page.locator('#city-retry')).to_be_visible()
    expect(badge).to_contain_text('Unsaved city')
    page.locator('#city-retry').click()
    expect(badge).to_contain_text('Saved')
    saved = page.evaluate(f'{BUILDER}.state.doc.header.id')
    page.locator('#city-generate').click()
    expect(page.locator('#city-replan [value=cancel]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator('#city-replan')).to_be_hidden()
    assert page.evaluate(f'{BUILDER}.state.doc.header.id') == saved
    expect(badge).to_contain_text('Saved')
