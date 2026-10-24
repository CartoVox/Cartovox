"""One exported structure carries source artwork through both import doors."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil

from PIL import Image
import pytest

from test_art_capacity_flow import open_scene
from test_artwork_originals_travel_flow import large_art, new_scene, scene_folder
from test_structure_library_flow import open_library
from test_map_structures_flow import open_structures, read_recipe
from conftest import reveal

pytestmark = pytest.mark.e2e


def test_single_structure_originals_export_direct_load_and_clean_library_import(atlas_page, tmp_path):
    library = atlas_page.server.data_root / 'structure-library'
    shutil.rmtree(library, ignore_errors=True)
    page = open_scene(atlas_page)
    page.locator('#render-art-upload').set_input_files(large_art(tmp_path))
    page.locator('#render-art-status').get_by_text('Artwork imported', exact=False).wait_for()
    reveal(page, '#btn-art-place'); page.locator('#btn-art-place').click()
    assert page.locator('#render-object-list option').count() == 1
    open_library(page)
    page.locator('#render-structure-name').fill('Portable etched tower')
    page.locator('#structure-library-save-tags').fill('etched, portable')
    page.locator('#btn-library-save-selection').click()
    page.locator('#structure-library-status').get_by_text('Saved Portable etched tower', exact=False).wait_for()
    entry = next(library.glob('structure_*'))
    source = next(entry.glob('original-*.png'))
    original = source.read_bytes(); digest = hashlib.sha256(original).hexdigest()
    assert source.name == f'original-{digest}.png'
    with page.expect_download() as download:
        page.locator('#btn-library-export').click()
    file = tmp_path / 'single.structure-library.json'; download.value.save_as(file)
    portable = json.loads(file.read_text())
    assert portable['format'] == 'cartovox-structure-library' and len(portable['entries']) == 1
    assert portable['entries'][0]['tags'] == 'etched, portable'
    assert base64.b64decode(portable['entries'][0]['originals'][source.name].split(',', 1)[1]) == original
    # The map's own Export structure carries the original as well.
    open_structures(page)
    with page.expect_download() as download:
        page.locator('#btn-structure-export').click()
    from_map = json.loads(Path(download.value.path()).read_text())
    assert from_map['format'] == 'cartovox-structure-library' and len(from_map['entries']) == 1
    assert base64.b64decode(from_map['entries'][0]['originals'][source.name].split(',', 1)[1]) == original
    open_library(page)

    new_scene(page, 'Direct structure destination')
    destination = scene_folder(atlas_page, 'Direct structure destination')
    assert not list((destination / 'map_documents').glob('original-*.png'))
    open_structures(page)
    page.locator('#render-structure-import').set_input_files(file)
    page.locator('#render-structure-status').get_by_text('Portable etched tower', exact=False).wait_for()
    assert (destination / 'map_documents' / source.name).read_bytes() == original
    assert len(list(library.glob('structure_*'))) == 1  # direct load adds no library entry
    reveal(page, '#btn-structure-center'); page.locator('#btn-structure-center').click()
    placed = read_recipe(page, tmp_path, 'direct-placement.json')
    assert len(placed['objects']) == 1 and placed['assets'][0]['original']['file'] == source.name
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")

    # A corrupt source is refused before adoption or replacement of the loaded piece.
    damaged = json.loads(file.read_text())
    replacement = io.BytesIO(); Image.new('RGBA', (1024, 1024), 'red').save(replacement, format='PNG')
    damaged['entries'][0]['originals'][source.name] = 'data:image/png;base64,' + base64.b64encode(replacement.getvalue()).decode()
    corrupt = tmp_path / 'corrupt.json'; corrupt.write_text(json.dumps(damaged))
    page.locator('#render-structure-import').set_input_files(corrupt)
    page.locator('#render-structure-status').get_by_text('checksum is corrupt', exact=False).wait_for()
    assert page.locator('#btn-structure-center').is_enabled()
    assert (destination / 'map_documents' / source.name).read_bytes() == original
    assert read_recipe(page, tmp_path, 'after-refusal.json') == placed
    # The existing source-adoption helper cannot mistake a corrupt file already
    # at the destination for a successfully kept original.
    kept_file = destination / 'map_documents' / source.name
    kept_file.write_bytes(b'corrupt destination original')
    page.locator('#render-structure-import').set_input_files(file)
    page.locator('#render-structure-status').get_by_text('not preserved intact', exact=False).wait_for()
    assert page.locator('#btn-structure-center').is_enabled()
    kept_file.write_bytes(original)

    # Clear only this isolated fixture library, then use its ordinary Import door.
    shutil.rmtree(library)
    new_scene(page, 'Clean library destination')
    clean_project = scene_folder(atlas_page, 'Clean library destination')
    open_library(page)
    page.locator('#btn-library-refresh').click()
    page.locator('#structure-library-status').get_by_text('0 /', exact=False).wait_for()
    page.locator('#structure-library-import').set_input_files(file)
    page.locator('#structure-library-status').get_by_text('Imported 1 structure.', exact=False).wait_for()
    imported = next(library.glob('structure_*'))
    assert (imported / source.name).read_bytes() == original
    page.locator('#btn-library-load').click()
    page.locator('#structure-library-status').get_by_text('Loaded Portable etched tower', exact=False).wait_for()
    reveal(page, '#btn-structure-center'); page.locator('#btn-structure-center').click()
    appearance = read_recipe(page, tmp_path, 'clean-library-placement.json')
    assert len(appearance['objects']) == 1 and appearance['assets'][0]['original']['file'] == source.name
    assert (clean_project / 'map_documents' / source.name).read_bytes() == original
    open_library(page)
    panel = page.locator('#structure-library-panel'); panel.scroll_into_view_if_needed()
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path / 'single-structure-originals.png'))
    (tmp_path / 'source-roundtrip.json').write_text(json.dumps({
        'original_sha256': digest, 'original_bytes': len(original),
        'portable_bytes': file.stat().st_size, 'direct_load': True,
        'clean_library_import': True, 'placed_assets_keep_original': True}, indent=2))
    # Preserve successful receipts too; concurrent pytest runs can prune their
    # temporary directories before the batch's evidence packet is assembled.
    if os.environ.get('ATLAS_E2E_ARTIFACTS'):
        evidence = Path(os.environ['ATLAS_E2E_ARTIFACTS']); evidence.mkdir(parents=True, exist_ok=True)
        label = atlas_page.viewport['name']
        shutil.copyfile(tmp_path / 'source-roundtrip.json', evidence / f'single-originals-{label}.json')
        shutil.copyfile(tmp_path / 'single-structure-originals.png', evidence / f'single-originals-{label}.png')
