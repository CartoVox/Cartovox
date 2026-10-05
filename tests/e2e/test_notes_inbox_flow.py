"""A watched phone inbox announces, reviews, saves and undoes real notes."""
import hashlib
import os
from pathlib import Path
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from compendium_helpers import open_compendium_transfers

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_phone_capture_enters_reviewed_vault_flow(atlas_page,tmp_path,theme,monkeypatch):
    from world import notes_inbox
    inbox=tmp_path/'inbox'
    monkeypatch.setattr(notes_inbox,'folder',lambda:inbox)
    page=atlas_page.page;world=atlas_page.server.world_dir
    before=hashlib.sha256((world/'world_data.npz').read_bytes()).hexdigest()
    atlas_page.set_theme(theme);atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier')
    open_compendium_transfers(page);page.locator('#notes-inbox-panel > summary').click()
    expect(page.locator('#notes-inbox-status')).to_contain_text('Create the default inbox')
    page.get_by_role('button',name='Create default inbox',exact=True).click()
    expect(page.locator('#notes-inbox-status')).to_contain_text('0 notes available')
    source=inbox/'Phone.md'
    source.write_text('# Ferry note\n\nMara waits for a ship at dawn.')
    source_bytes=source.read_bytes()
    page.get_by_role('button',name='Check inbox',exact=True).click()
    expect(page.locator('#notes-inbox-status')).to_contain_text('1 note available')
    page.get_by_label('Watch this inbox for the open world',exact=True).check()
    expect(page.locator('#notes-inbox-status')).to_contain_text('Watching every 20 seconds')
    if theme=='dark' and atlas_page.viewport['name']=='desktop':
        (inbox/'Road.txt').write_text('A road beside the northern cliff.')
        expect(page.locator('#notes-inbox-status')).to_contain_text('2 notes available',timeout=25000)
        assert not (world/'codex'/'Notes inbox').exists()
    else:page.get_by_label('Watch this inbox for the open world',exact=True).uncheck()
    page.get_by_role('button',name='Review inbox notes',exact=True).click()
    expect(page.locator('#vault-sync-dialog')).to_be_visible()
    expect(page.locator('#vault-sync-title')).to_contain_text('Bring back Notes inbox')
    expect(page.locator('#vault-sync-items')).to_contain_text('Ferry note')
    target=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e11-browser'))/(theme+'-'+atlas_page.viewport['name'])
    audit(page,target/'review-axe.json');page.screenshot(path=str(target/'review.png'))
    assert not (world/'codex'/'Notes inbox').exists()
    page.locator('#vault-sync-apply').click()
    expect(page.locator('#vault-sync-dialog')).not_to_be_visible()
    expect(page.locator('#vault-sync-status')).to_contain_text('Brought back')
    captured=world/'codex'/'Notes inbox';assert any(p.read_bytes()==source_bytes for p in captured.glob('*.md'))
    assert source.read_bytes()==source_bytes
    page.get_by_role('button',name='Review inbox notes',exact=True).click()
    expect(page.locator('#vault-sync-apply')).to_have_text('Nothing to bring back')
    page.locator('#vault-sync-cancel').click()
    page.get_by_role('button',name='Undo the last vault sync',exact=True).click()
    expect(page.locator('#vault-sync-status')).to_contain_text('undone')
    assert list(captured.glob('*.md'))==[] and source.read_bytes()==source_bytes
    page.get_by_label('Watch this inbox for the open world',exact=True).uncheck()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert hashlib.sha256((world/'world_data.npz').read_bytes()).hexdigest()==before
