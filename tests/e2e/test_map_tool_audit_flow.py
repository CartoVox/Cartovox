"""Tools and appearance used together on saved worlds, through their real menus."""
import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect
from PIL import Image

from test_environment_atlas_flow import _environment_fields

pytestmark = pytest.mark.e2e
SHOTS = Path('out/test-artifacts/map-tool-audit')


def _appearance(page, control=None):
    menu = page.locator('#map-view-menu')
    if menu.get_attribute('open') is None:
        menu.locator('summary').first.click()
    if control:
        page.locator(control).click()
        if menu.get_attribute('open') is not None:
            menu.locator('summary').first.click()


def _ready(page):
    page.wait_for_function("""() => {
      const img = document.getElementById('active-map-img');
      return img.complete && img.naturalWidth && !state.mapDetailPending
        && !document.getElementById('map-projection-select').disabled;
    }""", timeout=90000)


def test_appearance_menus_clear_the_rail_and_controls_keep_their_names(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Include the intermediate floating-toolbar width that first exposed the overlap.
    sizes = [(atlas_page.viewport['width'], atlas_page.viewport['height'])]
    if atlas_page.viewport['name'] == 'desktop':
        sizes += [(668, 738), (960, 600)]
    for width, height in sizes:
        page.set_viewport_size({'width': width, 'height': height})
        for trigger, panel in (
            ('#map-view-menu > summary', '#map-view-menu > .map-dock-popover'),
            ('#map-tools-menu > summary', '#map-tools-menu > .map-dock-popover'),
            ('#btn-export-dropdown', '#export-dropdown-menu'),
        ):
            page.locator(trigger).click()
            bounds = page.locator(panel).bounding_box()
            rail = page.locator('#world-task-rail').bounding_box()
            assert bounds['y'] >= rail['y'] + rail['height'], (width, panel, bounds, rail)
            assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= width + 1
            assert bounds['y'] + bounds['height'] <= height
            page.keyboard.press('Escape')
            expect(page.locator(trigger)).to_be_focused()
    _appearance(page)
    expect(page.get_by_role('combobox', name='Map look', exact=True)).to_be_enabled()
    expect(page.get_by_role('combobox', name='Shallows', exact=True)).to_be_enabled()
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / f"appearance-{atlas_page.viewport['name']}.png"))


def test_minimap_split_stack_planet_and_grid_controls_change_the_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _appearance(page, '#btn-toggle-planet')
    expect(page.locator('#world-planet')).to_be_hidden()
    _appearance(page, '#btn-toggle-planet')
    expect(page.locator('#world-planet')).to_be_visible()
    page.locator('#btn-zoom-in').click(click_count=3)
    _appearance(page, '#btn-map-minimap')
    mini = page.locator('.map-minimap')
    expect(mini).to_be_visible()
    before = page.locator('#map-container').get_attribute('style')
    mini.click(position={'x': 25, 'y': 25})
    assert page.locator('#map-container').get_attribute('style') != before
    page.get_by_role('button', name='Close minimap', exact=True).click()
    expect(mini).to_be_hidden()
    page.locator('#btn-zoom-reset').click()

    _appearance(page, '#btn-map-split')
    page.get_by_label('Second map view', exact=True).select_option('biomes')
    page.wait_for_function("document.querySelector('.map-split-img').complete && document.querySelector('.map-split-img').naturalWidth")
    divider = page.get_by_role('separator', name='Split view divider')
    divider.focus()
    page.keyboard.press('ArrowRight')
    expect(divider).to_have_attribute('aria-valuenow', '52')
    page.locator('[data-split-mode="stack"]').click()
    expect(divider).to_be_hidden()
    page.get_by_label('Opacity of the stacked map', exact=True).fill('0.3')
    page.get_by_label('Multiply', exact=True).check()
    assert page.locator('.map-split-img').evaluate("el=>el.style.opacity==='0.3' && el.style.mixBlendMode==='multiply'")
    _appearance(page)
    page.get_by_label('Map projection', exact=True).select_option('gott')
    _ready(page)
    page.locator('#map-view-menu > summary').click()
    expect(page.locator('.map-split-img')).to_be_visible(timeout=45000)
    assert 'projection=gott' in page.locator('.map-split-img').get_attribute('src')
    page.get_by_role('button', name='Close split view', exact=True).click()
    expect(page.locator('.map-split-img')).to_be_hidden()

    _appearance(page, '#btn-map-grid')
    expect(page.locator('.map-grid-overlay')).to_be_visible()
    # The Hexes switch; Lines (the world's lines, 6622388b5) shares its look.
    page.get_by_role('button', name='Hexes', exact=True).click()
    assert page.locator('.map-grid-overlay pattern').count() == 1
    page.locator('.map-grid-off').click()
    expect(page.locator('.map-grid-overlay')).to_be_hidden()


