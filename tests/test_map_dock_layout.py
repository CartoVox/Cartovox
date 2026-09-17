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
      host.append(document.getElementById('map-layer-legend'), document.getElementById('map-resolution-badge'));
      document.body.innerHTML = '<main id="app"><section id="tab-studio" class="tab-view active"><div class="studio-layout"><div class="map-panel"></div></div></section></main>';
      document.querySelector('.studio-layout').prepend(window.mapTestWorldPanel);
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
            page.keyboard.press('Escape')
            assert page.locator(f'#{menu} > summary').evaluate('e => e === document.activeElement')


def test_world_panel_clears_the_complete_readout_stack(page):
    for width, height in [(1600, 1000), (960, 720)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("AtlasMapDock.instance.resize()")
        panel = page.locator('#world-context-panel').bounding_box()
        reading = page.locator('#map-hover-reading').bounding_box()
        readout = page.locator('#map-dock-readout').bounding_box()
        assert panel and reading and readout
        assert _separate(panel, reading)
        assert _separate(panel, readout)


def test_world_panel_reacts_when_a_hover_reading_wraps(page):
    page.set_viewport_size({"width": 960, "height": 720})
    initial = page.evaluate("""() => {
      document.getElementById('map-layer-legend').hidden = true;
      document.getElementById('map-mouse-coords').hidden = true;
      document.getElementById('map-hover-reading').hidden = true;
      AtlasMapDock.instance.resize();
      return parseFloat(document.querySelector('.studio-layout').style
        .getPropertyValue('--world-bar-clearance'));
    }""")
    page.evaluate("""() => {
      const reading = document.getElementById('map-hover-reading');
      reading.textContent = 'sea floor −3529 m · Open ocean · '.repeat(8);
      reading.hidden = false;
    }""")
    page.wait_for_function("""before => parseFloat(document.querySelector(
      '.studio-layout').style.getPropertyValue('--world-bar-clearance')) > before
    """, arg=initial)
    assert _separate(
        page.locator('#world-context-panel').bounding_box(),
        page.locator('#map-hover-reading').bounding_box())


def test_resolution_readout_meets_the_functional_text_floor(page):
    typography = page.locator('#map-resolution-summary').evaluate("""node => {
      const probe = document.createElement('span');
      probe.style.color = 'var(--dock-ink-2)';
      node.parentElement.append(probe);
      const result = {
        fontSize: parseFloat(getComputedStyle(node).fontSize),
        weight: Number(getComputedStyle(node).fontWeight),
        color: getComputedStyle(node).color,
        expectedColor: getComputedStyle(probe).color,
      };
      probe.remove();
      return result;
    }""")
    assert typography['fontSize'] >= 11
    assert typography['weight'] >= 500
    assert typography['color'] == typography['expectedColor']


def test_focus_map_is_a_labeled_persistent_header_action(page):
    page.evaluate("""() => {
      const head = document.createElement('div');
      head.className = 'panel-head map-head';
      head.append(window.mapTestTitleGroup);
      document.querySelector('.map-panel').prepend(head);
    }""")
    focus = page.locator('.map-head .title-group > #btn-focus-map')
    assert focus.count() == 1
    assert focus.inner_text().strip() == 'Focus map'
    assert page.locator('#map-tools-menu #btn-focus-map').count() == 0
    assert page.locator('.map-hud-tools > #btn-focus-map').count() == 0
    for width, height in [(1600, 1000), (960, 720), (768, 900), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("AtlasMapDock.instance.resize()")
        assert focus.is_visible()
        box = focus.bounding_box()
        assert 0 <= box['x'] and box['x'] + box['width'] <= width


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
    page.locator('#map-resolution-toggle').click()
    page.wait_for_function("!document.getElementById('map-view-menu').open")
    assert page.locator('#map-resolution-explanation').is_visible()
    page.keyboard.press('Escape')
    assert not page.locator('#map-resolution-explanation').is_visible()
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


def test_recent_tool_removal_is_not_another_close_button(page):
    """Inactive tools use a distinct mark and remain removable by keyboard."""
    assert 'id="i-remove-tab"' in (ROOT / 'web/index.html').read_text()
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
    assert remove.get_attribute('aria-label') == 'Remove Climate Lab from recent tools'
    assert remove.locator('use').get_attribute('href') == '#i-remove-tab'
    assert remove.text_content() == ''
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
