"""Scene Studio's first minute: a ready-made place and its time of day, at desk and laptop widths."""
import shutil

import pytest
from clipped_text import format_rows, scan
from test_art_capacity_flow import open_scene
from test_standalone_scene_flow import navigating

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


def test_a_ready_made_tavern_and_its_time_of_day_are_one_click(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    quick = page.locator('#scene-quick-start')
    assert quick.is_visible()
    assert page.locator('[data-scene-quick]').count() == 5

    assert page.locator('[data-scene-quick="tavern"]').text_content() == 'Tavern street'
    page.locator('[data-scene-quick="tavern"]').click()
    page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')")
    assert not quick.is_visible()
    # The full-sheet ground is locked: a Space-drag or a drag in Select
    # picked it up with the whole street (CS-3).
    ground = "window.CartoVoxSceneStudio.payload().appearance.objects.find(o => o.name === 'Ground')"
    assert page.evaluate(f"{ground}.locked") is True
    canvas = page.locator('#render-object-canvas'); canvas.focus(); page.keyboard.press('v')
    box = canvas.bounding_box(); x, y = box['x'] + box['width'] * .04, box['y'] + box['height'] * .96
    page.mouse.click(x, y)
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 120, y - 90, steps=6); page.mouse.up()
    page.keyboard.down(' '); page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 120, y - 90, steps=6)
    page.mouse.up(); page.keyboard.up(' ')
    assert page.evaluate(f"[{ground}.x, {ground}.y]") == [50, 50]
    assert page.locator('#scene-time-of-day').input_value() == 'evening'
    state = page.evaluate("""() => {
      const p=window.CartoVoxSceneStudio.payload();
      return {objects:p.appearance.objects.length, lights:p.appearance.lighting.lights.length,
        enabled:p.appearance.lighting.enabled, sun:p.appearance.scene_sun.azimuth,
        layers:p.layers, hasRelief:p.layers.includes('scene_relief')};
    }""")
    assert state['objects'] >= 20 and state['lights'] >= 4 and state['enabled'] is True
    assert state['hasRelief'] is True and state['layers'].count('scene_relief') == 1

    page.set_viewport_size({'width': 1440, 'height': 900})
    page.wait_for_timeout(700)
    page.screenshot(path=str(tmp_path / 'scene-first-minute-1440.png'))
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 960, 'height': 640})
    page.wait_for_timeout(700)
    page.screenshot(path=str(tmp_path / 'scene-first-minute-960.png'))
    assert page.locator('#scene-time-of-day').is_visible()
    assert scan(page) == [], format_rows(scan(page))

    # Time of day is one scene-wide edit: it moves the sun and turns the room's
    # ambience off by day, while the four braziers and forge stay as placed lights.
    page.locator('#scene-time-of-day').select_option('day')
    page.wait_for_function("document.querySelector('#scene-time-of-day').value === 'day'")
    day = page.evaluate("""() => {const p=window.CartoVoxSceneStudio.payload();
      return {sun:p.appearance.scene_sun.azimuth, lighting:p.appearance.lighting.enabled, lights:p.appearance.lighting.lights.length}; }""")
    assert day == {'sun': 180, 'lighting': False, 'lights': 5}, day


