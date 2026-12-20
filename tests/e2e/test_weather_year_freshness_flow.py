"""Reopening Weather Year refreshes its saved climate epoch in a real browser."""
import os

import numpy as np
import pytest

pytestmark = pytest.mark.e2e


def test_reopen_reads_replaced_climate_with_preserved_timestamp(atlas_page):
    from environment_atlas_helpers import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    page = atlas_page.page
    requests = []
    page.on('request', lambda request: requests.append(request.url)
            if '/weather-year/' in request.url else None)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=temperature]')")
    page.locator('#weather-year-layer').select_option('temperature')
    page.wait_for_function("""() => document.querySelector('#weather-year-canvas')
      .getContext('2d').getImageData(20,20,1,1).data[3] === 255""")
    before = page.locator('#weather-year-canvas').evaluate('canvas => canvas.toDataURL()')
    old_revision = page.evaluate("""async () => (await (await fetch(
      '/api/worlds/world_professionalization/weather-year')).json()).source_revision""")
    assert 'Model climate year' in page.locator('#weather-year-date').inner_text()
    path = atlas_page.server.world_dir / 'world_data.npz'
    stat = path.stat()
    with np.load(path) as archive:
        fields = {name: archive[name] for name in archive.files}
    for name in fields:
        if name.startswith('season_') and name.endswith('_temperature'):
            fields[name] = np.full_like(fields[name], 40)
    np.savez_compressed(path, **fields)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    # Even a cached playback must check the climate it was drawn from.
    page.locator('#btn-weather-year-play').click()
    page.get_by_text('The climate has changed.', exact=False).wait_for()
    assert page.locator('#btn-weather-year-play').get_attribute('aria-pressed') == 'false'
    page.locator('#btn-close-weather-year').click()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("""before => {
      const canvas = document.querySelector('#weather-year-canvas');
      return !document.querySelector('#btn-weather-year-play').disabled
        && canvas.getContext('2d').getImageData(20,20,1,1).data[3] === 255
        && canvas.toDataURL() !== before;
    }""", arg=before)
    new_revision = page.evaluate("""async () => (await (await fetch(
      '/api/worlds/world_professionalization/weather-year')).json()).source_revision""")
    assert old_revision != new_revision
    for revision in (old_revision, new_revision):
        assert any('/frame?' in url and 'revision=' + revision in url for url in requests)
