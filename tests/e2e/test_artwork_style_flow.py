"""Preview, selective application and recovery through real editor workflows."""
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup,pending_preview_save
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def start(atlas_page,tmp_path,locked=False):
    values=[item(id='source',name='Source style',kind='rectangle',x=20,y=20,size=8,fill='#aa3311',stroke='#223344',width=3,dash='dashed',cap='square',join='bevel',opacity=.4,shadow=.7,shadow_blur=1,shadow_x=1,shadow_y=2,shadow_color='#123456',blend='erase'),item(id='a',name='Target one',kind='rectangle',x=40,y=45,size=8,group='room',group_names=['Dining room'],texture='art-1',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=.5)]),item(id='b',name='Target two',kind='art',asset='art-1',x=60,y=50,size=6,group='room',group_names=['Dining room'],locked=locked)]
    page,_=setup(atlas_page,tmp_path,values,'square')
    (reveal(page,'#btn-style-copy') or page.get_by_role('button',name='Copy active object style',exact=True).click())
    reveal(page,'#render-object-list')
    page.locator('#render-object-list').select_option('a')
    return page,values


def preview(page):(reveal(page,'#btn-style-preview') or page.get_by_role('button',name='Preview style on selection',exact=True).click())
def apply(page):(reveal(page,'#btn-style-apply') or page.get_by_role('button',name='Apply style to selection',exact=True).click())
def status(page,text):expect(page.locator('#render-style-status')).to_contain_text(text)


def test_preview_apply_undo_save_backup_reload(atlas_page,tmp_path):
    page,original=start(atlas_page,tmp_path)
    assert not page.locator('#render-style-blend').is_checked()
    preview(page)
    expect(page.locator('#render-style-preview-status')).to_contain_text('2 of 2')
    assert page.locator('[data-transform-handle]').count()==0
    expect(page.locator('[data-object-id=a] > g').first).to_have_attribute('opacity','0.4')
    expect(page.locator('[data-object-id=a] polygon').first).to_have_attribute('fill','url(#object-texture-a)')
    assert read_recipe(page,tmp_path,'preview.json')['objects']==original
    apply(page);status(page,'Style applied to 2 objects')
    applied=read_recipe(page,tmp_path,'applied.json')
    fields=['fill','stroke','width','dash','cap','join','opacity','blur','shadow','shadow_blur','shadow_x','shadow_y','shadow_color']
    assert applied['objects'][0]==original[0]
    for before,after in zip(original[1:],applied['objects'][1:]):
        assert after=={**before,**{key:original[0][key] for key in fields}}
    page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo.json')['objects']==original
    page.locator('#btn-object-redo').click()
    assert read_recipe(page,tmp_path,'redo.json')==applied
    preview(page);status(page,'already have these style values')
    expect(page.locator('#render-style-preview-controls')).to_be_hidden()
    # A no-op preview creates no extra history entry.
    page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'no-op.json')['objects']==original
    page.locator('#btn-object-redo').click()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'styles.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'restored.json')==applied
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===3")
    assert read_recipe(page,tmp_path,'reloaded.json')==applied
    expect(page.locator('#render-style-source')).to_contain_text('No style copied yet')


def test_property_scope_cancel_and_preview_stays_unsaved(atlas_page,tmp_path):
    page,original=start(atlas_page,tmp_path)
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    from world import map_documents as docs
    folder=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    reveal(page,'#render-style-colors')
    for key in ['colors','lines','effects']:page.locator('#render-style-'+key).uncheck()
    with pending_preview_save(page) as finish:
        before=docs.read_document(folder,'composition')
        preview(page)
        finish()
        assert docs.read_document(folder,'composition')==before
    page.keyboard.press('Escape');status(page,'preview cancelled')
    expect(page.locator('[data-object-id=a] > g').first).to_have_attribute('opacity','1')
    assert read_recipe(page,tmp_path,'cancel.json')['objects']==original
    preview(page);page.locator('#render-style-blend').check()
    expect(page.locator('#render-style-preview-controls')).to_be_hidden()
    preview(page);apply(page)
    applied=read_recipe(page,tmp_path,'scoped.json')['objects']
    assert applied==[original[0]]+[{**obj,'opacity':.4,'blend':'erase'} for obj in original[1:]]
    page.locator('#btn-object-undo').click()
    preview(page);reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('source')
    expect(page.locator('#render-style-preview-controls')).to_be_hidden()
    assert read_recipe(page,tmp_path,'selection.json')['objects']==original
    (reveal(page,'#btn-style-clear') or page.get_by_role('button',name='Clear copied style',exact=True).click())
    expect(page.get_by_role('button',name='Preview style on selection',exact=True)).to_be_disabled()


