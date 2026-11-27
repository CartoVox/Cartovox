"""Map aids stay where they belong: the grid on the map, the dock off the
Time strip. Both from a Delta V1 tester round (2026-09-26)."""

import re

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e

GRID_FIT = """() => {
  const img = document.getElementById('active-map-img');
  const gridNode = document.querySelector('#map-container .map-grid-overlay');
  if (!img?.complete || !img.naturalWidth || !gridNode?.getClientRects().length) return null;
  const grid = gridNode.getBoundingClientRect(), box = img.getBoundingClientRect();
  const ratio = img.naturalWidth / img.naturalHeight;
  let width = box.width, height = width / ratio;
  if (height > box.height) { height = box.height; width = height * ratio; }
  const plate = {left: box.left + (box.width - width) / 2,
    top: box.top + (box.height - height) / 2, width, height};
  return {dx: Math.abs(grid.left - plate.left), dy: Math.abs(grid.top - plate.top),
    dw: Math.abs(grid.width - plate.width), dh: Math.abs(grid.height - plate.height)};
}"""


def _boxes(page, selectors):
    return page.evaluate("""(selectors) => Object.fromEntries(selectors.map(sel => {
      const node = document.querySelector(sel);
      if (!node || !node.getClientRects().length) return [sel, null];
      const r = node.getBoundingClientRect();
      return [sel, {left: r.left, top: r.top, right: r.right, bottom: r.bottom}];
    }))""", selectors)


def _hover_settled(locator):
    """Point at a control once the popover around it has stopped moving.

    A language change rewrites the key and the popover's words, and the dock
    re-places its popover when they resize (map-dock.js); a scroll dismisses
    a pending tip, its event a frame after the scroll (ui-hints.js, and the
    same helper in tests/test_ui_hints_folding.py). Pointing before either
    lands leaves the pointer off the control or the tip dismissed as it
    arrived: about one run in six at laptop width with larger text.

    The map's detail status sits at the top of the same popover: "Visible
    map sharp" shows once the opened map has sharpened and leaves 1.6 s
    later (map-detail.js hideStatusSoon), lifting every control below it by
    a line. A hover in that window, just after a world opens, lands on the
    control and is left below it a moment later, before its tip is due. A
    detail drawing still under way ends by showing it, so that waits too.
    """
    locator.page.wait_for_function(
        "!state.mapDetailPending && !state.mapDetailStatusTimer"
        " && document.getElementById('map-detail-status')?.classList.contains('hidden') !== false")
    locator.evaluate("""el => new Promise(done => {
      el.scrollIntoView({block: 'nearest'});
      const place = () => {
        const box = el.getBoundingClientRect();
        const out = [box.left, box.top, box.width, box.height, scrollX, scrollY];
        for (let node = el.parentElement; node; node = node.parentElement) {
          out.push(node.scrollLeft, node.scrollTop);
        }
        return out.join();
      };
      // Six frames (about 100 ms) in the same place, so a scroll event or a
      // re-placed popover has had its frame to arrive.
      let last = place(), still = 0;
      const tick = () => {
        const now = place();
        still = now === last ? still + 1 : 0;
        last = now;
        if (still >= 6) done();
        else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    })""")
    locator.hover()


