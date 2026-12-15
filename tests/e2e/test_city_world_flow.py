"""An author's city on the World map and in its dossier (Delta V15, Workstream E).

A city saved in a world (world/city_document.py) is drawn on the World map at
its true size from its own districts (web/city-map-tiles.js) in place of the
world's plan of the town, and the town's dossier shows it with an Open city
button. Nothing in the world is written by looking.
"""
import copy

import pytest
from playwright.sync_api import expect

from city_node import run
from e2e.clipped_text import format_rows, scan
from test_map_town_plans_flow import CENTRE, READY, ZOOM_FOR

pytestmark = pytest.mark.e2e


def _save_city(world_dir):
    from studio_routes.cities import dispatch_city_route
    from world.city_names import city_names
    from world import city_document
    body = run("""
const generated=await city.generateCity({version:1,recipe:recipeFor(4000),name:'Westhaven',
 site:{world_id:'w',place_id:'C1',region_id:null,level:'world',lonlat:[0,0],north_rad:0,source_cell_m:null}});
out(await doc.packForSave(generated));
""")
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(world_dir.parent),
                                body={**copy.deepcopy(body), 'world_id': world_dir.name, 'place_id': 'C1'})
    assert saved.status == 201, saved.body
    header = saved.body['document']
    districts = [{'id': d['id'], 'kind': 'district'} for d in header['plan']['districts'] if d.get('boundary')]
    names = city_names(str(world_dir), 'C1', districts)['names']
    city_document.save('C1', {'document': header, 'base_revision': header['revision'],
                              'names': {'version': 1, 'names': names}}, world_dir=str(world_dir))
    return header, names


def test_a_saved_city_is_drawn_on_the_world_map_and_shown_in_its_dossier(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world_dir = atlas_page.server.world_dir
    header, names = _save_city(world_dir)
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    page.wait_for_function('() => AtlasTownPlans.instance.debug().indexed', timeout=30_000)
    index = page.evaluate("""async () => (await (await fetch(`/api/worlds/${state.activeWorldId}/town-plans`)).json())""")
    row = next(plan for plan in index['plans'] if plan['id'] == 'C1')
    assert row['source'] == 'city_document'
    footprint = page.evaluate("""async () => (await (await fetch(
      `/api/worlds/${state.activeWorldId}/town-plans/drawing?plan=city:C1`)).json()).footprint_m""")
    zoom = page.evaluate(ZOOM_FOR, [row['lat'], row['lon'], footprint, 320])
    page.evaluate(CENTRE, [row['lat'], row['lon'], zoom])
    drawn = page.locator('.map-town-plan[data-town-plan="C1"][data-source="city_document"].is-shown canvas')
    expect(drawn).to_have_count(1, timeout=30_000)
    # The city's districts, painted: the canvas is not empty.
    inked = page.evaluate("""() => {
      const canvas = document.querySelector('.map-town-plan[data-town-plan="C1"] canvas');
      const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      let count = 0;
      for (let i = 3; i < data.length; i += 4 * 97) if (data[i] > 0) count += 1;
      return count;
    }""")
    assert inked > 50

    # The dossier: the city's figures, its named quarter, and the Open city door.
    page.evaluate("() => globalThis.switchTab?.('codex')")
    dossier = page.evaluate("""async () => (await (await fetch(
      `/api/worlds/${state.activeWorldId}/gazetteer/entry?id=cities:C1`)).json())""")
    section = next((s for s in dossier.get('sections') or [] if s and s['id'] == 'city'), None)
    assert section, dossier.get('error')
    assert names and any(r['name'] in names.values() for r in dossier['related'])
    row_html = page.evaluate("""() => AtlasPlaceActions.rowHtml({id: 'C1', name: 'Westhaven', lat: 0, lon: 0},
      {worldId: state.activeWorldId})""")
    assert 'data-place-action="city"' in row_html and 'href="/city-builder.html?' in row_html
    clipped = [r for r in scan(page) if 'map-town' in r['selector']]
    assert not clipped, format_rows(clipped)


def test_area_set_in_the_dossier_is_used_when_planning_the_place(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("openGazetteerEntry('cities:C1')")
    article = page.locator('.gazetteer-article')
    area = article.get_by_label('Area (km²)', exact=True)
    area.fill('0.75')
    with page.expect_response(lambda response: '/lore_overrides' in response.url
                              and response.request.method == 'PATCH') as saved:
        article.get_by_role('button', name='Save area').click()
    assert saved.value.ok
    expect(article.get_by_label('Area (km²)', exact=True)).to_have_value('0.75')
    article.locator('[data-place-action="city"]').click()
    frame = page.frame_locator('iframe[src*="city-builder.html"]')
    expect(frame.locator('#city-stats')).to_contain_text('Aimed 0.75 km², built ', timeout=120000)
    expect(frame.locator('#city-area')).to_have_value('0.75')