def test_every_ready_made_scene_renders_at_desk_and_laptop_sizes(atlas_page, tmp_path):
    """U4c: each starter is a complete place by day and a lit one by night."""
    page = atlas_page.page
    for value in ('tavern', 'market', 'gate', 'harbour', 'battlefield'):
        page.set_viewport_size({'width': 1440, 'height': 900})
        page = open_scene(atlas_page)
        page.locator(f'[data-scene-quick="{value}"]').click()
        page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')")
        assert page.evaluate("() => CartoVoxSceneStudio.payload().appearance.scene.canvas") == '3:2'
        assert 'scene_grid' not in page.evaluate("() => CartoVoxSceneStudio.payload().layers")
        # Every roof, door and prop is on the sheet; only the painted ground
        # and water may run past its edges. Plain artwork and its -1.1..1.1
        # pick rectangle share one transformed <g> (084a24df6), so measure
        # each object's drawn ink ([data-object-ink], use) projected into
        # the SVG viewBox rather than :scope > g's local bbox.
        outside = page.evaluate("""() => {
          const s=document.querySelector('#render-object-canvas'),v=s.viewBox.baseVal,bad=[];
          const inv=s.getScreenCTM()?.inverse();
          if(!inv)return [['no-screen-ctm']];
          for(const g of s.querySelectorAll('[data-object-id]')){
            const name=g.querySelector('title')?.textContent||'';
            if(/^(Ground|Harbour water|Low rise|Churned ground)/.test(name))continue;
            const parts=[...g.querySelectorAll('[data-object-ink], use')];
            if(!parts.length)continue;
            let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
            for(const el of parts){
              const r=el.getBoundingClientRect();
              for(const [cx,cy] of [[r.left,r.top],[r.right,r.top],[r.left,r.bottom],[r.right,r.bottom]]){
                const pt=new DOMPoint(cx,cy).matrixTransform(inv);
                if(pt.x<minX)minX=pt.x;if(pt.y<minY)minY=pt.y;
                if(pt.x>maxX)maxX=pt.x;if(pt.y>maxY)maxY=pt.y;
              }
            }
            if(minX<-1||minY<-1||maxX>v.width+1||maxY>v.height+1)
              bad.push([name,+minX.toFixed(1),+minY.toFixed(1),+(maxX-minX).toFixed(1),+(maxY-minY).toFixed(1)]);
          }
          return bad;
        }""")
        assert outside == [], (value, outside)
        # The starter is 3:2: at both widths the view is filled by the
        # drawing, with neither a large empty band nor a long scroll.
        for width, height in ((1440, 900), (960, 640)):
            page.set_viewport_size({'width': width, 'height': height})
            page.wait_for_timeout(250)
            fit = page.evaluate("""() => {
              const p=document.querySelector('#render-object-viewport').getBoundingClientRect();
              const c=document.querySelector('#render-object-canvas').getBoundingClientRect();
              return [p.height,c.height];
            }""")
            assert -28 <= fit[1] - fit[0] <= 24, (value, width, fit)
        for time in ('day', 'night'):
            page.locator('#scene-time-of-day').select_option(time)
            page.wait_for_timeout(500)
            if time == 'night':
                assert page.locator('[data-scene-lighting]').count() == 1
                assert page.locator('[data-window-glow]').count() == (8 if value == 'tavern' else 12 if value == 'market' else 4 if value == 'gate' else 8 if value == 'harbour' else 0)
            else:
                assert page.locator('[data-window-glow]').count() == 0
            page.set_viewport_size({'width': 1440, 'height': 900})
            page.wait_for_timeout(300)
            page.screenshot(path=str(tmp_path / f'u4b-{value}-{time}-1440.png'))
            assert scan(page) == [], format_rows(scan(page))
            page.set_viewport_size({'width': 960, 'height': 640})
            page.wait_for_timeout(300)
            page.screenshot(path=str(tmp_path / f'u4b-{value}-{time}-960.png'))
            assert scan(page) == [], format_rows(scan(page))