def _overlap(a, b):
    return not (a["right"] <= b["left"] or b["right"] <= a["left"]
                or a["bottom"] <= b["top"] or b["bottom"] <= a["top"])


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_lettering_aid_is_compact_and_preserves_map_choices(atlas_page, tmp_path, theme):
    app = atlas_page
    page = app.page
    app.set_theme(theme)
    if theme == 'light':
        page.evaluate('atlasAppSettings.set({appearance:{textScale:1.25}})')
    app.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    panel = page.locator('#map-view-menu > .map-dock-popover')
    options = page.locator('#world-view-aids #map-lettering-controls')
    toggle = page.get_by_role('button', name='Text and symbols', exact=True)
    expect(options).not_to_be_visible()
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    toggle.scroll_into_view_if_needed()
    geometry = page.locator('.world-view-aids-row').evaluate('''row => {
      const box = row.getBoundingClientRect();
      const cells = [...row.children].map(el => el.getBoundingClientRect());
      return {count:cells.length, columns:new Set(cells.map(r=>Math.round(r.x))).size,
        rows:new Set(cells.map(r=>Math.round(r.y))).size,
        right:Math.max(...cells.map(r=>r.right)), edge:box.right,
        touch:cells.every(r=>r.width >= 44 && r.height >= 44)};
    }''')
    # Nine aids in three rows of three since True size joined them (UI
    # follow-up 3.1); Render Studio and Deposits moved to Tools (UI audit
    # 1.2, 2.3).
    assert geometry['count'] == 9 and geometry['columns'] == 3 and geometry['rows'] == 3, geometry
    assert geometry['touch'] and abs(geometry['right'] - geometry['edge']) < 1, geometry
    panel.screenshot(path=str(tmp_path / f'map-aids-{theme}.png'))
    toggle.focus()
    page.keyboard.press('Enter')
    expect(options).to_be_visible()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    page.locator('#map-lettering-text').uncheck()
    page.locator('#map-lettering-icons').uncheck()
    page.locator('#map-lettering-fixedSize').uncheck()
    page.locator('#map-lettering-textSize').focus()
    page.keyboard.press('End')
    page.locator('#map-lettering-iconSize').focus()
    page.keyboard.press('Home')
    page.keyboard.press('ArrowRight')
    chosen = {'text':False, 'icons':False, 'fixedSize':False, 'textSize':1.8, 'iconSize':0.7}
    assert page.evaluate('state.mapLettering') == chosen
    overlay = page.locator('#lore-map-overlay')
    expect(overlay).to_have_class(re.compile(r'\bhide-text\b'))
    expect(overlay).to_have_class(re.compile(r'\bhide-symbols\b'))
    assert not overlay.evaluate("el=>el.classList.contains('is-fixed-lettering')")
    assert overlay.evaluate("el=>el.style.getPropertyValue('--lore-text-size')") == '1.8'
    assert overlay.evaluate("el=>el.style.getPropertyValue('--lore-icon-size')") == '0.7'
    clipping = panel.evaluate('''el => {
      const outer=el.getBoundingClientRect();
      return [...el.querySelectorAll('fieldset,label,input,.world-view-aids-row,.world-view-aids-row > button')]
        .filter(node=>node.getClientRects().length).map(node=>{
          const r=node.getBoundingClientRect();
          return {id:node.id || node.className, left:r.left-outer.left, right:r.right-outer.right};
        }).filter(r=>r.left < -1 || r.right > -1);
    }''')
    assert not clipping, clipping
    assert panel.evaluate('el=>el.scrollWidth <= el.clientWidth + 1')
    options.screenshot(path=str(tmp_path / f'text-symbols-{theme}.png'))
    # The toggle closes its options; Escape closes Appearance and returns focus.
    toggle.click()
    expect(options).not_to_be_visible()
    toggle.click()
    expect(options).to_be_visible()
    page.keyboard.press('Escape')
    expect(panel).not_to_be_visible()
    expect(page.locator('#map-view-menu > summary')).to_be_focused()
    page.locator('#map-view-menu > summary').click()
    expect(options).not_to_be_visible()
    toggle.click()
    assert page.evaluate('state.mapLettering') == chosen
    # A language switch retains values and gives the icon a translated name/tip.
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(toggle).to_have_count(0)
    translated = page.locator('#btn-map-lettering')
    expect(translated).to_have_attribute('aria-label', 'Text und Symbole')
    _hover_settled(translated)
    expect(page.locator('#ui-tip > strong')).to_have_text('Text und Symbole')
    assert page.evaluate('state.mapLettering') == chosen
    # Also boot in that language, then switch back: tip names keep their key.
    app.reload()
    app.open_fixture_world()
    assert page.evaluate('state.mapLettering') == chosen
    page.locator('#map-view-menu > summary').click()
    expect(options).not_to_be_visible()
    page.locator('#btn-map-lettering').click()
    expect(translated).to_have_attribute('aria-label', 'Text und Symbole')
    page.evaluate("atlasAppSettings.set({appearance:{language:'en'}})")
    expect(translated).to_have_attribute('aria-label', 'Text and symbols')
    # Enter the icon afresh after the language change reflows this popover.
    page.mouse.move(0, 0)
    _hover_settled(translated)
    expect(page.locator('#ui-tip')).to_be_visible()
    expect(page.locator('#ui-tip > strong')).to_have_text('Text and symbols')
    expect(page.locator('#map-lettering-text')).not_to_be_checked()
    expect(page.locator('#map-lettering-icons')).not_to_be_checked()
    expect(page.locator('#map-lettering-fixedSize')).not_to_be_checked()
    expect(page.locator('#map-lettering-textSize')).to_have_value('1.8')
    expect(page.locator('#map-lettering-iconSize')).to_have_value('0.7')
    page.locator('#map-lettering-text').check()
    page.locator('#map-lettering-icons').check()
    page.locator('#map-lettering-fixedSize').check()
    assert overlay.evaluate("el=>el.classList.contains('is-fixed-lettering') && !el.classList.contains('hide-text') && !el.classList.contains('hide-symbols')")


