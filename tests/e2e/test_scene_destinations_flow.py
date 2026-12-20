"""Viewpoints, pins that open them, pages and files, and a child that follows its parent."""
import json
import re

import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_scene_hotspots_flow import preview
from test_scene_isometric_flow import drawn, settled_views
from test_standalone_scene_flow import navigating, open_scene_sections, studio_frame

pytestmark = pytest.mark.e2e
BATCH = 'lore-' + 'b' * 32


@pytest.fixture
def codex_world(atlas_page):
    """A saved world whose Codex has a page and an imported PDF of old notes,
    taken away again so the library the other journeys see is unchanged."""
    import shutil
    folder = world_with_codex(atlas_page.server.data_root)
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def world_with_codex(root):
    folder = root / 'worlds' / 'w_codex'
    (folder / 'codex').mkdir(parents=True, exist_ok=True)
    (folder / 'codex' / 'The Drowned Library.md').write_text('# The Drowned Library\n')
    (folder / 'world.json').write_text(json.dumps({'id': 'w_codex', 'name': 'Aster', 'created_at': 1.0,
                                                   'active_revision': 'r1', 'project_status': 'completed'}))
    # Enough of a world for the scene's link panel to read its places.
    (folder / 'world_summary.json').write_text(json.dumps({'planet': {'name': 'Aster'}}))
    (folder / 'regional_projects.json').write_text(json.dumps({'projects': []}))
    (folder / 'world_features.geojson').write_text(json.dumps({'features': []}))
    batch = folder / 'codex' / 'Imported lore' / BATCH
    (batch / '.import').mkdir(parents=True, exist_ok=True)
    (batch / 'attachments').mkdir(exist_ok=True)
    (batch / 'attachments' / 'Old campaign notes.pdf').write_bytes(b'%PDF-1.4 old notes')
    (batch / '.import' / 'report.json').write_text(json.dumps({
        'format': 'atlas-lore-import', 'version': 1, 'id': BATCH, 'created': 1.0, 'pages': [], 'selected': [],
        'files': [{'name': 'notes.zip'}], 'attachments': [{'name': 'Old campaign notes.pdf', 'bytes': 18, 'kind': 'file'}]}))
    return folder


def fresh_library(root):
    import shutil
    shutil.rmtree(root / 'scenes', ignore_errors=True)


def tavern(root):
    from world import map_documents as docs, map_objects, scene_projects as scenes
    fresh_library(root)
    made = scenes.create('The Crooked Oar', 'square')
    folder = scenes.resolve(made['id'])
    meta = scenes.metadata(folder)
    meta.update(link={'world_id': 'w_codex', 'world_created_at': 1.0, 'world_revision': 'r1', 'world_name': 'Aster',
                      'region_id': '', 'region_name': '', 'feature_id': '', 'feature_name': ''}, link_revision=1)
    (folder / 'scene.json').write_text(json.dumps(meta))
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    settings['appearance'] = {**settings['appearance'], 'objects': [
        {**map_objects.DEFAULT, 'id': 'walls', 'kind': 'rectangle', 'name': 'Walls', 'x': 50, 'y': 50, 'size': 40,
         'width': 8, 'height': 10, 'fill': 'none'},
        {**map_objects.DEFAULT, 'id': 'table', 'kind': 'rectangle', 'name': 'Table', 'x': 45, 'y': 45, 'size': 6,
         'height': 3}]}
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': settings})
    return made['id']


def open_studio(atlas_page, identifier, name):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/scene-studio.html?scene={identifier}')
    page.locator('#scene-title').get_by_text(name, exact=True).wait_for()
    open_scene_sections(page)
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin', exact=False).wait_for()
    return page


def add_pin(page, label, kind, destination, x, y):
    editor = page.locator('#hotspot-editor')
    if not editor.evaluate('el => el.open'):
        page.get_by_text('Add or edit a hotspot', exact=True).click()
    page.locator('#hotspot-label').fill(label)
    page.locator('#hotspot-kind').select_option(kind)
    page.locator('#hotspot-target').select_option(label=destination)
    exact = page.locator('#hotspot-editor details').filter(has=page.locator('#hotspot-x'))
    if not exact.evaluate('el => el.open'):
        exact.locator('summary').click()
    page.locator('#hotspot-x').fill(str(x)); page.locator('#hotspot-y').fill(str(y))
    page.locator('#hotspot-save').click()
    page.locator('#hotspot-status').get_by_text('Hotspot saved with this map.', exact=True).wait_for()


