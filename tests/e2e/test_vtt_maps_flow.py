"""The existing hexcrawl setup delivers portable hex and child-map editions."""
from tests.e2e.map_shell import open_world_export_formats
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

from PIL import Image
import pytest
from playwright.sync_api import expect
from axe_probe import audit

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_hexcrawl_and_regional_vtt_bundles(atlas_page, tmp_path, theme):
    from world.regional_projects import save_regional_projects
    root = atlas_page.server.world_dir
    save_regional_projects(str(root), {'projects':[dict(id='east', title='Eastern reach',
        center={'lat':0, 'lon':179}, radius_km=1800, pins=[dict(id='gate', title='Gate',
            summary='GM secret', lat=0, lon=-179)])]})
    before = hashlib.sha256((root / 'world_data.npz').read_bytes()).hexdigest()
    page = atlas_page.page
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    outputs = []
    for reference in (False, True):
        for kind in ('dd2vtt', 'foundry', 'atlas'):
            open_world_export_formats(page)
            page.locator('#btn-dl-hexcrawl').click()
            expect(page.locator('#hexcrawl-modal')).to_be_visible()
            page.locator('#hexcrawl-format').select_option(kind)
            page.locator('#hexcrawl-vtt-map').select_option('reference' if reference else 'hex')
            page.locator('#hexcrawl-region').select_option('child:east' if reference else 'world')
            page.locator('#hexcrawl-size').fill('1500')
            if not reference:
                page.locator('#hexcrawl-pixels').select_option('2048')
            expect(page.locator('#btn-hexcrawl-export')).to_be_enabled()
            if kind == 'foundry':
                reports = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/cartovox-e07-browser'))
                target = reports / (theme + '-' + atlas_page.viewport['name']) / ('reference' if reference else 'hex')
                audit(page, target / 'axe.json')
                page.screenshot(path=str(target / 'setup.png'))
            with page.expect_download(timeout=30000) as event:
                page.locator('#btn-hexcrawl-export').click()
            path = tmp_path / f'{reference}-{kind}.zip'; event.value.save_as(str(path)); outputs.append(path)
            expect(page.locator('#hexcrawl-modal')).to_be_hidden()
            with zipfile.ZipFile(path) as archive:
                assert archive.testzip() is None
                if kind == 'dd2vtt':
                    value = json.loads(archive.read('map.dd2vtt'))
                    assert base64.b64decode(value['image'], validate=True) == archive.read('map.png')
                    assert not value['line_of_sight'] and not value['lights']
                    metadata = json.loads(archive.read('grid.json'))
                elif kind == 'atlas':
                    manifest = json.loads(archive.read('manifest.json'))
                    scene_path = next(row['vaultPath'] for row in manifest['files'] if row['role'] == 'scene-map')
                    scene = json.loads(archive.read('files/' + scene_path))['state']
                    metadata_path = next(row['vaultPath'] for row in manifest['files'] if row['role'] == 'note-attachment')
                    metadata = json.loads(archive.read('files/' + metadata_path))
                    assert not scene['grid']['enabled'] and scene['objects']['pins']
                    assert not scene['objects']['walls'] and not scene['objects']['lights']
                    with Image.open(io.BytesIO(archive.read('files/' + scene['background']))) as image:
                        assert image.size == (metadata['width_px'], metadata['height_px'])
                else:
                    prefix = next(n for n in archive.namelist() if n.endswith('/module.json')).split('/')[0]
                    value = json.loads(archive.read(prefix + '/content.json'))
                    metadata = json.loads(archive.read(prefix + '/grid.json'))
                    scene = value['scenes'][0]['document']
                    assert scene['grid']['type'] == (0 if reference else 2)
                    assert scene['ownership'] == {'default':0}
                    with Image.open(io.BytesIO(archive.read(prefix + '/map.png'))) as image:
                        assert image.size == (scene['width'], scene['height'])
                    assert scene['notes']
                if reference:
                    assert metadata['bounds'][3] > 180 and metadata['project_id'] == 'east'
                else:
                    assert metadata['hex_width_px'] >= 50 and metadata['size_km'] == 1500
    assert len(outputs) == 6
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert hashlib.sha256((root / 'world_data.npz').read_bytes()).hexdigest() == before


def test_a_flat_top_hexcrawl_reaches_foundry_as_a_flat_top_grid(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator('#btn-dl-hexcrawl').click()
    expect(page.locator('#hexcrawl-modal')).to_be_visible()
    page.locator('#hexcrawl-format').select_option('foundry')
    # The grid and numbering lay every download, not only the sheet.
    expect(page.locator('#hexcrawl-grid')).to_be_visible()
    expect(page.locator('#hexcrawl-nest')).to_be_hidden()
    page.locator('#hexcrawl-grid').select_option('flat')
    page.locator('#hexcrawl-region').select_option('world')
    page.locator('#hexcrawl-size').fill('1500')
    page.locator('#hexcrawl-pixels').select_option('2048')
    expect(page.locator('#hexcrawl-plan')).to_contain_text('flat-top, odd columns shifted south')
    with page.expect_download(timeout=30000) as event:
        page.locator('#btn-hexcrawl-export').click()
    path = tmp_path / 'flat.zip'
    event.value.save_as(str(path))
    with zipfile.ZipFile(path) as archive:
        prefix = next(n for n in archive.namelist() if n.endswith('/module.json')).split('/')[0]
        scene = json.loads(archive.read(prefix + '/content.json'))['scenes'][0]['document']
        assert scene['grid']['type'] == 4
        assert json.loads(archive.read(prefix + '/grid.json'))['orientation'] == 'flat-top'


@pytest.mark.viewports('compact', reason='The download list must fit the German format names at phone width')
def test_hexcrawl_download_choices_fit(atlas_page):
    from clipped_text import scan

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    open_world_export_formats(page)
    page.locator('#btn-dl-hexcrawl').click()
    picker = page.locator('#hexcrawl-format')
    for value in picker.locator('option').evaluate_all('options => options.map(o => o.value)'):
        picker.select_option(value)
        assert not [row for row in scan(page) if row['selector'] == '#hexcrawl-format']
