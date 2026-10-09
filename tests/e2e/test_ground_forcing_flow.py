"""Inspector ground values follow archived orbital forcing despite a stale report."""
import hashlib
import json

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_saved_ground_forcing_is_visible_in_the_inspector(atlas_page, tmp_path):
    from test_environment_atlas_flow import _environment_fields
    from world.biomes import BIOME_INDEX
    from world.cell_inspector import inspect_world_cell
    world = atlas_page.server.world_dir
    _environment_fields(world)
    config_path = world / 'world_config.json'
    config = json.loads(config_path.read_text())
    config.update(surface_pressure_bar=.05, gravity=20.)
    config_path.write_text(json.dumps(config))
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
    expect(section).to_contain_text('Dry-air grey column estimate')
    expect(section).to_contain_text('0.05 bar / 20 m/s²')
    expect(section).to_contain_text(f"{expected['summer']['atmosphere']['local_pressure_bar']:.3f} bar")
    page.locator('#btn-close-cell-inspector').click()
    # A replaced, still-stale companion must not change archived forcing.
    (world / 'orbital_forcing.json').write_text(json.dumps({'orbital_state': {
        'obliquity_deg':1, 'solar_constant_wm2':5000}}))
    page.evaluate('([lat,lon]) => inspectMapCell(lat,lon)',[lat,lon])
    expect(section).to_contain_text(f"about {expected['summer']['midday_c']:.0f}")
    page.locator('#btn-close-cell-inspector').click()
    config['surface_pressure_bar'] = 20.
    config_path.write_text(json.dumps(config))
    dense = inspect_world_cell(str(world),lat,lon)['climate']['ground']
    page.evaluate('([lat,lon]) => inspectMapCell(lat,lon)',[lat,lon])
    expect(section).to_contain_text('20 bar / 20 m/s²')
    expect(section).to_contain_text(f"about {dense['summer']['midday_c']:.0f}")
    assert dense['summer']['range_c'] < expected['summer']['range_c']
    section.get_by_text('Ground pressure model', exact=True).scroll_into_view_if_needed()
    expect(section.get_by_text('Dry-air grey column estimate', exact=True)).to_be_visible()
    page.screenshot(path=str(tmp_path / 'ground-atmosphere-inspector.png'), full_page=True)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original
