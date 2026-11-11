"""A symbol pack zip comes in, draws its SVGs, and its pictures scatter."""
import io
import shutil
import zipfile

import pytest
from PIL import Image

from test_art_capacity_flow import open_scene
from conftest import reveal

pytestmark = pytest.mark.e2e


def _png(colour):
    image = Image.new("RGBA", (48, 64), (0, 0, 0, 0))
    image.paste(Image.new("RGBA", (32, 48), colour), (8, 8))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _pack(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Inkwell/mountains/crag.png", _png((120, 90, 60, 255)))
        archive.writestr("Inkwell/trees/pine/fir_tint.png", _png((40, 110, 50, 255)))
        archive.writestr("Inkwell/symbols/ships/cog.svg",
                         "<svg xmlns='http://www.w3.org/2000/svg' width='40' height='30'>"
                         "<path d='M2 18 L38 18 L30 28 L10 28 Z' fill='#5a3a20'/></svg>")
        archive.writestr("Inkwell/notes.txt", "not a picture")


def open_packs(page):
    page.wait_for_selector('#symbol-pack-zip', state='attached')
    tab = page.get_by_role('tab', name='Tool', exact=True)
    if tab.count() and tab.first.get_attribute('aria-selected') != 'true':
        tab.first.click()
    page.evaluate("""() => {
      let node = document.getElementById('symbol-pack-zip');
      while (node) {
        if (node.tagName === 'DETAILS') node.open = true;
        if (node.getAttribute('role') === 'tabpanel' && node.id) {
          const tab = document.querySelector(`[role="tab"][aria-controls="${node.id}"]`);
          if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
        }
        node = node.parentElement;
      }
    }""")
    page.wait_for_function("!document.querySelector('#symbol-pack-zip').disabled")


def test_a_zipped_pack_imports_draws_its_svgs_and_scatters(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / 'symbol-packs', ignore_errors=True)
    page = open_scene(atlas_page)
    open_packs(page)
    path = tmp_path / 'Inkwell.zip'
    _pack(path)
    page.locator('#symbol-pack-zip').set_input_files(path)
    reveal(page, '#symbol-pack-status')
    page.locator('#symbol-pack-status').get_by_text('Imported 3 pictures.', exact=False).wait_for()
    assert 'notes.txt' in page.locator('#symbol-pack-status').text_content()
    assert page.locator('#symbol-pack-list option').count() == 1
    labels = page.locator('#symbol-pack-symbols option').all_text_contents()
    assert 'mountains / crag' in labels and 'symbols / ships / cog' in labels
    page.wait_for_function("document.querySelector('#symbol-pack-preview').naturalWidth>0")
    # The sheet may draw its mountains with the pack.
    assert page.locator('#render-symbol-pack option').count() == 2
    page.locator('#symbol-pack-symbols').select_option(label='symbols / ships / cog')
    page.locator('#symbol-pack-scatter').click()
    page.locator('#symbol-pack-status').get_by_text('Paint on the canvas to scatter it', exact=False).wait_for()
    assert page.locator('#render-art-list option').count() == 1