def test_a_viewpoint_a_page_and_a_file_open_from_pins(atlas_page, codex_world, tmp_path):
    identifier = tavern(atlas_page.server.data_root)
    page = open_studio(atlas_page, identifier, 'The Crooked Oar')

    # Look at the room in isometric from another corner, and name that view.
    drawn(page, lambda: page.locator('#scene-view-iso').check())
    corner = page.locator('#scene-iso-corner').inner_text()
    page.locator('#scene-iso-turn-left').click()
    page.wait_for_function("c => document.querySelector('#scene-iso-corner').textContent !== c", arg=corner)
    turned = page.locator('#scene-iso-corner').inner_text()
    viewpoints = page.locator('#scene-viewpoints')
    if not viewpoints.evaluate('el => el.open'):
        viewpoints.locator('summary').click()
    page.locator('#scene-viewpoint-name').fill('The bar from behind')
    page.locator('#scene-viewpoint-save').click()
    page.locator('#scene-viewpoint-status').get_by_text('Viewpoint The bar from behind saved.', exact=True).wait_for()
    saved = settled_views(atlas_page, lambda value: value['viewpoints'], scene=identifier)
    assert saved['viewpoints'][0]['mode'] == 'iso' and saved['viewpoints'][0]['view'] in (0, 1, 2, 3)

    # Pins: to that viewpoint, to a Codex page of the linked world, to a kept file.
    page.locator('#scene-view-plan').check()
    page.get_by_role('button', name='Reload hotspots', exact=True).click()
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin', exact=False).wait_for()
    add_pin(page, 'Behind the bar', 'view', 'This scene: The bar from behind', 20, 20)
    add_pin(page, 'The old notes', 'attachment', 'Old campaign notes.pdf', 80, 20)
    add_pin(page, 'The library', 'article', 'The Drowned Library', 50, 80)
    expect(page.locator('#hotspot-list')).to_contain_text('Behind the bar → The bar from behind')
    page.locator('#scene-connections').screenshot(path=str(tmp_path / 'connections.png'))
    preview(page)
    page.locator('.hotspot-stage').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'pins.png'))

    # The viewpoint pin puts the picture back the way it was saved.
    page.get_by_role('button', name='Open hotspot Behind the bar', exact=True).click()
    page.locator('#scene-viewpoint-status').get_by_text('Looking at The bar from behind.', exact=True).wait_for()
    # The composition preview steps aside: the viewpoint is what is on screen.
    expect(page.locator('.scene-preview-surface')).to_be_hidden()
    expect(page.locator('#scene-iso')).to_be_visible()
    page.wait_for_function("c => document.querySelector('#scene-iso-corner').textContent === c", arg=turned)
    # The file pin downloads the file, never shows it in the app.
    page.locator('#scene-view-plan').check()
    preview(page)
    with page.expect_download() as download:
        page.get_by_role('button', name='Open hotspot The old notes', exact=True).click()
    assert download.value.suggested_filename == 'Old campaign notes.pdf'
    path = tmp_path / 'notes.pdf'; download.value.save_as(path)
    assert path.read_bytes().startswith(b'%PDF')
    # The page pin opens the world at that page. (This world is only a Codex,
    # so the app is not loaded behind the address it goes to.)
    page.route(re.compile(r'.*/\?scene_world=.*'), lambda route: route.fulfill(
        body='<link rel="icon" href="data:,"><p>World</p>', content_type='text/html'))
    with navigating(atlas_page):
        page.get_by_role('button', name='Open hotspot The library', exact=True).click()
        page.wait_for_url(re.compile(r'.*scene_world=w_codex.*'))
    assert 'scene_page=codex%2FThe+Drowned+Library.md' in page.url


