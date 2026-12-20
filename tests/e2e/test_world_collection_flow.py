"""Visible collection actions preserve an edited world through archive and restore."""
import json
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark=pytest.mark.e2e


def collection(atlas_page):
    page=atlas_page.page
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('#tab-archive.active').wait_for()
    page.locator('[popovertarget="library-saved"]').click()
    page.locator('#btn-open-collection').click()
    expect(page.locator('#world-collection')).to_have_attribute('open','')
    assert page.locator('#collection-filter').evaluate('el => AtlasUiHints.instance.explanationFor(el).trim()')
    page.locator('#collection-filter').select_option('all')
    page.wait_for_function("document.querySelector('#collection-grid [data-collection-id]')")
    return page,page.locator('#collection-grid .collection-card').first


def test_cards_archive_cancel_restore_favorite_and_share(atlas_page,tmp_path):
    root=atlas_page.server.world_dir
    paths=['codex/author-collection.md','writing/edited-manuscript.json','unknown/edited-file.data']
    for name in paths:
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('Preserve this edited content: '+name)
    cached=root/'.render-cache'/'disposable.bin';cached.parent.mkdir(exist_ok=True);cached.write_bytes(b'x'*1_000_000)
    atlas_page.open_fixture_world()
    expected={name:(root/name).read_bytes() for name in ['world_data.npz','world_lore.json','01_relief.png',*paths]}
    page,card=collection(atlas_page)
    identifier=card.get_attribute('data-collection-id')
    assert card.locator('[data-collection-action="view"]').evaluate(
        'el => AtlasUiHints.instance.explanationFor(el).trim()')
    card.locator('[data-collection-action="view"]').click()
    expect(page.locator('#collection-card-dialog')).to_be_visible()
    expect(page.locator('#collection-card-description')).to_have_count(0)
    expect(page.locator('#collection-card-image')).to_be_visible()
    with page.expect_download() as event:page.locator('#collection-card-share').click()
    assert Path(event.value.path()).read_bytes().startswith(b'\x89PNG')
    viewer_png = Path(event.value.path()).read_bytes()
    page.locator('#collection-card-close').click()
    with page.expect_download() as event:card.locator('[data-collection-action="share"]').click()
    assert Path(event.value.path()).read_bytes() == viewer_png
    card.locator('[data-collection-action="info"]').click()
    card.locator('[data-collection-action="favorite"]').click()
    expect(card.locator('[data-collection-action="favorite"]')).to_have_attribute('aria-pressed','true')
    # The card is redrawn in place; the reader stays on the control they used.
    expect(card.locator('[data-collection-action="favorite"]')).to_be_focused()
    expect(card.locator('.collection-card-body')).to_be_visible()
    expect(card.locator('[data-collection-action="info"]')).to_have_attribute('aria-expanded','true')
    card.locator('[data-collection-action="info"]').click()
    page.locator('#collection-filter').select_option('favorites')
    expect(page.locator('#collection-grid .collection-card')).to_have_count(1)
    # First cancel after the package has been prepared and verified.
    card.locator('[data-collection-action="archive"]').click()
    confirm=page.get_by_role('dialog').filter(has=page.get_by_role('button',name='Back up and remove',exact=True))
    expect(confirm).to_be_visible(timeout=60_000)
    expect(confirm).to_contain_text('comes back when the Trash is emptied')
    confirm.locator('button[data-cancel-text-input]').filter(has_text='Cancel').click()
    expect(page.locator('#collection-status')).to_contain_text('World kept')
    assert root.exists()
    card.locator('[data-collection-action="archive"]').click()
    expect(confirm).to_be_visible(timeout=60_000)
    confirm.get_by_role('button',name='Back up and remove',exact=True).click()
    expect(page.locator('#collection-status')).to_contain_text('World moved to the Trash',timeout=60_000)
    assert not root.exists()
    expect(card.locator('[data-collection-action="restore"]')).to_be_visible()
    page.locator('#collection-filter').select_option('archived')
    page.screenshot(path=str(tmp_path/'archived-collection.png'))
    card.locator('[data-collection-action="info"]').click()
    with page.expect_download() as event:card.locator('[data-collection-action="backup"]').click()
    with zipfile.ZipFile(event.value.path()) as archive:
        assert archive.testzip() is None
        assert all(archive.read('project/'+name)==data for name,data in expected.items())
    card.locator('[data-collection-action="restore"]').click()
    page.wait_for_function("id=>state.activeWorldId===id && state.activeWorldData?.id===id",arg=root.name)
    atlas_page.wait_for_map_ready()
    assert all((root/name).read_bytes()==data for name,data in expected.items())
    assert not cached.exists()
    page,card=collection(atlas_page)
    page.locator('#collection-filter').select_option('all')
    expect(card).to_have_attribute('data-collection-id',identifier)
    expect(card.locator('[data-collection-action="favorite"]')).to_have_attribute('aria-pressed','true')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    card.locator('[data-collection-action="open"]').click()
    atlas_page.wait_for_map_ready()


