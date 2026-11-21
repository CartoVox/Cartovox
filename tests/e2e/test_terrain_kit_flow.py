"""Terrain kit is a visible map export that downloads aligned saved fields."""
from tests.e2e.map_shell import open_world_export_formats
import io
import json
import zipfile

import numpy as np
from PIL import Image
import pytest

from browser_helpers import wait_until


pytestmark = pytest.mark.e2e


def test_terrain_kit_download_from_map_menu(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator('#export-dropdown-menu').wait_for(state='visible')
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        page.locator('#btn-dl-terrain-kit').click()
    download = caught.value
    assert download.suggested_filename.endswith('_terrain_kit.zip')
    with zipfile.ZipFile(download.path()) as bundle:
        assert bundle.testzip() is None
        metadata = json.loads(bundle.read('terrain_kit.json'))
        elevation = np.load(io.BytesIO(bundle.read('elevation_m.npy')), allow_pickle=False)
        with Image.open(io.BytesIO(bundle.read('land_mask.png'))) as mask:
            assert mask.size == (elevation.shape[1], elevation.shape[0])
        with Image.open(io.BytesIO(bundle.read('heightmap_16bit.png'))) as image:
            scale = json.loads(image.text['cartovox:heightmap'])
            restored = scale['low_m'] + np.asarray(image, float) * scale['metres_per_step']
            assert np.max(np.abs(restored - elevation)) <= scale['metres_per_step'] / 2 + 1e-7
        assert metadata['width'] == elevation.shape[1]
        assert 'natural_colour.png' in bundle.namelist()
        # This deliberately small browser fixture predates the full seasonal
        # Köppen inputs. The handoff must explain a missing optional product.
        assert 'climate_koppen.png' not in bundle.namelist()
        assert 'climate_koppen.png omitted: the saved seasonal climate fields are incomplete.' in metadata['notes']
    atlas_page.failures.ignore_navigation_aborts = False
    page.locator('#export-dropdown-menu').wait_for(state='hidden')
    # The server removes the unique transfer ZIP after it has been sent.
    cache = atlas_page.server.world_dir / '.export-cache'
    wait_until(lambda: not list(cache.glob('terrain-kit-*.zip')),
               'Terrain Kit transfer copies to be removed after download', timeout=5)