POPOVER_TOPS = """() => [...document.querySelectorAll(
  '#map-view-menu > .map-dock-popover > * > :not(#map-detail-status-line),'
  + ' #map-view-menu .world-view-detail > :not(#map-detail-status-line)')]
  .filter(el => el.getClientRects().length)
  .map(el => [el.id || el.className, Math.round(el.getBoundingClientRect().top * 2) / 2])"""


def test_the_detail_status_coming_and_going_moves_no_control(atlas_page):
    """"Visible map sharp" shows once the opened map sharpens and leaves 1.6 s
    later (map-detail.js hideStatusSoon). Every control below it used to rise
    a line as it left, so a click aimed at one landed on the next. Its line
    is now held while it is empty."""
    app = atlas_page
    page = app.page
    app.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function(
        "!state.mapDetailPending && !state.mapDetailStatusTimer"
        " && document.getElementById('map-detail-status').classList.contains('hidden')")
    empty = page.evaluate(POPOVER_TOPS)
    page.evaluate("mapDetailDomain.setStatus('Visible map sharp')")
    expect(page.locator('#map-detail-status')).to_be_visible()
    shown = page.evaluate(POPOVER_TOPS)
    page.evaluate("mapDetailDomain.setStatus('')")
    expect(page.locator('#map-detail-status')).to_be_hidden()
    assert shown == empty == page.evaluate(POPOVER_TOPS), (empty, shown)
    # The line sits under the Detail choice it reports on, whole.
    line = page.locator('#map-detail-status-line').bounding_box()
    detail = page.locator('#map-detail-control').bounding_box()
    assert line['y'] >= detail['y'] + detail['height'] - 0.5 and line['height'] >= 10, (line, detail)


