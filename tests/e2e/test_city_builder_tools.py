"""The city builder's authoring tools (Delta V15, workstream C): paint a district, draw an
arterial, fill a planned district and regenerate it, undo and redo, eras with a second
wall circuit, and a responsiveness probe with the plan drawn over a large city. Every
edit is planned by the engine as it is made."""
import pytest
from canvas_desk import city_tab

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, PROBE, status, tiles_settled
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

INTENT = f'{BUILDER}.editor.intent'


def open_builder(atlas_page, *, settings=True):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    if settings:
        page.locator('#city-settings-toggle').click()
    return page


def generate(page, people, water='none', timeout=120000):
    page.locator('#city-name').fill('Saltmere')
    page.locator('#city-population').fill(str(people))
    page.locator('#city-water').select_option(water)
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ', timeout=timeout)
    tiles_settled(page)


def view_box(page):
    """The view's box and the middle of the part of it on screen: on a short
    window the view runs on below the window's foot."""
    box = page.locator('#city-view').bounding_box()
    bottom = min(box['y'] + box['height'], page.viewport_size['height'])
    return box, box['x'] + box['width'] / 2, (max(box['y'], 0) + bottom) / 2


def lasso(page, cx, cy, r):
    page.mouse.move(cx - r, cy - r)
    page.mouse.down()
    for x, y in ((cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r), (cx - r, cy - r + 4)):
        page.mouse.move(x, y, steps=8)
    page.mouse.up()


def idle(page):
    page.wait_for_function(f'!{BUILDER}.editor.busy')


