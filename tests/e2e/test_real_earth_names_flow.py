"""A Real Earth build says what is real, and how much of it, in plain words."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.viewports('desktop')
def test_the_switch_and_the_open_say_what_is_real(atlas_page, atlas_server):
    page = atlas_page.page
    # The browser can hold an older English catalogue between journeys in one
    # session; serve this checkout's words so the plural count line is read.
    catalogue = (ROOT / 'web/locales/en.json').read_text(encoding='utf-8')
    page.route('**/locales/en.json', lambda route: route.fulfill(
        status=200, content_type='application/json', body=catalogue))
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#create-start-earth').click()
    card = page.locator('#create-earth-card')
    expect(card).to_be_visible()
    expect(card.locator('[data-i18n="Real names for natural features"]')).to_be_visible()
    expect(card.locator('[data-i18n^="Oceans, seas, continents"]')).to_be_visible()
    assert card.evaluate("""el => [el, ...el.querySelectorAll('p, label, span')].every(
      node => (!node.clientWidth || node.scrollWidth <= node.clientWidth + 1)
        && (!node.clientHeight || node.scrollHeight <= node.clientHeight + 1))""")

    world_dir = atlas_server.world_dir
    config = json.loads((world_dir / 'world_config.json').read_text(encoding='utf-8'))
    config['real_earth'] = 'named'
    (world_dir / 'world_config.json').write_text(json.dumps(config), encoding='utf-8')
    summary = json.loads((world_dir / 'world_summary.json').read_text(encoding='utf-8'))
    summary.setdefault('names', {})['real_earth_names'] = {
        'continents': 6, 'oceans': 5, 'waters': 12, 'ranges': 17, 'peaks': 21,
        'rivers': 9, 'lakes': 8, 'deserts': 5, 'regions': 44,
    }
    (world_dir / 'world_summary.json').write_text(json.dumps(summary), encoding='utf-8')

    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('#archive-grid article.world-card').first.wait_for(state='visible')
    atlas_page.open_fixture_world()
    atlas_page.open_world_panel().locator('.build-record-panel > summary').click()
    host = page.locator('#world-build-record')
    expect(host).to_contain_text('Real names: 6 continents')
    expect(host).to_contain_text('5 oceans')
    expect(host).to_contain_text('Nations and cities are invented.')
