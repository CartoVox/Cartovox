"""Scene context selection, hierarchy navigation and portable links."""
import json
from pathlib import Path
import shutil
import zipfile

import pytest
from playwright.sync_api import expect
from browser_helpers import search_entry
from test_standalone_scene_flow import navigating, open_scene_sections, studio_frame

pytestmark = pytest.mark.e2e


def test_scenes_tab_keeps_the_world_open_behind_it(atlas_page):
    """Scenes runs inside the app window: going there and back is a tab
    change, not two page loads, so the map the author left stays shown and
    the scene they left stays open."""
    from test_scene_workspace_flow import assert_document_controls_stay_in_view
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    atlas_page.open_fixture_world()
    page.evaluate("selectMapView('biomes')")
    world_url = page.url
    assert page.locator('#world-scenes').inner_text().strip() == 'Scene Studio'
    search_entry(page).click()
    page.get_by_role('combobox', name='Search commands', exact=True).fill('encounter')
    page.get_by_role('option').filter(has=page.get_by_text('World · Scene Studio', exact=True)).click()
    scene = studio_frame(atlas_page)
    scene.wait_for_url('**/scene-studio.html?world_id=*')
    assert page.evaluate("document.body.dataset.activeWorkspace") == 'world'
    assert scene.get_by_role('heading', name='Scene Studio', exact=True).is_visible()
    assert 'Chapter scenes section in Write → Manuscript' in scene.locator('.scene-library-intro').inner_text()
    # The frame wears the window's appearance.
    assert scene.locator('html').get_attribute('data-app-theme') \
        == page.locator('html').get_attribute('data-app-theme')
    scene.locator('#scene-name').fill('Kept open')
    scene.get_by_role('button', name='Create scene', exact=True).click()
    scene.locator('#scene-editor').wait_for(state='visible')
    scene.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    scene.get_by_role('button', name='Export', exact=True).click()
    assert_document_controls_stay_in_view(scene)
    scene.locator('#scene-back-world').click()
    page.locator('#tab-studio.active').wait_for()
    assert page.url == world_url

    assert page.evaluate("state.activeLayer") == 'biomes'
    page.locator('#world-scenes').click()
    page.locator('#tab-scenes.active').wait_for()
    assert scene.locator('#scene-editor').is_visible()
    assert scene.locator('#scene-title').inner_text() == 'Kept open'
    # The window's shortcuts still answer while the frame has focus.
    scene.locator('#scene-title').click()
    page.keyboard.press('ControlOrMeta+k')
    page.locator('.cmdk:not([hidden])').first.wait_for()
    page.keyboard.press('Escape')
    # Inside the window the Library is the rail's own button: the page
    # offers one way back (to the world), not a second World Library link.
    assert scene.locator('#scene-world-library').is_hidden()
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('#tab-archive.active').wait_for()
    assert page.url == world_url

    search_entry(page).click()
    page.get_by_role('combobox', name='Search commands', exact=True).fill('narrative scenes')
    page.get_by_role('option').filter(has=page.get_by_text('Write · Manuscript', exact=True)).click()
    page.locator('#tab-manuscript.active').wait_for()
    assert page.locator('#manuscript-scenes-title').text_content() == 'Chapter scenes'


def test_return_from_a_standalone_scenes_page_shows_world_loading_without_library_flash(atlas_page):
    # Scenes opened at its own address (not in the app) still returns by
    # loading the app at the world, and must not flash the Library first.
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world = page.evaluate('state.activeWorldId')
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html?world_id=' + world)
    page.locator('#scene-back-world').wait_for(state='visible')

    # Hold the first bootstrap request so the intermediate paint is observable:
    # the Library's list, since Create's presets load after it (654b0f5a6).
    held = []
    page.route('**/api/worlds', lambda route: held.append(route))
    with navigating(atlas_page):
        page.locator('#scene-back-world').click()
        page.wait_for_url('**/?scene_world=*')
    page.wait_for_function('window.location.search.includes("scene_world") && document.querySelector("#scene-return-loading")')
    page.locator('#scene-return-loading').wait_for(state='visible')
    page.locator('#tab-archive').wait_for(state='hidden')
    assert len(held) == 1

    held[0].continue_()
    page.locator('#tab-studio.active').wait_for(state='visible')
    page.locator('#scene-return-loading').wait_for(state='hidden')
    assert page.locator('#active-world-title').inner_text() == 'Meridian Test World'
    assert 'scene_world' not in page.url


