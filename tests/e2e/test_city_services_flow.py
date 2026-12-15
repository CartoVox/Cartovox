"""Click a named inn on a world city's plan and open the town sheet's own card."""
import json

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status
from test_map_town_plans_flow import READY

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'minimum', reason='the inspector and the inn card need room at both sizes')
def test_a_world_inn_opens_its_own_town_card(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    path = atlas_page.world_dir_now() / 'world_summary.json'
    summary = json.loads(path.read_text(encoding='utf-8'))
    summary.setdefault('names', {})['languages'] = {'C1': 'vahlen', 'C2': 'vahlen'}
    path.write_text(json.dumps(summary), encoding='utf-8')
    href = page.evaluate("AtlasPlaceActions.cityHref({id:'C1',name:'Westhaven'},state.activeWorldId)")
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(page.evaluate('location.origin') + href)
    status(page, 'Planned ', timeout=180000)
    german = page.viewport_size['width'] == 960
    if german:
        page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    sign, keeper = page.evaluate(f"""() => {{
      const B={BUILDER},doc=B.state.doc,roster=doc.header.recipe.worldContext.town_roster;
      const sign=roster.inns[0].name;
      const key=Object.keys(doc.names.names).find(k=>k.endsWith(':sign')&&doc.names.names[k]===sign);
      B.editor.select({{kind:'feature',id:key.slice(0,-5)}});
      return [sign,roster.notables.find(p=>p.trade==='innkeeper').name];
    }}""")
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-toggle').click()
    page.locator('#city-tab-inspect').click()
    inspector = page.locator('#city-inspector')
    expect(inspector).to_contain_text(keeper)
    assert scan(page) == [], format_rows(scan(page))
    with page.expect_response(lambda r: '/occupants?' in r.url) as roster:
        inspector.get_by_role('button', name='Menschen hier' if german else 'People here').click()
    assert roster.value.ok, roster.value.text()
    residents = page.locator('.city-people-sheet')
    entry = residents.locator('[data-person=innkeeper]')
    expect(entry).to_contain_text(keeper)
    assert not scan(page), format_rows(scan(page))
    with page.expect_response(lambda r: r.url.endswith('/manuscript') and r.request.method == 'PATCH') as created:
        entry.get_by_role('button', name='Figurenseite anlegen' if german else 'Make a character page').click()
    assert created.value.ok, created.value.text()
    assert created.value.json()['character']['name'] == keeper
    residents.get_by_role('button', name='Schließen' if german else 'Close', exact=True).click()
    with page.expect_response(lambda r: '/town-services/inn?' in r.url) as request:
        inspector.get_by_role('button', name='Karte des Gasthauses öffnen' if german else 'Open the inn’s card').click()
    card = request.value.json()
    def prices(rows):
        return [(r['what'], r['price']) for r in rows]
    assert prices(roster.value.json()['rooms']) == prices(card['rooms'])
    assert prices(roster.value.json()['menu']) == prices(card['fare'] + card['drinks'])
    assert card['name'] == sign and card['innkeeper']['name'] == keeper
    expect(page.locator('#town-services-body')).to_contain_text(keeper)
    expect(page.locator('#town-services [data-panel-close]')).to_be_in_viewport(ratio=1)
    assert page.locator('#town-services-body').evaluate('body => body.clientHeight > 120')
    assert scan(page) == [], format_rows(scan(page))


@pytest.mark.viewports('desktop', 'minimum', reason='purpose key, trade and inspector at both desk sizes')
def test_select_filter_and_repurpose_a_smithy(atlas_page):
    from test_city_builder_flow import tiles_settled
    from test_city_builder_tools import generate, open_builder

    page = open_builder(atlas_page)
    generate(page, 8000)
    if page.viewport_size['width'] == 960:
        page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    x, y = page.evaluate(f"""async () => {{
      const B={BUILDER},v=B.view;
      const [x,y,w,h]=v.header.frame.extent;
      const features=await v.pool.run('features',{{box:[x,y,x+w,y+h],classes:['buildings']}});
      const smith=features.features.find(f=>f.properties.trade==='smith'&&f.geometry.coordinates[0].length===5);
      const ring=smith.geometry.coordinates[0];
      const at=[0,1].map(i=>(ring[0][i]+ring[2][i])/2);
      await v.animateTo(at,.15,0);
      const box=v.host.getBoundingClientRect();
      return v.toScreen(at).map((n,i)=>n+[box.x,box.y][i]);
    }}""")
    tiles_settled(page)
    page.mouse.click(x, y)
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-toggle').click()
    page.locator('#city-tab-inspect').click()
    job = page.locator('select[name="building-trade"]')
    expect(job).to_have_value('smith')
    # Opening the dock shrinks a zoomed map. Its roof and selection must
    # still have the same centre after the resize observer has fired.
    page.wait_for_function("""() => {
      const rect = sel => document.querySelector(sel)?.getBoundingClientRect();
      const a=rect('#city-view'), b=rect('.city-ov-selected');
      return b && Math.abs(a.x+a.width/2-b.x-b.width/2)<1 && Math.abs(a.y+a.height/2-b.y-b.height/2)<1;
    }""", timeout=5000)
    assert scan(page) == [], format_rows(scan(page))
    page.locator('.canvas-options').click()
    page.locator('[data-canvas-layer="purposes"]').check()
    page.locator('select[name="purpose-filter"]').select_option('trade:smith')
    expect(page.locator('.city-purpose-key > span')).to_have_count(9)
    assert scan(page) == [], format_rows(scan(page))
    # A pointer choice in macOS WebKit can leave focus on the body.
    page.evaluate('document.activeElement.blur()')
    page.keyboard.press('Escape')
    expect(page.locator('.canvas-options-panel')).to_be_hidden()
    expect(job).to_have_value('smith')
    tiles_settled(page)
    assert page.evaluate(f"""() => {BUILDER}.view.pool.purposes.style().filter""") == 'trade:smith'
    # The selected workshop is at the centre. Read the actual tile under
    # the SVG selection, not the state of the checkbox.
    page.wait_for_function(f"""() => {{
      const c={BUILDER}.view.canvas;
      const [r,g,b]=c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data;
      return Math.abs(r-183)+Math.abs(g-130)+Math.abs(b-57)<8;
    }}""", timeout=10000)
    job.select_option('baker')
    page.wait_for_function(f"() => Object.values({BUILDER}.editor.doc.header.author.buildings||{{}}).some(x=>x.trade==='baker')")
    expect(job).to_have_value('baker')
    page.evaluate(f'{BUILDER}.editor.undo()')
    expect(job).to_have_value('smith')

    # The custom More menu follows the same rule as the native popover.
    more = page.locator('#city-view-more')
    more.click()
    page.evaluate('document.activeElement.blur()')
    page.keyboard.press('Escape')
    expect(more).to_have_attribute('aria-expanded', 'false')
    expect(job).to_have_value('smith')
    page.keyboard.press('Escape')
    expect(job).to_have_count(0)
