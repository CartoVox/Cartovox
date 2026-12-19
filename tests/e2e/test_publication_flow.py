"""The author can explore the map while the library is still being written."""
import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", "laptop", "minimum", reason="the publication controls must fit beside the map")
def test_write_library_while_map_is_open(atlas_page, monkeypatch):
    from world import publication_work

    # Keep the tail open across the test, exercising the real head, polling,
    # pause and resume routes without holding a simulation in memory.
    progress = {'state': 'writing', 'pending': ['goods', 'cities', 'vault']}

    def status(_directory, action=None):
        if action:
            progress['state'] = {'pause': 'paused', 'resume': 'writing'}[action]
        return dict(progress)

    monkeypatch.setattr(publication_work, 'status', status)
    page = atlas_page.page
    german = atlas_page.viewport["name"] == "minimum"
    if german:
        atlas_page.set_theme("light")
        page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    atlas_page.open_fixture_world()
    strip = page.locator('#publication-strip')
    toggle = strip.get_by_role('button')
    expect(strip).to_contain_text('Kompendium' if german else 'Compendium')
    assert strip.evaluate('el => el.scrollWidth <= el.clientWidth')
    toggle.click()
    expect(strip).to_contain_text('Das Speichern pausiert' if german else 'Writing is paused')
    toggle.click()
    expect(strip).to_contain_text('Noch in Arbeit' if german else 'Still writing')
    progress['state'] = 'complete'
    expect(strip).to_be_hidden(timeout=15000)
    atlas_page.wait_for_map_ready()
