"""Fresh generated ground paths reach the saved-source Travel workflow."""
import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("town_endpoint", [False, True], ids=["city", "town"])
def test_generated_native_road_reaches_travel_without_optional_vectors(atlas_page, tmp_path, town_endpoint):
    from world.config import CONFIG
    from world.settlement import Settlements
    from world.sphere import Grid
    from world.transport_facts import read_transport_source, write_transport_source
    from world.transport_integrity import native_route_issues

    world = atlas_page.server.world_dir
    summary = json.loads((world / 'world_summary.json').read_text())
    config = json.loads((world / 'world_config.json').read_text())
    end_role = 't1' if town_endpoint else 's1'
    if town_endpoint:
        summary['towns'] = summary['secondary_centres']
        summary['secondary_centres'] = []
        summary['names']['cities']['t1'] = summary['names']['cities'].pop('s1')
        (world / 'world_summary.json').write_text(json.dumps(summary))
    with np.load(world / 'world_data.npz') as data:
        land, lake, elev, biome, river = (data[key] for key in
            ('land', 'lake', 'elevation', 'biome_id', 'is_river'))
    grid = Grid(land.shape[1], land.shape[0], float(config.get('radius_km') or 6371.))
    gx, gy = grid.gradient(elev)
    settlement = Settlements(grid, replace(CONFIG, road_max_link_km=1e9), elev, land,
        SimpleNamespace(lake=lake, max_slope=np.hypot(gx, gy) / 1000., is_river=river), biome,
        SimpleNamespace(cradles=summary['cradles'], secondary=summary['secondary_centres'], towns=summary['towns']))
    settlement.build_routes()
    assert len(settlement.roads) == 1
    assert settlement.road_ends == [['C1', end_role]]
    if town_endpoint:
        assert settlement.road_class == ['track']
    write_transport_source(world, settlement, grid, summary['names'])
    assert native_route_issues(read_transport_source(world), land, lake)[0] == []
    (world / 'world_features.geojson').unlink()

    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'travel')
    page = atlas_page.page
    expect(page.locator('#travel-start')).to_be_enabled()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option(end_role)
    page.locator('#travel-mode').select_option('foot')
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    solved = response.value.json()
    assert response.value.ok and solved['road_share'] > 0
    expect(page.locator('#travel-summary')).to_contain_text('Estimated time')
    expect(page.locator('#travel-save-campaign')).to_be_enabled()
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && !state.mapDetailPending;
    }""")
    page.screenshot(path=str(tmp_path / 'native-generated-travel.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_generated_native_sea_lane_stays_readable_in_travel(atlas_page, tmp_path):
    from world.config import CONFIG
    from world.settlement import Settlements
    from world.sphere import Grid
    from world.transport_facts import read_transport_source, write_transport_source
    from world.transport_integrity import native_route_issues

    world = atlas_page.server.world_dir
    summary = json.loads((world / 'world_summary.json').read_text())
    config = json.loads((world / 'world_config.json').read_text())
    with np.load(world / 'world_data.npz') as data:
        land,lake,elev,biome = (data[key] for key in ('land','lake','elevation','biome_id'))
    grid = Grid(land.shape[1],land.shape[0],float(config.get('radius_km') or 6371.))
    settle = Settlements(grid,replace(CONFIG,sea_lane_max_km=1e9,port_max_coast_km=900.),
        elev,land,SimpleNamespace(lake=lake),biome,
        SimpleNamespace(cradles=summary['cradles'],secondary=summary['secondary_centres'],towns=[]))
    settle.build_sea_lanes()
    assert settle.sea_lane_roles == [['C1','s1']]
    write_transport_source(world,settle,grid,summary['names'])
    source = read_transport_source(world)
    assert source['settlement']['sea_network_model'] == 3
    assert native_route_issues(source,land,lake)[0] == []
    (world / 'world_features.geojson').unlink()

    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world','travel')
    page = atlas_page.page
    expect(page.locator('#travel-start')).to_be_enabled()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option('ship')
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    solved = response.value.json()
    assert response.value.ok and solved['mode'] == 'ship'
    # The approaches now say how they are measured between the two halves.
    expect(page.locator('#travel-summary')).to_contain_text('Harbour approaches, overland')
    expect(page.locator('#travel-summary')).to_contain_text('excluded from sailing time')
    expect(page.locator('#travel-save-campaign')).to_be_enabled()
    page.screenshot(path=str(tmp_path / 'native-generated-sea-travel.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
