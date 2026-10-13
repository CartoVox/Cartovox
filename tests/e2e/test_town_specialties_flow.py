"""The shipped Lore editor saves town narrative through the real HTTP route."""
import hashlib
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, open_and_divide, province_page  # noqa: F401
from test_write_flow import _open_lore_editor

pytestmark = pytest.mark.e2e


def _prepare_saved_markets(province_page):
    world = province_page.server.data_root / 'worlds' / WORLD_ID
    # Prepare the saved market derivatives before the journey's baseline;
    # this province fixture deliberately starts with only generated lore.
    from world.document_lock import document_lock
    from world.lore_override import reapply_to_world
    with document_lock(str(world)):
        generated_path = world / 'world_lore.generated.json'
        generated = json.loads(generated_path.read_text())
        generated['world_name'] = 'Province Test World'
        generated_path.write_text(json.dumps(generated))
        reapply_to_world(str(world))
    return world


def test_town_specialty_real_save_reload_and_restore(province_page):
    page = province_page.page
    world = _prepare_saved_markets(province_page)
    open_and_divide(province_page)
    source_names = ('world_data.npz', 'world_config.json', 'transport_source.json', 'world_lore.generated.json', 'world_names.generated.json')
    hashes = {name: hashlib.sha256((world / name).read_bytes()).hexdigest() for name in source_names if (world / name).exists()}
    baseline = json.loads((world / 'world_lore.json').read_text())
    before_bytes = (world / 'lore_overrides.json').read_bytes()
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('le-markets')
    expect(page.locator('#le-town-specialties')).to_be_visible()
    page.locator('#le-specialty-town').select_option('t5')
    page.locator('[data-town-specialty-name]').fill('Midden clockwork birds')
    page.locator('[data-town-specialty-description]').fill('An authored festival tradition.')
    with page.expect_response(lambda response: response.url.endswith('/lore_overrides') and response.request.method == 'PATCH') as response:
        page.locator('#le-markets-keep').click()
    assert response.value.status == 200
    expect(page.locator('#le-markets-status')).to_contain_text('Town specialties kept', timeout=30000)
    saved_bytes = (world / 'lore_overrides.json').read_bytes()
    saved = json.loads(saved_bytes)
    assert saved['markets']['town_specialties']['t5']['name'] == 'Midden clockwork birds'
    applied = json.loads((world / 'world_lore.json').read_text())
    assert applied['markets'] == baseline['markets']
    assert applied['trade'] == baseline['trade']
    dossier = page.evaluate("fetch('/api/worlds/" + WORLD_ID + "/gazetteer/entry?id=cities:t5').then(r=>r.json())")
    author = next(fact for section in dossier['sections'] for fact in section['facts'] if fact['label'] == 'Author specialty')
    assert author['status'] == 'authored' and 'does not establish' in author['note']
    province_page.reload()
    page.get_by_role('button', name='Open Province Test World', exact=True).click()
    page.locator('#active-world-badge').wait_for(state='hidden')
    province_page.open_workspace('write', 'dossier')
    _open_lore_editor(page)
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('le-markets')
    page.locator('#le-specialty-town').select_option('t5')
    expect(page.locator('[data-town-specialty-name]')).to_have_value('Midden clockwork birds')
    target = os.environ.get('TOWN_SPECIALTY_EVIDENCE')
    if target:
        folder = Path(target); folder.mkdir(parents=True, exist_ok=True)
        page.locator('#le-town-specialties').screenshot(path=str(folder / f'app-{province_page.viewport["name"]}.png'))
    page.locator('[data-specialty-default]').click()
    with page.expect_response(lambda response: response.url.endswith('/lore_overrides') and response.request.method == 'PATCH') as response:
        page.locator('#le-markets-keep').click()
    assert response.value.status == 200
    expect(page.locator('#le-markets-status')).to_contain_text('Town specialties kept', timeout=30000)
    restored = json.loads((world / 'world_lore.json').read_text())
    assert 'town_specialties' not in restored
    assert restored['markets'] == baseline['markets']
    assert restored['trade'] == baseline['trade']
    assert hashes == {name: hashlib.sha256((world / name).read_bytes()).hexdigest() for name in hashes}
    if target:
        viewport = province_page.viewport['name']
        (folder / f'app-{viewport}-saved-before.json').write_bytes(before_bytes)
        (folder / f'app-{viewport}-saved-authored.json').write_bytes(saved_bytes)
        (folder / f'app-{viewport}-saved-restored.json').write_bytes((world / 'lore_overrides.json').read_bytes())
        (folder / f'app-{viewport}-results.json').write_text(json.dumps({'source_hashes_unchanged': hashes, 'response_statuses':[200,200],
          'town_id':'t5', 'dossier':author, 'markets_unchanged':True, 'trade_unchanged':True,
          'scope':'real shipped app, HTTP PATCH, disk readback, browser reload, per-town restore'}, indent=2))


def test_existing_market_journey_with_saved_market_fixture(province_page, tmp_path):
    from test_markets_flow import test_a_market_is_made_famous as market_journey
    _prepare_saved_markets(province_page)
    market_journey(province_page, tmp_path)
