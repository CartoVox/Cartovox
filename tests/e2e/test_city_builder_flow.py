"""The city builder (Delta V15, Phase 0): generate a city, save it, reopen it, and pan and
zoom it through tiles, with a frame-time probe on the compositor."""
import pytest
from canvas_desk import city_settings
from canvas_gestures import check_panning, pinch

from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

BUILDER = 'window.CartoVoxCityBuilder'

# Pan and zoom on every animation frame for `seconds`; the gaps between frames, the
# compositor's own time per frame, and the tiles drawn meanwhile.
PROBE = """async (seconds) => {
  const view = window.CartoVoxCityBuilder.view, [cw, ch] = view.size;
  // Include visible tile timings since open. A warm pan can be entirely
  // cache hits. Speculative neighbours are outside both measurements.
  const {cacheHits, cacheMisses, blankFrames} = view.metrics;
  view.metrics.frameMs = [];
  const gaps = []; let last = performance.now(); const start = last;
  await new Promise(resolve => {
    function step(now) {
      gaps.push(now - last); last = now;
      const t = (now - start) / 1000;
      view.panBy(Math.cos(t * 1.7) * 12, Math.sin(t * 1.1) * 9);
      view.zoomAt(Math.exp(Math.sin(t * 2) * 0.04), cw / 2, ch / 2);
      if (t < seconds) requestAnimationFrame(step); else resolve();
    }
    requestAnimationFrame(step);
  });
  const sorted = list => [...list].sort((a, b) => a - b);
  const p95 = list => list.length ? sorted(list)[Math.floor(.95 * (list.length - 1))] : 0;
  const hits = view.metrics.cacheHits - cacheHits, misses = view.metrics.cacheMisses - cacheMisses;
  return {frames: gaps.length, gapP95: p95(gaps.slice(2)), drawP95: p95(view.metrics.frameMs),
          tileP95: p95(view.metrics.tileMs), cacheHitRate: hits / (hits + misses || 1),
          cachePeak: view.metrics.cachePeak, blankFrames: view.metrics.blankFrames - blankFrames};
}"""


def status(page, prefix, timeout=120000):
    page.wait_for_function('(prefix)=>document.getElementById("city-status").textContent.startsWith(prefix)',
                           arg=prefix, timeout=timeout)


def tiles_settled(page):
    # Street names update the overlay without invalidating tile bitmaps.
    page.wait_for_function(f'!{BUILDER}.state.naming && {BUILDER}.view.cache.size>0 && {BUILDER}.view.pending.size===0'
                           f' && !{BUILDER}.view.frameQueued && !{BUILDER}.view.gesturing', timeout=60000)


@pytest.mark.viewports("desktop", "laptop", "minimum", reason="Fit depends on the space beside the city controls.")
@pytest.mark.solo
@pytest.mark.parametrize("population", [3000, 8000, 30000, 60000])
def test_fitted_towns_show_houses_on_an_ordinary_screen(atlas_page, population):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-seed').fill('42')
    page.locator('#city-population').fill(str(population))
    page.locator('#city-water').select_option('coast' if population == 8000 else 'river')
    page.locator('#city-generate').click()
    status(page, 'Planned ')
    tiles_settled(page)
    assert page.evaluate('devicePixelRatio') == 1
    assert page.evaluate(f'{BUILDER}.view.viewport.lod') in ('buildings', 'full'), population