def test_map_appearance_fits_a_laptop_without_scrolling(atlas_page):
    """Browse looks and Style packs share a row, Sketch a symbol stands beside
    Map symbols, and Detail with Sharpen as I zoom sits under the aids, so at
    1280 x 800 the two columns are of a height and nothing is below the fold
    (owner, 27 Nov)."""
    page = atlas_page.page
    page.set_viewport_size({"width": 1280, "height": 800})
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    browse = page.locator('#map-view-menu .map-look-browse')
    expect(browse).to_be_visible()
    fit = page.evaluate("""() => {
      const menu = document.querySelector('#map-view-menu > .map-dock-popover');
      const top = selector => Math.round(document.querySelector(selector).getBoundingClientRect().top);
      const sharpen = document.querySelector('#map-view-menu .map-sharpen-control').getBoundingClientRect();
      const box = menu.getBoundingClientRect();
      return { scroll: menu.scrollHeight - menu.clientHeight,
        browse: top('#map-view-menu .map-look-browse'), packs: top('#map-view-menu .map-style-packs-open'),
        sketch: top('#map-view-menu .map-stamp-sketcher-open'), symbols: top('#map-view-menu .map-symbols-control'),
        sharpenInside: sharpen.bottom <= box.bottom && sharpen.top >= box.top,
        detailSide: Boolean(document.querySelector('#map-view-menu .world-view-side #map-detail-control')),
        parts: [...menu.children].map(part => Math.round(part.getBoundingClientRect().height)) };
    }""")
    assert fit["scroll"] <= 1 and fit["sharpenInside"] and fit["detailSide"], fit
    assert abs(fit["browse"] - fit["packs"]) <= 2 and abs(fit["sketch"] - fit["symbols"]) <= 8, fit
    assert abs(fit["parts"][0] - fit["parts"][1]) <= 120, fit
    # Browse looks names itself and closes by its own x as well as by Esc.
    browse.click()
    gallery = page.locator('#map-style-select-gallery')
    expect(gallery.locator('.map-look-title')).to_have_text('Map looks')
    shut = gallery.locator('[data-panel-close]')
    assert shut.get_attribute('aria-label') == 'Close Map looks'
    shut.click()
    expect(gallery).to_have_count(0)
    browse.click()
    expect(gallery).to_be_visible()
    page.keyboard.press('Escape')
    expect(gallery).to_have_count(0)
    page.keyboard.press('Escape')