def test_harbour_ships_lie_in_the_water_at_the_quay(atlas_page):
    page = open_scene(atlas_page)
    page.locator('[data-scene-quick="harbour"]').click()
    page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')")
    # Plain artwork shares its <g> with the square -1.1..1.1 pick rect
    # (084a24df6), so measure the drawn ink ([data-object-ink], use) rather
    # than :scope > g, which would read the pick square on wide strips like Quay.
    boxes = page.evaluate("""() => {
      const s=document.querySelector('#render-object-canvas');
      const find=name=>[...s.querySelectorAll('[data-object-id]')]
        .find(g=>g.querySelector('title')?.textContent===name);
      const box=g=>{
        const rects=[...g.querySelectorAll('[data-object-ink], use')].map(el=>el.getBoundingClientRect());
        return {left:Math.min(...rects.map(r=>r.left)),top:Math.min(...rects.map(r=>r.top)),
          right:Math.max(...rects.map(r=>r.right)),bottom:Math.max(...rects.map(r=>r.bottom))};
      };
      return {canvas:s.getBoundingClientRect().toJSON(),water:box(find('Harbour water')),quay:box(find('Quay')),
        ships:[...s.querySelectorAll('[data-object-id]')]
          .filter(g=>g.querySelector('title')?.textContent==='Sailing ship').map(box)};
    }""")
    assert len(boxes['ships']) == 2, boxes
    canvas, water, quay = boxes['canvas'], boxes['water'], boxes['quay']
    # The visible water runs across the canvas and ends at the quay face.
    left, right = max(canvas['left'], water['left']), min(canvas['right'], water['right'])
    top, bottom = max(canvas['top'], water['top']), min(quay['top'], water['bottom'])
    for ship in boxes['ships']:
        assert left - 1 <= ship['left'] < ship['right'] <= right + 1, boxes
        assert top - 1 <= ship['top'] < ship['bottom'] <= bottom + 1.5, boxes
        assert quay['top'] - ship['bottom'] <= 2, boxes
    assert page.locator('[data-object-id]').filter(has_text='Mooring line').count() >= 2
    assert page.locator('[data-object-id]').filter(has_text='Gangplank').count() >= 1


def test_one_undo_takes_a_starter_back_and_a_town_scene_offers_none(atlas_page):
    """QA116S round 6: Undo refused a starter ("not a local scene"), and a town
    saved as a scene offered the starters over its streets, where one click
    laid a tavern over the town."""
    from test_city_styles_layout_flow import _generate, _open
    from canvas_desk import city_settings
    from test_standalone_scene_flow import navigating
    errors = []
    atlas_page.page.on('pageerror', lambda error: errors.append(str(error)))
    page = open_scene(atlas_page)
    page.locator('[data-scene-quick="market"]').click()
    page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')")
    page.locator('#btn-object-undo').click()
    page.wait_for_function("document.querySelector('#render-object-count').textContent.startsWith('0 /')")
    assert page.locator('#scene-quick-start').is_visible()
    assert not errors, errors

    page = _open(atlas_page)
    _generate(page, 'star-fort', 'Fortstad', population='3000', seed='42')
    page.wait_for_function('!window.CartoVoxCityBuilder.editor.busy && !window.CartoVoxCityBuilder.state.busy')
    city_settings(page)
    page.locator('#city-scene-save').scroll_into_view_if_needed()
    page.locator('#city-scene-save').click()
    page.locator('#city-scene-open').wait_for(state='visible', timeout=60_000)
    href = page.locator('#city-scene-open').get_attribute('href')
    held = []
    composition = '**/api/scenes/*/map-documents?id=composition'
    page.route(composition, lambda route: held.append(route), times=1)
    with navigating(atlas_page), page.expect_request(composition):
        page.goto(atlas_page.server.url.rstrip('/') + href)
    try:
        page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
        assert page.locator('#scene-editor').get_attribute('aria-busy') == 'true'
        assert page.locator('#scene-loading').is_visible()
    finally:
        held[0].continue_()
    page.locator('#scene-status').get_by_text('Fortstad is ready to edit.', exact=False).wait_for(timeout=60_000)
    assert page.evaluate("() => Boolean(CartoVoxSceneStudio.payload().appearance.reference?.data)")
    assert page.locator('#scene-quick-start').is_hidden()


def test_the_time_of_day_picker_follows_undo_and_redo(atlas_page):
    """QA116S round 6: Undo moved the sun back but the picker still said Evening."""
    page = open_scene(atlas_page)
    picker = page.locator('#scene-time-of-day')
    assert picker.input_value() == 'custom'
    picker.select_option('evening')
    page.wait_for_function("CartoVoxSceneStudio.payload().appearance.scene_sun?.azimuth === 270")
    picker.select_option('night')
    page.wait_for_function("CartoVoxSceneStudio.payload().appearance.scene_sun?.azimuth === 330")
    page.locator('#btn-object-undo').click()
    page.wait_for_function("document.querySelector('#scene-time-of-day').value === 'evening'")
    page.locator('#btn-object-undo').click()
    page.wait_for_function("document.querySelector('#scene-time-of-day').value === 'custom'")
    page.locator('#btn-object-redo').click()
    page.wait_for_function("document.querySelector('#scene-time-of-day').value === 'evening'")


