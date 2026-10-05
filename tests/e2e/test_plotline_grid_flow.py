"""Plotline planning through saved manuscripts and actual Write controls."""
import json
import os
from pathlib import Path
from urllib.parse import quote, urljoin

import pytest

from axe_probe import audit
from test_write_flow import _remove_manuscript_fixture, open_book_menu, open_panel

pytestmark = pytest.mark.e2e
BASE = '/api/worlds/world_professionalization'


def command(page, body, endpoint='/manuscript'):
    return page.evaluate("""async ({url,body})=>{
      const response=await fetch(url,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const result=await response.json(); if(!response.ok)throw Error(result.error); return result;
    }""", {'url': BASE + endpoint, 'body': body})


def setup(atlas_page):
    page = atlas_page.page
    book = 'Plotlines ' + atlas_page.viewport['name']
    _remove_manuscript_fixture(atlas_page, book)
    command(page, {'action': 'create_book', 'title': book})
    command(page, {'action': 'create_chapter', 'book': book, 'title': 'First',
        'markdown': 'Opening words.\n\n<!-- atlas:scene id=s1 -->\n\nThe vow.\n'})
    command(page, {'action': 'create_chapter', 'book': book, 'title': 'Second',
        'markdown': 'An undated arrival.\n'})
    command(page, {'action': 'set_scene', 'book': book, 'chapter': 'First', 'scene': 'open',
        'details': {'title': 'Arrival', 'pov': 'Mara', 'characters': ['Íñigo'],
        'plotlines': ['Voyage'], 'location': 'Harbour', 'location_id': 'cities:C1',
        'year': 2, 'day': 5}})
    command(page, {'action': 'set_scene', 'book': book, 'chapter': 'First', 'scene': 's1',
        'details': {'title': 'The vow', 'pov': 'Íñigo', 'plotlines': ['Voyage', 'The vow'],
                    'year': 3, 'day': 7}})
    command(page, {'action': 'add_era', 'era': {'id': 'plotline-era', 'title': 'Scene years',
                                            'start_year': 0, 'end_year': 10}}, '/historical-map')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='First').wait_for()
    return book


def open_grid(page):
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-outline-plotlines').click()
    page.locator('.ms-plotline-grid').wait_for()


def saved_scene(page, book):
    url = BASE + f'/manuscript/chapter?book={quote(book)}&chapter=First'
    result = page.request.get(urljoin(page.url, url)).json()
    return result['scenes'][0], result['markdown']


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_scene_tags_grid_filters_and_reload_are_integrated(atlas_page, theme):
    page = atlas_page.page
    page.evaluate('theme=>atlasAppSettings.set({appearance:{theme}})', theme)
    book = setup(atlas_page)
    before = saved_scene(page, book)[1]
    open_panel(page, 'plan')
    page.locator('#manuscript-scene-plotlines').fill('Voyage, The promise')
    # Opening the grid flushes the pending metadata save as well as prose.
    open_grid(page)
    assert saved_scene(page, book)[0]['plotlines'] == ['Voyage', 'The promise']
    assert saved_scene(page, book)[1] == before
    assert page.locator('.ms-plotline-card').count() == 5
    assert page.get_by_role('rowheader', name='Unassigned', exact=True).count() == 1
    arrival = page.locator('.ms-plotline-card').filter(has_text='Arrival')
    assert arrival.count() == 2
    assert arrival.nth(0).get_attribute('data-pov-color') == arrival.nth(1).get_attribute('data-pov-color')
    page.locator('#manuscript-plotline-filters > summary').click()
    page.locator('#manuscript-plotline-character').fill('Mara')
    assert page.locator('.ms-plotline-card').count() == 2
    page.locator('#manuscript-plotline-character').fill('Íñigo')
    assert page.locator('.ms-plotline-card').count() == 4
    page.locator('#manuscript-plotline-place').fill('Harbour')
    assert page.locator('.ms-plotline-card').count() == 2
    page.locator('#manuscript-plotline-year-from').fill('3')
    assert page.locator('.ms-plotline-card').count() == 0
    assert 'No scenes match' in page.locator('#manuscript-outline-body').inner_text()
    page.locator('#manuscript-plotline-clear').click()
    assert page.locator('.ms-plotline-card').count() == 5
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    report = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    layout = page.evaluate("""()=>Object.fromEntries(['manuscript-outline','manuscript-plotline-filters','manuscript-outline-body']
      .map(id=>{const node=document.getElementById(id),style=getComputedStyle(node),r=node.getBoundingClientRect();
        return [id,{height:r.height,y:r.y,maxHeight:style.maxHeight,overflowY:style.overflowY,flex:style.flex}];}))""")
    report.mkdir(parents=True, exist_ok=True)
    (report / ('layout-' + theme + '-' + atlas_page.viewport['name'] + '.json')).write_text(json.dumps(layout,indent=2))
    assert layout['manuscript-outline-body']['height'] >= 140, layout
    audit(page, report / ('plotlines-' + theme + '-' + atlas_page.viewport['name']) / 'axe.json')
    page.locator('.ms-plotline-open').filter(has_text='The vow').first.click()
    page.wait_for_function("!manuscriptDomain.view.outlineOpen && manuscriptDomain.view.sceneId === 's1'")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    open_grid(page)
    assert page.get_by_role('rowheader', name='The promise', exact=True).count() == 1


def test_plotline_place_and_date_links_use_the_saved_destinations(atlas_page):
    page = atlas_page.page
    setup(atlas_page)
    open_grid(page)
    page.locator('[data-plotline-year="2"]').first.click()
    page.locator('#tab-chronicle.active').wait_for(state='visible')
    assert page.evaluate('state.chronicleYear') == 2
    assert page.locator('#chronicle-scale').input_value() == 'year'
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('[data-plotline-place="cities:C1"]').first.click()
    page.wait_for_function("manuscriptDomain.view.sideDossier?.id === 'cities:C1'")
    assert not page.evaluate('manuscriptDomain.view.outlineOpen')
    # Unavailable branches and dates never quietly clamp to another fact.
    result = page.evaluate("""async () => {
      const year=state.chronicleYear, branch=state.historicalMapData.branch_id;
      const errors=[];
      for (const [wanted,line] of [[200,'canon'],[2,'missing-branch']]) {
        try { await chronicleDomain.openYear(wanted,line); } catch(error) { errors.push(error.message); }
      }
      return {errors,unchanged:year===state.chronicleYear && branch===state.historicalMapData.branch_id};
    }""")
    assert len(result['errors']) == 2 and result['unchanged']
