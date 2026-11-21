"""An older healthy report exposes and locates a newly verified dry climb."""
import json

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_old_report_reveals_dry_channel_and_view_opens_its_location(atlas_page, tmp_path):
    root = atlas_page.server.world_dir
    with np.load(root/'world_data.npz', allow_pickle=False) as saved:
        fields = {name: saved[name] for name in saved.files}
    dry = fields['land'] & ~fields['lake']
    positions = np.argwhere(dry[:, :-2] & dry[:, 1:-1] & dry[:, 2:])
    row, col = map(int, positions[len(positions)//2]); width = dry.shape[1]
    cells = [row*width+col+i for i in range(3)]
    fields['elevation'].ravel()[cells] = [100.,150.,50.]
    np.savez_compressed(root/'world_data.npz', **fields)
    graph = {}
    graph['river_reaches'] = [{'id':7,'cells':cells,'start':{'cell':cells[0]},
                             'end':{'cell':cells[-1]},'downstream_reach':-1}]
    (root/'hydrology_graph.json').write_text(json.dumps(graph))
    old = {'schema_version':3,'status':'healthy','score':100,
           'counts':{'errors':0,'warnings':0,'passed':0},'checks':[]}
    (root/'simulation_health.json').write_text(json.dumps(old))

    page = atlas_page.page
    atlas_page.open_fixture_world()
    if not page.locator('#world-context-panel').is_visible():
        page.get_by_role('button', name='World overview', exact=True).click()
    finding = page.locator('.health-check').filter(has_text='Some dry riverbeds climb uphill')
    finding.scroll_into_view_if_needed()
    expect(finding).to_be_visible()
    expect(finding).to_contain_text('1 dry river edges climb')
    expect(page.locator('.simulation-health')).to_contain_text('physical contradiction')
    assert page.evaluate("state.activeWorldData.simulation_health.schema_version") == 4
    page.screenshot(path=str(tmp_path/'channel-health-finding.png'))
    finding.get_by_role('button',name='Show on map',exact=True).click()
    expect(page.locator('#cell-inspector')).to_be_visible()
    expect(page.locator('#cell-section-ground')).to_contain_text('100')
    page.wait_for_function('state.mapZoom > 1')
    assert page.evaluate('document.activeElement.id') == 'cell-section-ground'
    page.wait_for_function("""() => {
      const section = document.getElementById('cell-section-ground').getBoundingClientRect();
      const body = document.getElementById('cell-inspector-body').getBoundingClientRect();
      const drawer = document.getElementById('cell-inspector').getBoundingClientRect();
      return section.top >= body.top-1 && section.top < Math.min(body.bottom,drawer.bottom)-20;
    }""")
    assert json.loads((root/'simulation_health.json').read_text()) == old
    page.screenshot(path=str(tmp_path/'channel-health.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')


def test_an_earthlike_report_shows_its_comparison_with_earth_apart(atlas_page, tmp_path):
    from unittest import mock

    from world import earth_reference
    from world.health import build_saved_simulation_health

    root = atlas_page.server.world_dir
    with mock.patch.object(earth_reference, 'is_earthlike', return_value=True):
        report = build_saved_simulation_health(str(root))
    (root/'simulation_health.json').write_text(json.dumps(report))

    page = atlas_page.page
    atlas_page.open_fixture_world()
    if not page.locator('#world-context-panel').is_visible():
        page.get_by_role('button', name='World overview', exact=True).click()
    fold = page.locator('.health-more').filter(has_text='Compared with Earth (4)')
    fold.locator('summary').click()
    checks = fold.locator('.health-check')
    expect(checks).to_have_count(4)
    expect(checks.first).to_be_visible()
    page.evaluate('worldDashboardDomain.render(state.activeWorldData)')
    expect(checks.first).to_be_visible()
    expect(fold).to_contain_text("Earth's land covers 29.2%")
    limits = page.locator('.health-more').filter(has_text='Model limits')
    expect(limits).not_to_contain_text('Compared with Earth')
    expect(limits).not_to_contain_text('Land share of the surface')
    page.screenshot(path=str(tmp_path/'earth-comparison.png'))
