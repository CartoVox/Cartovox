"""The Export menu shows every choice without scrolling on a laptop or larger."""
from tests.e2e.map_shell import open_world_export_formats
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
        open_world_export_formats(page)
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
        expect(menu.locator('#btn-apply-plate-map, #btn-keep-current-terrain, #btn-keep-current-world')).to_have_count(0)
        rebuild = menu.locator('[aria-labelledby="export-group-records"] #btn-dl-rebuild-map')
        rebuild.scroll_into_view_if_needed()
        # The readout/key must not paint over any part of the moved label.
        assert rebuild.evaluate("""e => {
          const range = document.createRange();
          range.selectNodeContents(e.querySelector('.export-item-title'));
          return [...range.getClientRects()].every(r =>
            [r.left+2, (r.left+r.right)/2, r.right-2].every(x =>
              e.contains(document.elementFromPoint(x, (r.top+r.bottom)/2))));
        }""")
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
    open_world_export_formats(page)
    expect(page.locator('#btn-dl-mercator-shown')).to_be_visible()
    sizes = page.evaluate("""() => {
      const scroll = document.querySelector('#export-dropdown-menu .export-menu-scroll');
      return {scrollHeight: scroll.scrollHeight, clientHeight: scroll.clientHeight};
    }""")
    assert sizes['clientHeight'] > 0
    expect(page.locator('#btn-dl-mercator-shown')).to_be_in_viewport()


@pytest.mark.viewports('desktop', 'compact', reason='intent selection and scrolling use the dock at both widths')
def test_export_intents_preview_the_world_and_open_the_selected_format(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    menu = page.locator('#export-dropdown-menu')
    intents = menu.locator('.export-intent')
    expect(intents).to_have_count(5)
    # Two picks per intent, except Play at the table, which since 1.0.2 also
    # offers the Fantasy Grounds Unity, Owlbear Rodeo and Roll20 packs,
    # Share and publish (UI audit 2.1): World website, World Bible and the
    # Spinning globe, and Print a poster, which since 1.1.5 offers the Sea
    # chart poster between the Large map and the Bound atlas (e1c2d2250).
    # Game engines and GIS also offers the Layer ZIP.
    for intent, picks in zip(intents.all(), (3, 4, 5, 3, 2)):
        intent.locator('summary').click()
        expect(intent.locator('[data-export-format]:visible')).to_have_count(picks)
        expect(menu.locator('.export-intent[open]')).to_have_count(1)
        intent.locator('img').evaluate('image => image.decode()')
    play = menu.get_by_role('menuitem', name='Play at the table', exact=True)
    play.click()
    menu.locator('[data-export-format="btn-dl-hexcrawl"]').click()
    expect(page.locator('#hexcrawl-modal')).to_be_visible()
    expect(menu).to_be_hidden()


@pytest.mark.viewports("desktop", "minimum")
def test_globe_shortcuts_download_real_geopackage_and_tabletop_files(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    for key, suffix in [("gpkg", ".gpkg"), ("fgu-module", ".mod"),
                        ("owlbear-pack", ".zip"), ("roll20-pack", ".zip")]:
        if not page.locator("#export-dropdown-menu").is_visible():
            page.locator("#btn-export-dropdown").click()
        shortcut = page.locator(f'[data-export-format="btn-dl-{key}"]')
        if not shortcut.is_visible():
            shortcut.locator("xpath=ancestor::details[1]/summary").click()
        with page.expect_download(timeout=60000) as download:
            shortcut.click()
        assert download.value.suggested_filename.endswith(suffix)
        with download.value.path().open("rb") as saved:
            assert saved.read(16).startswith(b"SQLite format 3" if key == "gpkg" else b"PK")
