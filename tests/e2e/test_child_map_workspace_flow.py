"""Saved regional maps are discoverable and keep their nested context."""
import pytest
from playwright.sync_api import expect
from test_standalone_scene_flow import studio_frame

pytestmark = pytest.mark.e2e


def open_child_maps(page, screenshot_path=None):
    page.get_by_text('Tools', exact=True).click()
    button = page.locator('#map-tools-menu #btn-saved-child-maps')
    expect(button).to_be_visible()
    assert page.locator('#world-task-rail #btn-saved-child-maps').count() == 0
    if screenshot_path:
        page.screenshot(path=str(screenshot_path))
    button.click()
    expect(page.locator('#map-tools-menu')).not_to_have_attribute('open', '')


def create_map(page, title, radius=600, parent=None):
    return page.evaluate("""async command => {
      const response = await fetch('/api/worlds/world_professionalization/regional-projects', {
        method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(command)});
      const data=await response.json(); if(!response.ok) throw Error(data.error);
      return data.projects.find(row=>row.id===data.active_id);
    }""", {'action':'create','lat':0,'lon':-40,'radius_km':radius,'title':title,
            'parent_project_id':parent})


def test_saved_maps_open_without_search_and_keep_parent_navigation(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    parent = create_map(page, 'Western reach', 1200)
    child = create_map(page, 'River district', 600, parent['id'])
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.locator('#btn-zoom-in').click()
    extent = '() => [state.mapZoom, state.mapPan.x, state.mapPan.y]'
    before = page.evaluate(extent)
    open_child_maps(page, tmp_path / 'child-map-tools.png')
    expect(page.locator('#region-project-new')).to_have_text('Create from area')
    expect(page.locator('#region-project-heading')).to_have_text('River district')
    library = page.locator('#region-project-library')
    expect(library).to_be_visible()
    expect(page.locator('#region-project-library-count')).to_have_text('(2)')
    page.locator('#region-project-title').fill('District draft')
    page.locator('#region-project-breadcrumbs').get_by_role('button', name='Western reach').click()
    expect(page.locator('#region-project-heading')).to_have_text('Western reach')
    library.get_by_role('button', name='River district', exact=True).click()
    expect(page.locator('#region-project-title')).to_have_value('District draft')
    expect(page.locator('#region-project-status')).to_contain_text('recovered')
    page.locator('#region-project-save').click()
    expect(page.locator('#region-project-heading')).to_have_text('District draft')
    page.locator('#region-project-back').click()
    expect(page.locator('#region-project-heading')).to_have_text('Western reach')
    page.locator('#region-project-breadcrumbs').get_by_role('button', name='World', exact=True).click()
    expect(page.locator('#tab-studio')).to_be_visible()
    assert page.evaluate(extent) == before
    open_child_maps(page)
    library.get_by_role('button', name='District draft', exact=True).click()
    expect(page.locator('#region-project-scenes')).to_have_attribute('href', f'/scene-studio.html?world_id=world_professionalization&region_id={child["id"]}')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(tmp_path / 'child-map-directory.png'))


def test_editor_sections_keep_notes_and_save_available(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    project = create_map(page, 'Writing district')
    open_child_maps(page)
    expect(page.locator('#region-project-heading')).to_have_text('Writing district')
    page.locator('#region-project-library summary').click()
    expect(page.get_by_role('tab', name='Map', exact=True)).to_have_attribute('aria-selected', 'true')
    expect(page.locator('#region-project-view')).to_be_visible()
    expect(page.locator('#region-project-notes')).to_be_hidden()
    page.get_by_role('tab', name='Notes', exact=True).click()
    page.locator('#region-project-description').fill('A crossing between two realms.')
    page.locator('#region-project-notes').fill('Ask who owns the bridge.')
    expect(page.locator('#region-project-draft-status')).to_contain_text('Unsaved edits')
    page.get_by_role('tab', name='Connections', exact=True).click()
    expect(page.locator('#region-project-refresh')).to_be_visible()
    expect(page.locator('#region-project-save')).to_be_visible()
    page.get_by_role('tab', name='Connections', exact=True).press('Home')
    expect(page.get_by_role('tab', name='Map', exact=True)).to_be_focused()
    expect(page.locator('#region-project-view')).to_be_visible()
    page.locator('#region-project-save').click()
    expect(page.locator('#region-project-draft-status')).to_contain_text('Saved with this world')
    saved = page.request.get(f'{atlas_page.server.url}/api/worlds/world_professionalization/regional-projects').json()
    row = next(row for row in saved['projects'] if row['id'] == project['id'])
    assert (row['description'], row['notes']) == ('A crossing between two realms.', 'Ask who owns the bridge.')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if atlas_page.viewport['name'] == 'compact':
        assert page.evaluate("document.querySelector('.regional-project-stage').getBoundingClientRect().top < document.querySelector('.regional-project-controls').getBoundingClientRect().top")
    page.get_by_role('tab', name='Map', exact=True).scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'child-map-sections.png'))


def create_linked_scene(page, title, region_id):
    return page.evaluate("""async values => {
      async function json(path, command) {
        const response=await fetch(path, command ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(command)} : {});
        const data=await response.json();if(!response.ok)throw Error(data.error);return data;
      }
      const created=await json('/api/scenes',{name:values.title,canvas:'square'});
      const id=created.scene.id;
      const saved=await json(`/api/scenes/${id}/link`);
      await json(`/api/scenes/${id}/link`,{revision:saved.revision,world_id:'world_professionalization',region_id:values.region_id,feature_id:''});
      return id;
    }""", {'title':title,'region_id':region_id})