def test_the_time_strip_is_not_covered_by_the_dock_or_the_readings(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-timeline').click()
    page.locator('#map-view-menu > summary').click()
    page.locator("#map-viewport .map-timeline").wait_for(state="visible")
    page.wait_for_function("""() => {
      const strip = document.querySelector('#map-viewport .map-timeline');
      if (!strip?.getClientRects().length) return false;
      const a = strip.getBoundingClientRect();
      return ['.map-dock', '.map-dock-readout', '#map-mouse-coords'].every(selector => {
        const node = document.querySelector(selector);
        if (!node?.getClientRects().length) return true;
        const b = node.getBoundingClientRect();
        return a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
      });
    }""")
    boxes = _boxes(page, [".map-timeline", ".map-dock", ".map-dock-readout",
                          "#map-mouse-coords"])
    strip = boxes[".map-timeline"]
    assert strip
    for selector in (".map-dock", ".map-dock-readout", "#map-mouse-coords"):
        box = boxes[selector]
        if box is None:
            continue
        assert not _overlap(strip, box), f"{selector} covers the Time strip: {box} over {strip}"
    page.get_by_role('button', name='Close time strip', exact=True).click()
    page.locator("#map-viewport .map-timeline").wait_for(state="hidden")


def test_the_grid_covers_exactly_the_map_picture(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    page.wait_for_function(f"() => {{ const fit = ({GRID_FIT})(); return fit && Math.max(...Object.values(fit)) <= 1.5; }}")
    fit = page.evaluate(GRID_FIT)
    assert max(fit.values()) <= 1.5, fit


def test_exports_save_a_file_from_this_window(atlas_page):
    """Delta V1 tester: "every time I try to create an svg it does nothing".
    Exports went to window.open, which the desktop app hands to the system
    browser, where there is no CartoVox session. They are fetched and saved
    from the app's own window now."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    opened = []
    page.context.on("page", lambda popup: opened.append(popup.url))
    with page.expect_download(timeout=120_000) as caught:
        page.evaluate("document.getElementById('btn-dl-svg').click()")
    download = caught.value
    # Since Delta V4 the quick SVG is the layered vector map in the map's
    # own projection, not the flat sheet.
    assert download.suggested_filename.endswith("_vector_map.svg")
    path = download.path()
    head = open(path, "rb").read(1200).decode("utf-8", "replace")
    assert "<svg" in head
    assert opened == [], "no second window or browser tab"
    page.locator(".interaction-notice.is-completed").filter(
        has_text="vector_map.svg").wait_for(state="visible")


def test_an_export_says_it_is_working_on_the_export_button(atlas_page):
    """The menu closes as soon as a format is chosen, so the Export button
    is what says the file is being made: a spinner, "Exporting…" and
    aria-busy while the request is held, its own label again once the
    file has saved."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    button = page.locator("#btn-export-dropdown")
    resting = button.inner_text()
    held = []
    def hold_export(route):
        held.append(route)
        page.evaluate("window.__testHeldVectorExport = true")
    page.route("**/export/vector-map/svg**", hold_export)
    with page.expect_request("**/export/vector-map/svg**"):
        page.evaluate("document.getElementById('btn-dl-svg').click()")
    button.locator(".busy-spinner").wait_for(state="attached")
    assert button.get_attribute("aria-busy") == "true"
    assert "Exporting…" in button.inner_text()
    assert button.is_disabled()
    page.wait_for_function("window.__testHeldVectorExport === true")
    assert len(held) == 1, "the busy export must hold exactly one request"
    with page.expect_download(timeout=120_000):
        held[0].continue_()
    page.unroute("**/export/vector-map/svg**")
    button.locator(".busy-spinner").wait_for(state="detached")
    assert button.get_attribute("aria-busy") is None
    assert button.inner_text() == resting
    assert button.is_enabled()


GRID_STATE = """() => {
  const svg = document.querySelector('#map-container .map-grid-overlay');
  const lines = svg.querySelector('.map-grid-lines');
  return {curved: Boolean(lines), pattern: Boolean(svg.querySelector('pattern')),
          d: lines ? lines.getAttribute('d').length : 0, hidden: svg.hasAttribute('hidden')};
}"""


def test_the_grid_curves_with_the_two_hemispheres(atlas_page, tmp_path):
    """The user saw a square grid laid flat over the Gott double disk: the
    graticule is the projection's own, meridians radiating from each pole and
    parallels as circles, and a hex grid stays inside the two disks."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('gott')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'gott'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=gott')
        && document.querySelector('#active-map-img').complete""")
    atlas_page.wait_for_map_ready()
    page.wait_for_function("""() => {
      const svg = document.querySelector('#map-container .map-grid-overlay');
      return svg?.querySelector('.map-grid-lines')?.getAttribute('d')?.length > 1000
        && !svg.querySelector('pattern');
    }""")
    grid = page.evaluate(GRID_STATE)
    assert grid["curved"] and not grid["pattern"] and grid["d"] > 1000, grid
    page.locator("#map-container").screenshot(path=str(tmp_path / "gott-grid.png"))
    # Whatever sets the lens, the grid follows it at once, not at the next picture.
    before = grid["d"]
    page.evaluate("window.AtlasMapProjection.setActive('mollweide')")
    assert page.evaluate(GRID_STATE)["d"] != before
    page.evaluate("window.AtlasMapProjection.setActive('gott')")
    assert page.evaluate(GRID_STATE)["d"] == before
    # Hexes cannot lie true on the disks, but they stay inside them.
    page.evaluate("document.querySelector('#map-viewport .map-grid-mode').click()")
    clip = page.evaluate("document.querySelectorAll('#map-container .map-grid-overlay clipPath polygon').length")
    assert clip == 2


@pytest.mark.viewports('compact', reason='the map rail and key initially fold at phone widths')
def test_phone_tasks_and_scale_open_on_request(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    fold = page.locator('.world-task-fold')
    expect(fold).to_have_attribute('aria-expanded', 'false')
    expect(page.locator('#btn-place-finder')).to_be_hidden()
    fold.click()
    expect(page.locator('#btn-place-finder')).to_be_visible()
    fold.click()
    key = page.locator('#btn-map-legend')
    expect(key).to_have_attribute('aria-expanded', 'false')
    page.evaluate("selectMapView('biomes')")
    atlas_page.wait_for_map_ready()
    expect(key).to_have_attribute('aria-expanded', 'true')
    page.evaluate("selectMapView('relief')")
    atlas_page.wait_for_map_ready()
    expect(key).to_have_attribute('aria-expanded', 'false')
    key.click()
    expect(key).to_have_attribute('aria-expanded', 'true')
    key.click()
    expect(key).to_have_attribute('aria-expanded', 'false')