def test_climate_comparison_review_and_erosion_preview_preserve_saved_ground(atlas_page):
    page = atlas_page.page
    _environment_fields(atlas_page.server.world_dir)
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-climate-lab')
    # A season's name leads the readout with a capital (34495993e).
    expect(page.locator('#climate-lab-season-readout')).to_contain_text('Midwinter')
    page.get_by_label('Season', exact=True).fill('2')
    expect(page.locator('#climate-lab-season-readout')).to_contain_text('Midsummer')
    expect(page.locator('#climate-lab-season-readout')).to_be_visible()
    page.get_by_label('Seasonal climate layer', exact=True).select_option('pressure')
    # Pressure is a signed anomaly read in hPa (v0.9.8 unit fix), not 'rel'.
    expect(page.locator('#climate-lab-season-readout')).to_contain_text('hPa')
    page.get_by_label('Climate parameter', exact=True).select_option('axial_tilt_deg')
    page.get_by_label('New climate value', exact=True).fill('35')
    page.locator('#btn-climate-compare').click()
    expect(page.locator('#climate-lab-compare')).to_contain_text('35', timeout=90000)
    assert page.locator('#climate-lab-compare .cell-reading').count() > 0
    page.locator('#btn-climate-review').click()
    expect(page.locator('#climate-lab-review')).to_contain_text('Written as', timeout=90000)

    atlas_page.open_world_tool('#btn-erosion-lab')
    expect(page.locator('#climate-lab-panel')).to_be_hidden()
    page.get_by_label('Rounds of erosion', exact=False).fill('1')
    page.locator('#btn-erosion-run').click()
    expect(page.locator('#erosion-status')).to_contain_text('This is a preview', timeout=90000)
    assert page.locator('#erosion-compare .erosion-figure').count() == 3
    page.locator('[data-erosion-overlay="hillslope"]').click()
    overlay = page.locator('#erosion-overlay-img')
    expect(overlay).to_be_visible(timeout=45000)
    _appearance(page)
    page.get_by_label('Map projection', exact=True).select_option('gott')
    _ready(page)
    page.locator('#map-view-menu > summary').click()
    expect(overlay).to_be_visible(timeout=45000)
    assert 'projection=gott' in overlay.get_attribute('src')
    geometry = overlay.evaluate("""el => {
      const rect = AtlasMapGeometry.geoRectForImage(document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame());
      const box = el.getBoundingClientRect();
      return Math.max(...['left','top','width','height'].map(k=>Math.abs(rect[k]-box[k])));
    }""")
    assert geometry < 1.5
    assert overlay.evaluate("el=>{const c=document.createElement('canvas'); c.width=el.naturalWidth; c.height=el.naturalHeight; const g=c.getContext('2d'); g.drawImage(el,0,0); return g.getImageData(0,0,1,1).data[3]===0}")
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / f"erosion-{atlas_page.viewport['name']}.png"))
    atlas_page.open_world_tool('#btn-planet-advisor')
    expect(page.locator('#erosion-lab-panel')).to_be_hidden()
    expect(overlay).to_be_hidden()
    expect(page.locator('#planet-advisor-body')).not_to_be_empty()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


