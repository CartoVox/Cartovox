"""Author, preserve and export independently editable map decorations."""
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from playwright.sync_api import expect

from scene_ink import ink_point
from test_cartography_flow import _open_render

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e


def _task(page,name):
    """Select a Render Studio task: 0.9.8 sorts its sections into Look, Layers, Artwork and Export."""
    page.get_by_role('tab',name=name,exact=True).click()


def test_object_editing_roundtrip_and_vector_export(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    # Undo, Redo and Save are outside the disclosure. Leave room for the canvas.
    page.get_by_role('tab', name='Artwork', exact=True).click()
    open_object_panel(page)
    width = page.locator('#render-object-canvas').bounding_box()['width']
    page.locator('#btn-object-zoom-in').click()
    assert page.locator('#render-object-zoom').input_value() == '2'
    assert page.locator('#render-object-canvas').bounding_box()['width'] == pytest.approx(width * 2, abs=2)
    page.locator('#btn-object-zoom-fit').click()
    assert page.locator('#render-object-zoom').input_value() == '1'
    page.locator('#btn-object-background').click()
    page.locator('#render-object-bg-status').get_by_text('Background loaded.',exact=False).wait_for()
    page.locator('#render-object-kind').select_option('castle')
    page.locator('#render-object-mode').select_option('place')
    canvas=page.locator('#render-object-canvas')
    box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*.4,'y':box['height']*.4})
    assert page.locator('#render-object-list option').count()==1
    assert abs(float(page.locator('#render-object-x').input_value())-40)<1
    page.locator('#render-object-name').fill('Keep <North> & South')
    page.locator('#render-object-size').fill('5')
    page.locator('#render-object-angle').fill('30')
    page.locator('#render-object-opacity').fill('0.65')
    page.locator('#btn-object-apply').click()
    page.locator('#btn-object-copy').click()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==1
    page.locator('#btn-object-redo').click()
    assert page.locator('#render-object-list option').count()==2
    selected=page.locator('#render-object-list').input_value()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    assert page.locator('#btn-object-delete').is_disabled()
    assert page.locator('#render-object-x').is_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    page.locator('#render-object-mode').select_option('select')
    x,y=ink_point(page,selected)
    page.mouse.move(x,y)
    page.mouse.down()
    page.mouse.move(x+20,y+10,steps=4)
    page.mouse.up()
    assert float(page.locator('#render-object-x').input_value())>43
    page.locator('#btn-object-down').click()
    assert page.locator('#render-object-list option').last.get_attribute('value')==selected
    page.locator('#render-object-visible').uncheck()
    page.locator('#btn-object-apply').click()
    assert selected not in page.evaluate('AtlasRenderObjects.debug.drawnIds()')
    page.locator('#btn-object-undo').click()
    assert selected in page.evaluate('AtlasRenderObjects.debug.drawnIds()')
    page.get_by_role('tab', name='Look', exact=True).click()
    page.locator('#render-recipe-name').fill('Castles and coast')
    page.locator('#btn-render-save-recipe').click()
    with page.expect_download() as download:
        page.locator('#btn-render-export-recipe').click()
    target=tmp_path/'objects.json'
    download.value.save_as(target)
    recipe=json.loads(target.read_text())
    objects=recipe['settings']['appearance']['objects']
    assert len(objects)==2
    assert objects[0]['id']==selected
    assert objects[0]['angle']==30 and objects[0]['opacity']==.65
    reveal(page, '#btn-map-document-save')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page=_open_render(atlas_page)
    assert page.locator('#render-object-list option').count()==2
    page.locator('#render-recipe').select_option('physical')
    assert page.locator('#render-object-list option').count()==0
    page.locator('#render-import-recipe').set_input_files(target)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    page.get_by_role('tab', name='Export', exact=True).click()
    page.locator('#render-preview-img').wait_for(state='visible')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    manifests=list((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'))
    path=max(manifests,key=lambda p:p.stat().st_mtime)
    manifest=json.loads(path.read_text())
    assert manifest['appearance']['objects']==objects
    svg=ET.parse(path.parent/manifest['object_svg'])
    assert len(svg.findall('.//{http://www.w3.org/2000/svg}g[@id]'))==2
    # Capture the actual interactive editor at each supported viewport.
    if not page.locator('#render-studio').evaluate('panel => panel.open'):
        atlas_page.open_world_tool('#btn-open-render')
    page.get_by_role('tab', name='Artwork', exact=True).click()
    if not canvas.is_visible():
        open_object_panel(page)
    captures = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts'))
    artifact = captures / 'map-objects' / atlas_page.viewport['name']
    artifact.mkdir(parents=True, exist_ok=True)
    page.locator('.render-object-editor').screenshot(path=str(artifact/'editor.png'))


def test_custom_art_drawings_grouping_and_scene_roundtrip(atlas_page,tmp_path):
    from PIL import Image, ImageDraw
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    page.locator('summary').filter(has_text='Custom art library').click()
    art=tmp_path/'My crest.png'
    image=Image.new('RGBA',(100,60))
    ImageDraw.Draw(image).polygon([(5,5),(95,5),(50,55)],fill='#e17428')
    image.save(art)
    page.locator('#render-art-upload').set_input_files(art)
    page.locator('#render-art-status').get_by_text('Artwork imported',exact=False).wait_for()
    page.locator('#render-art-pack').fill('Autumn')
    page.locator('#render-art-tags').fill('crest, orange')
    page.locator('#btn-art-update').click()
    page.locator('#render-art-search').fill('autumn')
    assert page.locator('#render-art-list option').count()==1
    with page.expect_download() as downloaded:
        page.locator('#btn-art-export').click()
    art_pack=tmp_path/'pack.json';downloaded.value.save_as(art_pack)
    page.locator('#render-art-import').set_input_files(art_pack)
    page.locator('#render-art-status').get_by_text('Art pack imported.',exact=False).wait_for()
    assert page.locator('#render-art-list option').count()==1
    page.locator('#btn-art-place').click()
    first=page.locator('#render-object-list').input_value()
    assert first in page.evaluate('AtlasRenderObjects.debug.drawnIds()')
    assert page.locator('#render-object-canvas use[href^="#editor-art-"]').count()==1
    assert page.locator('#render-object-canvas defs image').count()==1
    page.locator('#render-object-shadow').fill('0.6')
    page.locator('#render-object-shadow_blur').fill('6')
    page.locator('#btn-object-apply').click()
    page.locator('#btn-object-copy').click()
    second=page.locator('#render-object-list').input_value()
    page.locator('#render-object-multi').check()
    page.locator('#render-object-list').select_option(first)
    reveal(page,'#btn-object-group');page.locator('#btn-object-group').click()
    page.locator('#render-object-multi').uncheck()
    assert page.locator('#render-object-list option').filter(has_text='[group]').count()==2
    page.locator('#render-selection-scale').fill('1.2')
    page.locator('#render-selection-angle').fill('30')
    page.locator('#btn-selection-transform').click()
    assert float(page.locator('#render-object-size').input_value())==9.6
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    assert page.locator('#btn-object-delete').is_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    page.locator('#btn-object-copy').click()
    assert page.locator('#render-object-list option').count()==4
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==2
    canvas=page.locator('#render-object-canvas')
    page.locator('#render-object-mode').select_option('polygon')
    def click_point(x,y):
        canvas.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
        box=canvas.bounding_box()
        canvas.click(position={'x':box['width']*x,'y':box['height']*y})
    for x,y in [(0.18,.25),(.35,.2),(.32,.7),(.15,.6)]:click_point(x,y)
    page.locator('#btn-object-finish').click()
    polygon=page.locator('#render-object-list').input_value()
    page.locator('#render-object-texture').select_option(index=1)
    page.locator('#render-object-dash').select_option('dashed')
    page.locator('#render-object-join').select_option('miter')
    page.locator('#render-object-cap').select_option('square')
    page.locator('#btn-object-apply').click()
    # The preview strokes the outline with the corners and ends chosen.
    assert canvas.locator('polygon[stroke-linejoin="miter"]').count() >= 1
    page.locator('#render-object-mode').select_option('vertices')
    assert canvas.locator('[data-vertex]').count()==4
    canvas.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    handle=canvas.locator('[data-vertex="1"]');box=handle.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.down();page.mouse.move(box['x']+box['width']/2-8,box['y']+box['height']/2+8,steps=3);page.mouse.up()
    page.locator('#render-object-mode').select_option('brush')
    canvas.scroll_into_view_if_needed()
    # Same hit path as the polygon clicks above. A viewport mouse point taken
    # from the sheet's box missed the canvas on WebKit at 960×640, so the
    # stroke never started. The canvas locator's own hit does.
    box=canvas.bounding_box()
    assert box and box['width']>8 and box['height']>8, box
    canvas.drag_to(canvas,
                   source_position={'x':box['width']*.35,'y':box['height']*.45},
                   target_position={'x':box['width']*.7,'y':box['height']*.62})
    assert page.locator('#render-object-list option').count()==4
    page.locator('#render-object-zoom').select_option('2')
    assert canvas.evaluate('el=>el.clientWidth>el.parentElement.clientWidth*1.8')
    page.locator('#render-object-zoom').select_option('1')
    page.locator('summary').filter(has_text='Scenes and encounter layouts').click()
    page.locator('#render-scene-template').select_option('hall')
    page.locator('#btn-scene-create').click()
    assert page.locator('#render-object-list option').count()>10
    # Line of sight: the keep's walls shade what cannot be seen from a point.
    page.locator('#render-object-mode').select_option('sight')
    click_point(.5,.5)
    assert canvas.locator('[data-sight-shade]').count()==1
    page.locator('#render-drawing-status').filter(has_text='of the scene is in view').wait_for()
    page.locator('#render-object-mode').select_option('select')
    assert canvas.locator('[data-sight-shade]').count()==0
    # Floors: a floor above is a new layer, shown at once, the ground faint under it.
    page.locator('#btn-floor-add').click()
    assert page.locator('#render-scene-level').input_value()=='1'
    assert canvas.locator('[data-floor-below]').count()==1
    page.locator('#render-scene-level').select_option('0')
    assert canvas.locator('[data-floor-below]').count()==0
    assert page.locator('#render-scene-level option').count()==2
    page.locator('#render-scene-grid').select_option('hex')
    page.locator('#render-scene-columns').fill('20')
    page.locator('#render-scene-cell_size').fill('10')
    page.locator('#render-scene-unit').select_option('m')
    page.locator('#btn-scene-apply').click()
    page.locator('#render-scene-status').get_by_text('20 columns · 10 m',exact=False).wait_for()
    # Recipes are part of the map's look.
    _task(page,'Look')
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    target=tmp_path/'scene.json';downloaded.value.save_as(target)
    recipe=json.loads(target.read_text())
    appearance=recipe['settings']['appearance']
    assert len(appearance['assets'])==1
    assert appearance['assets'][0]['pack']=='Autumn'
    assert appearance['assets'][0]['data'].startswith('data:image/png;base64,')
    named={obj['id']:obj for obj in appearance['objects']}
    assert named[first]['group']==named[second]['group']!=''
    assert named[first]['shadow']==.6
    assert named[polygon]['texture']==appearance['assets'][0]['id']
    assert (named[polygon]['join'], named[polygon]['cap']) == ('miter', 'square')
    assert named[polygon]['points'][1]!=[1,-1]
    assert any(obj['kind']=='path' and len(obj['points'])>=2 for obj in named.values())
    # A plausible PNG header with a corrupt compressed stream must not replace
    # a working composition, even before the backend preview validates it.
    import base64
    corrupt=json.loads(target.read_text())
    data=bytearray(base64.b64decode(corrupt['settings']['appearance']['assets'][0]['data'].split(',')[1]))
    offset=data.index(b'IDAT')+4
    data[offset]^=255
    corrupt['settings']['appearance']['assets'][0]['data']='data:image/png;base64,'+base64.b64encode(data).decode()
    broken=tmp_path/'broken.json';broken.write_text(json.dumps(corrupt))
    page.locator('#render-import-recipe').set_input_files(broken)
    page.locator('#render-recipe-status').get_by_text('Recipe was not loaded:',exact=False).wait_for()
    assert page.locator('#render-object-list option').count()==len(named)
    page.locator('#render-recipe').select_option('physical')
    page.locator('#render-import-recipe').set_input_files(target)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert page.locator('#render-object-list option').count()==len(named)
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    _task(page,'Export')
    page.locator('#render-preview-img').wait_for(state='visible')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(path.read_text())
    assert manifest['appearance']['assets']==appearance['assets']
    assert manifest['appearance']['objects']==appearance['objects']
    assert manifest['appearance']['scene']['grid']=='hex'
    assert not list(path.parent.rglob('*.pgw'))
    root=ET.parse(path.parent/'objects.svg')
    assert len(root.findall('.//{http://www.w3.org/2000/svg}image'))==1
    assert len(root.findall('.//{http://www.w3.org/2000/svg}use'))==3


def test_keyboard_edits_the_decoration_canvas(atlas_page):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    page.locator('#render-object-kind').select_option('tree')
    page.locator('#btn-object-add').click()
    page.locator('#btn-object-add').click()
    assert page.locator('#render-object-list option').count()==2
    canvas=page.locator('#render-object-canvas')
    assert canvas.get_attribute('tabindex')=='0'
    canvas.focus()
    # Arrow keys nudge the selection; Shift takes larger steps. Both are undoable.
    page.keyboard.press('ArrowRight')
    assert abs(float(page.locator('#render-object-x').input_value())-50.5)<.01
    page.keyboard.press('Shift+ArrowDown')
    assert abs(float(page.locator('#render-object-y').input_value())-52)<.01
    page.locator('#btn-object-undo').click()
    assert abs(float(page.locator('#render-object-y').input_value())-50)<.01
    # The canvas owns Escape while it has something to let go: Escape with
    # nothing being drawn lets the selection go, and Render Studio stays.
    canvas.focus()
    page.keyboard.press('Escape')
    assert '0 selected' in page.locator('#render-object-count').inner_text()
    expect(page.locator('#render-studio')).to_be_visible()
    page.keyboard.press('Delete')
    assert page.locator('#render-object-list option').count()==2
    # Chosen again, Delete removes it.
    page.locator('#render-object-list').select_option(page.locator('#render-object-list option').first.get_attribute('value'))
    canvas.focus()
    page.keyboard.press('Delete')
    assert page.locator('#render-object-list option').count()==1
    # A locked object ignores the keyboard.
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    canvas.focus()
    page.keyboard.press('Delete')
    assert page.locator('#render-object-list option').count()==1
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    # A path drawn by clicks is finished with Enter and cancelled with Escape.
    page.locator('#render-object-mode').select_option('path')
    box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*.2,'y':box['height']*.3})
    canvas.click(position={'x':box['width']*.5,'y':box['height']*.6})
    canvas.click(position={'x':box['width']*.7,'y':box['height']*.4})
    page.keyboard.press('Backspace')
    page.keyboard.press('Enter')
    assert page.locator('#render-object-list option').count()==2
    assert '2 anchors' in page.locator('#render-curve-status').text_content()
    canvas.click(position={'x':box['width']*.2,'y':box['height']*.7})
    page.keyboard.press('Escape')
    page.keyboard.press('Enter')
    assert page.locator('#render-object-list option').count()==2
    # Then Escape lets the selection go, and only an Escape with nothing
    # left to let go puts Render Studio away, on every screen.
    canvas.focus()
    page.keyboard.press('Escape')
    expect(page.locator('#render-object-count')).to_contain_text('0 selected')
    expect(page.locator('#render-studio')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#render-studio')).to_be_hidden()


def test_a_vertex_lands_on_another_shapes_vertex_and_a_caption_sits_above_artwork(atlas_page):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    canvas=page.locator('#render-object-canvas')
    # Centre the canvas's frame, as the studio does: macOS WebKit measures the
    # <svg> taller than it is and scrolls it out of its panel.
    frame=page.locator('#render-object-viewport')
    def centre():
        frame.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    def at(x,y):
        centre()
        box=canvas.bounding_box();px,py=box['x']+box['width']*x,box['y']+box['height']*y
        assert page.evaluate("([x,y]) => !!document.elementFromPoint(x,y)?.closest('#render-object-canvas')",[px,py]),(x,y,box)
        return px,py
    page.locator('#render-object-mode').select_option('polygon')
    # Keep both ends of the snap drag clear of the dock's sticky tabs.
    for shape in ([(.15,.38),(.3,.38),(.3,.52)],[(.5,.5),(.65,.5),(.65,.64)]):
        for x,y in shape:
            px,py=at(x,y);page.mouse.click(px,py)
        page.locator('#btn-object-finish').click()
    second=page.locator('#render-object-list').input_value()
    first=page.locator('#render-object-list option').first.get_attribute('value')
    def vertex(index):
        # The handle's centre in sheet units: its own frame, through the screen, back to the sheet.
        return canvas.locator(f'[data-vertex="{index}"]').evaluate(
            "el => { const svg = el.ownerSVGElement, p = svg.createSVGPoint();"
            " p.x = +el.getAttribute('cx'); p.y = +el.getAttribute('cy');"
            " const s = p.matrixTransform(el.getScreenCTM()).matrixTransform(svg.getScreenCTM().inverse());"
            " return [s.x, s.y]; }")
    def screen(x,y):
        return canvas.evaluate(
            "(el, [x, y]) => { const p = el.createSVGPoint(); p.x = x; p.y = y;"
            " const s = p.matrixTransform(el.getScreenCTM()); return [s.x, s.y]; }",[x,y])
    page.locator('#render-object-mode').select_option('vertices')
    page.locator('#render-object-list').select_option(first)
    target=vertex(1)
    page.locator('#render-object-list').select_option(second)
    reveal(page,'#render-object-art-snap')
    if not page.locator('#render-object-art-snap').is_checked():page.locator('#render-object-art-snap').check()
    handle=canvas.locator('[data-vertex="0"]');centre()
    box=handle.bounding_box();page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.down()
    tx,ty=screen(target[0]+3,target[1]+2)
    page.mouse.move(tx,ty,steps=6)
    assert 'On another vertex' in page.locator('#render-art-snap-status').inner_text()
    page.mouse.up()
    moved=vertex(0)
    assert abs(moved[0]-target[0])<0.05 and abs(moved[1]-target[1])<0.05, (moved,target)
    # A caption placed above the first shape, from the caption row.
    page.locator('summary').filter(has_text='Titles and captions').click()
    page.locator('#btn-render-add-caption').click()
    page.locator('[data-caption-align-object="0"]').select_option(first)
    page.locator('[data-caption-align-placement="0"]').select_option('above')
    page.locator('[data-caption-align="0"]').click()
    x=float(page.locator('input[data-caption-index="0"][data-caption-key="x"]').input_value())
    y=float(page.locator('input[data-caption-index="0"][data-caption-key="y"]').input_value())
    page.locator('#render-object-list').select_option(first)
    ox=float(page.locator('#render-object-x').input_value());oy=float(page.locator('#render-object-y').input_value())
    # Centred across the artwork and above it.
    assert abs(x-ox)<6 and y<oy-3, (x,y,ox,oy)
    # Right of it: the plan measures the caption, which then clears the art.
    page.locator('[data-caption-align-object="0"]').select_option(first)
    page.locator('[data-caption-align-placement="0"]').select_option('right')
    page.locator('[data-caption-align="0"]').click()
    page.wait_for_function("() => { const y = Number(document.querySelector('input[data-caption-index=\"0\"][data-caption-key=\"y\"]').value);"
                           f" return Math.abs(y - {oy}) < 6; }}")
    rx=float(page.locator('input[data-caption-index="0"][data-caption-key="x"]').input_value())
    assert rx>ox+3, (rx,ox)
