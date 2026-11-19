"""The World export menu downloads a real offline Foundry module."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path
import zipfile

import pytest
from axe_probe import audit

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_foundry_world_module_download(atlas_page, tmp_path, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    archive_path = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    open_world_export_formats(page)
    menu = page.locator('#export-dropdown-menu')
    menu.wait_for(state='visible')
    report = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/cartovox-e05-browser'))
    audit(page, report / (theme + '-' + atlas_page.viewport['name']) / 'axe.json')
    with page.expect_download(timeout=30000) as event:
        page.locator('#btn-dl-foundry-module').click()
    output = tmp_path / 'world-module.zip'
    event.value.save_as(str(output))
    assert event.value.suggested_filename.endswith('_foundry_module.zip')
    with zipfile.ZipFile(output) as archive:
        manifest_path = next(name for name in archive.namelist() if name.endswith('/module.json'))
        module_id = manifest_path.split('/')[0]
        manifest = json.loads(archive.read(manifest_path))
        content = json.loads(archive.read(module_id + '/content.json'))
        assert manifest['id'] == module_id
        assert manifest['esmodules'] == ['importer.js']
        assert content['journals'] and content['scenes'][0]['document']['notes']
        assert archive.testzip() is None
        assert archive.read(module_id + '/importer.js')
        assert b'GM-only' in archive.read(module_id + '/README.txt')
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == before
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
