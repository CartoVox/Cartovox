"""The Export menu shows every choice without scrolling on a laptop or larger."""
import pytest
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows
from test_no_clipped_text import _wait_for_rendered_controls

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('language', ('en', 'de'))
@pytest.mark.parametrize('text_scale', (1, 1.25))
def test_export_labels_remain_complete(atlas_page, tmp_path, language, text_scale):
    """Check words, not just the menu's outer box, including scrolled rows."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("""({language, textScale}) =>
      atlasAppSettings.set({appearance:{language, textScale, motion:'reduced'}})
    """, {'language': language, 'textScale': text_scale})
    expect(page.locator('html')).to_have_attribute('lang', language)
    failures = []
    for theme in ('dark', 'light'):
        atlas_page.set_theme(theme)
        page.locator('#btn-export-dropdown').click()
        menu = page.locator('#export-dropdown-menu')
        expect(menu).to_be_visible()
        _wait_for_rendered_controls(page)
        menu.screenshot(path=str(tmp_path / f'export-{theme}.png'))
        scroll = menu.locator('.export-menu-scroll')
        scroll.evaluate('e => e.scrollTop = 0')
        while True:
            _wait_for_rendered_controls(page)
            rows = page.evaluate(SCAN, {
                'candidates': f'#export-dropdown-menu :is({CANDIDATES})',
                'userText': [],
            })
            # The shared scanner also discovers intentional CSS truncation
            # outside its candidates. Keep this regression on the Export menu.
            for row in rows:
                if page.locator(row['selector']).evaluate(
                    "e => !!e.closest('#export-dropdown-menu')"
                ):
                    failures.append({**row, 'theme': theme,
                                     'viewport': atlas_page.viewport['name'],
                                     'surface': f'Export/{language}/{text_scale}'})
            done = scroll.evaluate("""e => {
              const before = e.scrollTop;
              e.scrollTop += e.clientHeight * .7;
              return e.scrollTop <= before + 1;
            }""")
            if done:
                break
        assert scroll.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
        plate = menu.locator('#btn-apply-plate-map')
        expected = page.evaluate("""() => ({
          label: __atlasInterfaceLanguage.t('Apply a plate map'),
          tip: __atlasInterfaceLanguage.t('Choose and review a plate map for this world. Saved heights, coastline and applied Sculpt edits are kept.')
        })""")
        expect(plate).to_have_text(expected['label'])
        plate.hover()
        expect(page.get_by_role('tooltip')).to_have_text(expected['tip'])
        expect(page.get_by_role('tooltip')).to_be_visible()
        # The explanation is also available without a pointer.
        page.mouse.move(0, 0)
        plate.focus()
        expect(page.get_by_role('tooltip')).to_have_text(expected['tip'])
        expect(page.get_by_role('tooltip')).to_be_visible()
        page.keyboard.press('Escape')
        expect(menu).not_to_be_visible()
    assert not failures, format_rows(failures)


def test_the_export_menu_fits_without_scrolling(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    menu = page.locator('#export-dropdown-menu')
    expect(menu).to_be_visible()
    sizes = page.evaluate("""() => {
      const scroll = document.querySelector('#export-dropdown-menu .export-menu-scroll');
      const menu = document.querySelector('#export-dropdown-menu');
      return {scrollHeight: scroll.scrollHeight, clientHeight: scroll.clientHeight,
              menuHeight: menu.getBoundingClientRect().height, viewport: innerHeight};
    }""")
    print(atlas_page.viewport['name'], sizes)
    if atlas_page.viewport['name'] == 'compact':
        return  # a phone may scroll the menu; it is the one place there is no room
    assert sizes['scrollHeight'] <= sizes['clientHeight'] + 1, sizes
    # Save this view is gone (owner, 16 October 2026); the Export menu offers the map as
    # it is on screen among its projection choices instead.
    expect(page.locator('#export-dropdown-menu #btn-dl-this-view')).to_have_count(0)

    # Mercator on screen adds Mercator (as shown) beside the square sheet;
    # the menu still fits.
    page.keyboard.press('Escape')
    page.evaluate("""() => {
      const select = document.getElementById('map-projection-select');
      select.value = 'mercator';
      select.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    page.wait_for_function("state.mapPresentation?.projection === 'mercator'", timeout=60_000)
    page.locator('#btn-export-dropdown').click()
    expect(page.locator('#btn-dl-mercator-shown')).to_be_visible()
    sizes = page.evaluate("""() => {
      const scroll = document.querySelector('#export-dropdown-menu .export-menu-scroll');
      return {scrollHeight: scroll.scrollHeight, clientHeight: scroll.clientHeight};
    }""")
    assert sizes['scrollHeight'] <= sizes['clientHeight'] + 1, sizes
