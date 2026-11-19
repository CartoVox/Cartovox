"""The World export menu draws a treasure map handout for a place on the map."""
from tests.e2e.map_shell import open_world_export_formats
import pytest
from PIL import Image
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_treasure_map_downloads_for_a_marked_place(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator('#export-dropdown-menu').wait_for(state='visible')
    page.locator('#btn-dl-treasure-map').click()
    dialog = page.locator('#treasure-map-dialog')
    expect(dialog).to_be_visible()
    expect(page.locator('#treasure-map-spot option').first).to_be_attached(timeout=30000)
    expect(page.locator('#treasure-map-download')).to_be_enabled()
    page.locator('#treasure-map-players').check()
    page.locator('#treasure-map-edges').select_option('burnt')
    with page.expect_download(timeout=60000) as event:
        page.locator('#treasure-map-download').click()
    assert event.value.suggested_filename == 'treasure-map-players.png'
    output = tmp_path / 'treasure.png'
    event.value.save_as(str(output))
    with Image.open(output) as image:
        assert image.mode == 'RGBA' and image.size[0] > image.size[1]
    expect(page.locator('#treasure-map-status')).to_have_text('Treasure map downloaded.')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button', name='Close Treasure map').click()
    expect(dialog).to_be_hidden()
