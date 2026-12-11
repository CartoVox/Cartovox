"""Dated Chronicle views, population charts and stable map-tool tabs."""
import json

import pytest
from playwright.sync_api import expect
from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e
WORLD_ID = 'world_professionalization'


def test_dated_views_open_the_event_editor_and_keep_the_saved_day(atlas_page, tmp_path):
    folder = atlas_page.server.world_dir
    historical = {'schema_version':1,'active_era_id':'early','lore_timeline_joined':True,'eras':[{'id':'early','title':'Early','start_year':0,'end_year':40,'events':[
        {'id':'fair','title':'First Fair','year':0,'day_of_year':2,'type':'politics','geometry':{'type':'point','coordinates':[0,0]}},
        {'id':'war','title':'Salt War','year':10,'end_year':20,'type':'war','geometry':{'type':'area','coordinates':[[0,0],[1,0],[0,1]]}},
    ]}]}
    (folder/'historical_map.json').write_text(json.dumps(historical))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write','dossier')
    atlas_page.open_tab('chronicle')
    page = atlas_page.page
    page.locator('#chronicle-date-views > summary').click()
    content = page.locator('#chronicle-date-content')
    expect(content).to_contain_text('First Fair')
    page.locator('#chronicle-date-view').select_option('gantt')
    expect(content.locator('.gantt-bar')).to_have_count(1)
    expect(content.locator('.gantt-point')).to_have_count(1)
    second = content.locator('[data-chronicle-edit-event="war"]')
    second.click()
    # Chosen in Read, an event is read first, its account above the map.
    expect(page.locator('#chronicle-connection-heading')).to_have_text('Salt War')
    expect(page.locator('#chronicle-context-read')).to_have_attribute('aria-selected', 'true')
    page.keyboard.press('Escape')
    expect(second).to_be_focused()
    page.locator('#chronicle-date-view').select_option('calendar')
    page.locator('#chronicle-calendar-year').fill('0')
    page.locator('#chronicle-calendar-year').press('Tab')
    expect(content.locator('.event-calendar')).to_be_visible()
    expect(content.locator('.event-calendar')).to_contain_text('First Fair')
    expect(content).not_to_contain_text('Salt War')
    content.locator('[data-chronicle-edit-event="fair"]').click()
    page.locator('#chronicle-connections [data-connection-edit]').click()
    expect(page.locator('#chronicle-event-day')).to_have_value('2')
    page.locator('#chronicle-event-day').fill('3')
    page.locator('#chronicle-save-event').click()
    expect(page.locator('#chronicle-status')).to_contain_text('Historical event saved')
    # An edited event keeps its place in the era (4a07a8805).
    assert json.loads((folder/'historical_map.json').read_text())['eras'][0]['events'][0]['id'] == 'fair'
    saved = next(e for e in json.loads((folder/'historical_map.json').read_text())['eras'][0]['events'] if e['id']=='fair')
    assert saved['day_of_year'] == 3
    content.locator('[data-chronicle-edit-event="fair"]').click()
    page.locator('#chronicle-connections [data-connection-edit]').click()
    expect(page.locator('#chronicle-event-day')).to_have_value('3')
    page.locator('#chronicle-date-views').screenshot(path=str(tmp_path/'calendar.png'))
    assert page.locator('#chronicle-date-views').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('#chronicle-date-view').select_option('timeline')
    page.locator('#chronicle-date-search').fill('Salt')
    expect(content).to_contain_text('Salt War')
    expect(content).not_to_contain_text('First Fair')


def test_charts_read_every_catalog_page_and_expose_missing_population(atlas_page, tmp_path):
    folder = atlas_page.server.world_dir
    summary = json.loads((folder/'world_summary.json').read_text())
    summary['settlements'] = [{'name':f'Site {i}','population':i,'lat':0,'lon':i} for i in range(105)]
    summary['names'].setdefault('cities', {}).update({f'u{i+1}':f'Site {i}' for i in range(105)})
    (folder/'world_summary.json').write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write','dossier')
    page=atlas_page.page
    # UF20: World charts is the first section of the one World reference
    # page; the chart controls and its status line are unchanged.
    open_compendium_section(page,'world')
    expect(page.locator('#world-reference-charts #world-chart-status')).to_contain_text('Charts read the saved world')
    expect(page.locator('#world-chart-output')).to_contain_text('saved total 5,460')
    expect(page.locator('#world-chart-output')).to_contain_text('missing')
    page.locator('#world-chart-type').select_option('pie')
    expect(page.locator('.world-pie svg')).to_be_visible()
    page.locator('.chart-values summary').click()
    expect(page.locator('.chart-values table')).to_contain_text('Site 104')
    page.locator('#world-chart-metric').select_option('settlements')
    expect(page.locator('#world-chart-output h2')).to_contain_text('Settlements by tier')
    page.locator('#world-chart-metric').select_option('population')
    page.locator('.world-chart-page').screenshot(path=str(tmp_path/'population-chart.png'))
    assert page.locator('.world-chart-page').evaluate('el=>el.scrollWidth<=el.clientWidth+1')