def test_link_scene_to_world_region_and_place(atlas_page, tmp_path):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    world = atlas_page.server.world_dir
    (world/'regional_projects.json').write_text(json.dumps({'projects': [{
        'id': 'regional_test', 'title': 'Keep district', 'center': {'lat': 5, 'lon': 10}}]}))
    atlas_page.open_fixture_world()
    page.locator('#world-scenes').click()
    scene = studio_frame(atlas_page)
    scene.wait_for_url('**/scene-studio.html?world_id=*')
    scene.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    scene.locator('#scene-name').fill('Linked keep')
    # The scene's creation and any link write; a picture's plan is a POST
    # that only reads.
    writes = []
    page.on('request', lambda request: writes.append(request.url.split('/api/', 1)[1])
            if request.method == 'POST' and (request.url.endswith('/api/scenes')
                                             or request.url.endswith('/link')) else None)
    scene.get_by_role('button', name='Create scene', exact=True).click()
    scene.wait_for_function("document.querySelector('#scene-link-region').options.length > 1")
    open_scene_sections(scene)
    scene.locator('#scene-link-region').select_option('regional_test')
    options = scene.locator('#scene-link-feature option').evaluate_all('rows => rows.map(row => ({id:row.value,name:row.textContent}))')
    feature = next(row for row in options if row['id'])
    scene.locator('#scene-link-feature').select_option(feature['id'])
    # Made from the world's Scene maps, the scene is linked to that world by
    # its one create request (link revision 1, dc838d17b); opening its tasks
    # writes nothing more.
    assert writes == ['scenes'], writes
    with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/link')) as first:
        scene.locator('#scene-link-save').click()
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district → ' + feature['name'], exact=True).wait_for()
    assert first.value.json()['revision'] == 2
    # Explicitly saving unchanged choices must reconfirm the current identity/revision.
    with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/link')) as confirmed:
        scene.locator('#scene-link-save').click()
    assert confirmed.value.json()['revision'] == 3
    page.screenshot(path=str(tmp_path/'scene-links.png'))
    scene.locator('#scene-link-open').click()
    page.locator('#lore-feature-name').get_by_text(feature['name'], exact=True).wait_for()
    # The place card takes us back to scenes in this world.
    page.locator('#lore-feature-card').get_by_role('link', name='Linked scenes').click()
    scene.wait_for_url('**/scene-studio.html?world_id=*&feature_id=*')
    page.locator('#tab-scenes.active').wait_for()
    scene.get_by_role('button', name='Open Linked keep', exact=True).click()
    open_scene_sections(scene)
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district → ' + feature['name'], exact=True).wait_for()
    # Change context to the regional map and return there with no feature selected.
    scene.locator('#scene-link-feature').select_option('')
    scene.locator('#scene-link-save').click()
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district', exact=True).wait_for()
    scene.locator('#scene-link-open').click()
    page.locator('#tab-region-project.active').wait_for()
    assert page.locator('#region-project-select').input_value() == 'regional_test'
    page.locator('#region-project-scenes').click()
    scene.wait_for_url('**/scene-studio.html?world_id=*&region_id=*')
    scene.get_by_role('button', name='Open Linked keep', exact=True).click()
    open_scene_sections(scene)
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district', exact=True).wait_for()
    with page.expect_download() as download:
        scene.locator('#scene-backup').click()
    exported = tmp_path/'keep.atlas-scene'; download.value.save_as(exported)
    with zipfile.ZipFile(exported) as archive:
        saved = json.loads(archive.read('scene.json'))
        assert saved['link']['region_id'] == 'regional_test'
    scene.locator('#scene-back').click()
    scene.locator('#scene-import').set_input_files(exported)
    scene.locator('#scene-title').get_by_text('Linked keep (Imported)', exact=True).wait_for()
    scene.get_by_text('Imported scene: choose a world to reconnect its saved context', exact=True).wait_for()
    assert scene.locator('#scene-link-world').input_value() == ''
    assert not scene.locator('#scene-link-open').is_visible()
    assert scene.locator('#scene-link-source').text_content() == 'Original context: Meridian Test World → Keep district'


