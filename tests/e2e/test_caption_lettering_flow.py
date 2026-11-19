"""Curved/path captions survive editing, undo, recipes and bundle export."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from test_cartography_flow import _open_render, reach

from conftest import open_object_panel, open_section
pytestmark=pytest.mark.e2e


def _draw_preview(page):
    page.locator('#btn-render-preview').click()
    # The finished preview selects Export. On a wide screen the sheet itself
    # stays in the large preview beside the controls.
    page.locator('#render-task-view-export').wait_for(state='visible')
    page.locator('#render-preview-img').wait_for(state='visible')


def test_curved_and_path_captions_roundtrip(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('antique')
    open_section(page,'Titles and captions')
    page.locator('#btn-render-add-caption').click()
    def change(label,value):
        # Captions live in the Artwork task; a preview moves the studio to Export.
        field=reach(page,page.get_by_label(label,exact=True));field.fill(value);field.press('Tab')
    change('Caption 1 caption','The <Northern> Isles & Seas')
    change('Caption 1 text size','2')
    change('Caption 1 vertical (%)','35')
    page.get_by_label('Caption 1 path and fine tuning',exact=True).click()
    change('Caption 1 rotation (°)','-20')
    change('Caption 1 curve (°)','120')
    change('Caption 1 letter spacing (em)','0.12')
    page.get_by_label('Caption 1 typeface',exact=True).select_option('italic')
    _draw_preview(page)
    reach(page,'#btn-render-add-caption').click()
    change('Caption 2 caption',"The Old King's Road across the Eastern Marches")
    change('Caption 2 text size','4')
    page.get_by_label('Caption 2 path and fine tuning',exact=True).click()
    # Adding a drawing after the caption exists refreshes its path choices.
    open_object_panel(page)
    page.locator('#render-object-kind').select_option('line')
    page.locator('#btn-object-add').click()
    object_id=page.locator('#render-object-list').input_value()
    page.locator('#render-object-size').fill('35')
    page.locator('#render-object-angle').fill('25')
    page.locator('#render-object-y').fill('65')
    page.locator('#btn-object-apply').click()
    path_select=page.get_by_label('Caption 2 drawing path',exact=True)
    path_select.select_option(object_id)
    page.get_by_role('button',name='Caption 2 use drawing path',exact=True).click()
    assert page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    assert not page.get_by_label('Caption 2 along path (%)',exact=True).is_disabled()
    # Render warnings are read in the Export task; Undo and Redo in the map document disclosure.
    reach(page,page.locator('#render-warnings').get_by_text('Caption 2 shrinks',exact=False))
    reach(page,'#btn-object-undo').click()
    assert not page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    page.locator('#btn-object-redo').click()
    assert page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    change('Caption 2 along path (%)','25')
    page.get_by_role('button',name='Caption 2 reverse path',exact=True).click()
    page.locator('#btn-object-undo').click()
    # Copied geometry survives deleting its source drawing.
    page.locator('#btn-object-delete').click()
    page.locator('#text-input-modal').get_by_role(
        'button', name='Delete object', exact=True).click()
    assert page.locator('#render-object-list option').count()==0
    assert page.get_by_role('button',name='Caption 2 use drawing path',exact=True).is_disabled()
    assert page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    page.get_by_role('button',name='Caption 2 detach path',exact=True).click()
    assert not page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    page.locator('#btn-object-undo').click()
    assert page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    reach(page,'#render-recipe-name').fill('Curved lettering')
    page.locator('#btn-render-save-recipe').click()
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    target=tmp_path/'lettering.json';downloaded.value.save_as(target)
    recipe=json.loads(target.read_text());captions=recipe['settings']['appearance']['page_labels']
    assert captions[0]['curve']==120 and captions[0]['angle']==-20
    assert captions[0]['spacing']==.12 and captions[0]['font']=='italic'
    assert len(captions[1]['path'])==2 and captions[1]['path_offset']==25
    assert captions[1]['path'][0][0]<captions[1]['path'][1][0]
    # An invalid curve import keeps the working captions.
    invalid=json.loads(target.read_text());invalid['settings']['appearance']['page_labels'][0]['curve']=181
    bad=tmp_path/'bad.json';bad.write_text(json.dumps(invalid))
    page.locator('#render-import-recipe').set_input_files(bad)
    page.locator('#render-recipe-status').get_by_text('Recipe was not loaded:',exact=False).wait_for()
    assert page.get_by_label('Caption 1 curve (°)',exact=True).input_value()=='120'
    page.locator('#render-recipe').select_option('physical')
    page.locator('#render-import-recipe').set_input_files(target)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    assert page.locator('#btn-object-undo').is_enabled()
    assert 'apply map recipe' in page.locator('#btn-object-undo').get_attribute('aria-label').lower()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert page.get_by_label('Caption 1 curve (°)',exact=True).input_value()=='120'
    assert page.get_by_label('Caption 2 curve (°)',exact=True).is_disabled()
    page.locator('#render-resolution').select_option('1k')
    _draw_preview(page)
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(path.read_text())
    assert manifest['appearance']['page_labels']==captions
    root=ET.parse(path.parent/manifest['caption_svg']);ns={'s':'http://www.w3.org/2000/svg'}
    assert root.find('.//s:title',ns).text=='The <Northern> Isles & Seas'
    assert len(root.findall('.//s:g[@id]',ns))==2
    assert root.findall('.//s:tspan[@rotate]',ns)
    artifact=Path('out/test-artifacts/lettering')/atlas_page.viewport['name'];artifact.mkdir(parents=True,exist_ok=True)
    # Retain the exported image as an inspectable integration artifact.
    from shutil import copyfile
    composite=path.parent/'composition.png'
    if composite.exists():copyfile(composite,artifact/'composition.png')


def test_contextual_curve_preview_and_recipe_export(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    open_section(page,'Titles and captions')
    page.locator('#btn-render-add-caption').click()
    field=page.get_by_label('Caption 1 caption',exact=True)
    field.fill('مرحبا River 123');field.press('Tab')
    page.get_by_label('Caption 1 path and fine tuning',exact=True).click()
    field=page.get_by_label('Caption 1 curve (°)',exact=True)
    field.fill('95');field.press('Tab')
    assert page.get_by_label('Caption 1 letter spacing (em)',exact=True).is_disabled()
    _draw_preview(page)
    # The preview moved the studio to Export; recipes are in the Look task.
    with page.expect_download() as result:reach(page,'#btn-render-export-recipe').click()
    value=json.loads(Path(result.value.path()).read_text())['settings']['appearance']['page_labels'][0]
    assert value['text']=='مرحبا River 123' and value['curve']==95 and value['spacing']==0
