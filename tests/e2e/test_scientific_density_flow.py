"""Scientific density changes keep readable maps and leave the archive alone."""
import hashlib
import os
from pathlib import Path
import numpy as np
import pytest

pytestmark = pytest.mark.e2e


def test_scientific_views_redraw_at_four_times_without_changing_saved_data(atlas_page):
    from test_environment_atlas_flow import _environment_fields, _open
    from test_sheet_density_flow import _detail, _close_view
    world = atlas_page.server.world_dir
    _environment_fields(world)
    archive = world / 'world_data.npz'
    with np.load(archive) as saved:
        fields = {key:saved[key] for key in saved.files}
    shape = fields['land'].shape
    for key, value in [('soil_depth_m', 1.), ('soil_rockiness', .2), ('soil_organic_carbon', .1)]:
        fields[key] = np.full(shape, value, np.float32)
    np.savez_compressed(archive, **fields)
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Grid dimensions below describe an equirectangular raster. The default
    # Equal Earth drawing legitimately has a different aspect ratio.
    _detail(page)
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function('''() => {
      const image=document.querySelector('#active-map-img');
      return image?.complete && image.naturalWidth &&
        new URL(image.src).searchParams.get('projection')==='equirectangular';
    }''')
    _close_view(page)
    packet = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/private/tmp/cartovox-scientific-density'))
    packet.mkdir(parents=True, exist_ok=True)
    for view, group in [('soil_properties', 'terrain'), ('fisheries', 'water_air'), ('sea_level_scenario', 'water_air')]:
        _open(atlas_page, view, group)
        select = _detail(page)
        select.select_option('4')
        page.wait_for_function('''([view,width,height]) => {
          const image=document.querySelector('#active-map-img');
          if (!image?.complete || !image.naturalWidth) return false;
          const url=new URL(image.src);
          return url.searchParams.get('view')===view && url.searchParams.get('scale')==='4'
            && image.naturalWidth===width*4 && image.naturalHeight===height*4;
        }''', arg=[view, shape[1], shape[0]])
        _close_view(page)
        assert page.locator('#map-layer-legend').is_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.get_by_role('button', name='Close map layers', exact=True).click()
        page.locator('#generated-map-library').wait_for(state='hidden')
        page.locator('#map-viewport').screenshot(path=str(packet / f'{view}-{page.viewport_size["width"]}.png'))
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before