def test_empty_regions_explain_creation_and_refresh_keeps_unsaved_place(atlas_page,tmp_path):
    from test_art_capacity_flow import open_scene
    page=open_scene(atlas_page)
    world=atlas_page.server.world_dir
    (world/'regional_projects.json').unlink(missing_ok=True)
    page.locator('#scene-link-world').select_option(world.name)
    page.locator('#scene-region-help').get_by_text('No saved working maps in this world.',exact=False).wait_for()
    assert page.locator('#scene-link-region').is_disabled()
    assert page.locator('#scene-region-create').is_visible()
    assert 'scene_create_region=1' in page.locator('#scene-region-create').get_attribute('href')
    feature=next(value for value in page.locator('#scene-link-feature option').evaluate_all('rows=>rows.map(row=>row.value)') if value)
    page.locator('#scene-link-feature').select_option(feature)
    # Another tab may add a saved region while these unsaved link choices stay open.
    (world/'regional_projects.json').write_text(json.dumps({'projects':[{'id':'regional_added','title':'New district','center':{'lat':5,'lon':10}}]}))
    page.locator('#scene-link-refresh').click()
    page.locator('#scene-region-help').get_by_text('1 saved working map available.',exact=False).wait_for()
    assert page.locator('#scene-link-feature').input_value()==feature
    assert not page.locator('#scene-link-region').is_disabled()
    page.locator('#scene-link-region').select_option('regional_added')
    page.locator('#scene-link-save').click()
    page.locator('#scene-link-status').get_by_text('Meridian Test World → New district',exact=False).wait_for()
    page.locator('#scene-link-refresh').click()
    page.wait_for_function('!document.querySelector("#scene-link-fields").disabled')
    assert page.locator('#scene-link-region').input_value()=='regional_added'
    page.screenshot(path=str(tmp_path/'region-choice-guidance.png'))
    with navigating(atlas_page):page.locator('#scene-region-create').click()
    page.wait_for_function('document.querySelector("#btn-region-lens")?.getAttribute("aria-pressed")==="true"')
    assert 'scene_create_region' not in page.url


def test_create_region_waits_for_latest_lens_then_appears_in_scene(atlas_page):
    page=atlas_page.page
    atlas_page.open_fixture_world()
    page.get_by_text('Tools',exact=True).click()
    atlas_page.open_world_tool('#btn-region-lens')
    held=[]
    page.route('**/region?*',lambda route:held.append(route))
    page.get_by_role('img',name='Physical relief map for the active world',exact=True).click()
    page.wait_for_function('document.querySelector("#btn-promote-region-project").disabled')
    assert page.locator('#btn-promote-region-project').is_disabled()
    assert len(held)==1
    choices=page.locator('#region-preset option').evaluate_all('rows=>rows.map(row=>({value:row.value,name:row.textContent}))')
    chosen=next(row for row in choices if row['value'])
    page.locator('#region-preset').select_option(chosen['value'])
    assert len(held)==2
    with page.expect_response(lambda response:'/region?' in response.url) as latest:
        held[1].continue_()
    center=latest.value.json()['center']
    page.wait_for_function('!document.querySelector("#btn-promote-region-project").disabled')
    with page.expect_response(lambda response:'/region?' in response.url):held[0].continue_()
    assert page.locator('#region-title').inner_text()==chosen['name']
    page.locator('#btn-promote-region-project').click()
    dialog=page.get_by_role('dialog',name='Create working map')
    assert dialog.get_by_role('textbox').input_value()==chosen['name']
    dialog.get_by_role('textbox').fill('UI created region')
    dialog.get_by_role('button',name='Create working map',exact=True).click()
    page.locator('#region-project-heading').get_by_text('UI created region',exact=True).wait_for()
    saved=json.loads((atlas_page.server.world_dir/'regional_projects.json').read_text())
    created=next(row for row in saved['projects'] if row['title']=='UI created region')
    assert created['center']==center
    page.locator('#region-project-scenes').click()
    scene=studio_frame(atlas_page)
    scene.wait_for_url('**/scene-studio.html?world_id=*&region_id=*')
    scene.locator('#scene-name').fill('UI region scene')
    scene.get_by_role('button',name='Create scene',exact=True).click()
    scene.wait_for_function('(id)=>document.querySelector("#scene-link-region").value===id',arg=created['id'])
    open_scene_sections(scene)
    scene.locator('#scene-link-save').click()
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → UI created region',exact=True).wait_for()


def test_link_scene_to_a_codex_article_and_come_back_from_its_dossier(atlas_page):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    atlas_page.open_fixture_world()
    page.locator('#world-scenes').click()
    scene = studio_frame(atlas_page)
    scene.wait_for_url('**/scene-studio.html?world_id=*')
    scene.locator('#scene-name').fill('Council hall')
    scene.get_by_role('button', name='Create scene', exact=True).click()
    scene.wait_for_function("document.querySelector('#scene-link-article').options.length > 1")
    open_scene_sections(scene)
    options = scene.locator('#scene-link-article option').evaluate_all(
        'rows => rows.map(row => ({id:row.value,name:row.textContent}))')
    article = next(row for row in options if row['id'].startswith('realms:'))
    scene.get_by_label('Linked Compendium article', exact=True).select_option(article['id'])
    scene.locator('#scene-link-save').click()
    scene.locator('#scene-link-status').get_by_text('Meridian Test World → ' + article['name'], exact=True).wait_for()
    # Open linked world lands on the article's dossier.
    scene.locator('#scene-link-open').click()
    page.locator('.gazetteer-article').wait_for()
    name = article['name'].split(' · ')[0]
    assert name in page.locator('.gazetteer-article header').inner_text()
    # And the dossier leads back to the scenes that name it.
    # Scene maps are named apart from Manuscript chapter scenes since e6f4152f.
    page.locator('.gazetteer-article #gazetteer-more-button').click()
    page.locator('.gazetteer-article').get_by_role('menuitem', name='Linked scene maps', exact=True).click()
    scene.wait_for_url('**/scene-studio.html?world_id=*&article_id=*')
    scene.get_by_text('Showing scenes linked to this Compendium article.', exact=True).wait_for()
    scene.get_by_role('button', name='Open Council hall', exact=True).wait_for()


