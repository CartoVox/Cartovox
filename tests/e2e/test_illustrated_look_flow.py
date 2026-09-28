"""The Illustrated realm recipe under another map look: its coastline ink and
its rivers are drawn in the look's colours, and under its own look in the
recipe's, through the Render Studio controls and a real bundle."""
import json

import numpy as np
import pytest
from PIL import Image, ImageColor

from test_cartography_flow import _open_render
from world import cartography, map_illustration

pytestmark = pytest.mark.e2e


def _bundle(atlas_page, page, look):
    # A finished bundle folds the studio away; open it again, as an author would.
    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    # The look sits in the Map appearance fold, closed or scrolled away on
    # some windows; choose it as the control itself would be chosen.
    page.evaluate('''look => { const pick = document.getElementById('render-palette');
      pick.value = look; pick.dispatchEvent(new Event('change', { bubbles: true })); }''', look)
    assert page.locator('#render-palette').input_value() == look
    before = {path.parent for path in (atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json')}
    page.locator('#btn-render-bundle').click()
    page.wait_for_function(
        "document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=90000)
    made = [path.parent for path in (atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json')
            if path.parent not in before]
    folder = max(made or before, key=lambda path: (path / 'render_manifest.json').stat().st_mtime)
    manifest = json.loads((folder / 'render_manifest.json').read_text())
    layers = {row['id']: folder / row['file'] for row in manifest['layers'] if row.get('file')}
    return manifest, layers


def _inks(path):
    pixels = np.asarray(Image.open(path).convert('RGBA'))
    solid = pixels[pixels[..., 3] > 0][:, :3]
    return {tuple(int(v) for v in row) for row in solid}


def test_the_illustrated_recipe_inks_its_coast_and_rivers_in_the_chosen_look(atlas_page):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('illustrated')
    assert page.locator('#render-palette').input_value() == 'illustrated'
    page.locator('#render-resolution').select_option('1k')
    native = next(row for row in cartography.RECIPES if row['id'] == 'illustrated')
    teal = ImageColor.getrgb(native['appearance']['layer_styles']['coastline']['color'])

    manifest, layers = _bundle(atlas_page, page, 'illustrated')
    assert manifest['appearance']['map_style'] == 'illustrated'
    assert _inks(layers['coastline']) == {teal}

    manifest, layers = _bundle(atlas_page, page, 'dusk')
    assert manifest['appearance']['map_style'] == 'dusk'
    plan = {'map_style': 'dusk', 'appearance': manifest['appearance'],
            'layer_ids': [row['id'] for row in manifest['layers']]}
    moved = ImageColor.getrgb(map_illustration.look_ink(
        plan, 'coastline', manifest['appearance']['layer_styles']['coastline'])['color'])
    assert moved != teal and _inks(layers['coastline']) == {moved}
    # The recipe as saved keeps its own ink; the look moves it as it is drawn.
    assert manifest['appearance']['layer_styles']['coastline']['color'] == native['appearance']['layer_styles']['coastline']['color']
    rivers = _inks(layers['rivers']) if 'rivers' in layers else set()
    water = map_illustration.look_water(plan)
    if rivers:
        assert tuple(water['river']) in rivers and (63, 216, 214) not in rivers