@pytest.mark.solo
@pytest.mark.viewports('desktop', reason='Tests the camera clock and reduced motion independently of the layout.')
def test_city_camera_eases_crossfades_and_honours_reduced_motion(atlas_page):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('8000')
    page.locator('#city-generate').click()
    status(page, 'Planned ')
    tiles_settled(page)
    page.emulate_media(reduced_motion='no-preference')
    result = page.evaluate("""async () => {
      const v = window.CartoVoxCityBuilder.view, root = document.documentElement;
      root.removeAttribute('data-motion');
      root.style.setProperty('--dur-1', '200ms');
      const centre = v.centre, start = v.mpp, end = start / 2;
      const mid = [], alphas = [], draw = v._blit;
      v._blit = function(...args) {
        alphas.push(this.ctx.globalAlpha);
        return draw.apply(this, args);
      };
      const move = v.animateTo(centre, end, 180);
      while (v.animation) {
        await new Promise(requestAnimationFrame);
        if (v.mpp > end && v.mpp < start) mid.push(v.mpp);
      }
      while (v.frameQueued || v.pending.size) await new Promise(requestAnimationFrame);
      const eased = await move && mid.length > 0 && v.mpp === end;
      const blended = alphas.some(x => x > 0 && x < 1);
      const interrupted = v.animateTo([5, 4], start, 500);
      v.panBy(1, 0);
      root.dataset.motion = 'reduce';
      alphas.length = 0;
      const snap = v.animateTo(centre, start, 500);
      const immediate = v.mpp === start && !v.animation;
      while (v.frameQueued || v.pending.size) await new Promise(requestAnimationFrame);
      v._blit = draw;
      root.removeAttribute('data-motion');
      return [eased, blended, !await interrupted, immediate, await snap,
              alphas.length > 0 && alphas.every(x => x === 1)];
    }""")
    assert all(result), result
    page.emulate_media(reduced_motion='reduce')
    assert page.evaluate("""() => {
      const v = window.CartoVoxCityBuilder.view, m = v.mpp / 2;
      v.animateTo(v.centre, m, 500);
      return !v.animation && v.mpp === m;
    }""")


@pytest.mark.solo
@pytest.mark.viewports('desktop', reason='One million people at the two pixel ratios of the audit.')
@pytest.mark.parametrize('dpr', [1, 2])
def test_metropolis_compositor_has_no_blank_wheel_frames(atlas_page, dpr):
    page = atlas_page.page.context.browser.new_page(
        viewport={'width': 1440, 'height': 900}, device_scale_factor=dpr)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('dialog', lambda dialog: dialog.accept())
    try:
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
        page.wait_for_function(f'!!{BUILDER}')
        page.locator('#city-settings-toggle').click()
        page.locator('#city-population').fill('1000000')
        page.locator('#city-water').select_option('coast')
        page.locator('#city-seed').fill('42')
        page.locator('#city-generate').click()
        status(page, 'Planned ')
        tiles_settled(page)
        page.evaluate(f'window.cityView = {BUILDER}.view')
        page.wait_for_function('!cityView.prefetchTimer && !cityView.pending.size && !cityView.frameQueued')
        # Chromium delivers wheel deltas in CSS pixels at the page's scale.
        start, blanks, levels = page.evaluate("""() => {
          const v = cityView;
          return [v.mpp, v.metrics.blankFrames,
                  [...new Set([...v.cache.values()].map(t => t.z - v.viewport.z))]];
        }""")
        assert set(levels) == {-1, 0, 1}
        box = page.locator('#city-view').bounding_box()
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        for _ in range(30):
            page.mouse.wheel(0, -100 * dpr)
        page.wait_for_function('(start) => cityView.mpp < start / 10', arg=start)
        tiles_settled(page)
        assert page.evaluate('cityView.metrics.blankFrames') == blanks
        for _ in range(30):
            page.mouse.wheel(0, 100 * dpr)
        page.wait_for_function('(start) => cityView.mpp > start / 4', arg=start)
        tiles_settled(page)
        assert page.evaluate('cityView.metrics.blankFrames') == blanks
        probe = page.evaluate(PROBE, 2)
        assert probe['drawP95'] <= 16 and probe['blankFrames'] == 0, probe
        assert probe['tileP95'] > 0 and 0 < probe['cacheHitRate'] <= 1, probe
        assert 0 < probe['cachePeak'] <= 256, probe
        assert not errors, errors
    finally:
        page.close()


