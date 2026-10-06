"""Saved regional maps are discoverable and keep their nested context."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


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
    page.get_by_role('button', name='Child maps', exact=True).click()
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
    page.get_by_role('button', name='Child maps', exact=True).click()
    library.get_by_role('button', name='District draft', exact=True).click()
    expect(page.locator('#region-project-scenes')).to_have_attribute('href', f'/scene-studio.html?world_id=world_professionalization&region_id={child["id"]}')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(tmp_path / 'child-map-directory.png'))


def test_editor_sections_keep_notes_and_save_available(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    project = create_map(page, 'Writing district')
    page.get_by_role('button', name='Child maps', exact=True).click()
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
    page.get_by_role('tab', name='Map', exact=True).scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'child-map-sections.png'))
