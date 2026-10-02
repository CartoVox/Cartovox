"""Import a real world backup through the browser, then navigate its copied scenes."""
import shutil
import pytest
from playwright.sync_api import expect
from test_standalone_scene_flow import navigating
from world import scene_projects as scenes, scene_links as links, scene_hotspots as pins
from world import scene_hierarchy as hierarchy, project_backup as backup
from test_scene_hotspots import pin

pytestmark=pytest.mark.e2e


def connections(page):
    page.get_by_role('button',name='Connect scenes',exact=True).click()


def test_world_backup_upload_reconnects_parent_and_hotspot_navigation(atlas_page,tmp_path,monkeypatch):
    page=atlas_page.page;root=atlas_page.server.data_root
    shutil.rmtree(root/'scenes',ignore_errors=True)
    monkeypatch.setattr(scenes,'data_root',lambda:root)
    parent=scenes.create('Linked village');child=scenes.create('Linked tavern',parent_id=parent['id'])
    outside=scenes.create('Outside destination')
    # The child may already have followed its parent's link (scene_inherit).
    for row in [parent,child]:links.save(row['id'],dict(revision=links.read(row['id'])['revision'],world_id=atlas_page.server.world_dir.name))
    pins.save(parent['id'],dict(revision=0,pins=[{**pin(child),'label':'Tavern door'}]))
    pins.save(child['id'],dict(revision=0,pins=[{**pin(outside),'label':'Outside route'}]))
    packed=backup.export_project_backup(str(atlas_page.server.world_dir))
    target=tmp_path/'world.atlas';shutil.copyfile(packed,target)
    with page.expect_response(lambda response:response.request.method=='POST' and response.url.endswith('/api/project-backup/import')) as response:
        page.locator('#project-backup-file').set_input_files(target)
    assert response.value.status==201
    page.locator('#tab-studio.active').wait_for()
    expect(page.locator('#active-world-title')).to_contain_text('(Imported)')
    world=page.evaluate('state.activeWorldId')
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/')+'/scene-studio.html?world_id='+world)
    expect(page.get_by_role('button',name='Open Linked village (Imported)',exact=True)).to_be_visible()
    assert page.locator('#scene-list article').count()==2
    assert page.get_by_role('button',name='Open Outside destination',exact=True).count()==0
    page.get_by_role('button',name='Open Linked village (Imported)',exact=True).click()
    connections(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Go to Tavern door',exact=True).click()
    connections(page)
    expect(page.locator('#scene-title')).to_have_text('Linked tavern (Imported)')
    expect(page.locator('#scene-ancestors')).to_contain_text('Linked village (Imported)')
    expect(page.get_by_role('button',name='Go to Outside route',exact=True)).to_be_disabled()
    page.get_by_role('button',name='Edit Outside route',exact=True).click()
    expect(page.locator('#hotspot-status')).to_contain_text('Original destination: Outside destination')
    page.get_by_role('button',name='Cancel hotspot edit',exact=True).click()
    page.get_by_role('button',name='Open scene Linked village (Imported)',exact=True).click()
    page.locator('#scene-back').click()
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Linked village (Imported)',exact=True).click()
    connections(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()
    assert hierarchy.read(child['id'])['parent']==hierarchy.reference(parent)
    assert pins.read(parent['id'])['pins'][0]['target']==hierarchy.reference(child)
