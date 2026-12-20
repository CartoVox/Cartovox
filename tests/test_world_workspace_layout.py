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
    # Compare maps, Detail preview and Time strip came back one to a
    # column (owner, 20 Dec), so the columns stay even.
    assert [name for name, _ in columns] == [
        "Inspect", "Closer maps", "Viewing", "Artwork", "Geography", "Peoples", "Simulation"]
    assert columns[0][1] == columns[1][1]
    assert columns[1][1] < columns[2][1] == columns[3][1] == columns[4][1]
    assert columns[4][1] < columns[5][1] == columns[6][1]
    for tile, group in (("btn-tool-compare", "Viewing"), ("btn-tool-detail-preview", "Inspect"),
                        ("btn-tool-time-strip", "Simulation")):
        assert page.locator(f"#map-tools-menu .world-tool-section:has(#{tile}) .world-tool-group").text_content().strip() == group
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
    # The disclosure opens before the toggle listener balances the columns.
    page.wait_for_function("""() => document.querySelectorAll(
        '#map-tools-menu .world-tool-column:not([hidden])').length === 3""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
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
    page.clock.install()
    trigger = page.locator("#map-tools-menu > summary")
    trigger.click()
    assert page.locator("#map-tools-menu > .map-dock-popover").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#map-tools-menu > .map-dock-popover").is_visible()
    assert trigger.evaluate("el => el === document.activeElement")
    cue = page.locator("#map-tools-menu.is-reopen-cued")
    cue.wait_for(state="visible")
    page.clock.fast_forward(4100)
    cue.wait_for(state="detached")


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
    assert not page.locator("#map-tools-menu.is-reopen-cued").count()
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
    cue = page.locator("#map-tools-menu.is-reopen-cued")
    cue.wait_for(state="visible")
    trigger.click()
    cue.wait_for(state="detached")
    page.keyboard.press("Escape")
    # The Sculptor's own button gets focus back from its workbench.
    page.locator("#btn-open-sculptor").click()
    page.locator("#editor-toolbar summary").first.focus()
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('editor-toolbar').open")
    assert page.locator("#btn-open-sculptor").evaluate("el => el === document.activeElement")


def test_empty_world_keeps_the_decision_surface_clear(page):
    page.evaluate("document.body.dataset.worldState = 'empty'")
    assert not page.locator("#world-task-rail").is_visible()
    assert not page.locator("#world-context-panel").is_visible()
    assert not page.locator(".map-dock-layout").is_visible()


def test_closed_tools_ignore_world_activity_until_opened(page):
    reads = page.evaluate("""async () => {
      const original = window.getComputedStyle;
      let reads = 0;
      const menu = document.getElementById('map-tools-menu');
      window.getComputedStyle = function (element, ...args) {
        if (element.matches('.world-task-action') && menu.contains(element)) reads++;
        return original.call(this, element, ...args);
      };
      try {
        document.body.classList.add('disc-world-open');
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        return reads;
      } finally {
        window.getComputedStyle = original;
      }
    }""")
    assert reads == 0
    page.locator('#map-tools-menu > summary').click()
    page.wait_for_function("""() => document.getElementById('btn-continents')
        .closest('.world-tool-section').hidden""")
