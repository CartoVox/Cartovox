"""Heatwave and gust layers, and the year's extremes, in the Weather panel."""
import pytest

pytestmark = pytest.mark.e2e


def test_extreme_layers_read_at_the_pointer_and_the_year_lists_its_extremes(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    path = atlas_page.server.world_dir / 'world_data.npz'
    before = path.read_bytes()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=gust_10yr]')")
    page.wait_for_function("document.querySelector('#weather-year-summary').textContent.includes('heatwave')")
    for layer, words in (('heatwave_days', 'heatwave'), ('gust_10yr', 'm/s')):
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
    # Jumping to a heatwave's date lists it in the log.
    heat = next(e for e in extremes['events'] if e['kind'] == 'heatwave')
    page.evaluate("step => { const slider = document.querySelector('#weather-year-step');"
                  " slider.value = String(step); slider.dispatchEvent(new Event('input')); }", heat['steps'][0])
    page.wait_for_function("document.querySelector('#weather-year-log').textContent.includes('Heatwave')")
    assert path.read_bytes() == before