@pytest.mark.solo
def test_city_builder_generates_saves_reopens_and_draws_through_tiles(atlas_page):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    # A blank page offers the quick town (E5) in place of the empty note.
    page.locator('#city-quick').wait_for()
    page.locator('#city-name').fill('Harrowgate')
    page.locator('#city-population').fill('30000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    assert page.locator('#city-empty').is_hidden()
    stats = page.locator('#city-stats').inner_text()
    assert 'People' in stats and 'Buildings' in stats and 'Generated in' in stats
    tiles_settled(page)
    # The readout follows the detail band on screen.
    lod = page.evaluate(f'{BUILDER}.view.viewport.lod')
    assert page.locator('#city-scale').inner_text().endswith(
        {'overview': 'Overview', 'blocks': 'Blocks', 'buildings': 'Buildings', 'full': 'Full detail'}[lod])
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    assert scan(page) == [], format_rows(scan(page))

    # The inspector reserves its own column. Settings slides over the sheet.
    assert page.locator('#city-new').is_hidden()
    assert page.locator('#city-current').is_visible()
    assert page.locator('#city-current legend').inner_text() == 'This city'
    # Folding a drawer leaves the camera and the sheet in place.
    size = page.viewport_size
    page.set_viewport_size({'width': 2560, 'height': 1440})
    sheet = page.locator('#city-view').bounding_box()
    assert sheet['width'] > 2100 and sheet['height'] > 1150, sheet
    assert page.evaluate('document.documentElement.scrollHeight <= innerHeight + 1')
    toggle = page.locator('#city-settings-toggle')
    toggle.click()
    assert page.locator('#city-settings-panel').is_hidden()
    assert page.locator('#city-view').bounding_box() == sheet
    page.set_viewport_size(size)

    # The names are drawn over the tiles, and none lies under the map key or the cartouche.
    page.evaluate("async()=>{window.__cityLabels=await import('./cartovox-city-labels.js');}")
    page.locator('#city-key-toggle').click()
    page.wait_for_function(f"""(()=>{{const v={BUILDER}.view,n=v.names;
      return v.legendKeys.length>0&&n&&n.generation===v.generation&&n.labels.length>0
        &&n.labels.every(l=>!window.__cityLabels.labelCovered(l,v.furnitureAvoid));}})()""", timeout=30000)
    page.locator('#city-key-toggle').click()

    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    page.get_by_role('button', name='Save city', exact=True).click()
    status(page, 'Saved Harrowgate.')
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    assert city_id.startswith('city_')
    assert page.locator('#city-saved').input_value() == city_id
    city_settings(page, False)
    more = page.locator('#city-view-more')
    more.click()
    wheel = page.get_by_role('combobox', name='Scroll wheel')
    assert wheel.input_value() == 'auto'
    assert wheel.get_attribute('data-tip')  # the title, as the page's tooltip holds it
    wheel.select_option('pan')
    more.click()
    saved_sha = page.evaluate(f'Object.fromEntries({BUILDER}.state.doc.header.plan.districts.map(d=>[d.id,d.sha256]))')

    with navigating(atlas_page):
        page.goto(f'{base}/city-builder.html?city={city_id}')
    status(page, 'Opened Harrowgate.')
    # Every ward came back from the server byte for byte.
    reopened_sha = page.evaluate(f"""async()=>{{
      const hashes={{}};
      for(const [id,raw] of {BUILDER}.state.doc.chunks){{
        const digest=await crypto.subtle.digest('SHA-256',raw);
        hashes[id]=[...new Uint8Array(digest)].map(b=>b.toString(16).padStart(2,'0')).join('');
      }}
      return hashes;}}""")
    assert reopened_sha == saved_sha
    assert page.locator('#city-settings-panel').is_hidden()
    city_settings(page)
    assert page.locator('#city-name').input_value() == 'Harrowgate'
    assert page.locator('#city-population').input_value() == '30000'
    assert page.locator('#city-water').input_value() == 'river'
    city_settings(page, False)
    assert 'Stored size' in page.locator('#city-stats').inner_text()
    tiles_settled(page)

    more.click()
    assert wheel.input_value() == 'pan'
    more.click()

    # Keyboard: plus zooms in, 0 fits again.
    fitted = page.evaluate(f'{BUILDER}.view.mpp')
    page.locator('#city-view').focus()
    page.keyboard.press('+')
    page.keyboard.press('+')
    assert page.evaluate(f'{BUILDER}.view.mpp') < fitted
    page.keyboard.press('0')
    assert abs(page.evaluate(f'{BUILDER}.view.mpp') - fitted) < 1e-9

    # Wheel in towards the middle and drag: the view follows, and buildings draw once it settles.
    box = page.locator('#city-view').bounding_box()
    cx, cy = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(cx, cy)
    for _ in range(30):
        pinch(page, -12)
    page.wait_for_function(f"{BUILDER}.view.mpp < {fitted} / 10")
    # Even with the drawing overlay up, Space and middle button pan without
    # adding a district. Automatic scrolling pans on both trackpad axes.
    page.locator('[data-tool="district"]').click()
    more.click()
    wheel.select_option('auto')
    more.click()
    page.locator('#city-view').focus()
    check_panning(page, cx, cy, f'{BUILDER}.view.centre[0] / {BUILDER}.view.mpp')
    assert page.evaluate(f'{BUILDER}.state.saved')
    page.locator('[data-tool="select"]').click()
    page.mouse.move(cx, cy)
    before = page.evaluate(f'{BUILDER}.view.centre')
    page.mouse.down()
    page.mouse.move(cx + 120, cy + 60, steps=12)
    page.mouse.up()
    assert page.evaluate(f'{BUILDER}.view.centre') != before
    page.wait_for_function(f"{BUILDER}.view.viewport.lod==='buildings'||{BUILDER}.view.viewport.lod==='full'")
    page.wait_for_function(f'!{BUILDER}.view.gesturing')
    tiles_settled(page)

    # A click picks what is under it and names it by its stable id.
    page.evaluate(f"{BUILDER}.view.addEventListener('pick',e=>{{window.__picked=e.detail;}})")
    page.mouse.click(cx, cy)
    page.wait_for_function('window.__picked!==undefined')
    picked = page.evaluate('window.__picked')
    assert picked['feature'] is None or picked['feature']['id'].split(':')[0] in saved_sha

    probe = page.evaluate(PROBE, 1.5)
    assert probe['frames'] > 30
    # The compositor's own work per frame stays far inside a 60 fps budget.
    assert probe['drawP95'] < 16.7, probe


def test_the_water_menus_island_builds_a_town_on_an_island_with_its_causeway(atlas_page):
    """Water: Island (Delta V16) plans the town on an island with the sea on every side
    but its causeway's, and the menu still reads Island once the town is drawn."""
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-name').fill('Holmwick')
    page.locator('#city-population').fill('2000')
    page.locator('#city-water').select_option('island')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)
    found = page.evaluate(f"""(()=>{{
      const h={BUILDER}.state.doc.header,water=h.recipe.waterSystem||{{}};
      const inRing=(p,r)=>{{let s=false;for(let i=0,j=r.length-1;i<r.length;j=i++){{const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])s=!s;}}return s;}};
      const sea=({BUILDER}.state.doc.terrain?.water||[]).filter(w=>w.kind==='sea'&&w.polygon);
      const sides=[0,90,180,270].map(d=>[Math.cos(d*Math.PI/180)*500,Math.sin(d*Math.PI/180)*500]).filter(p=>sea.some(w=>inRing(p,w.polygon))).length;
      return {{surface:water.surface,form:water.shoreForm,sea:sea.length,sides,people:h.population.placed,menu:document.getElementById('city-water').value}};
    }})()""")
    assert found['surface'] == 'coast' and found['form'] == 'island', found
    # One sea round the town on at least three sides; the fourth carries the causeway.
    assert found['sea'] == 1 and found['sides'] >= 3, found
    assert found['people'] >= 1600, found
    assert found['menu'] == 'island', found
    assert scan(page) == [], format_rows(scan(page))

    # The sheet's season (Delta V16): winter is the style under snow, and back to summer
    # is the style as it was.
    style = page.evaluate(f'{BUILDER}.view.style')
    # The season is in the map strip's More menu.
    page.locator('#city-view-more').click()
    page.locator('#city-season').select_option('winter')
    page.wait_for_function(f"{BUILDER}.view.style==='{style}@winter'")
    tiles_settled(page)
    assert page.evaluate(f'{BUILDER}.state.doc.header.style.palette') == style + '@winter'
    page.locator('#city-season').select_option('summer')
    page.wait_for_function(f"{BUILDER}.view.style==='{style}'")
    assert scan(page) == [], format_rows(scan(page))


