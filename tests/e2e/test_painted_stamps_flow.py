"""The Illustrated realm with painted stamps: an author picks Painted beside
Drawn in Render Studio, the bundle carries the choice and its mountains,
forests and settlements are the painted set; picking Drawn again brings the
inked stamps back exactly."""
import json

import numpy as np
import pytest
from PIL import Image

from test_cartography_flow import _open_render

pytestmark = pytest.mark.e2e

STAMP_LAYERS = ('mountains', 'forests', 'settlements')


def _choose(page, control, value):
    # The control sits in the Map appearance fold, closed or scrolled away on
    # some windows; choose it as the control itself would be chosen.
    page.evaluate('''([id, value]) => { const pick = document.getElementById(id);
      pick.value = value; pick.dispatchEvent(new Event('change', { bubbles: true })); }''', [control, value])
    assert page.locator(f'#{control}').input_value() == value


def _bundle(atlas_page, page):
    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    before = {path.parent for path in (atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json')}
    page.locator('#btn-render-bundle').click()
    page.wait_for_function(
        "document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=120000)
    made = [path.parent for path in (atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json')
            if path.parent not in before]
    folder = max(made or before, key=lambda path: (path / 'render_manifest.json').stat().st_mtime)
    manifest = json.loads((folder / 'render_manifest.json').read_text())
    layers = {row['id']: np.asarray(Image.open(folder / row['file']).convert('RGBA'))
              for row in manifest['layers'] if row.get('file') and row['id'] in STAMP_LAYERS}
    return manifest, layers


def test_an_author_paints_the_illustrated_realms_stamps(atlas_page):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('illustrated')
    page.locator('#render-resolution').select_option('1k')
    assert page.locator('#render-stamp-style').input_value() == 'drawn'
    drawn_manifest, drawn = _bundle(atlas_page, page)
    assert drawn_manifest['appearance']['stamp_style'] == 'drawn'

    _choose(page, 'render-stamp-style', 'painted')
    manifest, painted = _bundle(atlas_page, page)
    assert manifest['appearance']['stamp_style'] == 'painted'
    changed = [layer for layer in painted if not np.array_equal(painted[layer], drawn.get(layer))]
    assert changed, 'painting the stamps changed none of the stamp layers'
    for layer in changed:
        assert painted[layer][..., 3].any()

    # The painting brushes' stamp list offers the painted-only subjects too.
    options = page.locator('#render-paint-stamp option').evaluate_all('nodes => nodes.map(node => node.value)')
    assert {'castle', 'town', 'dune', 'swamp'} <= set(options)

    # Back to Drawn: the inked stamps exactly as before.
    _choose(page, 'render-stamp-style', 'drawn')
    again_manifest, again = _bundle(atlas_page, page)
    assert again_manifest['appearance']['stamp_style'] == 'drawn'
    for layer, pixels in drawn.items():
        assert np.array_equal(pixels, again[layer])
