"""Browser regression for the map chrome: real markup and stylesheet cascade."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(5000)
    markup = (ROOT / "web/index.html").read_text()
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', markup)
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    page.evaluate("""() => {
      document.body.dataset.worldState = 'ready';
      document.body.dataset.activeWorkspace = 'world';
      const host = document.getElementById('map-viewport');
      window.mapTestTitleGroup = document.querySelector('.map-head .title-group');
      window.mapTestWorldPanel = document.getElementById('world-context-panel');
      window.mapTestLibrary = document.getElementById('generated-map-library');
      host.append(document.getElementById('map-layer-legend'), document.getElementById('map-resolution-badge'));
      document.body.innerHTML = '<main id="app"><section id="tab-studio" class="tab-view active"><div class="studio-layout"><div class="map-panel"></div></div></section></main>';
      document.querySelector('.studio-layout').prepend(window.mapTestWorldPanel);
      window.mapTestLibrary.classList.add('is-panel-collapsed');
      window.mapTestLibrary.innerHTML = '<p>Stable map library</p>';
      document.querySelector('.studio-layout').append(window.mapTestLibrary);
      document.querySelector('.map-panel').append(host);
      document.getElementById('world-dashboard').innerHTML = '<div style="height:1200px">Long world findings</div>';
      const tools = host.querySelector('.map-hud-tools');
      for (const id of ['btn-map-timeline', 'btn-map-grid']) {
        const button = document.createElement('button'); button.id = id;
        button.className = 'hud-action'; button.textContent = id;
        tools.insertBefore(button, tools.querySelector('.zoom-controls'));
      }
      const legend = document.getElementById('map-layer-legend');
      legend.classList.remove('hidden'); legend.hidden = false;
      legend.innerHTML = '<strong>Scale</strong><p>Elevation, sea floor to summit</p><p>−11,151 m — 10,746 m</p>';
      document.getElementById('map-resolution-summary').textContent = '4320 × 2103 drawing · 1440 × 720 simulation · ~26.6 km/cell';
      document.getElementById('btn-export-dropdown').addEventListener('click', event => {
        event.stopPropagation();
        document.getElementById('export-dropdown-menu').classList.toggle('hidden');
      });
      const toggle = document.getElementById('map-resolution-toggle');
      toggle.addEventListener('click', event => {
        event.stopPropagation();
        const expanded = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', String(expanded));
        document.getElementById('map-resolution-explanation').hidden = !expanded;
      });
      const hover = document.createElement('div'); hover.id = 'map-hover-reading';
      hover.textContent = 'sea floor −3529 m · Open ocean with a wrapped reading'; host.append(hover);
    }""")
    for path in styles:
        page.add_style_tag(content=(ROOT / "web" / path.lstrip('/')).read_text())
    # Isolate the map surface from the unrelated application shell.
    page.add_style_tag(content="""
      #app, #app #tab-studio, #app #tab-studio .studio-layout,
      #app #tab-studio .map-panel { position: relative; display: block; margin: 0; padding: 0; width: 100%; height: 100vh; min-height: 0; overflow: visible; }
      #app #tab-studio #map-viewport { --map-aspect: 2; }
      *, *::before, *::after { transition: none !important; animation: none !important; }
    """)
    page.add_script_tag(path=str(ROOT / 'web/map-dock.js'))
    yield page
    page.close()


def _separate(a, b):
    return (a['x'] + a['width'] <= b['x'] or b['x'] + b['width'] <= a['x']
            or a['y'] + a['height'] <= b['y'] or b['y'] + b['height'] <= a['y'])


def test_chrome_and_popovers_fit_without_collisions(page):
    for width, height in [(1600, 1000), (960, 720), (768, 900), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("AtlasMapDock.instance.resize()")
        dock = page.locator('.map-dock').bounding_box()
        readout = page.locator('.map-dock-readout').bounding_box()
        assert _separate(dock, readout)
        assert 0 <= dock['x'] and dock['x'] + dock['width'] <= width
        assert dock['height'] <= 104
        boxes = [page.locator(selector).bounding_box() for selector in
                 ['#map-hover-reading', '#map-layer-legend', '#map-mouse-coords']]
        for i, box in enumerate(boxes):
            for other in boxes[i + 1:]:
                assert _separate(box, other)
        for menu in ['map-view-menu', 'map-tools-menu']:
            page.locator(f'#{menu} > summary').click()
            panel = page.locator(f'#{menu} > .map-dock-popover').bounding_box()
            assert 0 <= panel['x'] and panel['x'] + panel['width'] <= width
            assert 0 <= panel['y'] and panel['y'] + panel['height'] <= height
            # Wide layouts open clear of the whole dock, resolution line
            # included; compact ones are fixed to the window instead.
            if width >= 900:
                assert panel['y'] + panel['height'] <= dock['y']
            page.keyboard.press('Escape')
            assert page.locator(f'#{menu} > summary').evaluate('e => e === document.activeElement')


def test_hiding_classes_only_collapses_the_class_list(page):
    page.set_viewport_size({"width": 1600, "height": 1000})
    expanded = page.evaluate("""() => {
      const legend = document.getElementById('map-layer-legend');
      legend.hidden = false;
      legend.classList.remove('hidden');
      legend.classList.add('is-interactive');
      legend.innerHTML = `
        <div class="map-filter-head">
          <div><strong>Visible classes</strong><span>23 of 23 selected</span></div>
          <button type="button">Hide classes</button>
        </div>
        <div class="map-filter-options" style="height:180px">Class controls</div>`;
      const reading = document.getElementById('map-hover-reading');
      reading.hidden = false;
      reading.textContent = 'Wetland / marsh · Cwa Monsoon-influenced humid subtropical · 23.8 °C · 2068 mm';
      AtlasMapDock.instance.resize();
      const readout = document.getElementById('map-dock-readout')
        .getBoundingClientRect();
      const hover = reading.getBoundingClientRect();
      const classes = legend.getBoundingClientRect();
      return {
        readoutWidth: readout.width,
        hoverWidth: hover.width,
        hoverHeight: hover.height,
        classesHeight: classes.height,
      };
    }""")
    collapsed = page.evaluate("""() => {
      document.querySelector('.map-filter-options').classList.add('is-collapsed');
      return new Promise(resolve => requestAnimationFrame(() => {
        const readout = document.getElementById('map-dock-readout')
          .getBoundingClientRect();
        const hover = document.getElementById('map-hover-reading')
          .getBoundingClientRect();
        const classes = document.getElementById('map-layer-legend')
          .getBoundingClientRect();
        resolve({
          readoutWidth: readout.width,
          hoverWidth: hover.width,
          hoverHeight: hover.height,
          classesHeight: classes.height,
        });
      }));
    }""")
    assert collapsed['classesHeight'] < expanded['classesHeight']
    assert collapsed['readoutWidth'] == expanded['readoutWidth']
    assert collapsed['hoverWidth'] == expanded['hoverWidth']
    assert collapsed['hoverHeight'] == expanded['hoverHeight']


def test_menus_preserve_controls_events_and_timeline_clearance(page):
    page.evaluate("""() => {
      window.originalMeasure = document.getElementById('btn-map-measure');
      originalMeasure.addEventListener('click', () => window.measured = true);
    }""")
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("AtlasMapDock.instance.resize()")
    assert page.locator('#map-tools-menu #btn-map-measure').count() == 1
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-tools-menu > summary').click()
    page.wait_for_function("!document.getElementById('map-view-menu').open")
    page.locator('#btn-map-measure').click()
    assert page.evaluate('window.measured && originalMeasure === document.getElementById("btn-map-measure")')
    assert not page.locator('#map-tools-menu').evaluate('e => e.open')
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-export-dropdown').click()
    assert not page.locator('#map-view-menu').evaluate('e => e.open')
    assert page.locator('#export-dropdown-menu').is_visible()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function("document.getElementById('export-dropdown-menu').classList.contains('hidden')")
    # The resolution line and its "What this means" are off the map surface
    # so it no longer takes part in closing the menus.
    page.keyboard.press('Escape')
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.evaluate("""() => {
      AtlasMapDock.instance.resize();
      const host = document.getElementById('map-viewport');
      const strip = document.createElement('div'); strip.className = 'map-timeline';
      strip.style.height = '180px'; host.append(strip); host.classList.add('has-timeline');
    }""")
    page.wait_for_function("parseFloat(getComputedStyle(document.getElementById('map-viewport')).getPropertyValue('--map-timeline-clearance')) >= 204")
    assert page.locator('.map-hud-tools > #btn-map-measure').count() == 1
    assert _separate(page.locator('.map-timeline').bounding_box(), page.locator('.map-dock-layout').bounding_box())


def test_recent_tool_close_is_clear_and_keyboard_accessible(page):
    """Inactive tools use a visible × and remain removable by keyboard."""
    page.add_script_tag(path=str(ROOT / 'web/map-instruments.js'))
    page.evaluate("""() => {
      for (const tool of AtlasMapInstruments.TOOLS) {
        const panel = document.getElementById(tool.id);
        if (panel) { panel.hidden = false; panel.classList.add('hidden'); }
      }
      const climate = document.getElementById('climate-lab-panel');
      climate.classList.remove('hidden');
      AtlasMapInstruments.instance.render();
      climate.classList.add('hidden');
      document.getElementById('weather-year-panel').classList.remove('hidden');
      AtlasMapInstruments.instance.render();
    }""")
    current = page.locator('.map-tool-tab[aria-current="true"]')
    recent = page.locator('.map-tool-tab[data-tool="climate-lab-panel"]')
    remove = recent.locator('.map-tool-tab-forget')
    assert current.get_attribute('data-tool') == 'weather-year-panel'
    assert current.locator('.map-tool-tab-forget').count() == 0
    assert remove.get_attribute('aria-label') == 'Close Climate tab'
    assert remove.locator('use').count() == 0
    assert remove.text_content() == '×'
    assert remove.get_attribute('tabindex') == '0'
    name = recent.locator('.map-tool-tab-name')
    assert name.get_attribute('aria-keyshortcuts') == 'Delete Backspace'
    name.focus()
    name.press('Delete')
    assert page.locator('.map-tool-tabs').count() == 0
    assert page.evaluate("AtlasMapInstruments.instance.opened()") == ['weather-year-panel']
    assert page.locator('.map-tool-tab-forget').count() == 0
    assert page.locator('#btn-close-weather-year').evaluate('node => node === document.activeElement')


def test_every_tool_panel_stops_above_the_dock_and_timeline(page):
    """A tall tool scrolls internally without taking the tool switcher away."""
    panels = [
        'cell-inspector', 'lore-overlay-panel', 'lore-feature-card',
        'region-explorer', 'climate-lab-panel', 'weather-year-panel',
        'director-audit-panel', 'erosion-lab-panel', 'planet-advisor-panel',
        'world-facts-panel', 'coast-lab-panel',
    ]

    def open_tall_panel(panel_id):
        page.evaluate("""panelId => {
          document.querySelectorAll('#map-viewport > .map-tool-test-open').forEach(panel => {
            panel.classList.add('hidden');
            panel.classList.remove('map-tool-test-open');
            panel.querySelector('[data-map-tool-test-filler]')?.remove();
          });
          const panel = document.getElementById(panelId);
          const filler = document.createElement('div');
          filler.dataset.mapToolTestFiller = '';
          filler.style.height = '1400px';
          panel.append(filler);
          panel.classList.remove('hidden');
          panel.classList.add('map-tool-test-open');
        }""", panel_id)

    for width, height in [(1600, 1000), (960, 720)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("AtlasMapDock.instance.resize()")
        dock = page.locator('.map-dock').bounding_box()
        for panel_id in panels:
            open_tall_panel(panel_id)
            panel = page.locator(f'#{panel_id}')
            box = panel.bounding_box()
            metrics = panel.evaluate("""node => ({
              clientHeight: node.clientHeight,
              scrollHeight: node.scrollHeight,
              overflowY: getComputedStyle(node).overflowY,
            })""")
            header = panel.locator(':scope > .cell-inspector-head, :scope > .explorer-panel-head')
            header_start = header.bounding_box()
            panel.evaluate('node => { node.scrollTop = 400; }')
            header_box = header.bounding_box()
            header_background = header.evaluate(
                'node => getComputedStyle(node).backgroundColor')
            assert _separate(box, dock), panel_id
            assert box['y'] + box['height'] <= dock['y'], panel_id
            assert metrics['scrollHeight'] > metrics['clientHeight'], panel_id
            assert metrics['overflowY'] in ('auto', 'scroll'), panel_id
            assert abs(header_box['y'] - header_start['y']) <= 1, panel_id
            assert header_background.startswith('rgb('), panel_id

    page.set_viewport_size({"width": 1600, "height": 1000})
    page.evaluate("""() => {
      const host = document.getElementById('map-viewport');
      const strip = document.createElement('div');
      strip.className = 'map-timeline';
      strip.style.height = '180px';
      host.append(strip);
      host.classList.add('has-timeline');
      AtlasMapDock.instance.resize();
    }""")
    page.wait_for_function("parseFloat(getComputedStyle(document.getElementById('map-viewport')).getPropertyValue('--map-timeline-clearance')) >= 204")
    dock = page.locator('.map-dock').bounding_box()
    timeline = page.locator('.map-timeline').bounding_box()
    for panel_id in panels:
        open_tall_panel(panel_id)
        box = page.locator(f'#{panel_id}').bounding_box()
        assert _separate(box, dock), panel_id
        assert _separate(box, timeline), panel_id
        assert box['y'] + box['height'] <= dock['y'], panel_id


def _drag(page, selector, dx, dy):
    grip = page.locator(selector).bounding_box()
    x, y = grip['x'] + grip['width'] / 2, grip['y'] + grip['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    for step in range(1, 9):
        page.mouse.move(x + dx * step / 8, y + dy * step / 8)
    page.mouse.up()


def test_the_bar_floats_centred_and_drags_anywhere_inside_the_map(page):
    """The HUD split (Delta V5): the actions float as one bar, centred at the
    bottom, clear of the readout corner; the grip drags it anywhere on the
    map and never off it; double-click sends it home."""
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.evaluate("AtlasMapDock.instance.resize()")
    host = page.locator('#map-viewport').bounding_box()
    bar = page.locator('.map-dock').bounding_box()
    assert page.locator('.map-dock-layout').evaluate("e => e.classList.contains('is-floating')")
    # One row, in the order the author reads it.
    order = page.evaluate("""() => [...document.querySelectorAll(
        '.map-dock-actions #map-view-menu, .map-dock-actions #btn-export-dropdown, .map-dock-actions #map-tools-menu')]
        .map(node => [node.id, Math.round(node.getBoundingClientRect().x)])
        .sort((a, b) => a[1] - b[1]).map(([id]) => id)""")
    assert order == ['map-view-menu', 'btn-export-dropdown', 'map-tools-menu']
    assert bar['height'] <= 40
    assert abs((bar['x'] + bar['width'] / 2) - (host['x'] + host['width'] / 2)) <= 2
    assert _separate(bar, page.locator('#map-dock-readout').bounding_box())
    home = bar
    for dx, dy in [(-3000, -3000), (3000, -3000), (3000, 3000), (-3000, 3000)]:
        page.evaluate("AtlasMapDock.instance.goHome()")
        _drag(page, '#map-dock-grip', dx, dy)
        bar = page.locator('.map-dock').bounding_box()
        grip = page.locator('#map-dock-grip').bounding_box()
        for box in (bar, grip):
            assert host['x'] <= box['x'] and box['x'] + box['width'] <= host['x'] + host['width']
            assert host['y'] <= box['y'] and box['y'] + box['height'] <= host['y'] + host['height']
        # Never on the readout corner, where zoom, Focus and the switch are.
        assert _separate(bar, page.locator('#map-dock-readout').bounding_box()), (dx, dy)
    page.locator('#map-dock-grip').dblclick()
    assert page.locator('.map-dock').bounding_box() == home
    # A smaller window keeps a dragged bar on the map.
    _drag(page, '#map-dock-grip', 3000, -3000)
    page.set_viewport_size({"width": 960, "height": 720})
    page.evaluate("AtlasMapDock.instance.resize()")
    bar = page.locator('.map-dock').bounding_box()
    assert bar['x'] + bar['width'] <= 960 and bar['y'] >= 0


def test_the_grip_moves_by_keyboard_and_home_returns_it(page):
    page.evaluate("AtlasMapDock.instance.goHome()")
    home = page.locator('.map-dock').bounding_box()
    grip = page.locator('#map-dock-grip')
    assert grip.evaluate("e => e.tagName") == 'BUTTON'
    assert grip.get_attribute('aria-label') == 'Move the toolbar'
    grip.focus()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowRight')
    moved = page.locator('.map-dock').bounding_box()
    # Position is deliberately rounded to whole pixels after the nudge;
    # text metrics can put the unrounded home between two pixels.
    assert abs(moved['y'] - (home['y'] - 16)) <= 1
    assert abs(moved['x'] - (home['x'] + 16)) <= 1
    page.keyboard.press('Home')
    assert page.locator('.map-dock').bounding_box() == home


def test_popovers_open_towards_the_room_wherever_the_bar_sits(page):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.evaluate("AtlasMapDock.instance.goHome()")
    host = page.locator('#map-viewport').bounding_box()
    for dx, dy, way in [(0, 0, 'up'), (-3000, -3000, 'down'), (3000, -3000, 'down')]:
        page.evaluate("AtlasMapDock.instance.goHome()")
        if dx or dy:
            _drag(page, '#map-dock-grip', dx, dy)
        bar = page.locator('.map-dock').bounding_box()
        for menu in ['map-view-menu', 'map-tools-menu']:
            page.locator(f'#{menu} > summary').click()
            panel = page.locator(f'#{menu} > .map-dock-popover')
            box = panel.bounding_box()
            assert panel.get_attribute('data-open') == way, (menu, way)
            assert host['x'] <= box['x'] and box['x'] + box['width'] <= host['x'] + host['width']
            assert host['y'] <= box['y'] and box['y'] + box['height'] <= host['y'] + host['height']
            assert _separate(box, bar)
            page.keyboard.press('Escape')
        page.locator('#btn-export-dropdown').click()
        box = page.locator('#export-dropdown-menu').bounding_box()
        assert host['x'] <= box['x'] and box['x'] + box['width'] <= host['x'] + host['width']
        assert _separate(box, bar)
        page.keyboard.press('Escape')
        assert not page.locator('#export-dropdown-menu').is_visible()


def test_the_bar_hides_and_returns_from_the_corner(page):
    switch = page.locator('#map-dock-corner > #btn-map-toolbar')
    assert switch.get_attribute('aria-pressed') == 'true'
    assert switch.get_attribute('aria-controls') == 'map-dock map-dock-readout'
    switch.click()
    assert not page.locator('.map-dock').is_visible()
    assert not page.locator('#map-dock-readout').is_visible()
    assert switch.get_attribute('aria-pressed') == 'false'
    # A hidden bar has nothing for the right-edge tools to clear.
    assert page.evaluate("""() => document.querySelector('.studio-layout').style
        .getPropertyValue('--world-bar-clearance')""") == '0px'
    switch.click()
    assert page.locator('.map-dock').is_visible()
    assert page.locator('#map-dock-readout').is_visible()


def test_any_other_bar_or_corner_action_closes_an_open_popover(page):
    """Sculpt terrain, zoom and Focus left Map appearance open over the
    Sculptor (on a phone it then took the Sculptor's first click)."""
    for width, height in [(1600, 1000), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("AtlasMapDock.instance.resize()")
        for target in ['#btn-zoom-in', '#btn-map-toolbar']:
            if width < 621 and target == '#btn-zoom-in':
                continue  # the phone popover is a sheet over the corner
            page.locator('#map-view-menu > summary').click()
            assert page.locator('#map-view-menu').evaluate('e => e.open')
            page.locator(target).click()
            assert not page.locator('#map-view-menu').evaluate('e => e.open'), target
            if target == '#btn-map-toolbar':
                page.locator(target).click()
        page.locator('#btn-export-dropdown').click()
        assert page.locator('#export-dropdown-menu').is_visible()
        page.locator('#map-tools-menu > summary').click()
        assert not page.locator('#export-dropdown-menu').is_visible()
        page.keyboard.press('Escape')


def test_escape_closes_the_export_menu_from_an_open_format_group(page):
    """All formats turns the menu into a sheet. Escape used to step back to
    the group list and leave the menu open, so a keyboard close needed two
    presses and the vector-map journey timed out waiting for the menu."""
    page.locator('#btn-export-dropdown').click()
    page.evaluate("""() => {
      const menu = document.getElementById('export-dropdown-menu');
      menu.classList.remove('hidden');
      menu.classList.add('is-sheet');
      document.getElementById('export-sheet-head').hidden = false;
      document.getElementById('export-all-formats').open = true;
      document.querySelector('#export-all-formats summary').focus();
    }""")
    assert page.locator('#export-dropdown-menu').is_visible()
    page.keyboard.press('Escape')
    assert not page.locator('#export-dropdown-menu').is_visible()
    assert page.evaluate("document.activeElement.id") == 'btn-export-dropdown'


def test_the_bar_lays_out_after_a_resize_observation_not_inside_it(page):
    # The dock's resize observer set the readout's room and the World bar
    # clearances inside its own callback. A panel beside the map (the World
    # card, which the panel mover observes) changed size after its
    # observation had been delivered, and every such frame raised "ResizeObserver
    # loop completed with undelivered notifications" (WebKit reports it as a
    # page error). Laid out at the next frame, the panel still follows.
    result = page.evaluate("""async () => {
      const errors = [];
      window.addEventListener('error', event => errors.push(String(event.message)));
      const frames = count => new Promise(resolve => {
        const step = left => left ? requestAnimationFrame(() => step(left - 1)) : resolve();
        step(count);
      });
      await frames(3);
      const heights = [];
      new ResizeObserver(entries => {
        for (const entry of entries) heights.push(Math.round(entry.contentRect.height));
      }).observe(window.mapTestWorldPanel);
      await frames(3);
      const reading = document.getElementById('map-hover-reading');
      for (const width of [400, 900, 300, 1200, 700]) {
        document.getElementById('map-viewport').style.width = `${width}px`;
        await frames(4);
        reading.textContent = 'x '.repeat(width / 4);
        await frames(4);
      }
      return { errors, heights };
    }""")
    assert result["errors"] == []
    # The World card did follow the bar as it moved.
    assert len(set(result["heights"])) > 1
