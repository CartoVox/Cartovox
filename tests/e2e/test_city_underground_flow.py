"""The level beneath a city, a plot split by hand and the street gazetteer (1.0.2): a small
town is planned, Underground shows its sewers, cisterns and catacombs under the streets, a
plot is cut in two along a line drawn on the map, and the gazetteer finds an inn."""
import pytest
from canvas_desk import city_settings, city_tab

from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import open_builder

pytestmark = pytest.mark.e2e

# A plot holding one house, wide enough to cut: its id, middle and width (frame metres).
FIND_PLOT = """async()=>{const d=await import('/cartovox-city-doc.js');const doc=window.CartoVoxCityBuilder.state.doc;
 for(const [district,bytes] of doc.chunks){const c=d.decodeChunk(bytes);
 const area=r=>{let a=0;for(let i=0;i<r.length;i++){const p=r[i],q=r[(i+1)%r.length];a+=p[0]*q[1]-q[0]*p[1];}return Math.abs(a/2);};
 for(let i=0;i<c.lots.count;i++){let n=0;for(let b=0;b<c.buildings.count;b++)if(c.buildings.lot[b]===i)n++;const r=d.ringOf(c,'lots',i);
  if(n===1&&area(r)>250){const xs=r.map(p=>p[0]),ys=r.map(p=>p[1]);
   return {id:`${district}:lot:${c.lots.serial[i]}`,c:[(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2],w:Math.max(...xs)-Math.min(...xs)};}}
 }return null;}"""


@pytest.mark.viewports('desktop', 'laptop', reason='drawing a line on the map')
def test_underground_split_a_plot_and_search_the_gazetteer(atlas_page):
    page = open_builder(atlas_page)
    page.locator('#city-name').fill('Saltmere')
    page.locator('#city-population').fill('3000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)

    # Underground: the level beneath the streets, laid out from the plan and kept with it.
    city_tab(page, 'layers')
    page.locator('#city-underground-toggle').click()
    page.wait_for_function(f'{BUILDER}.underground.shown && !!{BUILDER}.state.doc.header.underground')
    level = page.evaluate(f'{BUILDER}.state.doc.header.underground')
    assert level['sewers'] and level['outfalls'] and level['cisterns'] and level['catacombs']
    assert all(o['into'] == 'river' for o in level['outfalls'])
    assert page.locator('[data-underground="sewers"]').count() >= 1
    assert page.locator('#city-underground-parts input[type="checkbox"]').count() == 4
    # Hiding the catacombs is a change of its own, undone like any other.
    page.locator('[data-underground-part="catacombs"]').uncheck()
    page.wait_for_function(f"({BUILDER}.state.doc.header.author?.underground?.hidden||[]).includes('catacombs')")
    page.wait_for_function("!document.querySelector('[data-underground=\"catacombs\"]')")
    page.locator('#city-underground-toggle').click()
    page.wait_for_function(f'!{BUILDER}.underground.shown')

    # A plot split along a line drawn on the map.
    plot = page.evaluate(FIND_PLOT)
    assert plot
    lots = page.evaluate(f'{BUILDER}.state.doc.header.stats.lots')
    page.evaluate(f"""(()=>{{const B={BUILDER};B.view.centre={plot['c']};B.view.mpp=.15;B.view.zoomBy(1);
     B.editor.select({{kind:'feature',id:'{plot['id']}'}});}})()""")
    page.locator('#city-inspector').get_by_role('button', name='Split along a line').click()
    page.wait_for_function(f"{BUILDER}.editor.tool==='plot'")
    box = page.locator('#city-view').bounding_box()
    for dx, dy in ((-0.7, 0.3), (0.7, -0.3)):
        x, y = page.evaluate(f"{BUILDER}.view.toScreen([{plot['c'][0] + dx * plot['w']},{plot['c'][1] + dy}])")
        page.mouse.click(box['x'] + x, box['y'] + y)
    status(page, 'Split a plot.')
    page.wait_for_function(f"{BUILDER}.editor.tool==='select' && !{BUILDER}.editor.busy")
    assert page.evaluate(f'{BUILDER}.state.doc.header.stats.lots') == lots + 1
    assert 'Split a plot' in page.locator('#city-history').inner_text()

    # The gazetteer: every street numbered, and an inn found by searching.
    city_settings(page)
    page.locator('#city-gazetteer > summary').click()
    page.wait_for_function("document.querySelectorAll('#city-gazetteer-list .city-gazetteer-entry').length>5")
    assert 'Nos. 1–' in page.locator('#city-gazetteer-list').inner_text()
    page.locator('#city-gazetteer-search').fill('inn')
    page.wait_for_function("/^\\d+ of \\d+ match/.test(document.querySelector('#city-gazetteer-note').textContent)")
    first = page.locator('#city-gazetteer-list .city-gazetteer-entry').first
    assert 'Inn' in first.inner_text()
    first.click()
    page.wait_for_function(f"{BUILDER}.editor.selection?.kind==='feature'")
    assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth')