@pytest.mark.viewports('desktop', 'laptop', reason='drawing on the map; the phone layout is scanned inside the journey')
def test_paint_draw_regenerate_undo_eras_and_walls(atlas_page):
    page = open_builder(atlas_page)
    # Nothing is open: the tools wait for a city.
    assert page.locator('[data-tool="district"]').is_disabled()
    page.locator('#city-population-scale').fill('1000')
    assert page.locator('#city-population').input_value() == '2000000'
    page.get_by_label('City settings').get_by_role('button', name='Village', exact=True).click()
    assert page.locator('#city-population').input_value() == '800'
    generate(page, 30000, water='coast')
    box, cx, cy = view_box(page)

    # Paint a docks district by lassoing round part of the town.
    page.locator('body').press('d')
    page.wait_for_function(f"{BUILDER}.editor.tool==='district'")
    page.locator('#city-tool-options').get_by_role('button', name='Docks', exact=True).click()
    # Read where the plan is once its tool is open: the stage's bars above
    # it settle after the first plan is drawn.
    box, cx, cy = view_box(page)
    lasso(page, cx, cy, 80)
    page.wait_for_function(f'{INTENT}.districts.length===1')
    painted = page.evaluate(f'{INTENT}.districts[0]')
    assert painted['type'] == 'docks' and painted['pattern'] == 'grid' and len(painted['polygon']) >= 3
    assert page.locator('.city-ov-district').count() == 1
    status(page, 'Paint Docks district.')
    idle(page)
    assert page.evaluate(f"{BUILDER}.state.doc.header.plan.districts.some(d=>d.type==='docks')")
    assert 'Paint Docks district' in page.locator('#city-history').inner_text()

    # Draw a locked high road through it: three clicks and Enter.
    page.locator('body').press('a')
    for dx in (-200, 0, 220):
        page.mouse.click(cx + dx, cy + dx / 10)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.arterials.length===1')
    road = page.evaluate(f'{INTENT}.arterials[0]')
    assert road['class'] == 'high' and road['locked'] is True and len(road['points']) == 3
    idle(page)

    # Fill the planned district as an old town with a grid, then regenerate only it.
    page.locator('body').press('f')
    page.locator('#city-tool-options').get_by_role('button', name='Old town', exact=True).click()
    page.locator('#city-tool-options select').first.select_option('grid')
    # Click inside a planned district the painted one does not cover.
    spot = page.evaluate(f"""(()=>{{const b={BUILDER},h=b.state.doc.header,r=b.view.host.getBoundingClientRect();
      for(const d of h.plan.districts){{if(d.type==='network')continue;
        const ring=d.boundary||[];let x=0,y=0;for(const p of ring){{x+=p[0];y+=p[1];}}x/=ring.length;y/=ring.length;
        const hit=b.overlay.districtAt([x,y]);if(!hit||hit.kind!=='planned')continue;
        const s=b.view.toScreen([x,y]);if(s[0]<20||s[1]<20||s[0]>r.width-20||s[1]>r.height-20)continue;
        return [r.left+s[0],r.top+s[1]];}}return null;}})()""")
    assert spot, 'a planned district on screen'
    page.mouse.click(*spot)
    page.wait_for_function(f"{INTENT}.districts.some(d=>!d.polygon&&d.type==='old-town'&&d.pattern==='grid')")
    idle(page)
    filled = page.evaluate(f"{INTENT}.districts.find(d=>!d.polygon&&d.type==='old-town').id")
    entry = f"{BUILDER}.state.doc.header.plan.districts.find(d=>d.id==='{filled}')"
    page.locator('body').press('v')
    page.evaluate(f"{BUILDER}.editor.select({{kind:'districts',id:'{filled}'}})")
    before = page.evaluate(entry)
    page.locator('#city-inspector').get_by_role('button', name='Regenerate district', exact=True).click()
    status(page, f'Planned district {filled} again')
    tiles_settled(page)
    after = page.evaluate(entry)
    assert after['sha256'] != before['sha256'] and after['revision'] == before['revision'] + 1
    assert page.evaluate(f"""async()=>{{
      const raw={BUILDER}.state.doc.chunks.get('{filled}');
      const digest=await crypto.subtle.digest('SHA-256',raw);
      return [...new Uint8Array(digest)].map(b=>b.toString(16).padStart(2,'0')).join('');}}""") == after['sha256']

    # Undo the regeneration with the keyboard: the old chunk is back; redo brings the new one.
    page.keyboard.press('Control+z')
    page.wait_for_function(f"{entry}.sha256==='{before['sha256']}'")
    page.keyboard.press('Control+Shift+z')
    page.wait_for_function(f"{entry}.sha256==='{after['sha256']}'")
    idle(page)
    # Undo back past the road: it goes, and comes back on redo.
    page.get_by_role('button', name='Undo', exact=True).click()
    idle(page)
    page.get_by_role('button', name='Undo', exact=True).click()
    idle(page)
    page.get_by_role('button', name='Undo', exact=True).click()
    page.wait_for_function(f'{INTENT}.arterials.length===0')
    page.get_by_role('button', name='Redo', exact=True).click()
    page.wait_for_function(f'{INTENT}.arterials.length===1')

    # Eras, and a second wall circuit for a later era.
    city_tab(page, 'history')
    page.get_by_role('button', name='Add an era', exact=True).click()
    page.wait_for_function(f'{INTENT}.eras.length===3')
    page.locator('body').press('w')
    options = page.locator('#city-tool-options')
    options.locator('select').first.select_option('e1')
    options.get_by_role('button', name='Plan a circuit for me', exact=True).click()
    page.wait_for_function(f'{INTENT}.walls.length===1')
    page.locator('body').press('w')
    options.locator('select').first.select_option('e2')
    for dx, dy in ((-260, -200), (260, -200), (260, 200), (-260, 200)):
        page.mouse.click(cx + dx, cy + dy)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.walls.length===2')
    walls = page.evaluate(f'{INTENT}.walls')
    assert [w['era'] for w in walls] == ['e1', 'e2']
    assert walls[0]['circuit'] == 'auto' and len(walls[1]['circuit']) == 4
    # A click on the selected wall's line places a gate there.
    page.mouse.click(cx, cy - 200)
    page.wait_for_function(f'{INTENT}.walls[1].gates.length===1')
    # "Show the city then": the founding era hides the later era's wall. The founding
    # wall, laid by the planner, is drawn on the engine's circuit.
    idle(page)
    walls = page.locator('.city-ov-wall').count()
    assert walls == 2
    city_tab(page, 'history')
    page.locator('.city-era-show').first.click()
    assert page.evaluate(f'{BUILDER}.editor.eraView') == 0
    assert page.locator('.city-ov-wall').count() == walls - 1
    page.locator('.city-era-show').first.click()
    assert page.locator('.city-ov-wall').count() == walls

    # Essentials hides the eras strip behind "N more tools"; the plan itself stays.
    page.evaluate("""(surface) => {
      const key = 'cartovox.appPreferences.v1';
      const prefs = JSON.parse(localStorage.getItem(key) || '{}');
      prefs.workspace = {...(prefs.workspace || {}), surface};
      localStorage.setItem(key, JSON.stringify(prefs));
      dispatchEvent(new StorageEvent('storage', {key}));
    }""", 'essentials')
    more = page.locator('#city-more')
    more.wait_for()
    assert page.locator('#city-eras').is_hidden()
    assert 'more tools' in more.inner_text()
    more.click()
    assert page.locator('#city-eras').is_visible()
    page.evaluate("""(surface) => {
      const key = 'cartovox.appPreferences.v1';
      const prefs = JSON.parse(localStorage.getItem(key) || '{}');
      prefs.workspace = {...(prefs.workspace || {}), surface};
      localStorage.setItem(key, JSON.stringify(prefs));
      dispatchEvent(new StorageEvent('storage', {key}));
    }""", 'everything')
    more.wait_for(state='hidden')

    # Shortcuts dialog opens with ? and closes with its close button.
    page.locator('body').press('?')
    dialog = page.locator('#city-shortcuts')
    assert dialog.is_visible()
    dialog.get_by_role('button', name='Close keyboard shortcuts').click()
    assert dialog.is_hidden()

    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('body').press('d')
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 1440, 'height': 900})

    # Save, reopen: the plan and the regenerated district come back.
    page.locator('body').press('Escape')
    page.get_by_role('button', name='Save city', exact=True).click()
    status(page, 'Saved Saltmere.')
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    sha = page.evaluate(f'{BUILDER}.state.doc.header.plan.districts[0].sha256')
    with navigating(atlas_page):
        page.goto(f"{atlas_page.server.url.rstrip('/')}/city-builder.html?city={city_id}")
    status(page, 'Opened Saltmere.')
    assert page.evaluate(f'{INTENT}.walls.length') == 2
    assert page.evaluate(f'{INTENT}.arterials.length') == 1
    assert page.evaluate(f'{BUILDER}.state.doc.header.plan.districts[0].sha256') == sha


