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


def test_hover_updates_do_not_resize_the_world_panel(page):
    page.set_viewport_size({"width": 960, "height": 720})
    initial = page.evaluate("""() => {
      document.getElementById('map-layer-legend').hidden = true;
      document.getElementById('map-mouse-coords').hidden = true;
      const reading = document.getElementById('map-hover-reading');
      reading.textContent = '…';
      reading.hidden = false;
      AtlasMapDock.instance.resize();
      return {
        clearance: parseFloat(document.querySelector('.studio-layout').style
          .getPropertyValue('--world-bar-clearance')),
        panelHeight: document.getElementById('world-context-panel')
          .getBoundingClientRect().height,
        readingHeight: reading.getBoundingClientRect().height,
      };
    }""")
    page.evaluate("""() => {
      const reading = document.getElementById('map-hover-reading');
      reading.textContent = 'sea floor −3529 m · Open ocean · '.repeat(8);
    }""")
    page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
      () => requestAnimationFrame(resolve)))""")
    after = page.evaluate("""() => ({
      clearance: parseFloat(document.querySelector('.studio-layout').style
        .getPropertyValue('--world-bar-clearance')),
      panelHeight: document.getElementById('world-context-panel')
        .getBoundingClientRect().height,
      readingHeight: document.getElementById('map-hover-reading')
        .getBoundingClientRect().height,
    })""")
    assert after == initial
    assert _separate(
        page.locator('#world-context-panel').bounding_box(),
        page.locator('#map-hover-reading').bounding_box())
    page.evaluate("document.getElementById('map-hover-reading').hidden = true")
    assert not page.locator('#map-hover-reading').is_visible()


def test_coordinates_and_hover_share_one_stable_readout(page):
    for width, height in [(960, 720), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        result = page.evaluate("""() => {
          document.body.classList.add('world-workspace-ready');
          const coordinates = document.getElementById('map-mouse-coords');
          const reading = document.getElementById('map-hover-reading');
          coordinates.textContent = '8.3°S 111.5°W';
          coordinates.hidden = false;
          reading.textContent = '844 m · Temperate broadleaf forest';
          reading.hidden = false;
          // The workspace shell wraps both in one line beneath the key.
          let host = document.getElementById('world-readout-line');
          if (!host) {
            host = document.createElement('div');
            host.id = 'world-readout-line'; host.className = 'world-readout-line';
            host.append(coordinates, reading);
            document.getElementById('map-dock-readout').appendChild(host);
          }
          const before = host.getBoundingClientRect();
          const coordinateBox = coordinates.getBoundingClientRect();
          const style = getComputedStyle(reading);
          const clipped = reading.scrollWidth > reading.clientWidth + 1;
          reading.textContent = 'A much longer saved-cell description '.repeat(12);
          const after = host.getBoundingClientRect();
          const coordinateAfter = coordinates.getBoundingClientRect();
          const longClipped = reading.scrollWidth > reading.clientWidth + 1
            || reading.scrollHeight > reading.clientHeight + 1;
          const box = rect => ({x: rect.x, bottom: rect.bottom, width: rect.width, height: rect.height});
          return {
            sameParent: coordinates.parentElement === host && reading.parentElement === host,
            clipped,
            longClipped,
            coordinateBefore: {x: coordinateBox.x, y: coordinateBox.y},
            coordinateAfter: {x: coordinateAfter.x, y: coordinateAfter.y},
            whiteSpace: style.whiteSpace,
            before: box(before),
            after: box(after),
            coordinate: coordinates.textContent,
          };
        }""")
        assert result["sameParent"]
        # A real reading is shown whole: it was cut to "Sub…" when the line
        # was a fixed 430px with the scale bar at its end (Delta V3 tester).
        assert not result["clipped"], result
        # The line grows from a fixed corner -- its left and bottom edges and
        # the coordinates' column stay put as the reading changes -- and a
        # reading too long for the room wraps rather than being cut off (no
        # text is cut off anywhere, 2026-10-02), so a long one may lift the
        # coordinates by the rows it needs.
        assert result["coordinateBefore"]["x"] == result["coordinateAfter"]["x"]
        assert result["before"]["x"] == result["after"]["x"]
        assert result["before"]["bottom"] == result["after"]["bottom"]
        assert not result["longClipped"], result
        assert "click to inspect" not in result["coordinate"].lower()


def test_coordinate_updates_do_not_resize_the_world_panel(page):
    page.set_viewport_size({"width": 960, "height": 720})
    initial = page.evaluate("""() => {
      document.getElementById('map-layer-legend').hidden = true;
      document.getElementById('map-hover-reading').hidden = true;
      const coordinates = document.getElementById('map-mouse-coords');
      coordinates.textContent = '4.1°S 9.1°E';
      coordinates.hidden = false;
      AtlasMapDock.instance.resize();
      return {
        clearance: parseFloat(document.querySelector('.studio-layout').style
          .getPropertyValue('--world-bar-clearance')),
        panelHeight: document.getElementById('world-context-panel')
          .getBoundingClientRect().height,
        coordinateHeight: coordinates.getBoundingClientRect().height,
      };
    }""")
    page.evaluate("""() => {
      document.getElementById('map-mouse-coords').textContent =
        '34.1°S 110.1°E';
    }""")
    page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
      () => requestAnimationFrame(resolve)))""")
    after = page.evaluate("""() => ({
      clearance: parseFloat(document.querySelector('.studio-layout').style
        .getPropertyValue('--world-bar-clearance')),
      panelHeight: document.getElementById('world-context-panel')
        .getBoundingClientRect().height,
      coordinateHeight: document.getElementById('map-mouse-coords')
        .getBoundingClientRect().height,
    })""")
    assert after == initial
    assert _separate(
        page.locator('#world-context-panel').bounding_box(),
        page.locator('#map-mouse-coords').bounding_box())


