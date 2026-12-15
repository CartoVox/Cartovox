"""CN-1: a name clicked on the city map renames the place, and the author picks what the
Places key lists; the key's controls fit the window in English and German."""
import json

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, tiles_settled
from test_city_builder_tools import open_builder

pytestmark = pytest.mark.e2e

SIZES = ((1440, 1000), (1280, 800), (960, 640))
THEMES = ('parchment-light', 'cartovox-dark')
WALL = "{type:'intent.add',collection:'walls',item:{id:'w1',era:null,circuit:'auto',gates:'auto',towers_m:60,ringRoad:true,demolished:false}}"


def _idle(page):
    page.wait_for_function(f'!{BUILDER}.editor.busy && !{BUILDER}.state.busy', timeout=120000)


def _town(page, wall=False):
    page.locator('#city-quick [data-site=coast]').click()
    page.locator('#city-quick [data-people="8000"]').click()
    page.locator('#city-quick [data-palette=plan]').click()
    page.wait_for_function("/Planned/.test(document.querySelector('#city-status')?.textContent)", timeout=120000)
    _idle(page)
    if wall:
        page.evaluate(f"{BUILDER}.editor.run({WALL},'Wall')")
        _idle(page)
    tiles_settled(page)


def _candidates(page):
    return page.evaluate(f"{BUILDER}.view.pool.run('place-candidates',{{}})")


def _first(page, kind):
    # The tile workers take the replanned town a moment after the editor is idle.
    for _ in range(200):
        found = next((p for p in _candidates(page) if p['kind'] == kind), None)
        if found:
            return found
        page.wait_for_timeout(300)
    raise AssertionError(f'no {kind} among the places the key may list')


def _places(page):
    return page.evaluate(f"{BUILDER}.view.pool.run('places',{{area:null,marker:0}})")['places']


def _label_on_screen(page, feature, at):
    """Look at `at` close up until the name of `feature` is drawn; its point on screen."""
    page.evaluate(f"(()=>{{const v={BUILDER}.view;v.centre={json.dumps(at)};v.mpp=.6;v.zoomBy(1);}})()")
    page.wait_for_function(
        f"(()=>(({BUILDER}.view.names?.labels)||[]).some(l=>l.feature==={json.dumps(feature)}))()", timeout=30000)
    return page.evaluate(
        f"(()=>{{const v={BUILDER}.view,l=v.names.labels.find(l=>l.feature==={json.dumps(feature)}),"
        "s=v.toScreen([l.x,l.y]);return {text:l.text,x:s[0],y:s[1]};})()")


@pytest.mark.viewports('desktop')
def test_a_gate_renamed_by_its_name_is_renamed_in_the_key_and_kept(atlas_page):
    page = open_builder(atlas_page)
    _town(page, wall=True)
    gate = _first(page, 'gate')
    label = _label_on_screen(page, gate['id'], gate['at'])
    box = page.locator('#city-view').bounding_box()
    page.mouse.click(box['x'] + label['x'], box['y'] + label['y'])
    page.wait_for_function(f"{BUILDER}.editor.selection?.kind==='label'")
    name = page.locator('#city-inspector input[type=text]').first
    expect(name).to_have_value(label['text'])
    name.fill('Kingsgate')
    name.press('Enter')
    _idle(page)
    names = page.evaluate(f"{BUILDER}.state.doc.names")
    # The gate itself is renamed, under the id the key uses, and kept when names are drawn again.
    assert names['names'][gate['id']] == 'Kingsgate'
    assert gate['id'] in names['locked']
    assert any(p['id'] == gate['id'] and p['name'] == 'Kingsgate' for p in _places(page))
    page.wait_for_function(
        f"(()=>(({BUILDER}.view.names?.labels)||[]).some(l=>l.feature==={json.dumps(gate['id'])}&&/kingsgate/i.test(l.text)))()",
        timeout=30000)
    # One undo takes the rename back.
    page.evaluate(f"{BUILDER}.editor.undo()")
    _idle(page)
    assert page.evaluate(f"{BUILDER}.state.doc.names.names[{json.dumps(gate['id'])}] ?? null") is None


@pytest.mark.viewports('desktop')
def test_the_key_lists_only_my_landmarks_and_its_choices_fit(atlas_page):
    page = open_builder(atlas_page)
    _town(page)
    church = _first(page, 'church')
    assert any(p['id'] == church['id'] for p in _places(page))
    page.locator('#city-tab-layers').click()
    choice = page.locator('#city-key-places')
    expect(choice).to_be_enabled()
    expect(choice).to_have_value('all')
    point = [church['at'][0] + 60, church['at'][1] + 60]
    page.evaluate(f"{BUILDER}.editor.run({{type:'intent.add',collection:'landmarks',item:{{id:'tower1',kind:'tower',point:{json.dumps(point)}}}}},'Tower')")
    _idle(page)
    choice.select_option('mine')
    page.wait_for_function(f"{BUILDER}.state.doc.header.author?.keyPlaces?.only==='mine'")
    # Only my landmarks: the tower the author placed, none of the generated sights.
    assert [p['id'] for p in _places(page)] == ['tower1']
    page.evaluate(f"{BUILDER}.editor.select({{kind:'feature',id:{json.dumps(church['id'])},point:{json.dumps(church['at'])}}})")
    add = page.get_by_role('button', name='Add to the key', exact=True)
    expect(add).to_have_attribute('aria-pressed', 'false')
    add.click()
    _idle(page)
    expect(page.get_by_role('button', name='Add to the key', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert sorted(p['id'] for p in _places(page)) == sorted(['tower1', church['id']])
    # Back to the town's sights, the church still listed; then left out.
    page.locator('#city-tab-layers').click()
    choice.select_option('all')
    page.wait_for_function(f"{BUILDER}.state.doc.header.author?.keyPlaces?.only!=='mine'")
    page.evaluate(f"{BUILDER}.editor.select({{kind:'feature',id:{json.dumps(church['id'])},point:{json.dumps(church['at'])}}})")
    page.get_by_role('button', name='Leave out of the key', exact=True).click()
    _idle(page)
    assert all(p['id'] != church['id'] for p in _places(page))
    saved = page.evaluate(f"{BUILDER}.state.doc.header.author.keyPlaces")
    assert [e['id'] for e in saved['omit']] == [church['id']] and 'add' not in saved

    row = page.locator('.city-key-choice')
    for width, height in SIZES:
        page.set_viewport_size({'width': width, 'height': height})
        for theme in THEMES:
            page.evaluate("""theme => {
              const root = document.documentElement;
              root.dataset.appTheme = theme;
              root.dataset.themeChoice = theme;
              root.style.colorScheme = theme === 'parchment-light' ? 'light' : 'dark';
            }""", theme)
            for language in ('en', 'de'):
                page.evaluate('lang => window.__atlasInterfaceLanguage.set(lang)', language)
                page.evaluate(f"{BUILDER}.editor.select({{kind:'feature',id:{json.dumps(church['id'])},point:{json.dumps(church['at'])}}})")
                if page.locator('#city-tab-inspect').count():
                    page.locator('#city-tab-inspect').click()
                expect(row.locator('button')).to_have_count(2)
                row.scroll_into_view_if_needed()
                assert not scan(page), (width, height, theme, language, format_rows(scan(page)))
                page.locator('#city-tab-layers').click()
                expect(choice).to_be_visible()
                choice.scroll_into_view_if_needed()
                assert not scan(page), (width, height, theme, language, format_rows(scan(page)))
