"""Preview, invalidate, publish and reopen a geology-guided editable scene."""
import hashlib
import os
from pathlib import Path
import numpy as np
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from test_standalone_scene_flow import navigating

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_saved_rock_cave_preview_create_and_edit(atlas_page,tmp_path,theme):
    from world import lithology,map_documents,scene_projects,cave_scenes
    page=atlas_page.page;atlas_page.set_theme(theme)
    archive=atlas_page.server.world_dir/'world_data.npz'
    with np.load(archive) as data:fields={key:data[key] for key in data.files}
    fields.update(lithology.classify(fields,31))
    fields['lithology_id'][fields['land']]=lithology.INDEX['basalt' if theme=='dark' else 'limestone']
    np.savez_compressed(archive,**fields);before=hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world();page.evaluate('() => inspectMapCell(0,-45)')
    panel=page.locator('.cave-generator');panel.locator('summary').click()
    panel.get_by_label('Scene name',exact=True).fill('White caverns')
    panel.get_by_label('Ruined chambers',exact=True).fill('2')
    panel.get_by_role('button',name='Preview cave',exact=True).click()
    expect(panel.locator('[data-cave-preview] img')).to_be_visible()
    save=panel.get_by_role('button',name='Create editable scene',exact=True)
    expect(save).to_be_enabled()
    panel.get_by_label('Seed',exact=True).fill('32');expect(save).to_be_disabled()
    panel.get_by_role('button',name='Preview cave',exact=True).click();expect(save).to_be_enabled()
    assert panel.locator('[data-cave-preview] img').evaluate('el=>el.naturalWidth')>0
    save.click();expect(panel.locator('[data-cave-status]')).to_contain_text('Scene saved.')
    link=panel.get_by_role('link',name='Open generated scene',exact=True);expect(link).to_be_visible()
    url=link.get_attribute('href');identifier=url.split('scene=')[1]
    folder=scene_projects.resolve(identifier)
    assert cave_scenes.read(folder)['kind']==('lava-tube' if theme=='dark' else 'karst')
    doc=map_documents.read_document(folder,'composition');assert len(doc['settings']['appearance']['objects'])>20
    reports=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e12-browser'))/(theme+'-'+atlas_page.viewport['name'])
    audit(page,reports/'axe.json');panel.locator('[data-cave-preview]').scroll_into_view_if_needed()
    page.locator('#logo').hover() if page.locator('#logo').count() else page.mouse.move(4,4)
    page.screenshot(path=str(reports/'cave.png'))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    with navigating(atlas_page):page.goto(atlas_page.server.url.rstrip('/')+url)
    expect(page.locator('#scene-title')).to_contain_text('White caverns')
    expect(page.locator('#render-object-list option')).to_have_count(min(200,len(doc['settings']['appearance']['objects'])),timeout=45000)
    expected = [o['id'] for o in doc['settings']['appearance']['objects']]
    assert sorted(page.evaluate('AtlasRenderObjects.debug.drawnIds()')) == sorted(expected)
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==before
