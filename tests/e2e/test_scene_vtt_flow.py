"""A saved scene exports to virtual tabletops: tall shapes as walls, its lamps as lights."""
import base64
import json
import zipfile

import pytest
from test_map_objects import item
from test_transform_handles_flow import setup

from conftest import reveal
pytestmark = pytest.mark.e2e


def test_scene_exports_walls_objects_and_a_picture_for_a_tabletop(atlas_page, tmp_path):
    objects = [item(id='wall', kind='path', points=[[-1, 0], [1, 0]], x=50, y=50, size=30, height=10),
               item(id='table', kind='rectangle', x=25, y=30, size=4, height=3),
               item(id='rug', kind='rectangle', x=75, y=70, size=6)]
    page, _ = setup(atlas_page, tmp_path, objects, 'wide')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    reveal(page, '#scene-vtt')
    if not page.locator('#scene-vtt').evaluate('el => el.open'):
        page.locator('#scene-vtt > summary').click()
    plan = page.locator('#scene-vtt-plan')
    plan.get_by_text('walls: 1', exact=False).wait_for(timeout=30_000)
    assert 'low obstacles: 1' in plan.inner_text() and 'lights: 0' in plan.inner_text()
    with page.expect_download(timeout=60_000) as download:
        page.locator('#scene-vtt-dd2vtt').click()
    target = tmp_path / download.value.suggested_filename
    download.value.save_as(target)
    assert target.suffix == '.dd2vtt'
    document = json.loads(target.read_text())
    assert len(document['line_of_sight']) == 1 and len(document['objects_line_of_sight']) == 1
    assert document['resolution']['map_size'] == {'x': 40, 'y': 20}
    picture = base64.b64decode(document['image'])
    assert picture[:8] == b'\x89PNG\r\n\x1a\n'
    page.locator('#scene-vtt-status').get_by_text('Universal VTT downloaded', exact=False).wait_for()
    with page.expect_download() as foundry:
        page.locator('#scene-vtt-foundry').click()
    # A one-scene module: its picture at the path its background names.
    archive = zipfile.ZipFile(foundry.value.path())
    scene = json.loads(archive.read(next(name for name in archive.namelist() if name.endswith('/scene.json'))))
    assert archive.read(scene['background']['src'].removeprefix('modules/'))[:8] == b'\x89PNG\r\n\x1a\n'
    assert scene['grid']['units'] == 'ft' and len(scene['walls']) >= 2
