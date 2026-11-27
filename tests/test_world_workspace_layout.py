"""Browser contracts for the fixed, map-first World workspace."""
from __future__ import annotations

import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    script_errors = []
    page.on("pageerror", lambda error: script_errors.append(str(error)))
    page.set_default_timeout(5000)
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', markup)
    markup = re.sub(r"<script\b[^>]*>.*?</script>", "", markup, flags=re.S)
    markup = re.sub(r"<link\b[^>]*>", "", markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    for path in styles:
        page.add_style_tag(content=(WEB / path.lstrip("/")).read_text())
    page.add_style_tag(content="""
      *, *::before, *::after { animation: none !important; transition: none !important; }
    """)

    page.evaluate("""() => {
      const memory = new Map();
      window.toolbarMemory = memory;
      Object.defineProperty(window, 'localStorage', { configurable: true,
        value: { getItem: key => memory.get(key) || null,
          setItem: (key, value) => memory.set(key, value),
          removeItem: key => memory.delete(key) } });
      document.body.dataset.worldState = 'ready';
      document.body.dataset.activeWorkspace = 'world';
      document.querySelectorAll('.tab-view').forEach(view =>
        view.classList.toggle('active', view.id === 'tab-studio'));
      document.getElementById('world-empty-state').classList.add('hidden');
      document.getElementById('candidate-preview-context').classList.add('hidden');
      const image = document.getElementById('active-map-img');
      image.removeAttribute('src');
      image.style.background = 'linear-gradient(135deg,#163e55,#5d7758 48%,#c1ad77 49%,#315f73)';
      const viewport = document.getElementById('map-viewport');
      const hover = document.createElement('div');
      hover.id = 'map-hover-reading';
      hover.textContent = 'Open ocean · sea floor −3529 m';
      viewport.appendChild(hover);
      // The map aids stand in the markup (map-extras.js binds them when the
      // World workspace loads), so the dock gathers them from the page.
      const tools = viewport.querySelector('.map-hud-tools');
      const fullscreen = document.createElement('button');
      fullscreen.type = 'button'; fullscreen.className = 'map-fullscreen-toggle hud-action';
      fullscreen.textContent = 'Fullscreen';
      tools.appendChild(fullscreen);

      const layout = document.querySelector('#tab-studio .studio-layout');
      window.setWorldPanelCollapsed = collapsed =>
        layout.classList.toggle('world-panel-collapsed', Boolean(collapsed));
      document.getElementById('btn-toggle-world-panel').addEventListener('click', () =>
        window.setWorldPanelCollapsed(!layout.classList.contains('world-panel-collapsed')));
      const rightPanels = [
        'generated-map-library', 'editor-toolbar', 'render-studio',
        'cell-inspector', 'lore-feature-card', 'region-explorer',
        'climate-lab-panel', 'weather-year-panel', 'director-audit-panel',
        'erosion-lab-panel', 'planet-advisor-panel'
      ];
      window.clearRightEdge = () => rightPanels.forEach(id => {
        const panel = document.getElementById(id);
        if (!panel) return;
        if (id === 'generated-map-library') panel.classList.add('is-panel-collapsed');
        else if (panel.matches('details')) panel.open = false;
        else panel.classList.add('hidden');
      });
      window.openMapLibrary = () => {
        window.clearRightEdge();
        document.getElementById('generated-map-library').classList.remove('is-panel-collapsed');
      };
      document.getElementById('btn-toggle-map-library').addEventListener('click', () =>
        window.openMapLibrary());
      for (const [buttonId, panelId] of [
        ['btn-open-sculptor', 'editor-toolbar'],
        ['btn-open-render', 'render-studio'],
      ]) document.getElementById(buttonId).addEventListener('click', () => {
        window.clearRightEdge();
        document.getElementById(panelId).open = true;
      });
      for (const [buttonId, panelId] of [
        ['btn-lore-overlay', 'lore-overlay-panel'],
        ['btn-region-lens', 'region-explorer'],
        ['btn-climate-lab', 'climate-lab-panel'],
        ['btn-weather-year', 'weather-year-panel'],
        ['btn-director-audit', 'director-audit-panel'],
        ['btn-erosion-lab', 'erosion-lab-panel'],
        ['btn-planet-advisor', 'planet-advisor-panel'],
      ]) document.getElementById(buttonId).addEventListener('click', () => {
        window.clearRightEdge();
        document.getElementById(panelId).classList.remove('hidden');
      });
      for (const [buttonId, panelId] of [
        ['btn-close-lore-overlay', 'lore-overlay-panel'],
        ['btn-close-region', 'region-explorer'],
        ['btn-close-climate-lab', 'climate-lab-panel'],
        ['btn-close-weather-year', 'weather-year-panel'],
        ['btn-close-director-audit', 'director-audit-panel'],
        ['btn-close-erosion-lab', 'erosion-lab-panel'],
        ['btn-close-planet-advisor', 'planet-advisor-panel'],
      ]) document.getElementById(buttonId).addEventListener('click', () =>
        document.getElementById(panelId).classList.add('hidden'));
    }""")
    page.add_script_tag(path=str(WEB / "map-dock.js"))
    page.add_script_tag(path=str(WEB / "world-workspace.js"))
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.locator("#world-task-rail").count() == 1, {
        "errors": script_errors,
        "module": page.evaluate("typeof AtlasWorldWorkspace"),
        "body": page.evaluate("document.body.className"),
    }
    yield page
    page.close()


def _rect(page, selector):
    return page.locator(selector).evaluate("el => { const r=el.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }")


def _approximately_equal(first, second, tolerance=1):
    return all(abs(first[key] - second[key]) <= tolerance for key in first)


@pytest.mark.parametrize('width,height', [(1440, 1000), (1280, 720)])
def test_floating_commands_preserve_controls_and_map_geometry(page, width, height):
    page.set_viewport_size({'width': width, 'height': height})
    page.evaluate('AtlasMapDock.instance.resize()')
    viewport = _rect(page, '#map-viewport')
    dock = _rect(page, '#map-dock')
    assert viewport['y'] < dock['y'] < viewport['y'] + viewport['height']
    assert page.locator('#world-commandbar').count() == 0
    assert page.locator('#map-viewport #map-dock').count() == 1
    for control in ['#btn-open-sculptor', '#btn-export-dropdown', '#map-tools-menu > summary']:
        assert page.locator(control).is_visible()
        box = _rect(page, control)
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
    assert page.locator('#map-dock-grip').is_visible()
    page.locator('#map-dock-grip').press('ArrowUp')
    assert _rect(page, '#map-dock')['y'] < dock['y']
    assert page.evaluate("JSON.parse(toolbarMemory.get('cartovox.mapToolbar')).y > 0")
    page.locator('#map-dock-grip').press('Home')
    assert _approximately_equal(dock, _rect(page, '#map-dock'))
    page.locator('#btn-map-toolbar').click()
    assert page.locator('#map-dock').is_hidden()
    assert page.locator('#world-task-rail').is_visible()
    assert _approximately_equal(viewport, _rect(page, '#map-viewport'))
    page.locator('#btn-map-toolbar').click()
    assert page.locator('#btn-open-sculptor').is_visible()


def test_task_rail_uses_one_drawer_without_resizing_the_map(page):
    viewport = _rect(page, "#map-viewport")
    page.locator('button[data-world-task="world"]').click()
    world = _rect(page, "#world-context-panel")
    assert page.locator("#world-context-panel").is_visible()
    assert _approximately_equal(_rect(page, "#map-viewport"), viewport)

    page.locator('button[data-world-task="maps"]').click()
    library = _rect(page, "#generated-map-library")
    assert not page.locator("#world-context-panel").is_visible()
    assert page.locator("#generated-map-library").is_visible()
    assert _approximately_equal(library, world)
    assert _approximately_equal(_rect(page, "#map-viewport"), viewport)


@pytest.mark.parametrize('width', [1280, 1024, 820])
def test_enlarged_map_toolbar_leaves_fixed_zoom_controls_clear(page, width):
    page.set_viewport_size({'width': width, 'height': 720})
    page.evaluate("document.documentElement.dataset.textScale = '1.25'")
    page.evaluate("AtlasMapDock.instance.goHome()")
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    dock, corner = _rect(page, '#map-dock'), _rect(page, '#map-dock-corner')
    assert (dock['x'] + dock['width'] <= corner['x']
            or dock['y'] + dock['height'] <= corner['y'])
    for identity in ['btn-zoom-in', 'btn-zoom-reset', 'btn-zoom-out']:
        page.locator('#' + identity).click()
    page.locator('#map-dock-grip').press('ArrowUp')
    page.locator('#map-dock-grip').press('Home')
    assert _approximately_equal(dock, _rect(page, '#map-dock'))


def test_enlarged_toolbar_and_readout_leave_the_workbench_clear(page):
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.evaluate("""() => {
      document.documentElement.dataset.textScale = '1.25';
      const legend = document.getElementById('map-layer-legend');
      legend.hidden = false; legend.classList.remove('hidden');
      legend.innerHTML = '<p>Elevation, sea floor to summit</p><p>−11,151 m — 10,746 m</p>';
      AtlasMapDock.instance.goHome();
    }""")
    page.locator('#btn-open-sculptor').click()
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    panel = _rect(page, '#editor-toolbar')
    dock = _rect(page, '#map-dock')
    assert panel['y'] + panel['height'] <= dock['y']
    # A user-dragged toolbar does not make the active workbench jump.
    page.locator('#map-dock-grip').press('ArrowUp')
    assert _approximately_equal(panel, _rect(page, '#editor-toolbar'))
    page.locator('#map-dock-grip').press('Home')
    assert _approximately_equal(dock, _rect(page, '#map-dock'))


def test_original_actions_fill_the_dock_tools_menu_and_open_the_shared_slot(page):
    assert page.locator('button[data-world-task="tools"]').count() == 0
    menu = page.locator("#map-tools-menu")
    popover = page.locator("#map-tools-menu > .map-dock-popover")
    assert not popover.is_visible()
    page.locator("#map-tools-menu > summary").click()
    assert popover.is_visible()
    for control in ("btn-weather-year", "btn-map-measure",
                    "btn-open-voxels", "btn-planet-advisor", "btn-saved-child-maps"):
        assert page.locator(f"#map-tools-menu > .map-dock-popover #{control}").count() == 1
    assert page.locator('#world-task-rail #btn-saved-child-maps').count() == 0
    assert page.locator('#btn-region-lens ~ #btn-atlas-rectangle ~ #btn-saved-child-maps').count() == 1
    # Sculpt terrain is in one place: the dock, not also a Tools tile.
    assert page.locator("#map-tools-menu #btn-open-sculptor").count() == 0
    # It stands between Map appearance and Export in the markup as on
    # screen, so Tab walks the bar in the order it is drawn.
    assert page.locator("#map-view-menu + #btn-open-sculptor + .dropdown-container").count() == 1
    assert page.locator("[data-world-edit-map]").count() == 1
    # The groups read as three columns of ten tiles at this width (UI audit
    # 3.2; owner, 27 Nov): Inspect and Closer maps; Viewing, Artwork and
    # Geography; Peoples (the Nations panel, nations.js) and Simulation.
    columns = page.evaluate("""() => [...document.querySelectorAll(
        '#map-tools-menu .world-tool-group')].map(group => [
          group.textContent.trim(), Math.round(group.getBoundingClientRect().x)])""")
    assert [name for name, _ in columns] == [
        "Inspect", "Closer maps", "Viewing", "Artwork", "Geography", "Peoples", "Simulation"]
    assert columns[0][1] == columns[1][1]
    assert columns[1][1] < columns[2][1] == columns[3][1] == columns[4][1]
    assert columns[4][1] < columns[5][1] == columns[6][1]
    # No column stands short beside the others: the menu hugs them.
    heights = page.evaluate("""() => [...document.querySelectorAll('#map-tools-menu .world-tool-column')]
      .filter(column => !column.hidden).map(column => column.getBoundingClientRect().height)""")
    assert len(heights) == 3 and max(heights) - min(heights) <= 48, heights
    # Report is help, in the foot under every group (UI audit 2.4).
    assert page.locator("#map-tools-menu .world-tool-footer > #btn-report-map").count() == 1
    assert page.locator("#map-tools-menu > .map-dock-popover #btn-nations").count() == 1
    # Sized to its grid, not to the viewport (the second column's twelve
    # tiles since Climate joined Simulation, Delta V15, and fourteen since
    # the Name forge and Trade flows joined Peoples, Delta V16).
    box = _rect(page, "#map-tools-menu > .map-dock-popover")
    assert box["height"] < 580
    assert box["x"] + box["width"] <= 1440 and box["y"] >= 0
    dock = _rect(page, '.map-dock')
    assert box['y'] + box['height'] <= dock['y']
    page.locator("#btn-weather-year").click()
    assert not popover.is_visible()
    assert page.locator("#weather-year-panel").is_visible()
    assert menu.evaluate("el => el.classList.contains('is-active')")
    page.locator("#btn-close-weather-year").click()
    assert not page.locator("#weather-year-panel").is_visible()
    assert not menu.evaluate("el => el.classList.contains('is-active')")


TOOL_SECTIONS = """() => [...document.querySelectorAll('#map-tools-menu .world-tool-section')].map(section => ({
  title: section.querySelector('.world-tool-group').textContent.trim(),
  shown: section.checkVisibility(),
  column: [...section.parentElement.parentElement.children].indexOf(section.parentElement),
  tiles: [...section.querySelectorAll('.world-task-action')].filter(tile => tile.checkVisibility()).length,
  notes: [...section.querySelectorAll('.world-task-note')].filter(note => note.checkVisibility())
    .map(note => note.previousElementSibling.checkVisibility()),
}))"""


@pytest.mark.parametrize("mode", ["disc", "hidden", "essentials"])
def test_a_put_away_tool_takes_its_line_and_an_empty_heading_with_it(page, mode):
    """A disc world puts the closer maps away (continent-maps.css); their
    lines and their heading went with them only in CSS that knew one way of
    hiding, so a disc's Tools showed four lines under a heading over nothing.
    However a tile is put away, its line and an emptied heading follow, and
    the columns share what is left."""
    page.locator("#map-tools-menu > summary").click()
    before = page.evaluate(TOOL_SECTIONS)
    closer = next(row for row in before if row["title"] == "Closer maps")
    # No tile carries a line of its own: every tool explains itself on hover
    # (owner, 27 Nov).
    assert closer["shown"] and closer["tiles"] == 4 and closer["notes"] == []
    if mode == "disc":
        page.evaluate("document.body.classList.add('disc-world-open')")
    elif mode == "hidden":
        page.evaluate("""() => ['btn-continents', 'btn-region-lens', 'btn-atlas-rectangle',
          'btn-saved-child-maps'].forEach(id => { document.getElementById(id).hidden = true; })""")
    else:
        page.evaluate("""() => {
          for (const id of ['btn-continents', 'btn-region-lens', 'btn-atlas-rectangle', 'btn-saved-child-maps'])
            document.getElementById(id).dataset.depthScope = 'tools';
          document.getElementById('app').dataset.surface = 'essentials';
        }""")
    # Essentials CSS hides the empty section immediately. Wait for the
    # controller to set its hidden flag and rebalance both columns.
    page.wait_for_function("""() => document.querySelector(
        '#map-tools-menu .world-tool-section:has(#btn-continents)').hidden""")
    after = page.evaluate(TOOL_SECTIONS)
    for row in after:
        # No line without its tile, no heading over nothing.
        assert all(row["notes"]), row
        assert row["shown"] == bool(row["tiles"]), row
    shown = [row for row in after if row["shown"]]
    # Reading order holds across the columns (three at this width, UI audit
    # 3.2), and none is left short.
    assert [row["column"] for row in shown] == sorted(row["column"] for row in shown)
    columns = sorted({row["column"] for row in shown})
    assert len(columns) == 3, shown
    heights = [sum(row["tiles"] for row in shown if row["column"] == column) for column in columns]
    assert max(heights) - min(heights) <= 4, (heights, shown)
    tops = page.evaluate("""() => [...document.querySelectorAll('#map-tools-menu .world-tool-column')]
      .filter(column => column.checkVisibility())
      .map(column => [...column.querySelectorAll('.world-tool-group')].find(head => head.checkVisibility())
        ?.getBoundingClientRect().top)""")
    assert max(tops) - min(tops) <= 1, tops
    # Back on the globe, the closer maps return in their place.
    if mode == "disc":
        page.evaluate("document.body.classList.remove('disc-world-open')")
        page.wait_for_function("""() => document.querySelector(
            '#map-tools-menu .world-tool-section:has(#btn-continents)').checkVisibility()""")
        assert page.evaluate(TOOL_SECTIONS) == before


def test_sculpt_does_not_highlight_the_separate_tools_menu(page):
    menu = page.locator('#map-tools-menu')
    sculpt = page.locator('#btn-open-sculptor')
    for _ in range(2):
        sculpt.click()
        assert page.locator('#editor-toolbar').evaluate('el => el.open')
        assert not menu.evaluate("el => el.classList.contains('is-active')")
        page.locator('#btn-close-sculptor').click()
        assert not menu.evaluate("el => el.classList.contains('is-active')")
    # Actual Tools panels retain their active indicator.
    page.locator('#map-tools-menu > summary').click()
    page.locator('#btn-weather-year').click()
    assert page.locator('#weather-year-panel').is_visible()
    assert menu.evaluate("el => el.classList.contains('is-active')")
    page.locator('#btn-close-weather-year').click()
    sculpt.click()
    # Stand up the companion state; this fixture's fake Weather launcher
    # clears all panels and does not implement the real pin controller.
    page.evaluate("""() => {
      window.pinnedWorldPanel = () => 'editor-toolbar';
      document.getElementById('weather-year-panel').classList.remove('hidden');
    }""")
    assert page.locator('#editor-toolbar').evaluate('el => el.open')
    assert menu.evaluate("el => el.classList.contains('is-active')")
    page.locator('#btn-close-weather-year').click()
    assert page.locator('#editor-toolbar').evaluate('el => el.open')
    assert not menu.evaluate("el => el.classList.contains('is-active')")


def test_every_dock_popover_opens_clear_of_the_dock(page):
    dock = _rect(page, ".map-dock")
    for menu in ("map-view-menu", "map-tools-menu"):
        page.locator(f"#{menu} > summary").click()
        box = _rect(page, f"#{menu} > .map-dock-popover")
        assert box["y"] + box["height"] <= dock["y"], menu
        page.keyboard.press("Escape")
    page.evaluate("document.getElementById('export-dropdown-menu').classList.remove('hidden')")
    box = _rect(page, "#export-dropdown-menu")
    assert box["y"] + box["height"] <= dock["y"]
    page.evaluate("document.getElementById('export-dropdown-menu').classList.add('hidden')")


def test_map_aids_join_the_view_menu_so_tools_is_one_word(page):
    for aid in ("btn-map-minimap", "btn-map-split", "btn-map-timeline",
                "btn-map-hd", "btn-map-grid", "btn-map-true-size"):
        assert page.locator(f"#map-view-menu > .map-dock-popover #world-view-aids #{aid}").count() == 1
        assert page.locator(f"#map-tools-menu #{aid}").count() == 0
    page.locator("#map-view-menu > summary").click()
    assert page.locator("#btn-map-grid").is_visible()
    aids = _rect(page, "#world-view-aids")
    assert aids["x"] >= 0 and aids["y"] >= 0
    # Render Studio is a workbench with one door, Tools › Artwork; Deposits
    # reads the map beside Landmarks (UI audit 1.2, 2.3). Neither is an aid.
    assert page.locator('#world-view-aids [data-capability-task="render_studio"]').count() == 0
    assert page.locator("#world-view-aids #btn-deposits").count() == 0
    assert page.locator("#map-tools-menu #btn-deposits").count() == 1
    # The Planet switch leads the aids since Delta V5.
    assert page.locator("#world-view-aids #btn-toggle-planet").count() == 1
    # Map aids fill the menu in three columns, with text/symbol options
    # behind their own icon. No words on the cells; the name stays available
    # for assistive technology and is said
    # by the app's own tip, the pressed state kept for the toggles.
    cells = page.evaluate("""() => [...document.querySelectorAll('#world-view-aids-row > *, .world-view-aids-row > *')]
      .map(node => { const box = node.getBoundingClientRect(), before = getComputedStyle(node, '::before');
        return {id: node.id, label: node.getAttribute('aria-label'), tip: node.dataset.tipName,
          pressed: node.getAttribute('aria-pressed'), x: Math.round(box.x), y: Math.round(box.y),
          w: box.width, h: box.height, font: parseFloat(getComputedStyle(node).fontSize),
          glyph: parseFloat(before.width), clipped: node.scrollWidth > node.clientWidth + 1}; })""")
    # With room (the two-column menu, 1100 px and wider) the aids say
    # their names under their icons; otherwise they are icons in cells half
    # as wide again as tall, whose names are in the tips.
    labelled = page.evaluate("() => matchMedia('(min-width: 1100px)').matches")
    # Nine in the app (True size joined them, 26 November 2026); this page
    # has no world, so Rivers is not drawn.
    assert len(cells) >= 8
    assert len({cell["x"] for cell in cells}) == 3 and len({cell["y"] for cell in cells}) == 3
    for cell in cells:
        if labelled:
            assert cell["h"] >= 60 and cell["font"] > 0 and not cell["clipped"], cell
        else:
            assert cell["h"] >= 44 and cell["w"] == pytest.approx(cell["h"] * 1.5, abs=1), cell
            assert cell["font"] == 0, cell
        assert cell["glyph"] == 24, cell
        assert cell["label"] and cell["tip"] == cell["label"], cell
    row = _rect(page, '.world-view-aids-row')
    assert max(cell['x'] + cell['w'] for cell in cells) == pytest.approx(row['x'] + row['width'], abs=1)
    lettering = page.locator('#world-view-aids #map-lettering-controls')
    assert not lettering.is_visible()
    page.locator('#btn-map-lettering').click()
    assert lettering.is_visible()
    assert page.locator('#btn-map-lettering').get_attribute('aria-expanded') == 'true'
    assert {cell["id"]: cell["pressed"] for cell in cells}["btn-map-grid"] in {"true", "false"}
    # Borders and places fold away at the bottom of the menu (the fold
    # itself is drawn once a world's layers are read: test_divisions_flow).
    # In the second part of the menu, which stands beside the first where
    # the window is wide (UI audit 3.3).
    assert page.evaluate("""() => document.querySelector(
        '#map-view-menu > .map-dock-popover > .world-view-side').lastElementChild.id""") == "map-political-layers"
    # Detail and Sharpen as I zoom stand under the aids, so the two parts
    # are of a height at 1280 x 800 (owner, 27 Nov); Sketch a symbol shares
    # Map symbols' row and Style packs the row Browse looks leads.
    assert page.locator(
        "#map-view-menu .world-view-side > .world-view-detail > #map-detail-control").count() == 1
    assert page.locator("#map-view-menu .world-view-detail > .map-sharpen-control").count() == 1
    assert page.locator(
        "#map-view-menu .map-symbols-row > .map-symbols-control + .map-stamp-sketcher-open").count() == 1
    assert page.locator(
        '#map-view-menu [data-look-links-for="map-style-select"] > .map-style-packs-open').count() == 1
    columns = page.evaluate("""() => [...document.querySelectorAll(
        '#map-view-menu > .map-dock-popover > :is(.world-view-main, .world-view-side)')]
        .map(part => Math.round(part.getBoundingClientRect().x))""")
    assert len(columns) == 2 and columns[0] < columns[1], columns
    # Its trigger says Map appearance; the popover repeats no title bar.
    assert page.locator("#map-view-menu .world-view-head").count() == 0
    assert not page.locator("#map-view-menu .map-style-note").is_visible()
    assert page.locator("#export-dropdown-menu .capability-crosslink").count() == 0
    assert page.locator('#export-dropdown-menu [data-capability-task="render_studio"]').count() == 0
    page.keyboard.press("Escape")


def test_workbenches_close_from_their_own_header(page):
    for opener, panel, close in (
        ("btn-open-render", "render-studio", "btn-close-render-studio"),
        ("btn-open-sculptor", "editor-toolbar", "btn-close-sculptor"),
    ):
        # Edit artwork is a Tools tile; Sculpt terrain is on the dock.
        if opener == "btn-open-render":
            page.locator("#map-tools-menu > summary").click()
        page.locator(f"#{opener}").click()
        assert page.locator(f"#{panel}").evaluate("el => el.open"), panel
        button = page.locator(f"#{close}")
        assert button.is_visible(), close
        box = _rect(page, f"#{close}")
        head = _rect(page, f"#{panel} > summary")
        assert box["x"] + box["width"] <= head["x"] + head["width"]
        assert box["y"] >= head["y"] and box["y"] + box["height"] <= head["y"] + head["height"] + 1
        button.click()
        assert not page.locator(f"#{panel}").evaluate("el => el.open"), panel
        assert not page.locator(f"#{panel}").is_visible()


def test_the_rail_is_a_short_horizontal_pill_above_its_drawer(page):
    rail = _rect(page, "#world-task-rail")
    layout = _rect(page, "#tab-studio .studio-layout")
    assert not page.locator(".map-panel > .map-head").is_visible()
    assert [b.get_attribute("data-world-task") for b in
            page.locator("#world-task-rail > [data-world-task]").all()] == ["world", "maps"]
    assert page.locator('#world-task-rail #btn-map-views').is_visible()
    assert page.locator('#world-task-rail #btn-place-finder').is_visible()
    assert rail["y"] - layout["y"] <= 9
    assert rail["height"] <= 44
    page.locator('button[data-world-task="world"]').click()
    drawer = _rect(page, "#world-context-panel")
    assert rail["x"] + rail["width"] <= layout["x"] + layout["width"]
    assert drawer["y"] >= rail["y"] + rail["height"]
    assert abs(drawer["x"] - rail["x"]) <= 1


def test_focus_map_stands_beside_fullscreen_in_the_corner(page):
    assert page.locator("#world-task-rail #btn-focus-map").count() == 0
    # Focus holds the view, so it sits with zoom in the bottom-left corner,
    # not on the bar of actions.
    assert page.locator(".map-dock #btn-focus-map").count() == 0
    focus = page.locator("#map-dock-corner > #btn-focus-map")
    assert focus.count() == 1
    assert page.locator("#map-dock-corner > .zoom-controls").count() == 1
    assert focus.evaluate(
        "el => el.nextElementSibling?.nextElementSibling?.id") == "btn-map-toolbar"
    assert focus.is_visible()
    assert focus.inner_text().strip() == "Fullscreen"
    assert focus.evaluate(
        "el => el.nextElementSibling?.classList.contains('map-fullscreen-toggle')")
    assert page.locator("#world-scenes").count() == 1
    assert page.locator("#tab-studio #world-scenes").count() == 0
    assert page.locator(".context-nav-row .nav-tabs > #world-scenes").count() == 1
    page.evaluate("document.body.classList.add('world-map-focused')")
    assert not page.locator("#world-task-rail").is_visible()
    assert focus.is_visible()
    page.evaluate("document.body.classList.remove('world-map-focused')")


@pytest.mark.parametrize('width', [390, 1440])
def test_dock_keeps_appearance_sculpt_export_tools_in_their_existing_order(page, width):
    page.set_viewport_size({'width': width, 'height': 900})
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    controls = page.evaluate('''() => ['map-view-menu', 'btn-open-sculptor',
      'btn-export-dropdown', 'map-tools-menu'].map(id => {
        const control=document.getElementById(id);
        const el=id==='btn-export-dropdown' ? control.closest('.dropdown-container') : control;
        const box=el.getBoundingClientRect();
        return {id,x:box.x,order:Number(getComputedStyle(el).order)};
      })''')
    assert [row['order'] for row in controls] == [1, 2, 3, 4]
    assert [row['x'] for row in controls] == sorted(row['x'] for row in controls)
    assert page.locator('#map-tools-menu > summary').evaluate('el => getComputedStyle(el).padding') == '0px 10px'


def test_hover_and_class_content_never_change_the_canvas_and_stay_clear_of_the_drawer(page):
    page.locator('button[data-world-task="maps"]').click()
    before_viewport = _rect(page, "#map-viewport")
    page.evaluate("""() => {
      const hover = document.getElementById('map-hover-reading');
      hover.hidden = false;
      hover.textContent = 'Wetland / marsh · Monsoon-influenced humid subtropical · '.repeat(12);
      const legend = document.getElementById('map-layer-legend');
      legend.hidden = false;
      legend.classList.remove('hidden');
      legend.classList.add('is-interactive');
      legend.innerHTML = `<div class="map-filter-head"><strong>Visible classes</strong></div>
        <div class="map-filter-options" style="height:720px">Many class controls</div>`;
      AtlasMapDock.instance.resize();
    }""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert _approximately_equal(_rect(page, "#map-viewport"), before_viewport)
    legend = _rect(page, ".map-dock-readout > #map-layer-legend")
    line = _rect(page, "#world-readout-line")
    library = _rect(page, "#generated-map-library")
    # The key scrolls inside itself instead of growing without bound.
    assert legend["height"] <= 230
    assert page.locator("#map-layer-legend").evaluate("el => el.scrollHeight > el.clientHeight")
    # Key above the coordinate line, both at the left; the drawer stops above them.
    assert legend["y"] + legend["height"] <= line["y"]
    assert abs(legend["x"] - line["x"]) <= 1
    assert library["y"] + library["height"] <= legend["y"]
    # Unbounded descriptions stay in the DOM, but cannot grow the HUD.
    assert page.locator("#map-hover-reading").evaluate(
        "el => el.scrollWidth > el.clientWidth"
        " && getComputedStyle(el).textOverflow === 'ellipsis'")
    reading = _rect(page, "#map-hover-reading")
    assert reading["width"] <= line["width"]
    assert reading["y"] > line["y"] + 12, "the reading has a reserved row"


@pytest.mark.parametrize("width", [1440, 1280, 820])
@pytest.mark.parametrize("text_scale", [1, 1.25])
def test_hover_readout_keeps_its_frame_for_missing_loading_and_long_text(page, width, text_scale):
    page.set_viewport_size({"width": width, "height": 900})
    page.evaluate("""scale => {
      document.documentElement.dataset.textScale = String(scale);
      document.getElementById('map-hover-reading').remove();
      const ruler = document.createElement('div');
      ruler.id = 'map-distance-scale';
      ruler.innerHTML = '<span class="map-distance-bar" style="width:120px"><i></i><i></i></span>'
        + '<span class="map-distance-label">2,000 km</span>'
        + '<span class="map-distance-at">at the equator</span>';
      document.getElementById('world-readout-line').appendChild(ruler);
      AtlasMapDock.instance.resize();
    }""", text_scale)

    def settle():
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")

    settle()
    selectors = ['#world-readout-line', '#map-viewport', '#map-dock', '#map-dock-corner']
    before = {selector: _rect(page, selector) for selector in selectors}
    for text, coords in [
        ('…', '0.0°N 0.0°E'),
        ('sea floor -3777 m · Open ocean', '15.8°S 13.3°E'),
        ('Wetland / marsh · Monsoon-influenced humid subtropical · ' * 12, '90.0°S 180.0°W'),
        ('LongUnbrokenReading' * 30, '0.0°N 0.0°E'),
        ('', 'Hover for coordinates'),
    ]:
        page.evaluate("""({text, coords}) => {
          let reading = document.getElementById('map-hover-reading');
          if (!reading) {
            reading = document.createElement('div');
            reading.id = 'map-hover-reading';
            document.getElementById('map-dock-readout').prepend(reading);
          }
          reading.textContent = text;
          reading.title = text;
          reading.hidden = !text;
          document.getElementById('map-mouse-coords').textContent = coords;
        }""", {"text": text, "coords": coords})
        settle()
        for selector in selectors:
            assert _approximately_equal(_rect(page, selector), before[selector]), (selector, width, text_scale, text)
        assert abs(_rect(page, '.map-distance-bar')['width'] - 120) <= 1
        assert page.locator('#map-mouse-coords').evaluate(
            'el => el.scrollWidth <= el.clientWidth + 1')
        if text:
            assert page.locator('#map-hover-reading').get_attribute('title') == text
            assert page.locator('#map-hover-reading').evaluate(
                "el => getComputedStyle(el).pointerEvents === 'auto'")
            line = _rect(page, '#world-readout-line')
            reading = _rect(page, '#map-hover-reading')
            assert reading['y'] + reading['height'] <= line['y'] + line['height']


def test_the_key_and_the_planet_keep_their_corners(page):
    page.evaluate("""() => {
      const legend = document.getElementById('map-layer-legend');
      legend.hidden = false; legend.classList.remove('hidden');
      legend.innerHTML = `<div class="map-property-head"><strong>Scale</strong>
          <span>Elevation, sea floor to summit</span></div>
        <div class="map-property-scale"><span>-7,953</span>
          <i style="--map-property-gradient:linear-gradient(90deg,#152e42,#c5c7be)"></i>
          <span>4,223 m</span></div>`;
      // The pointer is off the map; the reading's empty row stays reserved.
      document.getElementById('map-hover-reading').hidden = true;
      AtlasMapDock.instance.resize();
    }""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    viewport = _rect(page, "#map-viewport")
    legend = _rect(page, ".map-dock-readout > #map-layer-legend")
    line = _rect(page, "#world-readout-line")
    assert legend["x"] - viewport["x"] <= 9
    assert legend["y"] + legend["height"] <= line["y"]
    # Zoom, Focus and the toolbar switch sit at the bottom right (a tester:
    # "i wanted the zoom control and focus on the bottom right"), level with
    # the foot of the readout and clear of it.
    corner = _rect(page, "#map-dock-corner")
    assert viewport["x"] + viewport["width"] - (corner["x"] + corner["width"]) <= 9
    assert corner["y"] + corner["height"] >= viewport["y"] + viewport["height"] - 9
    assert corner["x"] >= line["x"] + line["width"]
    # The colour scale stays compact above the reserved readout rows.
    assert legend["height"] < line["height"]
    assert legend["width"] <= line["width"]
    assert not page.locator("#map-layer-legend .map-property-head > span").is_visible()
    assert page.locator("#map-layer-legend .map-property-scale > i").is_visible()
    assert page.locator("#generated-map-library #map-layer-legend").count() == 0

    planet = page.locator("#world-planet")
    assert page.locator("#world-context-panel #world-planet").count() == 0
    assert planet.is_visible()
    box = _rect(page, "#world-planet")
    # The resolution line is off the map surface (board item 49), so the
    # planet's column starts at the top right corner itself.
    assert not page.locator("#map-resolution-badge").is_visible()
    assert box["y"] - viewport["y"] <= 9
    assert abs((box["x"] + box["width"]) - (viewport["x"] + viewport["width"])) <= 9
    assert box["y"] + box["height"] <= legend["y"]
    page.evaluate("document.getElementById('world-planet').classList.add('is-put-away')")
    assert not planet.is_visible()
    page.evaluate("document.getElementById('world-planet').classList.remove('is-put-away')")
    assert planet.is_visible()
    # Opening the World drawer leaves the planet where it is.
    page.locator('button[data-world-task="world"]').click()
    assert planet.is_visible()
    assert _approximately_equal(_rect(page, "#world-planet"), box)


def test_clicking_the_selected_ambient_mode_returns_to_the_bare_map(page):
    viewport = _rect(page, "#map-viewport")
    maps = page.locator('button[data-world-task="maps"]')
    maps.click()
    assert page.locator("#generated-map-library").is_visible()
    maps.click()
    assert not page.locator("#generated-map-library").is_visible()
    assert maps.get_attribute("aria-pressed") == "false"
    assert _approximately_equal(_rect(page, "#map-viewport"), viewport)


def test_a_new_inspector_replaces_an_open_overlay_filter(page):
    page.locator("#map-tools-menu > summary").click()
    page.locator("#btn-lore-overlay").click()
    assert page.locator("#lore-overlay-panel").is_visible()
    page.evaluate("document.getElementById('cell-inspector').classList.remove('hidden')")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#cell-inspector").is_visible()
    assert not page.locator("#lore-overlay-panel").is_visible()


def test_compact_workspace_stays_inside_the_application_viewport(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("AtlasMapDock.instance.resize()")
    rail = _rect(page, "#world-task-rail")
    dock = _rect(page, ".map-dock")
    assert page.locator(".map-dock-layout").is_visible()
    assert rail["x"] >= 0 and rail["y"] >= 0
    assert rail["x"] + rail["width"] <= 390
    assert dock["x"] >= 0 and dock["x"] + dock["width"] <= 390
    assert dock["y"] + dock["height"] <= 844
    page.locator("#map-tools-menu > summary").click()
    popover = _rect(page, "#map-tools-menu > .map-dock-popover")
    assert popover["x"] >= 0 and popover["y"] >= 0
    assert popover["x"] + popover["width"] <= 390
    assert popover["y"] + popover["height"] <= dock["y"]
    page.keyboard.press("Escape")
    page.locator('.world-task-fold').click()
    page.locator('button[data-world-task="world"]').click()
    page.evaluate("AtlasMapDock.instance.resize()")
    sheet = _rect(page, "#world-context-panel")
    # The sheet stops above the dock, so Tools stays reachable beside it.
    assert page.locator(".map-dock-layout").is_visible()
    assert sheet["y"] + sheet["height"] <= dock["y"]
    assert sheet["y"] >= rail["y"] + rail["height"]
    assert page.locator("#map-tools-menu > summary").is_visible()
    assert page.evaluate("document.documentElement.scrollHeight <= document.documentElement.clientHeight")


def test_compact_sculptor_leaves_the_whole_plate_clickable(page):
    """The Sculptor is placed by clicking the map, so it cannot cover it.

    Measured before this split at 390x844: the stage was 390x674, a 2:1 world
    contain-fits it as a 390x195 band across the middle, and the sheet ran
    from y=186 to y=676. `elementFromPoint` at the map's own centre answered
    an `editor-tool-btn`, so there was no point on the plate left to place a
    peak on -- on a phone the tool could be opened and never used.
    """
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("AtlasMapDock.instance.resize()")
    page.locator("#btn-open-sculptor").click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")

    stage = _rect(page, "#map-container")
    sheet = _rect(page, "#editor-toolbar")
    assert sheet["y"] >= stage["y"] + stage["height"]
    # The plate is object-fit: contain, so a stage the sheet does not reach
    # shows the whole world whatever shape the window is.
    assert stage["height"] > 0 and stage["width"] == 390
    covered = page.evaluate("""() => {
      const r = document.getElementById('active-map-img').getBoundingClientRect();
      const seen = [];
      for (let row = 1; row < 10; row += 1) {
        for (let column = 1; column < 10; column += 1) {
          const hit = document.elementFromPoint(
            r.x + r.width * (column / 10), r.y + r.height * (row / 10));
          if (!hit || !hit.closest('#map-container')) {
            seen.push([column / 10, row / 10, hit && (hit.id || hit.className)]);
          }
        }
      }
      return seen;
    }""")
    assert covered == [], covered
    # The globe is a companion view, not a working surface; at this width it
    # sat over the east half of that band.
    assert not page.locator("#world-planet").is_visible()

    # Closing the workbench gives the stage straight back.
    page.evaluate("document.getElementById('editor-toolbar').open = false")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert _rect(page, "#map-container")["height"] == _rect(
        page, "#map-viewport")["height"]
    assert page.locator("#world-planet").is_visible()


def test_escape_closes_only_the_transient_tools_menu_and_restores_focus(page):
    trigger = page.locator("#map-tools-menu > summary")
    trigger.click()
    assert page.locator("#map-tools-menu > .map-dock-popover").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#map-tools-menu > .map-dock-popover").is_visible()
    assert trigger.evaluate("el => el === document.activeElement")


def test_escape_puts_the_front_tool_panel_away_once_nothing_else_wants_it(page):
    page.evaluate("document.getElementById('tab-studio').classList.add('active')")
    trigger = page.locator("#map-tools-menu > summary")
    trigger.click()
    page.locator("#btn-climate-lab").click()
    panel = page.locator("#climate-lab-panel")
    assert panel.is_visible()
    # An open popover takes the first Escape; the panel stays.
    trigger.click()
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('map-tools-menu').open")
    assert panel.is_visible()
    # A key someone else handled is not also a close.
    page.evaluate("""() => document.addEventListener('keydown', function once(event) {
      event.preventDefault(); document.removeEventListener('keydown', once, true);
    }, true)""")
    page.keyboard.press("Escape")
    page.evaluate("() => new Promise(resolve => setTimeout(resolve, 20))")
    assert panel.is_visible()
    # Then Escape closes it, and focus goes back to the Tools trigger.
    page.keyboard.press("Escape")
    page.wait_for_function("document.getElementById('climate-lab-panel').classList.contains('hidden')")
    assert trigger.evaluate("el => el === document.activeElement")
    # The Sculptor's own button gets focus back from its workbench.
    page.locator("#btn-open-sculptor").click()
    page.locator("#editor-toolbar summary").first.focus()
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('editor-toolbar').open")
    assert page.locator("#btn-open-sculptor").evaluate("el => el === document.activeElement")


def test_workspace_assets_load_after_the_legacy_map_dock():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('href="/map-dock.css"') < index.index(
        'href="/world-workspace.css"')
    assert index.index('src="map-dock.js"') < index.index(
        'src="world-workspace.js"')
    source = (WEB / "world-workspace.js").read_text(encoding="utf-8")
    for control in (
        "btn-open-sculptor", "btn-weather-year", "btn-map-measure",
        "btn-planet-advisor",
    ):
        assert source.count(f"'{control}'") == 1


def test_empty_world_keeps_the_decision_surface_clear(page):
    page.evaluate("document.body.dataset.worldState = 'empty'")
    assert not page.locator("#world-task-rail").is_visible()
    assert not page.locator("#world-context-panel").is_visible()
    assert not page.locator(".map-dock-layout").is_visible()
