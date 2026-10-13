"""Actual saved force records become private, durable campaign snapshots."""
import hashlib
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.test_campaign_table_flow import saved, status
from world import regiments
from world.manifest import atomic_write_json

pytestmark = pytest.mark.e2e


def test_saved_regiment_and_fleet_place_edit_move_undo_reload_and_player_copy(atlas_page, tmp_path):
    world = atlas_page.server.world_dir
    lore_path = world / 'world_lore.json'
    lore = json.loads(lore_path.read_text())
    summary = json.loads((world / 'world_summary.json').read_text())
    # Real military-model suggestions, generated from the disposable saved
    # fixture's realm/settlement records. No generation result is intercepted.
    lore['regiments'] = regiments.generated(lore, summary, {'realm_0': ['C1', 's1', 't1'], 'realm_1': ['C2', 's2', 't2']})
    assert {'army', 'fleet'} <= {row['kind'] for row in lore['regiments']}
    army = next(row for row in lore['regiments'] if row['kind'] == 'army')
    fleet = next(row for row in lore['regiments'] if row['kind'] == 'fleet')
    army['notes'] = 'PRIVATE-SOURCE-ORDERS-UNSHARED'
    atomic_write_json(str(lore_path), lore)
    canonical = {name: hashlib.sha256((world / name).read_bytes()).hexdigest() for name in ('world_lore.json', 'world_summary.json', 'world_data.npz')}
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    panel = page.locator('#campaign-table-panel')
    expect(panel).to_be_visible()
    page.locator('#campaign-military-controls > summary').click()
    source = page.locator('#campaign-military-source')
    source.select_option(army['id'])
    assert page.locator('#campaign-military-controls .btn-row').evaluate('row => row.scrollWidth <= row.clientWidth + 1')
    expect(page.locator('#campaign-military-summary')).to_contain_text(army['station_name'])
    with page.expect_response(lambda response: response.request.method == 'PATCH' and response.url.endswith('/campaigns')) as placed:
        page.locator('#campaign-military-station').click()
    assert placed.value.ok
    request = placed.value.request.post_data_json
    assert request['action'] == 'place_military_token' and request['source_id'] == army['id']
    record = saved(atlas_page)['tokens'][0]
    assert record['military_source']['snapshot']['units'] == army['units']
    assert record['kind'] == 'army' and record['player_visible'] is False
    original = dict(lat=record['lat'], lon=record['lon'])
    token_id = record['id']
    row = page.locator(f'#campaign-tokens [data-token="{token_id}"]')
    row.locator('[data-token-field="name"]').fill('Public Scouts')
    row.locator('[data-token-field="name"]').dispatch_event('change')
    status(page, 'Saved.')
    # Movement uses the existing campaign map handles and the actual API.
    token = page.locator(f'#campaign-table-layer [data-campaign-token="{token_id}"] circle')
    token.scroll_into_view_if_needed()
    box = token.bounding_box()
    page.mouse.move(box['x'] + box['width']/2, box['y'] + box['height']/2)
    page.mouse.down(); page.mouse.move(box['x'] + box['width']/2 + 35, box['y'] + box['height']/2 + 12, steps=5); page.mouse.up()
    status(page, 'moved on Day')
    moved = saved(atlas_page)['tokens'][0]
    assert (moved['lat'], moved['lon']) != (original['lat'], original['lon'])
    assert moved['military_source'] == record['military_source']
    row.locator('[data-token-undo]').click()
    status(page, 'Last recorded token move undone.')
    assert {key: saved(atlas_page)['tokens'][0][key] for key in original} == original
    # A fleet can be placed at the author's chosen position, independent of
    # any solver/routing command. It also starts private.
    source.select_option(fleet['id'])
    page.locator('#campaign-military-map').click()
    layer = page.locator('#campaign-table-layer'); layer.scroll_into_view_if_needed()
    box = layer.bounding_box(); layer.click(position={'x': box['width']*.6, 'y': box['height']*.4})
    status(page, 'Saved force placed privately on the campaign map.')
    fleet_token = next(token for token in saved(atlas_page)['tokens'] if token['kind'] == 'fleet')
    assert not fleet_token['player_visible'] and fleet_token['military_source']['snapshot']['units'] == fleet['units']
    # The source is frozen and readable; a later canonical edit is explicit.
    lore['regiments'][0]['notes'] = 'SOURCE-CHANGED-AFTER-PLACEMENT'
    atomic_write_json(str(lore_path), lore)
    page.locator('#campaign-military-reload').click()
    status(page, 'Saved military sources reloaded.')
    row.locator('.campaign-token-source > summary').click()
    expect(row.locator('.campaign-token-source')).to_contain_text('saved source changed')
    expect(row.locator('.campaign-token-source')).to_contain_text('PRIVATE-SOURCE-ORDERS-UNSHARED')
    row.locator('[data-token-field="player_visible"]').check()
    status(page, 'Saved.')
    artifacts = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', str(tmp_path))) / 'successful-campaign-military'
    artifacts.mkdir(parents=True, exist_ok=True)
    if not row.locator('.campaign-token-source').evaluate('node => node.open'):
        row.locator('.campaign-token-source > summary').click()
    row.locator('.campaign-token-source').scroll_into_view_if_needed()
    page.screenshot(path=str(artifacts / f'gm-{atlas_page.viewport["name"]}.png'))
    # Source data belongs to the GM; player copies get only the chosen label.
    with page.expect_download() as download:
        atlas_page.open_campaign_exports(); page.locator('#campaign-handout').click()
    handout = download.value.path().read_text()
    assert 'Public Scouts' in handout
    for secret in ('PRIVATE-SOURCE-ORDERS', 'SOURCE-CHANGED-AFTER', army['id'], fleet['name'], 'military_source', 'source_hash'):
        assert secret not in handout
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('#campaign-table-layer .campaign-token')).to_have_count(1)
    expect(page.locator('#campaign-table-layer [data-campaign-token]')).to_have_count(0)
    assert not page.locator('#campaign-military-controls').is_visible()
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    atlas_page.reload(); atlas_page.open_fixture_world(); atlas_page.open_tab('campaign')
    restored = saved(atlas_page)['tokens']
    assert len(restored) == 2 and restored[0]['name'] == 'Public Scouts'
    assert restored[0]['military_source'] == record['military_source']
    # Only the deliberate fixture-source edit above changed canonical lore.
    assert all(hashlib.sha256((world / name).read_bytes()).hexdigest() == digest for name, digest in canonical.items() if name != 'world_lore.json')
    assert json.loads(lore_path.read_text()) == lore
    (artifacts / f'receipt-{atlas_page.viewport["name"]}.log').write_text(json.dumps({
        'source_rows': [army, fleet], 'placement_request': request, 'tokens_after_reload': restored,
        'canonical_hashes_before_campaign': canonical, 'player_handout_private_fields_absent': True}, indent=2))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    assert not atlas_page.failures.messages()
