"""The town lettering menu stays inside the window in English and German."""
import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, tiles_settled
from test_city_builder_tools import open_builder

pytestmark = pytest.mark.e2e

SIZES = ((1440, 1000), (1280, 800), (960, 640))
THEMES = ('parchment-light', 'cartovox-dark')


@pytest.mark.viewports('desktop')
def test_lettering_choices_fit_the_window(atlas_page):
    page = open_builder(atlas_page)
    page.locator('#city-quick [data-site=river-crossing]').click()
    page.locator('#city-quick [data-people="8000"]').click()
    page.locator('#city-quick [data-palette=verdigris]').click()
    tiles_settled(page)
    more = page.locator('#city-view-more')
    expect(more).to_be_visible()
    more.click()
    face = page.locator('#city-lettering-face')
    expect(face).to_be_visible()
    face.select_option('legible')
    page.locator('#city-lettering-shadow').check()
    page.locator('#city-lettering-halo').uncheck()
    page.wait_for_function(
        f"() => {{ const lettering = {BUILDER}.state.doc.header.author?.lettering; "
        "return lettering && lettering.face === 'legible' && lettering.shadow === true && lettering.halo === false; }")
    face.select_option('')
    page.locator('#city-lettering-halo').check()
    page.locator('#city-lettering-shadow').uncheck()
    page.wait_for_function(f"() => !{BUILDER}.state.doc.header.author?.lettering")
    more.click()
    for width, height in SIZES:
        page.set_viewport_size({'width': width, 'height': height})
        for theme in THEMES:
            # The city builder page paints its theme from data-app-theme. It does
            # not load the library's atlasAppSettings object.
            page.evaluate("""theme => {
              const root = document.documentElement;
              root.dataset.appTheme = theme;
              root.dataset.themeChoice = theme;
              root.style.colorScheme = theme === 'parchment-light' ? 'light' : 'dark';
            }""", theme)
            page.wait_for_function(
                'theme => document.documentElement.dataset.appTheme === theme', arg=theme)
            for language in ('en', 'de'):
                page.evaluate('lang => window.__atlasInterfaceLanguage.set(lang)', language)
                expect(more).to_be_visible()
                if more.get_attribute('aria-expanded') != 'true':
                    more.click()
                menu = page.locator('#city-view-more-items')
                expect(menu).to_be_visible()
                expect(face).to_be_visible()
                box = menu.bounding_box()
                assert box['x'] >= -1 and box['y'] >= -1, (width, height, theme, language, box)
                assert box['x'] + box['width'] <= width + 1, (width, height, language, box)
                assert box['y'] + box['height'] <= height + 1, (width, height, language, box)
                assert not scan(page), format_rows(scan(page))
                more.click()