def test_class_legend_does_not_resize_or_cover_the_map_library(page):
    page.set_viewport_size({"width": 960, "height": 720})
    before = page.evaluate("""() => {
      const library = document.getElementById('generated-map-library');
      library.classList.remove('is-panel-collapsed');
      const legend = document.getElementById('map-layer-legend');
      legend.classList.remove('hidden');
      legend.classList.add('is-interactive');
      legend.innerHTML = '<div class="map-filter-head">Visible classes</div>';
      AtlasMapDock.instance.resize();
      const box = library.getBoundingClientRect();
      return {
        top: box.top, bottom: box.bottom, width: box.width, height: box.height,
        dock: document.querySelector('.studio-layout').style
          .getPropertyValue('--world-bar-clearance'),
      };
    }""")
    page.evaluate("""() => {
      document.getElementById('map-layer-legend').insertAdjacentHTML(
        'beforeend', '<div class="map-filter-options" style="height:300px">Expanded classes</div>');
    }""")
    page.evaluate("""() => new Promise(resolve => requestAnimationFrame(
      () => requestAnimationFrame(resolve)))""")
    after = page.evaluate("""() => {
      const box = document.getElementById('generated-map-library')
        .getBoundingClientRect();
      return {
        top: box.top, bottom: box.bottom, width: box.width, height: box.height,
        dock: document.querySelector('.studio-layout').style
          .getPropertyValue('--world-bar-clearance'),
      };
    }""")
    assert after == before
    assert _separate(
        page.locator('#map-dock-readout').bounding_box(),
        page.locator('#generated-map-library').bounding_box())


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
    assert focus.inner_text().strip() == 'Fullscreen'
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
    assert remove.get_attribute('aria-label') == 'Close Climate Lab tab'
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
    assert switch.get_attribute('aria-controls') == 'map-dock'
    switch.click()
    assert not page.locator('.map-dock').is_visible()
    assert switch.get_attribute('aria-pressed') == 'false'
    # A hidden bar has nothing for the right-edge tools to clear.
    assert page.evaluate("""() => document.querySelector('.studio-layout').style
        .getPropertyValue('--world-bar-clearance')""") == '0px'
    switch.click()
    assert page.locator('.map-dock').is_visible()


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


def test_the_resolution_line_reads_at_the_top_right(page):
    host = page.locator('#map-viewport').bounding_box()
    line = page.locator('#map-dock-resolution').bounding_box()
    assert page.locator('#map-dock-resolution > #map-resolution-badge').count() == 1
    assert abs((line['x'] + line['width']) - (host['x'] + host['width'])) <= 12
    assert line['y'] - host['y'] <= 12
    assert line['height'] <= 32
    toggle = page.locator('#map-resolution-toggle')
    page.locator('#map-resolution-explanation').evaluate(
        "e => { e.textContent = 'This product does not claim detail below the saved grid.'; }")
    page.wait_for_function(
        "document.getElementById('map-resolution-toggle').title.includes('does not claim')")
    toggle.click()
    card = page.locator('#map-resolution-explanation').bounding_box()
    assert card['y'] >= line['y'] + line['height']
    assert card['x'] + card['width'] <= host['x'] + host['width'] + 1