def test_locked_group_and_hidden_layer_cannot_paste(atlas_page,tmp_path):
    page,original=start(atlas_page,tmp_path,locked=True)
    expect(page.locator('#btn-style-preview')).to_be_disabled()
    status(page,'visible, unlocked')
    page.locator('#render-object-list').select_option('source')
    reveal(page,'#render-style-opacity')
    page.locator('#render-style-opacity').uncheck()
    reveal(page,'#render-layer-visible');page.locator('#render-layer-visible').uncheck()
    expect(page.locator('#btn-style-preview')).to_be_disabled()
    page.locator('#render-layer-visible').check()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check()
    expect(page.locator('#btn-style-preview')).to_be_disabled()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    reveal(page,'#render-style-colors')
    for key in ['colors','lines','effects']:page.locator('#render-style-'+key).uncheck()
    expect(page.locator('#btn-style-preview')).to_be_disabled()
    assert read_recipe(page,tmp_path)['objects']==original


def test_a_saved_style_survives_a_reload_and_restyles_through_the_same_preview(atlas_page,tmp_path):
    page,original=start(atlas_page,tmp_path)
    reveal(page,'#style-library-panel')
    page.locator('#style-library-panel').evaluate("panel=>{panel.open=true;panel.dispatchEvent(new Event('toggle'));}")
    expect(page.locator('#style-library-status')).to_contain_text(' / 500 saved styles')
    library=atlas_page.server.data_root/'style-library'
    before=set(library.glob('style_*.json'))
    page.locator('#style-library-save-name').fill('Dashed rust')
    page.locator('#style-library-save-tags').fill('rooms')
    page.locator('#btn-style-library-save').click()
    expect(page.locator('#style-library-status')).to_contain_text('Saved “Dashed rust”')
    expect(page.locator('#style-library-list option:checked')).to_have_text('Dashed rust · rooms')
    expect(page.locator('#style-library-info')).to_contain_text('Ink #223344, fill #aa3311, 3 px dashed line, 40% opacity')
    # Saving changed no artwork, and wrote exactly one library file.
    assert read_recipe(page,tmp_path,'saved-style.json')['objects']==original
    added=set(library.glob('style_*.json'))-before
    assert len(added)==1
    identifier=next(iter(added)).stem

    # The library outlives the editor: reopen the scene, and the copied style is gone
    # but the saved one is still there to use.
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===3")
    expect(page.locator('#render-style-source')).to_contain_text('No style copied yet')
    reveal(page,'#style-library-panel')
    page.locator('#style-library-panel').evaluate("panel=>{panel.open=true;panel.dispatchEvent(new Event('toggle'));}")
    page.locator('#style-library-list').select_option(identifier)
    page.locator('#btn-style-library-use').click()
    expect(page.locator('#render-style-source')).to_contain_text('Using saved style Dashed rust')
    reveal(page,'#render-object-list')
    page.locator('#render-object-list').select_option('a')
    preview(page)
    expect(page.locator('#render-style-preview-status')).to_contain_text('2 of 2')
    apply(page);status(page,'Style applied to 2 objects')
    applied=read_recipe(page,tmp_path,'applied-saved.json')
    fields=['fill','stroke','width','dash','cap','join','opacity','blur','shadow','shadow_blur','shadow_x','shadow_y','shadow_color']
    for before,after in zip(original[1:],applied['objects'][1:]):
        assert after=={**before,**{key:original[0][key] for key in fields}}
    # One Undo, like any other paste.
    page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undone-saved.json')['objects']==original
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