def test_starter_zoom_reuses_ink_and_two_quick_turns_reach_the_opposite_corner(atlas_page):
    page = open_scene(atlas_page)
    page.locator('[data-scene-quick="market"]').click()
    page.locator('#render-object-canvas [data-object-id]').first.wait_for()
    # A camera change must not construct a detached copy of every roof and
    # shop sign just to update the width of its stroke.
    created, sync_reads = page.evaluate("""async () => {
      const stage = document.querySelector('#render-object-canvas');
      const box = stage.getBoundingClientRect;
      let reads = 0;
      stage.getBoundingClientRect = function() { reads++; return box.call(this); };
      const create = document.createElementNS;
      let count = 0;
      document.createElementNS = function(ns, tag, ...rest) {
        if (tag === 'polygon' || tag === 'polyline') count++;
        return create.call(this, ns, tag, ...rest);
      };
      try {
        const zoom = document.querySelector('#render-object-zoom');
        zoom.value = '2';
        zoom.dispatchEvent(new Event('change'));
        const syncReads = reads;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        return [count, syncReads];
      } finally {
        document.createElementNS = create;
        delete stage.getBoundingClientRect;
      }
    }""")
    assert created < 5, created
    assert sync_reads == 0
    # A zoom between two magnified sizes changes the sheet, while the
    # viewport and the aspect used for the Whole sheet choice stay put.
    fit_reads = page.evaluate("""async () => {
      const port = document.querySelector('#render-object-viewport');
      const get = Object.getOwnPropertyDescriptor(Element.prototype, 'clientHeight').get;
      let reads = 0;
      Object.defineProperty(port, 'clientHeight', {
        configurable: true, get() { reads++; return get.call(this); }
      });
      try {
        const zoom = document.querySelector('#render-object-zoom');
        zoom.value = '4';
        zoom.dispatchEvent(new Event('change'));
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        return reads;
      } finally {
        delete port.clientHeight;
      }
    }""")
    assert fit_reads == 0
    page.locator('#scene-view-iso').check()
    canvas = page.locator('#scene-iso-canvas')
    page.wait_for_function("Number(document.querySelector('#scene-iso-canvas').dataset.draws) > 0")
    before = canvas.get_attribute('data-corner')
    page.locator('#scene-iso-turn-right').evaluate('button => { button.click(); button.click(); }')
    corners = ['south-east', 'north-east', 'north-west', 'south-west']
    page.wait_for_function("corner => document.querySelector('#scene-iso-canvas').dataset.corner === corner",
                           arg=corners[(corners.index(before) + 2) % 4])


def test_a_quick_start_pressed_the_moment_the_scene_opens_is_laid(atlas_page):
    """Pressed while the new scene is still being read, the choice waits with
    "Getting ready…" and is laid once it is ready: never a silent no-op."""
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()

    # The new scene's links are read slowly, as on a large world: the editor
    # is showing while the scene is still being read.
    def slow(route):
        page.wait_for_timeout(1500)
        route.continue_()
    page.route('**/api/scenes/*/hierarchy', slow)
    page.get_by_role('button', name='Create scene', exact=True).click()
    harbour = page.locator('[data-scene-quick="harbour"]')
    harbour.wait_for(state='visible')
    harbour.click()
    assert page.locator('.scene-quick-start-wait').is_visible()
    page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')",
                           timeout=20_000)
    assert page.evaluate("() => CartoVoxSceneStudio.payload().appearance.objects.length") >= 20
    assert page.locator('.scene-quick-start-wait').is_hidden()
    assert page.locator('#scene-time-of-day').input_value() == 'morning'
