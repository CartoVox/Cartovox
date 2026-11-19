"""A refined child map's hex outputs read its refinement: the hexcrawl sheet,
the illustrated hex map and a VTT bundle's hex notes describe one map, river
for river (Delta V9: hex terrain, lakes and rivers from the refinement)."""
from tests.e2e.map_shell import open_world_export_formats
import json
import zipfile

from PIL import Image
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _setup(page, kind):
    open_world_export_formats(page)
    page.locator('#btn-dl-hexcrawl').click()
    expect(page.locator('#hexcrawl-modal')).to_be_visible()
    page.locator('#hexcrawl-region').select_option('child:west')
    page.locator('#hexcrawl-size').fill('300')
    page.locator('#hexcrawl-format').select_option(kind)
    if kind != 'sheet':
        expect(page.locator('#hexcrawl-illustrated')).to_be_visible()
        page.locator('#hexcrawl-pixels').select_option('2048')
    expect(page.locator('#btn-hexcrawl-export')).to_be_enabled()


def _download(page, tmp_path, name, route):
    with page.expect_request(lambda request: route in request.url and 'preview' not in request.url) as sent, \
            page.expect_download(timeout=120_000) as saved:
        page.locator('#btn-hexcrawl-export').click()
    expect(page.locator('#hexcrawl-modal')).to_be_hidden()
    target = tmp_path / name
    saved.value.save_as(str(target))
    return sent.value.url, target


def test_a_refined_child_maps_sheet_picture_and_vtt_notes_read_its_refinement(atlas_page, tmp_path):
    from world.regional_projects import save_regional_projects, update_regional_projects
    root = atlas_page.server.world_dir
    save_regional_projects(str(root), {'projects': [dict(
        id='west', title='Western reach', center={'lat': 0, 'lon': -40}, radius_km=1800, pins=[])]})
    update_regional_projects(str(root), {'action': 'refine', 'project_id': 'west', 'factor': 4})
    page = atlas_page.page
    atlas_page.open_fixture_world()

    # The sheet (table, flat hex map and note) now reads the child map too.
    _setup(page, 'sheet')
    url, path = _download(page, tmp_path, 'sheet.zip', '/export/hexcrawl?')
    assert 'project=west' in url
    with zipfile.ZipFile(path) as bundle:
        sheet = json.loads(bundle.read('hexes.json'))
        note = bundle.read('README.txt').decode()
    assert sheet['child_map'] == 'Western reach' and sheet['read_from'] == 'refined child map'
    assert "working map's refinement" in note
    rivers = {cell['hex'] for cell in sheet['hexes'] if cell['river']}
    assert rivers

    # The picture is painted from the same refinement.
    _setup(page, 'png')
    url, path = _download(page, tmp_path, 'map.png', '/export/hexcrawl?')
    assert 'project=west' in url
    with Image.open(path) as image:
        meta = json.loads(image.text['cartovox:hexmap'])
    assert meta['child_map'] == 'Western reach' and meta['rivers_from'] == 'refined child map'
    assert meta['hexes'] == len(sheet['hexes'])

    # A VTT bundle's hexes say what the sheet says, river for river.
    _setup(page, 'dd2vtt')
    url, path = _download(page, tmp_path, 'vtt.zip', '/export/vtt-map?')
    assert 'project=west' in url
    with zipfile.ZipFile(path) as bundle:
        hexes = json.loads(bundle.read('hexes.json'))['hexes']
    assert {cell['hex'] for cell in hexes if cell['river']} == rivers
    assert {cell['hex']: (cell['terrain'], cell['lake']) for cell in hexes} == \
        {cell['hex']: (cell['terrain'], cell['lake']) for cell in sheet['hexes']}
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
