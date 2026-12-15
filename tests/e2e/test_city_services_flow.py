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
    with page.expect_response(lambda r: '/town-services/inn?' in r.url) as request:
        inspector.get_by_role('button', name='Karte des Gasthauses öffnen' if german else 'Open the inn’s card').click()
    card = request.value.json()
    assert card['name'] == sign and card['innkeeper']['name'] == keeper
    expect(page.locator('#town-services-body')).to_contain_text(keeper)
    expect(page.locator('#town-services [data-panel-close]')).to_be_in_viewport(ratio=1)
    assert page.locator('#town-services-body').evaluate('body => body.clientHeight > 120')
    assert scan(page) == [], format_rows(scan(page))