def test_discover_entry_uses_create_and_seed_typing_opts_out(atlas_page):
    page,_=collection(atlas_page)
    page.locator('#collection-discover-open').click()
    expect(page.locator('#tab-explorer.active')).to_be_visible()
    expect(page.locator('#collection-discover')).to_be_checked()
    expect(page.locator('#collection-discover')).to_be_visible()
    seed=page.locator('#header-seed-input')
    seed.fill('77881')
    expect(page.locator('#collection-discover')).not_to_be_checked()


def test_prepared_backup_after_reload_can_be_downloaded_and_removed(atlas_page):
    page,card=collection(atlas_page)
    identifier=card.get_attribute('data-collection-id')
    # Model a closed tab after preview preparation, before its confirmation.
    response=page.request.post(atlas_page.server.url.rstrip('/')+f'/api/collection/{identifier}/archive',
        headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},
        data={'preview':True})
    assert response.ok
    package=atlas_page.server.world_dir.parent.parent/'world-collection'/identifier/response.json()['card']['archive']['file']
    assert package.exists()
    atlas_page.reload();page,card=collection(atlas_page)
    expect(card.locator('.collection-card-body')).not_to_be_visible()
    card.locator('[data-collection-action="info"]').click()
    expect(card.locator('.collection-card-body')).to_be_visible()
    expect(card).to_contain_text('Prepared backup')
    expect(card).to_contain_text('World kept')
    expect(card).not_to_contain_text('reclaimed')
    with page.expect_download() as event:card.locator('[data-collection-action="backup"]').click()
    with zipfile.ZipFile(event.value.path()) as archive:assert archive.testzip() is None
    card.locator('[data-collection-action="discard"]').click()
    expect(page.locator('#collection-status')).to_contain_text('World kept')
    expect(card.locator('[data-collection-action="discard"]')).to_have_count(0)
    assert not package.exists() and atlas_page.server.world_dir.is_dir()


@pytest.mark.viewports('desktop', reason='The real simulation is exercised once; collection controls run at all three sizes.')
def test_real_discovery_generation_mints_one_card_and_reopening_keeps_it(atlas_page,monkeypatch):
    from world import world_collection
    from conftest import opened_world_id
    # The server picks the seed. The spawned builder draws the edition
    # independently, so check its durable receipt rather than forcing a roll.
    randbelow=world_collection.secrets.randbelow
    monkeypatch.setattr(world_collection.secrets,'randbelow',lambda size:991 if size==2**31 else randbelow(size))
    page,_=collection(atlas_page)
    page.locator('#collection-discover-open').click()
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    with page.expect_response('**/api/generate',timeout=60_000) as started:
        page.get_by_role('button',name='Create Sketch world',exact=True).click()
    request=started.value.request.post_data_json
    assert request['discover_card'] is True and started.value.ok
    started_id=started.value.json()['world_id']
    page.locator('#btn-view-generated-world').wait_for(state='visible',timeout=600_000)
    page.locator('#btn-view-generated-world').click()
    world_id=opened_world_id(page,started_id)
    atlas_page.wait_for_map_ready()
    page,_=collection(atlas_page)
    data=page.evaluate("fetch('/api/collection').then(r=>r.json())")
    [card]=[row for row in data['cards'] if row['world_id']==world_id]
    assert card['seed']==991 and card['origin']=='discovered'
    ticket=world_collection.root()/'tickets'/(card['ticket']+'.json')
    reward=json.loads(ticket.read_text(encoding='utf-8'))['reward']
    before,edition=reward['id'],reward['edition']
    assert edition in dict(world_collection.EDITIONS)
    assert (card['id'],card['edition'])==(before,edition)
    page.locator('#collection-search').fill(card['name'])
    target=page.locator('[data-collection-id="'+before+'"]')
    target.locator('[data-collection-action="info"]').click()
    expect(target.locator('.collection-card-body')).to_contain_text(f'{edition.capitalize()} edition')
    target.locator('[data-collection-action="open"]').click()
    atlas_page.wait_for_map_ready()
    page,_=collection(atlas_page)
    data=page.evaluate("fetch('/api/collection').then(r=>r.json())")
    assert [(row['id'],row['edition']) for row in data['cards']
            if row['world_id']==world_id]==[(before,edition)]
