"""Reach writing directly from a Chronicle event and return to the exact event."""
import json
import shutil

import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['cartovox-dark', 'parchment-light'])
def test_event_place_scene_round_trip_reload_and_unlink(atlas_page, theme, tmp_path):
    page = atlas_page.page
    book = f"Chronicle links {atlas_page.viewport['name']} {theme}"
    directory = atlas_page.server.world_dir / 'codex' / 'novels' / book
    shutil.rmtree(directory, ignore_errors=True)
    try:
        page.evaluate("""theme => localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify({
            version:1, appearance:{theme,density:'compact',textScale:1.25,motion:'reduced'}}))""", theme)
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'chronicle')
        link = page.locator('#chronicle-events [data-chronicle-connect-event="event_fixture"]')
        link.click()
        host = page.locator('#chronicle-connections')
        expect(host).to_be_visible()
        expect(host.locator('h2')).to_have_text('Meridian Road opened')
        expect(host.locator('h2')).to_be_focused()
        host.locator('h2').press('Escape')
        expect(host).to_be_hidden()
        expect(link).to_be_focused()
        link.click()
        expect(host.locator('#chronicle-connection-place')).to_be_visible()
        page.locator('#chronicle-connection-place').select_option('cities:C1')
        host.locator('[data-connection-write]').click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        expect(page.locator('#scene-start-event')).to_contain_text('Meridian Road opened')
        expect(page.locator('#scene-start-year')).to_have_value('1')
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('Arrival')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        expect(page.locator('#tab-manuscript.active')).to_be_visible()
        open_panel(page, 'plan')
        expect(page.locator('#manuscript-scene-chronicle-open')).to_be_visible()
        manifest = json.loads((directory / 'manuscript.json').read_text())
        scene, = manifest['chapters'][0]['scenes']
        assert (scene['chronicle_event_id'], scene['chronicle_event_branch']) == ('event_fixture', 'canon')
        prose = page.locator('#manuscript-editor-pane .manuscript-prose')
        page.locator('#manuscript-side-close').click()
        prose.locator('p').last.click()
        page.keyboard.type('Mara arrived before the charter was signed.')
        # Returning immediately must flush the prose before leaving the desk.
        open_panel(page, 'plan')
        page.locator('#manuscript-scene-chronicle-open').click()
        expect(page.locator('#tab-chronicle.active')).to_be_visible()
        expect(host.locator('h2')).to_have_text('Meridian Road opened')
        expect(host.locator('[data-connection-scene]')).to_have_count(1)
        host.locator('[data-connection-map]').click()
        expect(page.locator('#chronicle-map-overlay .is-linked')).not_to_have_count(0)
        host.locator('[data-connection-scene]').click()
        expect(page.locator('#tab-manuscript.active')).to_be_visible()
        expect(prose).to_contain_text('Mara arrived before the charter was signed.')
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        open_panel(page, 'plan')
        expect(page.locator('#manuscript-scene-chronicle-open')).to_be_visible()
        page.locator('#manuscript-scene-chronicle-open').click()
        expect(page.locator('#tab-chronicle.active')).to_be_visible()
        expect(host.locator('[data-connection-scene]')).to_have_count(1)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        page.screenshot(path=str(tmp_path / 'chronicle-connections.png'), full_page=True)
        host.locator('[data-connection-scene]').click()
        expect(page.locator('#tab-manuscript.active')).to_be_visible()
        page.locator('#manuscript-scene-chronicle-unlink').click()
        expect(page.locator('#manuscript-scene-chronicle')).to_be_hidden()
        expect(prose).to_contain_text('Mara arrived before the charter was signed.')
        atlas_page.open_workspace('write', 'chronicle')
        link.click()
        expect(host.locator('[data-connection-scene]')).to_have_count(0)
        assert 'Mara arrived' in (directory / 'Arrival.md').read_text()
    finally:
        shutil.rmtree(directory, ignore_errors=True)