@pytest.mark.viewports('desktop', reason='Every look shares the same renderer; responsive controls are covered separately')
def test_every_map_look_and_shallows_option_redraws_without_changing_simulation(atlas_page):
    page = atlas_page.page
    folder = atlas_page.server.world_dir
    before = {name: (folder / name).read_bytes() for name in ('world_data.npz', 'world_config.json')}
    atlas_page.open_fixture_world()
    _appearance(page)
    look = page.get_by_role('combobox', name='Map look', exact=True)
    options = look.locator('option').evaluate_all('nodes=>nodes.map(n=>n.value)')
    # The Satellite look joined in 6215c1678; Vintage atlas, Ink and wash,
    # Modern minimal and Night atlas in ec5c65f1c.
    assert len(options) == 20
    for value in options:
        look.select_option(value)
        _ready(page)
        expect(look).to_have_value(value)
        assert f'appearance={value}' in page.locator('#active-map-img').get_attribute('src')
        # A disabled shallow-style choice is deliberate for flat band palettes.
        if value in ('tints', 'tints_fine'):
            expect(page.locator('#map-shallows-select')).to_be_disabled()
    look.select_option('natural')
    _ready(page)
    shallows = page.get_by_role('combobox', name='Shallows', exact=True)
    for value in ('soft', 'flat', 'glow'):
        shallows.select_option(value)
        _ready(page)
        expect(shallows).to_have_value(value)
        assert json.loads((folder / 'presentation.json').read_text())['shallows'] == value
    for name, contents in before.items():
        assert (folder / name).read_bytes() == contents


def test_climate_pick_turn_and_local_report_use_the_selected_map(atlas_page):
    page = atlas_page.page
    _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-climate-explain')
    # Hit the displayed geographic picture, avoiding the planet/toolbar.
    point = page.evaluate("""() => {
      const r=AtlasMapGeometry.geoRectForImage(document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame());
      for(const fy of [.45,.55,.6,.4]) for(const fx of [.35,.45,.55]) {
        const p=[r.left+r.width*fx,r.top+r.height*fy];
        if(document.elementFromPoint(...p)?.id==='active-map-img')return p;
      }
      return null;
    }""")
    assert point
    page.mouse.click(*point)
    expect(page.locator('#cell-inspector')).to_be_visible()
    expect(page.locator('#cell-why .cell-why-block').first).to_be_visible(timeout=90000)
    expect(page.locator('#btn-climate-explain')).to_have_attribute('aria-pressed', 'false')
    page.locator('#cell-inspector [data-panel-close]').click()

    _appearance(page)
    page.get_by_label('Map projection', exact=True).select_option('equirectangular')
    _ready(page)
    page.locator('#map-view-menu > summary').click()
    atlas_page.open_world_tool('#btn-turn-world')
    expect(page.locator('#btn-turn-world')).to_have_attribute('aria-pressed', 'true')
    page.mouse.move(*point)
    page.mouse.down()
    page.mouse.move(point[0]+50, point[1], steps=5)
    page.mouse.up()
    assert page.evaluate('AtlasMapProjection.centreLongitude()') != 0
    page.locator('#btn-zoom-reset').click()
    assert page.evaluate('AtlasMapProjection.centreLongitude()') == 0

    atlas_page.open_world_tool('#btn-report-map')
    page.locator('#report-expected').fill('The selected map should remain readable.')
    page.locator('#report-observed').fill('Tool audit report on a disposable world.')
    page.locator('#btn-report-preview').click()
    expect(page.locator('#report-preview')).to_contain_text('Tool audit report', timeout=90000)
    assert not (atlas_page.server.world_dir / 'tester-reports').exists()
    page.locator('#btn-report-write').click()
    expect(page.locator('#report-status')).to_contain_text('Written to', timeout=90000)
    # Chromium cancels document navigation when an attachment starts downloading.
    # Verify the actual archive before restoring strict request-failure collection.
    atlas_page.failures.ignore_navigation_aborts = True
    try:
        with page.expect_download() as pending:
            page.locator('#report-status a').click()
        with zipfile.ZipFile(pending.value.path()) as archive:
            markdown = [name for name in archive.namelist() if name.endswith('.md')]
            assert markdown
            assert any(b'Tool audit report' in archive.read(name) for name in markdown)
    finally:
        atlas_page.failures.ignore_navigation_aborts = False
    page.locator('#btn-close-report').click()
    expect(page.locator('#report-modal')).to_be_hidden()


