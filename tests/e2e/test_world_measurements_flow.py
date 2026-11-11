"""World-owned measures survive a cleared measurement cache and HTTP conflicts."""
import hashlib
import json
import os
from pathlib import Path
from browser_helpers import wait_until

import pytest
from playwright.sync_api import expect
from test_map_measurements_flow import _free_row, _map_click
from world import map_measurements

pytestmark = pytest.mark.e2e


def wait_file(path, predicate):
    def saved():
        value = json.loads(path.read_text()) if path.exists() else None
        return value if value is not None and predicate(value) else None

    return wait_until(saved, f'Saved measurements reaching the expected state ({path})',
                      timeout=12, interval=0.025)


def test_migration_fresh_browser_source_geometry_and_conflict_recovery(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    target = world / map_measurements.FILENAME
    legacy = {'sequence': 2, 'items': [
        {'id': 'm1', 'number': 1, 'name': 'Sea crossing 雪', 'colour': 1, 'closed': False, 'hidden': False,
         'points': [{'lat': 10.12345, 'lon': 179.8}, {'lat': 12.5, 'lon': -179.5}]},
        {'id': 'm2', 'number': 2, 'name': 'Polar triangle', 'colour': 3, 'closed': True, 'hidden': True,
         'points': [{'lat': 75, 'lon': 0}, {'lat': 77, 'lon': 20}, {'lat': 79, 'lon': -10}]},
    ]}
    key = 'cartovox.mapMeasurements.v1.' + world.name
    page.evaluate('([key,value])=>localStorage.setItem(key,JSON.stringify(value))', [key, legacy])
    tracked = {name: hashlib.sha256((world / name).read_bytes()).hexdigest()
               for name in ('world_data.npz', 'world_config.json', 'world_summary.json')}
    atlas_page.open_fixture_world()
    saved = wait_file(target, lambda data: len(data['items']) == 2)
    assert saved['items'] == legacy['items']
    assert page.evaluate('(key)=>localStorage.getItem(key)', key) is None
    atlas_page.open_world_tool('#btn-map-measure')
    rows = page.locator('#map-measure-list .map-measure-item')
    expect(rows).to_have_count(2)
    expect(page.locator('#map-measure-detail')).to_contain_text('Saved in world folder')
    # Clear only measurement storage; preserve onboarding and other app settings.
    page.evaluate("()=>Object.keys(localStorage).filter(key=>key.startsWith('cartovox.mapMeasurements.v1.')).forEach(key=>localStorage.removeItem(key))")
    atlas_page.reload();atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-map-measure')
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text('Sea crossing 雪')
    expect(rows.nth(1)).to_have_class(__import__('re').compile('is-hidden'))
    assert json.loads(target.read_text())['items'] == legacy['items']
    # A genuine competing server save changes the revision, without intercepting requests.
    remote = map_measurements.read(str(world))
    remote['items'][0]['name'] = 'Another window kept this'
    map_measurements.save(str(world), {k: v for k, v in remote.items() if k != 'exists'})
    rows.nth(0).locator('[data-measure-action="rename"]').click()
    dialog = page.locator('#text-input-modal')
    expect(dialog).to_be_visible()
    dialog.locator('#text-input-value').fill('Local unconfirmed name')
    dialog.locator('#text-input-submit').click()
    expect(page.locator('#map-measure-detail')).to_contain_text('Not saved:')
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
    assert json.loads(target.read_text())['items'][0]['name'] == 'Another window kept this'
    assert page.evaluate('(key)=>JSON.parse(localStorage.getItem(key)).items[0].name', key) == 'Local unconfirmed name'
    page.locator('#btn-measure-reload').click()
    expect(dialog).to_be_visible();dialog.locator('#text-input-submit').click()
    expect(rows.nth(0)).to_contain_text('Another window kept this')
    page.locator('#btn-measure-recover').click()
    expect(dialog).to_be_visible();dialog.locator('#text-input-submit').click()
    expect(rows.nth(0)).to_contain_text('Local unconfirmed name')
    wait_file(target, lambda data: data['items'][0]['name'] == 'Local unconfirmed name')
    expect(page.locator('#map-measure-detail')).to_contain_text('Saved in world folder')
    # Add a real map gesture, retaining all geographic records from migration.
    fy = _free_row(page, [.36, .56], [round(.02 + .02 * step, 2) for step in range(48)])
    page.screenshot(path=f'/tmp/cartovox-v9-measure-before-click-{atlas_page.viewport["name"]}.png')
    assert fy is not None
    _map_click(page, .36, fy);_map_click(page, .56, fy)
    page.locator('#btn-measure-finish').click()
    final = wait_file(target, lambda data: len(data['items']) == 3)
    assert final['items'][0]['points'] == legacy['items'][0]['points']
    assert final['items'][1] == legacy['items'][1]
    assert final['items'][2]['id'] == 'm3'
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    out = Path(os.environ.get('CARTOVOX_MEASUREMENT_CAPTURES', '/tmp/cartovox-v9-world-measures'))
    out.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(out / f'measurements-{atlas_page.viewport["name"]}.png'), full_page=True)
    after = {name: hashlib.sha256((world / name).read_bytes()).hexdigest() for name in tracked}
    assert tracked == after
    (out / f'{atlas_page.viewport["name"]}.json').write_text(json.dumps({
        'legacy': legacy, 'final': final, 'source_before': tracked, 'source_after': after,
        'scope': 'Disposable saved fixture; real HTTP writes, source coordinates and conflict recovery.'}, indent=2) + '\n')
