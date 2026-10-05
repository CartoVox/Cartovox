"""All four provider exports use one review/merge/recovery workflow."""
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile
from PIL import Image
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from compendium_helpers import open_compendium_section

pytestmark=pytest.mark.e2e


def archive(path,kind):
    image=io.BytesIO();Image.new('RGB',(40,24),'navy').save(image,'PNG')
    if kind=='world-anvil':
        files={'Westreach.json':json.dumps({'title':'Westreach','content':'The imported harbour council.','id':'reach'}),'Westreach.html':'<h1>Westreach</h1>Alternate'}
    elif kind=='kanka':
        files={'organisations/Westreach_1.json':json.dumps({'name':'Westreach','entry':'<p>The imported harbour council.</p>','entity':{'id':1,'is_private':True}}),'info.json':'{}'}
    elif kind=='legendkeeper':
        files={'Lore/Westreach.md':'# Westreach\nThe imported harbour council.\n[Watch](Watch.md) ![map](../map.png)','Lore/Watch.md':'# Watch\nThe guards.','map.png':image.getvalue()}
    else:
        from world.writing_interchange import _combined_docx
        files={'Westreach.docx':_combined_docx([{'title':'Westreach','markdown':'The imported harbour council.'}])}
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        for name,body in files.items():z.writestr(name,body)


@pytest.mark.parametrize('theme',['dark','light'])
def test_provider_review_merge_download_and_recovery(atlas_page,tmp_path,theme):
    page=atlas_page.page;root=atlas_page.server.world_dir
    before=hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()
    atlas_page.set_theme(theme);atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier')
    open_compendium_section(page,'lore_import')
    expect(page.locator('#lore-import-status')).to_have_text('Import history refreshed.')
    for provider in ('world-anvil','kanka','legendkeeper','campfire'):
        page.get_by_label('Lore source tool').select_option(provider)
        file=tmp_path/(provider+'.zip');archive(file,provider)
        page.get_by_label('Choose lore files').set_input_files(file)
        expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
        report_path=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e08-browser'))/(theme+'-'+atlas_page.viewport['name'])/provider
        if provider=='legendkeeper':
            audit(page,report_path/'review-axe.json')
            page.screenshot(path=str(report_path/'review.png'))
        page.get_by_role('button',name='Import selected lore pages',exact=True).click()
        expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
        with page.expect_download() as dl:page.get_by_role('button',name='Download source '+file.name,exact=True).click()
        downloaded=tmp_path/(provider+'-original.zip');dl.value.save_as(downloaded)
        assert downloaded.read_bytes()==file.read_bytes()
        page.get_by_role('button',name='Read Westreach',exact=True).click()
        expect(page.locator('#lore-import-page')).to_contain_text('imported harbour council')
        page.get_by_role('button',name='Find it in the world',exact=True).click()
        page.locator('[data-merge-entity="realms:C1"]').click()
        expect(page.locator('#lore-import-status')).to_contain_text('Merged with Westreach')
        page.get_by_role('button',name='Undo merge',exact=True).click()
        expect(page.locator('#lore-import-status')).to_contain_text('Merge undone')
        if provider=='legendkeeper':
            expect(page.locator('#lore-import-page img')).to_be_visible()
            audit(page,report_path/'imported-axe.json')
        page.locator('article').filter(has=page.locator('strong',has_text=file.name)).get_by_role('button',name='Move lore batch to trash',exact=True).click()
        expect(page.locator('#lore-import-status')).to_contain_text('moved to trash')
        page.get_by_role('button',name='Restore lore batch',exact=True).click()
        expect(page.locator('#lore-import-status')).to_contain_text('restored')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()==before