def test_city_builder_inspector_panel_hides_reopens_and_persists(atlas_page):
    """Right-hand Inspector panel hides via header ×, reopens via map-edge handle or I, survives reload, and keeps map key clear."""
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')

    # No redundant "City builder" tooltip over top-left title or current rail link.
    for selector in ('.studio-head h1', '.city-rail-hierarchy'):
        assert not page.locator(selector).get_attribute('title'), selector
        assert not page.locator(selector).get_attribute('data-tip'), selector

    panel = page.locator('#city-inspection-panel')
    reopen = page.locator('#city-inspection-reopen')
    close_btn = page.locator('#city-inspection-close')

    # Ensure panel starts open on desktop/laptop (on compact, open it first so the hide flow runs everywhere).
    if panel.is_hidden():
        reopen.click()
    assert panel.is_visible()
    assert reopen.is_hidden()

    # Hide via the panel's own close button; reopen handle appears on the map edge.
    close_btn.click()
    assert panel.is_hidden()
    assert reopen.is_visible()
    assert page.locator('#city-inspection-toggle').get_attribute('aria-expanded') == 'false'

    # Hidden choice survives a reload.
    with navigating(atlas_page):
        page.reload()
    page.wait_for_function(f'!!{BUILDER}')
    assert panel.is_hidden()
    assert reopen.is_visible()

    # Reopen via the map-edge handle and confirm open state survives a reload.
    reopen.click()
    assert panel.is_visible()
    assert reopen.is_hidden()
    assert page.locator('#city-inspection-toggle').get_attribute('aria-expanded') == 'true'
    with navigating(atlas_page):
        page.reload()
    page.wait_for_function(f'!!{BUILDER}')
    assert panel.is_visible()
    assert reopen.is_hidden()

    # Keyboard shortcut I toggles the panel and appears in the shortcuts dialog.
    page.locator('#city-view').focus()
    page.keyboard.press('i')
    assert panel.is_hidden()
    assert reopen.is_visible()
    page.keyboard.press('i')
    assert panel.is_visible()
    assert reopen.is_hidden()
    page.locator('#city-shortcuts-open').click()
    assert 'Show or hide the Inspector panel' in page.locator('#city-shortcuts').inner_text()
    page.locator('#city-shortcuts [data-panel-close]').click()

    # Generate a quick city and check that the map key stays clear of the open Inspector panel.
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    page.locator('#city-name').fill('Clearport')
    page.locator('#city-population').fill('1500')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)
    if panel.is_hidden():
        reopen.click()
    page.locator('#city-key-toggle').click()
    page.wait_for_function(f"{BUILDER}.view.legendKeys.length > 0", timeout=30000)
    clearance = page.evaluate(f"""(() => {{
      const v = {BUILDER}.view;
      const p = document.getElementById('city-inspection-panel').getBoundingClientRect();
      const h = document.getElementById('city-view').getBoundingClientRect();
      return {{ rightClearance: v.rightClearance, panelLeft: p.left, viewRight: h.right, panelWidth: p.width, viewWidth: h.width }};
    }})()""")
    assert clearance['panelWidth'] > 0
    overlap = clearance['viewRight'] - clearance['panelLeft']
    if overlap > clearance['viewWidth'] / 2:
        # A panel over most of a phone's map lies over the furniture, which keeps its
        # own places (tests/e2e/test_city_builder_phone_furniture.py).
        assert clearance['rightClearance'] == 0, clearance
    else:
        assert clearance['rightClearance'] >= overlap, clearance
    assert scan(page) == [], format_rows(scan(page))


