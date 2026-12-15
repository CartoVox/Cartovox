"""Expanded art library controls, atomic batches and shared SVG image resources."""
import json
import shutil

from PIL import Image
import pytest

from test_art_capacity import art_assets
from test_standalone_scene_flow import navigating, open_scene_sections
from test_map_objects import item

pytestmark = pytest.mark.e2e


def open_scene(atlas_page):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    open_scene_sections(page)
    page.get_by_role('tab', name='Tool', exact=True).click()
    page.locator('summary').filter(has_text='Custom art library').click()
    return page


def test_large_library_filter_cleanup_undo_and_svg_reuse(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    assets = art_assets()
    pack = tmp_path/'large-pack.json'
    pack.write_text(json.dumps({'format': 'cartovox-art-pack', 'version': 1, 'assets': assets}))
    assert pack.stat().st_size > 4*1024*1024
    page.locator('#render-art-import').set_input_files(pack)
    page.locator('#render-art-status').get_by_text('Art pack imported.', exact=False).wait_for()
    assert page.locator('#render-art-list option').count() == 96
    page.locator('#render-art-pack-filter').select_option('Forest')
    assert page.locator('#render-art-list option').count() == 48
    page.locator('#render-art-list').select_option('art-0')
    page.locator('#btn-art-place').click()
    page.locator('#render-art-usage').select_option('used')
    assert page.locator('#render-art-list option').count() == 1
    page.locator('#render-art-name').fill('Renamed stamp')
    page.locator('#btn-art-update').click()
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-art-name').input_value() == 'Stamp 0'
    page.locator('#btn-art-prune').click()
    page.locator('#scene-confirm').get_by_role('button', name='Remove unused', exact=True).click()
    page.wait_for_function("document.querySelector('#render-art-capacity').textContent.startsWith('1 /')")
    page.locator('#btn-object-undo').click()
    page.wait_for_function("document.querySelector('#render-art-capacity').textContent.startsWith('96 /')")
    # A large portable recipe crosses the old 4 MiB import cap and repeats one image 200 times.
    recipe = tmp_path/'large-recipe.json'
    settings = {'base': 'full', 'layers': ['scene', 'objects'], 'appearance': {
        'scene': {'space': 'local', 'canvas': 'square'}, 'assets': assets,
        'objects': [item(id=f'repeat-{i}',kind='art',asset='art-0',x=5+i%20*4,y=5+i//20*8,size=2) for i in range(200)]}}
    recipe.write_text(json.dumps({'format': 'atlas-cartography-recipe', 'version': 1, 'name': 'Capacity check', 'settings': settings}))
    page.locator('#render-import-recipe').set_input_files(recipe)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.', exact=False).wait_for()
    canvas = page.locator('#render-object-canvas')
    assert canvas.locator('defs image').count() == 1
    assert page.evaluate('AtlasRenderObjects.debug.drawnIds()') == [f'repeat-{i}' for i in range(200)]
    # This small scene specifically exercises reuse of a single SVG resource.
    assert canvas.locator('use[href="#editor-art-art-0"]').count() == 200
    # Rasterize the exported SVG and its equivalent with repeated inline
    # images. Reusing resources must preserve pixels, including textures.
    from world import cartography, map_objects, render_studio
    sample = {**settings['appearance'], 'objects': [settings['appearance']['objects'][0],
        item(id='texture',kind='rectangle',texture='art-0',x=50,y=50,size=30,angle=25)]}
    svg = map_objects.svg_document(cartography.clean_appearance(sample,render_studio.LAYER_IDS),256,256)
    result = page.evaluate("""async text => {
      const parsed=new DOMParser().parseFromString(text,'image/svg+xml');
      for(const use of [...parsed.querySelectorAll('use')]){
        const reference=parsed.getElementById(use.getAttribute('href').slice(1));
        const copy=reference.cloneNode(true);copy.removeAttribute('id');
        if(use.hasAttribute('transform'))copy.setAttribute('transform',use.getAttribute('transform'));
        use.replaceWith(copy);
      }
      async function pixels(svg){
        const url=URL.createObjectURL(new Blob([svg],{type:'image/svg+xml'}));
        try{const image=new Image();image.src=url;await image.decode();
          const canvas=document.createElement('canvas');canvas.width=canvas.height=256;
          const context=canvas.getContext('2d');context.drawImage(image,0,0);
          return context.getImageData(0,0,256,256).data;
        }finally{URL.revokeObjectURL(url);}
      }
      const [shared,expanded]=await Promise.all([pixels(text),pixels(new XMLSerializer().serializeToString(parsed))]);
      return {same:shared.every((byte,i)=>byte===expanded[i]),painted:shared.some((byte,i)=>i%4===3&&byte>0)};
    }""", svg)
    assert result == {'same': True, 'painted': True}
    # Record real editor operation times, without imposing a hardware-specific gate.
    timings = page.evaluate("""() => {
      const times=[];
      for(let i=0;i<5;i++){
        document.querySelector('#render-object-x').value=20+i;
        const start=performance.now(); document.querySelector('#btn-object-apply').click();
        times.push(performance.now()-start);
      }
      return times;
    }""")
    (tmp_path/'art-performance.json').write_text(json.dumps({'assets': 96, 'stamps': 200,
        'edit_ms': timings, 'svg_bytes': len(canvas.evaluate('el=>el.outerHTML')),
        'one_png_bytes': len(assets[0]['data'])}, indent=2))
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    scene_folder = next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    assert len(list((scene_folder/'map_documents').glob('art-*'))) == 96
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    page.get_by_role('button', name='Open My scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#render-object-list option').count() == 200
    assert page.locator('#render-art-list option').count() == 96


def test_batch_import_is_atomic_deduplicated_and_undoable(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    files = []
    for i in range(32):
        path=tmp_path/f'tile-{i}.png'; Image.new('RGBA',(16,16),(i*7,50,100,255)).save(path); files.append(path)
    page.locator('#render-art-upload').set_input_files(files)
    page.locator('#render-art-status').get_by_text('Artwork imported: 32 assets', exact=False).wait_for()
    assert page.locator('#render-art-list option').count() == 32
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-art-list option').count() == 0
    page.locator('#btn-object-redo').click()
    assert page.locator('#render-art-list option').count() == 32
    page.locator('#render-art-upload').set_input_files(files)
    page.get_by_text('These images are already in the library.', exact=True).wait_for()
    valid=tmp_path/'new.png'; Image.new('RGBA',(16,16),(250,5,10,255)).save(valid)
    invalid=tmp_path/'broken.png'; invalid.write_bytes(b'not a PNG')
    page.locator('#render-art-upload').set_input_files([valid, invalid])
    page.wait_for_function("!document.querySelector('#render-art-status').textContent.startsWith('Preparing') && document.querySelector('#render-art-upload').value === ''")
    assert page.locator('#render-art-list option').count() == 32


def test_large_images_keep_their_original_beside_the_saved_map(atlas_page, tmp_path):
    import numpy as np
    page = open_scene(atlas_page)
    scene_folder = next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    big = tmp_path/'Painted keep.png'
    yy, xx = np.indices((900, 1500))
    on = (((yy // 3 + xx // 3) % 2) * 255).astype(np.uint8)
    Image.fromarray(np.stack([on, on // 2, 255 - on, np.full_like(on, 255)], axis=-1), 'RGBA').save(big)
    page.locator('#render-art-upload').set_input_files(big)
    page.locator('#render-art-status').get_by_text('Artwork imported: 1 asset', exact=False).wait_for()
    originals = list((scene_folder/'map_documents').glob('original-*.png'))
    assert len(originals) == 1
    with Image.open(originals[0]) as kept:
        assert kept.size == (1500, 1500)
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    snapshots = [json.loads(path.read_text()) for path in (scene_folder/'map_documents').glob('snapshot-*.json')]
    references = [art.get('original') for snap in snapshots for art in snap['appearance']['assets']]
    assert {'file': originals[0].name, 'side': 1500} in references
    # Too large to be artwork: refused with the reason, nothing added.
    huge = tmp_path/'huge.png'
    Image.new('RGBA', (16385, 8), (10, 10, 10, 255)).save(huge)
    page.locator('#render-art-upload').set_input_files(huge)
    page.locator('#render-art-status').get_by_text('16,385 × 8 pixels', exact=False).wait_for()
    assert page.locator('#render-art-list option').count() == 1
    expected = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
