"""Every available seasonal layer reaches the canvas without changing the world."""
import re
from urllib.parse import urlencode

import numpy as np
import pytest
from playwright.sync_api import expect

from environment_atlas_helpers import _environment_fields

pytestmark = pytest.mark.e2e


def _matches_frame(page, url):
    page.evaluate("""async url => {
      const image = new Image(); image.src = url; await image.decode();
      const current = document.getElementById('weather-year-canvas');
      const expected = document.createElement('canvas');
      expected.width = current.width; expected.height = current.height;
      expected.getContext('2d').drawImage(image, 0, 0, expected.width, expected.height);
      window.expectedWeatherFrame = expected.toDataURL();
    }""", url)
    page.wait_for_function("document.getElementById('weather-year-canvas').toDataURL() === window.expectedWeatherFrame")


def test_all_saved_seasonal_layers_overlays_and_steps(atlas_page, tmp_path):
    app, page, world = atlas_page, atlas_page.page, atlas_page.server.world_dir
    _environment_fields(world)
    archive = world / 'world_data.npz'
    with np.load(archive) as data:
        fields = dict(data)
    fields['sst_anomaly'] = np.full(fields['land'].shape, -2., np.float32)
    fields['is_river'][8, 12:18] = True
    np.savez_compressed(archive, **fields)
    terrain = archive.read_bytes()
    app.open_fixture_world()
    assert archive.read_bytes() == terrain
    # Opening this legacy-format fixture adds lore field-status metadata.
    # Bind the exact canonical files after startup, before any tool is used.
    protected = {name: (world / name).read_bytes() for name in
                 ('world_data.npz', 'world_lore.json', 'world_config.json', 'overrides.json')}
    app.open_world_tool('#btn-weather-year')
    select = page.locator('#weather-year-layer')
    expect(select).to_be_enabled()
    endpoint = app.server.url.rstrip('/') + f'/api/worlds/{world.name}/weather-year'
    index = page.request.get(endpoint + '?steps=12').json()
    available = [row for row in index['layers'] if row['available']]
    assert {'circulation', 'exposure', 'coastal_wind', 'heat', 'strong_wind',
            'ice_albedo', 'bloom', 'hydrography'} <= {row['id'] for row in available}
    # Headings keep each group's index order: the year, then the day.
    year_ids = [row['id'] for row in available if row.get('group', 'year') != 'day']
    day_ids = [row['id'] for row in available if row.get('group') == 'day']
    assert day_ids
    assert select.locator('option').evaluate_all(
        'rows=>rows.map(row=>row.value)') == year_ids + day_ids
    for row in available:
        select.select_option(row['id'])
        expect(page.locator('#weather-year-legend')).to_contain_text(row['note'])
        _matches_frame(page, endpoint + '/frame?' + urlencode({
            'layer': row['id'], 'step': 0, 'steps': 12, 'ice': 1,
            'revision': index['source_revision'],
        }))
    # Clouds/drift draw separately; their switches leave the actual layer intact.
    for toggle in ('cloud', 'drift'):
        page.locator('#weather-year-' + toggle).check()
        expect(page.locator('#weather-year-' + toggle)).to_be_checked()
    for steps in (24, 48):
        with page.expect_response(lambda response: '/weather-year?' in response.url
                                   and f'steps={steps}' in response.url):
            page.locator('#weather-year-steps').select_option(str(steps))
        expect(select).to_be_enabled()
        expect(select).to_have_value('hydrography')
        expect(page.locator('#weather-year-step')).to_have_attribute('max', str(steps - 1))
        page.locator('#weather-year-step').fill(str(steps // 2))
        _matches_frame(page, endpoint + '/frame?' + urlencode({
            'layer': 'hydrography', 'step': 0, 'steps': steps, 'ice': 1,
            'revision': index['source_revision'],
        }))
    page.locator('#btn-weather-year-enlarge').click()
    expect(page.locator('#weather-year-panel')).to_have_class(re.compile('is-enlarged'))
    page.keyboard.press('Escape')
    expect(page.locator('#weather-year-panel')).not_to_have_class(re.compile('is-enlarged'))
    for theme in ('dark', 'light'):
        app.set_theme(theme)
        panel = page.locator('#weather-year-panel')
        assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        panel.screenshot(path=str(tmp_path / f'weather-options-{theme}.png'))
    page.locator('#btn-close-weather-year').click()
    expect(page.locator('#weather-year-panel')).not_to_be_visible()
    changed = [name for name, data in protected.items() if (world / name).read_bytes() != data]
    assert changed == []
