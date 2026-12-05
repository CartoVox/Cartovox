"""C-13: an imported artwork's original (up to 4,096 px) travels with it: art
packs, recipes and the shared artwork library bring it to the next project."""
import json
import shutil

import numpy as np
import pytest
from PIL import Image
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe

from conftest import open_object_panel, reveal
pytestmark = pytest.mark.e2e


def large_art(tmp_path):
    """Detail a working copy cannot hold, at 1,024 pixels."""
    yy, xx = np.indices((1024, 1024))
    on = (((yy // 2 + xx // 2) % 2) * 255).astype(np.uint8)
    path = tmp_path / 'etching.png'
    Image.fromarray(np.stack([on, on, on, np.full_like(on, 255)], axis=-1), 'RGBA').save(path)
    return path


def scene_folder(atlas_page, name):
    for folder in (atlas_page.server.data_root / 'scenes').glob('scene_*'):
        if json.loads((folder / 'scene.json').read_text())['name'] == name:
            return folder
    raise AssertionError(name)


def new_scene(page, name):
    page.locator('#scene-back').click()
    page.locator('#scene-name').fill(name)
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    if not page.locator('#render-object-canvas').is_visible():
        open_object_panel(page)
    reveal(page, '#render-art-import')