def test_connections_open_nested_maps_and_their_own_linked_scenes(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    parent = create_map(page, 'Regional crossing', 1200)
    child = create_map(page, 'Bridge district', 600, parent['id'])
    own = create_linked_scene(page, 'Bridge cave', child['id'])
    other = create_linked_scene(page, 'Regional hall', parent['id'])
    try:
        open_child_maps(page)
        expect(page.locator('#region-project-heading')).to_have_text('Bridge district')
        page.get_by_role('tab', name='Connections', exact=True).click()
        linked = page.locator('#region-project-linked-scenes')
        expect(linked.get_by_role('link', name='Bridge cave', exact=True)).to_be_visible()
        expect(linked).not_to_contain_text('Regional hall')
        count = len(page.context.pages)
        linked.get_by_role('button', name='Play scene', exact=True).click()
        table = studio_frame(atlas_page, 'tabletop')
        expect(table.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
        expect(table.locator('#tabletop-scene')).to_have_value(own)
        expect(table.locator('#tabletop-context')).to_contain_text('Bridge district')
        assert len(page.context.pages) == count
        table.get_by_role('button', name='Connections', exact=True).click()
        table.locator('#tabletop-open-world').click()
        expect(page.locator('#tab-region-project.active')).to_be_visible()
        page.locator('#region-project-select').select_option(parent['id'])
        expect(page.locator('#region-project-heading')).to_have_text('Regional crossing')
        expect(linked.get_by_role('link', name='Regional hall', exact=True)).to_be_visible()
        page.locator('#region-project-children').get_by_role('button', name='Bridge district', exact=False).click()
        expect(page.locator('#region-project-heading')).to_have_text('Bridge district')
        expect(linked.get_by_role('link', name='Bridge cave', exact=True)).to_be_visible()
        linked.get_by_role('link', name='Bridge cave', exact=True).click()
        scene = studio_frame(atlas_page)
        expect(scene.locator('#scene-title')).to_contain_text('Bridge cave', timeout=20_000)
        scene.get_by_role('button', name='Connect scenes', exact=True).click()
        context = scene.locator('#scene-context')
        if not context.evaluate('el => el.open'):
            context.locator(':scope > summary').click()
        expect(scene.locator('#scene-link-open')).to_be_visible()
        # Another map was last saved while the author was in Scene Studio.
        page.evaluate("""async id => { const answer=await fetch('/api/worlds/world_professionalization/regional-projects', {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'activate',project_id:id})}); if(!answer.ok)throw Error(await answer.text()); }""", parent['id'])
        scene.locator('#scene-link-open').click()
        expect(page.locator('#tab-region-project.active')).to_be_visible()
        expect(page.locator('#region-project-heading')).to_have_text('Bridge district', timeout=20_000)
        saved=page.request.get(atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization/regional-projects').json()
        assert saved['active_id'] == child['id']
        page.get_by_role('tab', name='Connections', exact=True).click()
        expect(page.locator('#region-project-linked-scenes')).to_contain_text('Bridge cave')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#region-project-map').scroll_into_view_if_needed()
        page.screenshot(path=str(tmp_path / 'child-map-connections.png'))
    finally:
        page.evaluate("""async ids => { for (const id of ids) await fetch(`/api/scenes/${id}/trash`, {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}); }""", [own, other])


def test_empty_directory_guides_creation_and_old_scene_reads_cannot_leak(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_child_maps(page)
    expect(page.locator('#region-project-library-list')).to_contain_text('No working maps saved')
    page.locator('#region-project-new').click()
    expect(page.locator('#tab-studio')).to_be_visible()
    expect(page.locator('#btn-region-lens')).to_have_attribute('aria-pressed', 'true')
    image = page.locator('#active-map-img')
    image.scroll_into_view_if_needed()
    box = image.bounding_box()
    page.mouse.click(box['x'] + box['width'] * .388, box['y'] + box['height'] * .5)
    expect(page.locator('#region-explorer')).to_be_visible()
    first = create_map(page, 'First district')
    second = create_map(page, 'Second district')
    open_child_maps(page)
    expect(page.locator('#region-project-heading')).to_have_text('Second district')
    # Returning to an already armed lens must keep it ready to choose a centre.
    page.locator('#region-project-new').click()
    expect(page.locator('#btn-region-lens')).to_have_attribute('aria-pressed', 'true')
    open_child_maps(page)
    held = []
    def read(route):
        if f'region_id={second["id"]}' in route.request.url:
            held.append(route)
        else:
            route.fulfill(json={'scenes':[], 'trash':[], 'damaged':[]})
    page.route('**/api/scenes?**', read)
    try:
        page.get_by_role('tab', name='Connections', exact=True).click()
        page.wait_for_function("document.querySelector('#region-project-linked-scenes').textContent.includes('Reading')")
        page.locator('#region-project-select').select_option(first['id'])
        expect(page.locator('#region-project-heading')).to_have_text('First district')
        expect(page.locator('#region-project-linked-scenes')).to_contain_text('No linked scenes yet')
        assert len(held) == 1
        with page.expect_response(lambda response: f'region_id={second["id"]}' in response.url):
            held.pop().fulfill(json={'scenes':[{'id':'old','name':'Old map scene','link':{'world_id':'world_professionalization','region_id':second['id']}}]})
        page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        expect(page.locator('#region-project-linked-scenes')).not_to_contain_text('Old map scene')
        page.locator('#region-project-scenes-refresh').click()
        expect(page.locator('#region-project-linked-scenes')).to_contain_text('No linked scenes yet')
    finally:
        for route in held:
            route.fulfill(json={'scenes':[]})
        page.unroute('**/api/scenes?**', read)
