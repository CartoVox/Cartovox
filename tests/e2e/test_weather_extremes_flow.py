"""Heatwave and gust layers, and the year's extremes, in the Weather panel."""
import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_extreme_layers_read_at_the_pointer_and_the_year_lists_its_extremes(atlas_page, tmp_path):
    from test_environment_atlas_flow import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    path = atlas_page.server.world_dir / 'world_data.npz'
    with np.load(path) as archive:
        fields = {key: archive[key] for key in archive.files}
    # Resolve the midlatitude band at this tiny fixture's scale.
    shape = fields["season_midwinter_temperature"].shape
    for key, value in fields.items():
        if key.startswith("season_") and value.shape == shape:
            fields[key] = np.repeat(np.repeat(value, 2, axis=0), 2, axis=1)
    # Give each winter a cold polar cap in the disposable saved seasons.
    for season, sign in (("midwinter", 1), ("midsummer", -1)):
        key = f"season_{season}_temperature"
        saved = fields[key].astype(np.float32)
        latitude = np.linspace(90, -90, saved.shape[0], dtype=np.float32)[:, None]
        fields[key] = saved - np.maximum(sign * latitude - 45, 0) * 1.2
    np.savez_compressed(path, **fields)
    before = path.read_bytes()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=gust_10yr]')")
    page.wait_for_function("document.querySelector('#weather-year-summary').textContent.includes('heatwave')")
    note = page.locator('#weather-year-extremes-note')
    expect(note).to_contain_text('thermal-wind index')
    expect(note).to_contain_text('never a forecast')
    for layer, words in (('heatwave_days', 'heatwave'), ('heatwave_peak', '°C'),
                         ('gust_1yr', 'm/s'), ('gust_10yr', 'm/s')):
        page.locator('#weather-year-layer').select_option(layer)
        page.wait_for_function(
            "words => document.querySelector('#weather-year-legend').textContent.includes(words)", arg=words)
    # The pointer reading of a gust layer gives both return periods.
    page.locator('#weather-year-canvas').hover()
    page.wait_for_function(
        "document.querySelector('#weather-year-reading').textContent.includes('a decade')")
    events = page.evaluate("""async () => {
      const response = await fetch('/api/worlds/world_professionalization/weather-year/events?steps=12');
      return response.json();
    }""")
    extremes = events['extremes']
    assert extremes['summary']['heatwaves'] == len([e for e in extremes['events'] if e['kind'] == 'heatwave'])
    assert all('peak_gust' in event for event in events['events'])
    assert len(extremes['vortex']) == 12
    winter = next(index for index, row in enumerate(extremes['vortex'])
                  if any(hemisphere.get('state') != 'none' for hemisphere in
                         (row.get('north'), row.get('south')) if hemisphere))

    def select_step(step):
        page.evaluate("""step => {
           const slider = document.querySelector('#weather-year-step');
           slider.value = String(step);
           slider.dispatchEvent(new Event('input'));
        }""", step)

    select_step(winter)
    expect(page.locator('#weather-year-log')).to_contain_text('Polar vortex')
    page.locator('#weather-year-panel').screenshot(path=tmp_path / 'gusts-and-vortex.png')
    # Jumping to a heatwave's date lists it in the log.
    heat = next(e for e in extremes['events'] if e['kind'] == 'heatwave')
    select_step(heat['steps'][0])
    page.locator('#weather-year-layer').select_option('heatwave_days')
    expect(page.locator('#weather-year-log')).to_contain_text('Heatwave')
    page.locator('#weather-year-panel').screenshot(path=tmp_path / 'heatwaves.png')
    assert path.read_bytes() == before
