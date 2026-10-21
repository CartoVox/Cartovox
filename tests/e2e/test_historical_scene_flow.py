"""An authored historical railway is the same journey throughout Writing."""
import json
import shutil

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_native_routes_without_optional_vectors_reach_historical_travel(atlas_page, tmp_path):
    from types import SimpleNamespace
    from world.transport_facts import write_transport_source
    from world.living_history import run_history
    from world.historical_maps import update_historical_map

    world = atlas_page.server.world_dir
    summary = json.loads((world / 'world_summary.json').read_text())
    with np.load(world / 'world_data.npz') as data:
        height, width = data['land'].shape
    places = [summary['cradles'][0], summary['secondary_centres'][0]]
    cells = [[row['row'], row['col']] for row in places]
    config = json.loads((world / 'world_config.json').read_text())
    radius = float(config.get('radius_km') or 6371.)
    summary.setdefault('planet', {})['radius_km'] = radius
    (world / 'world_summary.json').write_text(json.dumps(summary))
    grid = SimpleNamespace(w=width, h=height, radius_km=radius)
    write_transport_source(world, SimpleNamespace(railways=[cells], railway_ends=[['C1', 's1']],
        railway_class=['branch'], railway_drawn=['test-native-rail'], railway_names=['The Branch Railway']),
        grid, summary['names'])
    (world / 'world_features.geojson').unlink(missing_ok=True)
    run_history(str(world), {'span': 100})
    # Start on the physical sheet used under dated borders. This route journey
    # does not exercise cancellation of the present-day realms image when the
    # asynchronously loaded history changes the Chronicle's initial base map.
    update_historical_map(str(world), {'action': 'set_base_map', 'base_map_view': 'relief'})

    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'travel')
    page.wait_for_function("!document.querySelector('#travel-start').disabled")
    expect(page.locator('#travel-mode option[value="rail"]')).to_have_count(1)
    page.locator('#travel-assumptions').evaluate('(node) => { node.open = true; }')
    year = page.locator('#travel-year')
    year.fill('0')
    with page.expect_response(lambda response: '/travel/places' in response.url):
        year.dispatch_event('change')
    expect(page.locator('#travel-mode option[value="rail"]')).to_have_count(1)
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option('rail')
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    solved = response.value.json()
    assert response.value.ok and solved['year'] == 0 and solved['history']['transport'] == 'known'
    assert solved['rail_share'] > .5
    expect(page.locator('[data-travel-history]')).to_contain_text('Year 0')
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && !state.mapDetailPending;
    }""")
    page.locator('#travel-report').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'native-historical-transport.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_chronicle_map_change_dates_travel_handoff_reload_and_show_route(atlas_page):
    from e2e.browser_helpers import open_manuscript_panel as open_panel
    page = atlas_page.page
    world = atlas_page.server.world_dir
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    book = f"Dated railway {atlas_page.viewport['name']}"
    folder = world / 'codex' / 'novels' / book
    shutil.rmtree(folder, ignore_errors=True)
    try:
        atlas_page.open_fixture_world()
        catalog = page.request.get(base + '/travel/places').json()
        a,b = (next(row for row in catalog['places'] if row['id'] == pid) for pid in ('C1','s1'))
        def command(body):
            return page.evaluate("""async ({url,body}) => {
              const response = await fetch(url,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
              const data = await response.json(); if (!response.ok) throw Error(data.error); return data;
            }""",{'url':base + '/historical-map','body':body})
        command({'action':'add_era',
            'era':{'id':'dated-rail-era','title':'The railway years','start_year':1,'end_year':100}})
        command({'action':'save_event','era_id':'dated-rail-era',
            'event':{'id':'dated-rail-event','title':'The first railway','type':'route','year':50,'end_year':80,
                     'geometry':{'type':'line','coordinates':[[a['lon'],a['lat']],[b['lon'],b['lat']]]}}})
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','chronicle')
        page.locator('#chronicle-scale').select_option('year')
        page.locator('#chronicle-timeline').fill('50')
        page.locator('#chronicle-timeline').dispatch_event('input')
        page.locator('#chronicle-events [data-chronicle-edit-event="dated-rail-event"]').click()
        page.locator('.chronicle-state-changes summary').click()
        page.locator('#chronicle-add-state-change').click()
        changes = page.locator('#chronicle-state-changes [data-state-change]')
        changes.locator('[data-state-field="action"]').select_option('open')
        changes.locator('[data-state-field="name"]').fill('First railway')
        changes.locator('[data-state-field="route_kind"]').select_option('steam')
        page.locator('#chronicle-save-event').click()
        expect(page.locator('#chronicle-status')).to_contain_text('Historical event saved')
        saved = json.loads((world / 'historical_map.json').read_text())
        event = next(row for era in saved['eras'] for row in era['events'] if row['id'] == 'dated-rail-event')
        assert event['state_changes'][0]['route']['properties']['type'] == 'railway'

        atlas_page.open_workspace('world','travel')
        page.wait_for_function("!document.querySelector('#travel-start').disabled")
        page.locator('#travel-assumptions').evaluate('(node) => { node.open = true; }')
        year = page.locator('#travel-year')
        year.fill('49')
        with page.expect_response(lambda response:'/travel/places' in response.url):
            year.dispatch_event('change')
        expect(page.locator('#travel-mode option[value="rail"]')).to_have_count(0)
        year.fill('50')
        with page.expect_response(lambda response:'/travel/places' in response.url):
            year.dispatch_event('change')
        expect(page.locator('#travel-mode option[value="rail"]')).to_have_count(1)
        page.locator('#travel-start').select_option('C1')
        page.locator('#travel-end').select_option('s1')
        page.locator('#travel-mode').select_option('rail')
        with page.expect_response(lambda response:'/travel/route' in response.url) as solved_response:
            page.locator('#travel-solve').click()
        solved = solved_response.value.json()
        assert solved['year'] == 50 and solved['history']['transport'] == 'partial'
        expect(page.locator('[data-travel-history]')).to_contain_text('Year 50')
        expect(page.locator('#travel-report')).to_contain_text('Current economic records do not establish past tolls')
        page.locator('[data-travel-write-scene]').click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        expect(page.locator('#scene-start-year')).to_have_value('50')
        expect(page.locator('#scene-start-history-branch')).to_have_value('canon')
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('Arrival')
        page.locator('#scene-start-pov').fill('Mara')
        page.locator('#scene-start-day').fill('150')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        card = json.loads((folder / 'manuscript.json').read_text())['chapters'][0]['scenes'][0]
        assert (card['year'],card['history_branch'],card['travel_mode']) == (50,'canon','rail')
        atlas_page.reload()
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write','manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        open_panel(page,'plan')
        expect(page.locator('#manuscript-scene-year')).to_have_value('50')
        expect(page.locator('#manuscript-scene-history-branch')).to_have_value('canon')
        expect(page.locator('[data-scene-history]')).to_contain_text('Year')
        route = page.locator('#manuscript-scene-world [data-world-route]')
        expect(route).to_be_visible(timeout=20_000)
        with page.expect_response(lambda response:'/travel/route' in response.url) as reopened_response:
            route.click()
        reopened = reopened_response.value.json()
        assert {key:reopened[key] for key in ('year','history_branch','mode','travel_days','distance_km')} == {
            key:solved[key] for key in ('year','history_branch','mode','travel_days','distance_km')}
        report = page.request.get(base + '/manuscript/continuity',params={'book':book}).json()
        journey, = report['chapters'][0]['journeys']
        assert journey['params']['year'] == 50 and journey['travel_days'] == solved['travel_days']
        assert next(row for row in report['chapters'][0]['coverage'] if row['id'] == 'historical_state')['status'] == 'unavailable'
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        shutil.rmtree(folder,ignore_errors=True)