def test_hd_region_rebuilds_styles_and_downloads_without_changing_saved_ground(atlas_page):
    page = atlas_page.page
    _environment_fields(atlas_page.server.world_dir)
    ground = atlas_page.server.world_dir / 'world_data.npz'
    before = ground.read_bytes()
    atlas_page.open_fixture_world()
    _appearance(page, '#btn-map-hd')
    # The fixture opens in Equal Earth. Rectangular HD pixels must not be
    # pasted onto that curved sheet; use the explicit flat-map handoff.
    expect(page.locator('.map-hd-select')).to_be_hidden()
    page.get_by_role('button', name='Use Stretched & draw', exact=True).click()
    _ready(page)
    expect(page.locator('.map-hd-select')).to_be_visible()
    assert page.evaluate('AtlasMapProjection.activeId()') == 'equirectangular'
    rect = page.evaluate("""() => AtlasMapGeometry.geoRectForImage(
      document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame())""")
    start = (rect['left'] + rect['width'] * .35, rect['top'] + rect['height'] * .4)
    end = (rect['left'] + rect['width'] * .5, rect['top'] + rect['height'] * .6)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=8)
    page.mouse.up()
    expect(page.locator('.map-hd-head strong')).to_contain_text('Detail preview ·', timeout=90000)
    for style in ('relief', 'temperature', 'rainfall', 'drainage'):
        page.get_by_label('What the detail preview shows', exact=True).select_option(style)
        page.wait_for_function("""style => {
          const img=document.querySelector('.map-hd-img');
          return img.complete && img.naturalWidth > 0 && img.src.includes('style='+style)
            && !img.classList.contains('is-loading');
        }""", arg=style, timeout=90000)
    page.get_by_label('Detail preview refinement', exact=True).select_option('2')
    expect(page.locator('.map-hd-head strong')).to_contain_text('Detail preview · 2×', timeout=90000)
    page.wait_for_function("""() => {
      const img=document.querySelector('.map-hd-img');
      return img.complete && img.naturalWidth && !img.classList.contains('is-loading') && img.src.includes('scale=2');
    }""", timeout=90000)
    dimensions = page.locator('.map-hd-img').evaluate('img=>[img.naturalWidth,img.naturalHeight]')
    with page.expect_download() as pending:
        page.locator('.map-hd-link').click()
    with Image.open(pending.value.path()) as downloaded:
        assert list(downloaded.size) == dimensions
        assert downloaded.width > 1 and downloaded.height > 1
    _appearance(page)
    page.get_by_label('Map projection', exact=True).select_option('gott')
    _ready(page)
    page.locator('#map-view-menu > summary').click()
    expect(page.locator('.map-hd-img')).to_be_hidden()
    expect(page.get_by_role('button', name='Use Stretched & draw', exact=True)).to_be_visible()
    page.get_by_role('button', name='Leave detail preview', exact=True).click()
    expect(page.locator('.map-hd-img')).to_be_hidden()
    expect(page.locator('.map-hd-card')).to_be_hidden()
    assert ground.read_bytes() == before


