"""Export › Game engine pack (world/engine_pack.py, web/engine-pack.js).

From the World map's Export menu the dialog offers each engine's own
heightmap sizes, tiles only for Unreal, and downloads the zip; from a
continent map's Export menu it downloads that continent's pack.
"""
from tests.e2e.map_shell import open_world_export_formats
import shutil
import zipfile

import numpy as np
import pytest
from playwright.sync_api import expect
from tests.e2e.map_shell import press, EXPORT

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='one real download is the point; one viewport is enough')
def test_the_world_map_downloads_an_unreal_pack_in_tiles(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator('#export-dropdown-menu').wait_for(state='visible')
    page.locator('#btn-dl-engine-pack').click()
    dialog = page.locator('#engine-pack')
    expect(dialog).to_be_visible()
    expect(page.locator('#engine-pack-tiles-field')).to_be_hidden()
    assert page.locator('#engine-pack-size option').count() == 4
    page.locator('#engine-pack-engine').select_option('unreal')
    expect(page.locator('#engine-pack-tiles-field')).to_be_visible()
    page.locator('#engine-pack-size').select_option('505')
    page.locator('#engine-pack-tiles').select_option('2')
    with page.expect_download(timeout=120000) as event:
        page.locator('#engine-pack-download').click()
    assert event.value.suggested_filename.endswith('_unreal_terrain_505.zip')
    output = tmp_path / 'pack.zip'
    event.value.save_as(str(output))
    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
        assert {'heightmap.r16', 'splatmap.png', 'rivers.json', 'settlements.csv', 'README.md',
                'tiles/heightmap_x1_y1.r16'} <= names
        raw = np.frombuffer(archive.read('heightmap.r16'), dtype='<u2')
        assert raw.size == 505 * 505
    expect(page.locator('#engine-pack-status')).not_to_be_empty()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button', name='Close Game engine pack').click()
    expect(dialog).to_be_hidden()


@pytest.mark.viewports('desktop', reason='one real download is the point; one viewport is enough')
def test_a_continent_map_downloads_its_own_pack(atlas_page, tmp_path):
    from tests.e2e.test_large_map_export_flow import WORLD_NAME, _build_world
    page = atlas_page.page
    world_dir, smallest = _build_world()
    try:
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", smallest["number"])
        page.wait_for_function(
            """() => {
              const stage = document.getElementById('continent-stage');
              return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
            }""", timeout=60_000)
        press(page, EXPORT)
        page.get_by_role("menuitem", name="Game engine pack", exact=True).click()
        expect(page.locator('#engine-pack')).to_be_visible()
        expect(page.locator('#engine-pack-what')).to_have_text(
            'This continent’s ground, for Unity, Unreal Engine or Godot.')
        page.locator('#engine-pack-size').select_option('1025')
        with page.expect_download(timeout=180000) as event:
            page.locator('#engine-pack-download').click()
        assert event.value.suggested_filename.endswith('_unity_terrain_1025.zip')
        output = tmp_path / 'continent.zip'
        event.value.save_as(str(output))
        with zipfile.ZipFile(output) as archive:
            readme = archive.read('README.md').decode()
            assert 'continent map' in readme and 'drawn, not simulated' in readme
            assert len(archive.read('heightmap.r16')) == 1025 * 1025 * 2
        page.keyboard.press('Escape')
        expect(page.locator('#engine-pack')).to_be_hidden()
    finally:
        shutil.rmtree(world_dir, ignore_errors=True)