def test_area_drives_the_saved_plan_in_the_selected_units(atlas_page):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    area = page.locator('#city-area')
    assert area.input_value() == ''
    page.locator('#city-population').fill('3000')
    area.fill('0.04')
    assert 'Unusual population density.' in page.locator('#city-area-density').inner_text()
    area.fill('1.2')
    assert page.locator('#city-area-density').inner_text() == '2,500 people/km²'
    # The embedded builder receives the host's unit preference on its root.
    page.evaluate("document.documentElement.setAttribute('data-unit-system', 'imperial')")
    assert page.get_by_label('Area (mi²)', exact=True).is_visible()
    assert float(area.input_value()) == pytest.approx(1.2 / 2.589988110336)
    area.fill('0.5')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    stats = page.locator('#city-stats').inner_text()
    assert 'Aimed 0.5 mi², built ' in stats and 'people/mi²' in stats
    assert page.evaluate(f'{BUILDER}.state.doc.header.recipe.settlement.targetAreaKm2') == pytest.approx(1.294994055168)
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    page.locator('#city-save').click()
    status(page, 'Saved ')
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html?city=' + city_id)
    status(page, 'Opened ')
    assert float(area.input_value()) == pytest.approx(1.294994055168)
    assert 'people/km²' in page.locator('#city-stats').inner_text()


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_city_desk_reserves_the_sheet_and_replans_this_city(atlas_page):
    from canvas_desk import city_tab
    from test_city_builder_tools import generate, open_builder

    page = open_builder(atlas_page)
    width = page.viewport_size['width']
    page.set_viewport_size({'width': width, 'height': {960: 640, 1280: 800, 1440: 900}[width]})
    generate(page, 1200, 'coast')
    assert page.locator('#city-settings-panel').is_hidden()
    assert page.locator('#city-new').is_hidden()
    panel = page.locator('#city-inspection-panel')
    assert panel.is_hidden() == (width <= 1280)
    sheet = page.locator('#city-view').bounding_box()
    assert sheet['width'] >= width * .70, sheet
    edge = page.locator('#city-inspection-reopen' if panel.is_hidden() else '#city-inspection-panel').bounding_box()
    assert sheet['x'] + sheet['width'] <= edge['x'] + 1
    if panel.is_hidden():
        assert edge['width'] == 40
    city_settings(page)
    seed = page.locator('#city-seed')
    old = seed.input_value()
    page.locator('#city-roll-seed').click()
    assert seed.input_value() != old
    assert str(page.evaluate(f'{BUILDER}.state.doc.header.recipe.seed')) == old
    new = seed.input_value()
    page.locator('#city-generate').click()
    page.locator('#city-replan [value=replace]').click()
    page.wait_for_function(f'{BUILDER}.state.doc.header.recipe.seed === {new} && !{BUILDER}.state.busy')
    assert page.locator('#city-settings-panel').is_hidden()
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    page.wait_for_function("document.documentElement.lang==='de'")
    assert scan(page) == [], format_rows(scan(page))
    city_settings(page)
    assert scan(page) == [], format_rows(scan(page))
    city_tab(page, 'inspect')
    page.locator('#city-tab-inspect').press('ArrowRight')
    assert page.locator('#city-pane-tool').is_visible()
    for tab in ['layers', 'history', 'inspect']:
        city_tab(page, tab)
        assert page.locator(f'#city-pane-{tab}').is_visible()
        assert scan(page) == [], format_rows(scan(page))


@pytest.mark.viewports('desktop', reason='The order of the naming and save responses is independent of layout.')
def test_saving_while_names_are_in_flight_keeps_them_in_the_saved_city(atlas_page):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.evaluate("""() => {
      const fetch = window.fetch;
      const held = new Promise(resolve => window.finishNaming = resolve);
      window.fetch = async (...args) => {
        const response = await fetch(...args);
        if (String(args[0]).endsWith('/api/city-names')) {
          window.namesReady = true;
          await held;
        }
        return response;
      };
    }""")
    page.locator('#city-population').fill('3000')
    page.locator('#city-generate').click()
    page.wait_for_function('window.namesReady')
    page.locator('#city-save').click()
    page.evaluate('finishNaming()')
    status(page, 'Saved ')
    page.wait_for_function(f'!!{BUILDER}.state.tongue')
    result = page.evaluate("""async () => {
      const {loadCity}=await import('./cartovox-city-store.js');
      const {state}=window.CartoVoxCityBuilder;
      const file=await loadCity(state.doc.header.id);
      return {saved:state.saved,shown:state.doc.names.names,stored:file.names?.names};
    }""")
    assert result['saved']
    assert result['shown']
    assert result.get('stored') == result['shown']