def _box_overlap(a, b):
    return (min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x']) > 1
            and min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y']) > 1)


@pytest.mark.viewports('desktop', 'laptop', reason='below 900px the inspector is a bottom sheet and panels do not move')
def test_hd_card_and_cell_inspector_never_cover_each_other_and_move_by_their_headers(atlas_page):
    # A tester: "when you have an HD region up the ui element blocks the
    # information box." The card docks at the top right, the inspector keeps
    # the left column, and either can be dragged or folded out of the way.
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _appearance(page, '#btn-map-hd')
    page.get_by_role('button', name='Use Stretched & draw', exact=True).click()
    _ready(page)
    rect = page.evaluate("""() => AtlasMapGeometry.geoRectForImage(
      document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame())""")
    page.mouse.move(rect['left'] + rect['width'] * .45, rect['top'] + rect['height'] * .4)
    page.mouse.down()
    page.mouse.move(rect['left'] + rect['width'] * .55, rect['top'] + rect['height'] * .55, steps=8)
    page.mouse.up()
    expect(page.locator('.map-hd-head strong')).to_contain_text('Detail preview ·', timeout=90000)
    page.evaluate('()=>inspectMapCell(0,-45)')
    inspector = page.locator('#cell-inspector')
    expect(inspector).to_be_visible()
    card = page.locator('.map-hd-card')
    assert not _box_overlap(card.bounding_box(), inspector.bounding_box())
    assert not _box_overlap(card.bounding_box(), page.locator('#world-planet').bounding_box())

    # Drag the inspector by its header; it follows and stays inside the map.
    home = inspector.bounding_box()
    head = page.locator('#cell-inspector > .cell-inspector-head').bounding_box()
    page.mouse.move(head['x'] + 40, head['y'] + 10)
    page.mouse.down()
    page.mouse.move(head['x'] + 140, head['y'] + 10, steps=4)
    page.mouse.move(head['x'] + 240, head['y'] + 10, steps=4)
    page.mouse.up()
    moved = inspector.bounding_box()
    assert round(moved['x'] - home['x']) == 200 and round(moved['y'] - home['y']) == 0
    expect(inspector).to_be_visible()
    # The grip answers the keyboard and puts it back with Home; Escape is
    # still the panel's own.
    grip = inspector.get_by_role('button', name='Move this panel', exact=True)
    grip.focus()
    page.keyboard.press('ArrowDown')
    page.keyboard.press('Home')
    back = inspector.bounding_box()
    assert (round(back['x']), round(back['y'])) == (round(home['x']), round(home['y']))

    # Fold the HD card: its explanation goes, its controls stay.
    card.get_by_role('button', name='Fold this panel', exact=True).click()
    expect(page.locator('.map-hd-note')).to_be_hidden()
    expect(page.get_by_role('button', name='Leave detail preview', exact=True)).to_be_visible()
    card.get_by_role('button', name='Unfold this panel', exact=True).click()
    expect(page.locator('.map-hd-note')).to_be_visible()
    # Dragged far off the corner, the card stops inside the map.
    viewport = page.locator('#map-viewport').bounding_box()
    title = page.locator('.map-hd-head strong').bounding_box()
    page.mouse.move(title['x'] + 10, title['y'] + 5)
    page.mouse.down()
    page.mouse.move(title['x'] - 4000, title['y'] + 4000, steps=8)
    page.mouse.up()
    box = card.bounding_box()
    assert box['x'] >= viewport['x'] + 7 and box['y'] + box['height'] <= viewport['y'] + viewport['height'] - 7
    # One Escape puts the front tool panel, the cell inspector, away
    # (8913a3286); the HD card stays for its own Leave button.
    grip.focus()
    page.keyboard.press('Escape')
    expect(inspector).to_be_hidden()
    page.get_by_role('button', name='Leave detail preview', exact=True).click()
    expect(card).to_be_hidden()
