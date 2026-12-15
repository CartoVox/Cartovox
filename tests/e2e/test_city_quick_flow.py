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
    page = open_builder(atlas_page)
    page.evaluate("()=>window.__atlasInterfaceLanguage.set('de')")
    quick = page.locator('#city-quick')
    expect(quick).to_be_visible()
    assert quick.evaluate('e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1')
    assert not scan(page), format_rows(scan(page))
    start = monotonic()
    quick.locator('[data-site=river]').click()
    quick.locator('[data-people="8000"]').click()
    quick.locator('[data-palette=verdigris]').click()
    tiles_settled(page)
    seconds = monotonic() - start
    assert seconds < 30, seconds
    print(f'Quick town in {seconds:.2f} s')
    expect(quick).to_be_hidden()
    header = f'{BUILDER}.state.doc.header'
    first = page.evaluate(header)
    assert first['recipe']['waterSystem']['surface'] == 'river'
    assert first['population']['target'] == 8000
    assert first['population']['placed'] > 0
    assert first['style']['palette'] == 'verdigris'
    assert page.evaluate(f'{BUILDER}.view.style') == 'verdigris'
    page.locator('#city-another').click()
    page.wait_for_function(f'{header}.seed!=={first["seed"]} && !{BUILDER}.state.busy')
    tiles_settled(page)
    another = page.evaluate(header)
    assert another['style'] == first['style']
    assert another['recipe']['waterSystem'] == first['recipe']['waterSystem']
    assert another['population']['target'] == 8000
    page.locator('#city-undo').click()
    page.wait_for_function(f'{header}.seed==={first["seed"]}')
    tiles_settled(page)


@pytest.mark.viewports('desktop', 'minimum')
def test_quick_town_can_be_skipped_for_more_settings(atlas_page):
    atlas_page.page.evaluate("() => atlasAppSettings.set({appearance:{theme:'cartovox-dark'}})")
    page = open_builder(atlas_page)
    expect(page.locator('#city-plan-style')).to_be_hidden()
    page.locator('#city-quick-close').click()
    expect(page.locator('#city-quick')).to_be_hidden()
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
