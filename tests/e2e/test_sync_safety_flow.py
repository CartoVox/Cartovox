"""The real server refuses contested edits while the Compendium resolves copies."""
import hashlib
import json
import os
from pathlib import Path
import time
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from compendium_helpers import open_compendium_section, open_compendium_transfers

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_contested_edit_session_and_preserved_conflict(atlas_page,tmp_path,theme):
    from world import edit_session
    root=atlas_page.server.world_dir;page=atlas_page.page
    before=hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()
    atlas_page.set_theme(theme);atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier')
    open_compendium_section(page,'lore_import')
    expect(page.locator('#lore-import-status')).to_have_text('Import history refreshed.')
    # A fresh remote marker allows inspection but rejects changes before mutation.
    marker=root/edit_session.FILENAME
    marker.write_text(json.dumps(dict(schema=1,session='remote-test',machine='other-machine',pid=42,updated=time.time())))
    world_id=root.name
    endpoint=f'{atlas_page.server.url.rstrip("/")}/api/worlds/{world_id}'
    auth={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content'), 'Origin':atlas_page.server.url.rstrip('/')}
    original=(root/'world.json').read_bytes()
    response=atlas_page.context.request.patch(endpoint,headers=auth,data={'notes':'must not save'})
    assert response.status==409 and response.json()['reason']=='project_sync_conflict'
    assert (root/'world.json').read_bytes()==original
    read=atlas_page.context.request.post(endpoint+'/lore-import',headers=auth,data={'action':'list'})
    assert read.ok and read.json()['batches']==[]
    # The product never steals a live foreign owner. After its stale marker is
    # reviewed, authoring can own the project again.
    remote=json.loads(marker.read_text());remote['updated']=time.time()-600;marker.write_text(json.dumps(remote))
    open_compendium_transfers(page)
    page.locator('#sync-safety-panel > summary').click()
    expect(page.locator('#sync-safety-status')).to_contain_text('No visible conflict copies')
    page.get_by_role('button',name='Release reviewed stale session',exact=True).click()
    expect(page.locator('#sync-safety-status')).to_contain_text('Session released')
    # Copies added by sync block even this device's next author save.
    own=root/'codex'/'Author page.md';own.parent.mkdir(exist_ok=True);own.write_text('# Current\nThe local edition.')
    incoming=own.with_name('Author page (Mara conflicted copy 2026-10-05).md');incoming.write_text('# Incoming\nThe phone edition.')
    response=atlas_page.context.request.patch(endpoint,headers=auth,data={'notes':'still must not save'})
    assert response.status==409 and (root/'world.json').read_bytes()==original
    page.get_by_role('button',name='Check project sync safety',exact=True).click()
    expect(page.locator('#sync-safety-status')).to_contain_text('1 edition needs review')
    page.get_by_role('button',name='Review codex/'+incoming.name,exact=True).click()
    expect(page.get_by_label('Current edition text')).to_have_value('# Current\nThe local edition.')
    expect(page.get_by_label('Incoming edition text')).to_have_value('# Incoming\nThe phone edition.')
    target=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e09-browser'))/(theme+'-'+atlas_page.viewport['name'])
    audit(page,target/'review-axe.json');page.screenshot(path=str(target/'review.png'))
    page.get_by_role('button',name='Use incoming text; retain both',exact=True).click()
    expect(page.locator('#sync-safety-status')).to_contain_text('Editions retained')
    assert own.read_text()=='# Incoming\nThe phone edition.' and not incoming.exists()
    assert any(path.read_text().startswith('# Current') for path in (root/'.sync-preserved').glob('*/current.md'))
    response=atlas_page.context.request.patch(endpoint,headers=auth,data={'notes':'Reviewed safe edit'})
    assert response.ok and json.loads((root/'world.json').read_text())['notes']=='Reviewed safe edit'
    page.get_by_role('button',name='Check project sync safety',exact=True).click()
    expect(page.get_by_role('button',name='Release this edit session',exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()==before