def test_a_hotspot_on_the_world_map_opens_what_it_names(atlas_page):
    world = atlas_page.server.world_dir
    (world / 'codex').mkdir(exist_ok=True)
    (world / 'codex' / 'The Salt Archive.md').write_text('# The Salt Archive\n\nKept under the harbour.\n', encoding='utf-8')
    atlas_page.open_fixture_world()
    page = atlas_page.page
    button = atlas_page.open_world_tool('#btn-add-hotspot')
    page.wait_for_function('document.querySelector("#btn-add-hotspot")?.getAttribute("aria-pressed")==="true"')
    image = page.locator('#active-map-img')
    image.scroll_into_view_if_needed()
    box = image.bounding_box()
    page.mouse.click(box['x'] + box['width'] * .62, box['y'] + box['height'] * .5)
    page.locator('#hotspot-editor').wait_for()
    page.locator('#hotspot-label').fill('Salt stairs')
    page.locator('#hotspot-kind').select_option('article')
    # The author names the page: the first of all pages is not chosen for them.
    expect(page.locator('#hotspot-target')).to_have_value('')
    page.locator('#hotspot-editor button[type="submit"]').click()
    expect(page.locator('#hotspot-target')).to_be_focused()
    assert not (world / 'world_hotspots.json').exists() or not json.loads(
        (world / 'world_hotspots.json').read_text())['pins']
    assert not [name for name in page.locator('#hotspot-target option').all_inner_texts()
                if '(phys_' in name or '_' in name]
    page.locator('#hotspot-target').select_option(label='The Salt Archive')
    page.locator('#hotspot-note').fill('Down the stairs behind the customs house.')
    artifact = Path('out/test-artifacts/hotspots'); artifact.mkdir(parents=True, exist_ok=True)
    page.locator('#lore-feature-card').screenshot(path=str(artifact / f'editor-{atlas_page.viewport["name"]}.png'))
    # The press shows on the button itself until the server answers: a
    # spinner, aria-busy, and no second press.
    held = []
    def hold(route):
        if route.request.method == 'PATCH':
            held.append(route)
            page.evaluate("window.__testHeldHotspotSave = true")
        else: route.continue_()
    page.route('**/hotspots', hold)
    save = page.locator('#hotspot-editor button[type="submit"]')
    with page.expect_request(lambda request: request.method == 'PATCH'
                             and request.url.endswith('/hotspots')):
        save.click()
    page.wait_for_function('document.querySelector(\'#hotspot-editor button[type="submit"]\')?.getAttribute("aria-busy") === "true"')
    assert save.locator('.busy-spinner').count() == 1 and save.is_disabled()
    page.wait_for_function("window.__testHeldHotspotSave === true")
    assert len(held) == 1, "one press must hold exactly one hotspot save"
    held[0].continue_()
    page.unroute('**/hotspots', hold)
    marker = page.locator('.lore-marker[aria-label="Salt stairs"]')
    marker.wait_for()
    saved = json.loads((world / 'world_hotspots.json').read_text())
    assert saved['pins'][0]['target'] == {'kind': 'article', 'title': 'The Salt Archive',
                                          'path': 'codex/The Salt Archive.md'}
    marker.dblclick()
    card = page.locator('#lore-feature-card')
    card.get_by_text('Down the stairs behind the customs house.').wait_for()
    page.locator('#map-container').screenshot(path=str(artifact / f'card-{atlas_page.viewport["name"]}.png'))
    card.get_by_role('button', name='Open article', exact=True).click()
    page.get_by_text('Kept under the harbour.').first.wait_for()
    # Back on the map, the hotspot can be taken away again.
    atlas_page.open_workspace('world', 'studio')
    page.locator('.lore-marker[aria-label="Salt stairs"]').dblclick()
    page.locator('#lore-feature-card').get_by_role('button', name='Edit hotspot', exact=True).click()
    page.get_by_role('button', name='Remove hotspot', exact=True).click()
    page.locator('.lore-marker[aria-label="Salt stairs"]').wait_for(state='detached')
    assert json.loads((world / 'world_hotspots.json').read_text())['pins'] == []