@pytest.mark.viewports('desktop', reason='a timing probe, measured once')
@pytest.mark.solo
def test_the_tools_stay_responsive_on_a_large_city(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 1000000, timeout=180000)
    box, cx, cy = view_box(page)
    # Edit to visible: a painted district is on screen within a frame or two.
    page.locator('body').press('d')
    page.evaluate("""() => {
      const overlay = window.CartoVoxCityBuilder.overlay;
      window.__drawn = [];
      const draw = overlay.draw.bind(overlay);
      overlay.draw = () => { const t0 = performance.now(); draw(); window.__drawn.push(performance.now() - t0); };
      document.querySelector('.city-overlay').addEventListener('pointerup', () => { window.__released = performance.now(); }, {capture: true});
      window.__painted = new Promise(resolve => new MutationObserver((_, obs) => {
        if (document.querySelector('.city-ov-district')) { obs.disconnect(); resolve(performance.now()); }
      }).observe(document.querySelector('.city-overlay'), {subtree: true, childList: true}));
    }""")
    lasso(page, cx, cy, 120)
    painted = page.evaluate('window.__painted')
    released = page.evaluate('window.__released')
    assert painted - released < 150, (painted, released)
    page.locator('body').press('a')
    for dx in (-240, 0, 240):
        page.mouse.click(cx + dx, cy + 40)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.arterials.length===1')
    # Redrawing the plan walks the plan, never the city.
    assert max(page.evaluate('window.__drawn')) < 16, page.evaluate('window.__drawn')
    page.locator('body').press('v')
    # Pan and zoom with the plan drawn over a million people.
    probe = page.evaluate(PROBE, 2)
    assert probe['frames'] > 30
    assert probe['drawP95'] < 16.7, probe
    # Undo shows as quickly as the edit: the plan on the map at once (measured in the
    # page, from the key to the plan drawn), the city after it.
    page.evaluate("""() => {
      window.__undoAt = null; window.__shownAt = null;
      document.addEventListener('keydown', () => { window.__undoAt = performance.now(); }, {capture: true, once: true});
      window.CartoVoxCityBuilder.editor.addEventListener('preview', () => {
        if (window.__shownAt === null && !document.querySelector('.city-ov-road')) window.__shownAt = performance.now();
      });
    }""")
    page.keyboard.press('Control+z')
    page.wait_for_function('window.__shownAt !== null')
    shown = page.evaluate('window.__shownAt - window.__undoAt')
    assert shown < 150, shown
    page.wait_for_function(f'{INTENT}.arterials.length===0')