def test_a_child_follows_its_parents_dark_until_it_sets_its_own(atlas_page, tmp_path):
    from studio_routes.scenes import dispatch_scene_route
    from world import map_documents as docs, scene_projects as scenes
    fresh_library(atlas_page.server.data_root)
    parent = scenes.create('Ashford at night')
    folder = scenes.resolve(parent['id'])
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    settings['appearance'] = {**settings['appearance'], 'lighting': {
        'enabled': True, 'darkness': .7, 'shade': '#101830', 'lights': []}}
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': settings})
    page = open_studio(atlas_page, parent['id'], 'Ashford at night')
    child_options = page.locator('#scene-child-options')
    if not child_options.evaluate('el => el.open'):
        child_options.locator('summary').click()
    page.locator('#scene-child-name').fill('The inn')
    page.locator('#scene-child-submit').click()
    page.locator('#scene-title').get_by_text('The inn', exact=True).wait_for()
    for part in ('place', 'sun', 'lighting'):
        expect(page.locator(f'#scene-inherit-{part}')).to_be_checked()
    page.locator('#scene-navigation').screenshot(path=str(tmp_path / 'following.png'))
    child = next(row for row in scenes.listing()['scenes'] if row['name'] == 'The inn')
    darkness = lambda: docs.read_document(scenes.resolve(child['id']), 'composition')['settings']['appearance']['lighting']['darkness']
    assert darkness() == .7
    # It stops following the dark: the parent's next change does not reach it.
    reveal(page, '#scene-inherit-lighting')
    page.locator('#scene-inherit-lighting').uncheck()
    page.locator('#scene-inherit-status').get_by_text('Following the parent scene’s world and place, time of day.',
                                                      exact=True).wait_for()
    body = docs.read_document(folder, 'composition')
    changed = dict(body['settings'])
    changed['appearance'] = {**changed['appearance'], 'lighting': {**changed['appearance']['lighting'], 'darkness': .3}}
    response = dispatch_scene_route('POST', f"/api/scenes/{parent['id']}/map-documents", body={
        'id': 'composition', 'revision': body['revision'], 'name': body['name'], 'settings': changed})
    assert response.status == 200
    assert darkness() == .7
    # Following it again takes the parent's dark, and the open map shows it.
    page.locator('#scene-inherit-lighting').check()
    page.locator('#scene-inherit-status').get_by_text('Following the parent scene’s world and place, time of day, lighting.',
                                                      exact=True).wait_for()
    assert darkness() == .3
    assert json.loads((scenes.resolve(child['id']) / 'scene.json').read_text())['inherit'] == ['place', 'sun', 'lighting']


def test_a_world_map_hotspot_opens_a_scene_at_its_viewpoint(atlas_page, codex_world, tmp_path):
    from world import scene_views as views
    fresh_library(atlas_page.server.data_root)
    identifier = tavern(atlas_page.server.data_root)
    views.save(identifier, {'revision': 0, 'action': 'save_view', 'view': {
        'id': 'bar', 'name': 'The bar from behind', 'document': 'composition', 'level': 0, 'mode': 'iso',
        'zoom': 1, 'x': 50, 'y': 50, 'view': 2}})
    kept = atlas_page.server.world_dir / 'world_hotspots.json'
    before = kept.read_bytes() if kept.exists() else None
    try:
        world_viewpoint_journey(atlas_page, tmp_path)
    finally:
        # The fixture world is left as it was found.
        if before is None:
            kept.unlink(missing_ok=True)
        else:
            kept.write_bytes(before)


def world_viewpoint_journey(atlas_page, tmp_path):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    atlas_page.open_world_tool('#btn-add-hotspot')
    page.wait_for_function('document.querySelector("#btn-add-hotspot")?.getAttribute("aria-pressed")==="true"')
    image = page.locator('#active-map-img')
    image.scroll_into_view_if_needed()
    box = image.bounding_box()
    page.mouse.click(box['x'] + box['width'] * .4, box['y'] + box['height'] * .5)
    page.locator('#hotspot-editor').wait_for()
    page.locator('#hotspot-label').fill('The Crooked Oar')
    page.locator('#hotspot-kind').select_option('view')
    page.locator('#hotspot-target').select_option(label='The Crooked Oar: The bar from behind')
    page.locator('#hotspot-editor button[type="submit"]').click()
    marker = page.locator('.lore-marker[aria-label="The Crooked Oar"]')
    marker.wait_for()
    saved = json.loads((atlas_page.server.world_dir / 'world_hotspots.json').read_text())
    assert saved['pins'][-1]['target']['kind'] == 'view' and saved['pins'][-1]['target']['view'] == 'bar'
    marker.dblclick()
    card = page.locator('#lore-feature-card')
    world_url = page.url
    card.get_by_role('button', name='Open viewpoint', exact=True).click()
    # The scene opens in the Scenes tab; the world stays loaded behind it.
    scene = studio_frame(atlas_page)
    scene.wait_for_url(re.compile(r'.*/scene-studio\.html\?scene=.*&view=bar'))
    assert page.url == world_url
    scene.locator('#scene-title').get_by_text('The Crooked Oar', exact=True).wait_for()
    expect(scene.locator('#scene-iso')).to_be_visible()
    scene.wait_for_function("document.querySelector('#scene-iso-corner').textContent === 'Seen from the north-west'",
                            timeout=20000)
    scene.locator('#scene-iso').screenshot(path=str(tmp_path / 'opened-from-the-world.png'))
