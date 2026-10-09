"""Inspector ground values follow archived orbital forcing despite a stale report."""
import hashlib
import json

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_saved_ground_forcing_is_visible_in_the_inspector(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    from world.biomes import BIOME_INDEX
    from world.cell_inspector import inspect_world_cell
    world = atlas_page.server.world_dir
    _environment_fields(world)
    path = world / 'world_data.npz'
    with np.load(path) as data:
        fields = {name: data[name] for name in data.files}
    r,c = 10,10
    shape = fields['land'].shape
    fields['biome_id'][r,c] = BIOME_INDEX['hot_desert']
    fields['temp_warmest'] = np.full(shape,32.)
    fields['temp_coldest'] = np.full(shape,5.)
    fields['aridity'] = np.full(shape,.1)
    for name,value in {'orbital_obliquity_deg':60, 'orbital_eccentricity':.2,
                      'orbital_precession_deg':30, 'orbital_distance_au':1.5,
                      'annual_mean_stellar_flux_wm2':900}.items():
        fields[name] = np.array([value],dtype=float)
    np.savez_compressed(path,**fields)
    (world / 'orbital_forcing.json').write_text(json.dumps({'orbital_state': {
        'obliquity_deg':10, 'solar_constant_wm2':500}}))
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    lat,lon = 90-(r+.5)*180/shape[0], -180+(c+.5)*360/shape[1]
    expected = inspect_world_cell(str(world),lat,lon)['climate']['ground']
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate('([lat,lon]) => inspectMapCell(lat,lon)',[lat,lon])
    section = page.locator('#cell-section-climate')
    expect(section).to_contain_text('Ground at midday in summer')
    expect(section).to_contain_text(f"about {expected['summer']['midday_c']:.0f}")
    page.locator('#btn-close-cell-inspector').click()
    # A replaced, still-stale companion must not change archived forcing.
    (world / 'orbital_forcing.json').write_text(json.dumps({'orbital_state': {
        'obliquity_deg':1, 'solar_constant_wm2':5000}}))
    page.evaluate('([lat,lon]) => inspectMapCell(lat,lon)',[lat,lon])
    expect(section).to_contain_text(f"about {expected['summer']['midday_c']:.0f}")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original
