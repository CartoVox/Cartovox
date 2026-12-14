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
    # The picture is drawn at the pixels a square chosen (CS-1): 140 unless
    # changed, exactly the squares times that, Foundry's background too.
    from PIL import Image
    import io
    assert scene['grid']['size'] == 140 and (scene['width'], scene['height']) == (40 * 140, 20 * 140)
    assert document['resolution']['pixels_per_grid'] == 140
    with Image.open(io.BytesIO(picture)) as drawn:
        assert drawn.size == (40 * 140, 20 * 140)
    page.locator('#scene-vtt-pixels').select_option('70')
    plan.get_by_text('picture 2,800 × 1,400 pixels', exact=False).wait_for(timeout=30_000)
    with page.expect_download(timeout=60_000) as battle:
        page.locator('#scene-vtt-png').click()
    assert battle.value.suggested_filename.endswith('_40x20.png')
    with Image.open(battle.value.path()) as drawn:
        assert drawn.size == (40 * 70, 20 * 70)


def test_table_drawings_notes_and_played_doors_go_with_the_universal_vtt(atlas_page, tmp_path):
    from world import scene_projects as scenes, tabletop as table
    from test_tabletop import act
    objects = [item(id='wall', kind='path', points=[[-1, 0], [1, 0]], x=50, y=50, size=30, height=10),
               item(id='gate', kind='door', x=50, y=50, size=3)]
    page, _ = setup(atlas_page, tmp_path, objects, 'wide')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    [scene] = scenes.listing()['scenes']
    identifier = scene['id']
    # Played at the table: the gate locked, a stroke drawn, a note shown.
    act(identifier, 'door', id=table.read(identifier)['doors'][0]['id'], state='locked')
    act(identifier, 'draw', drawing=dict(points=[[10, 80], [90, 80]], color='#ff0000', width=8))
    act(identifier, 'pin', pin=dict(title='Gatehouse', text='The key hangs inside', x=50, y=40, shown=True))
    reveal(page, '#scene-vtt')
    if not page.locator('#scene-vtt').evaluate('el => el.open'):
        page.locator('#scene-vtt > summary').click()
    page.locator('#scene-vtt-plan').get_by_text('walls: 1', exact=False).wait_for(timeout=30_000)
    page.locator('#scene-vtt-table-drawings').check()
    page.locator('#scene-vtt-table-notes').check()
    downloads = []
    page.on('download', lambda download: downloads.append(download))
    with page.expect_download(timeout=60_000):
        page.locator('#scene-vtt-dd2vtt').click()
    if len(downloads) < 2:
        page.wait_for_event('download', timeout=30_000)
    page.locator('#scene-vtt-status').get_by_text('notes beside it', exact=False).wait_for()
    files = {download.suggested_filename: download.path().read_bytes() for download in downloads}
    [map_name] = [name for name in files if name.endswith('.dd2vtt')]
    document = json.loads(files[map_name])
    assert [portal['state'] for portal in document['portals']] == ['locked']
    from PIL import Image
    import io
    with Image.open(io.BytesIO(base64.b64decode(document['image']))) as picture:
        red, green, blue = picture.convert('RGB').getpixel((picture.width // 2, round(picture.height * .8)))
        assert red > 200 and green < 80 and blue < 80
    notes = json.loads(files[map_name.removesuffix('.dd2vtt') + '.notes.json'])
    assert [(row['title'], row['shown']) for row in notes['notes']] == [('Gatehouse', True)]
    # As drawn: the gate as the author left it.
    page.locator('#scene-vtt-doors').select_option('drawn')
    page.locator('#scene-vtt-table-notes').uncheck()
    with page.expect_download(timeout=60_000) as drawn:
        page.locator('#scene-vtt-dd2vtt').click()
    page.locator('#scene-vtt-status').get_by_text('Universal VTT downloaded, with a picture of the scene. Foundry', exact=False).wait_for()
    assert [portal['state'] for portal in json.loads(drawn.value.path().read_text())['portals']] == ['closed']
