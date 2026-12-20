"""Tools and appearance used together on saved worlds, through their real menus."""
import hashlib
import json
import zipfile

import pytest
from playwright.sync_api import expect
from PIL import Image
from world.map_appearance import MAP_STYLES

from environment_atlas_helpers import _environment_fields

pytestmark = pytest.mark.e2e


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
    mini.locator('.map-minimap-sheet').click(position={'x': 25, 'y': 25})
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


def test_compare_from_tools_sharpens_with_the_map(atlas_page, tmp_path):
    """Compare maps is a Tools tile again (owner, 20 Dec), pressing Split
    view, and the compared map sharpens as the map shown does: its own
    tiles over its picture, cut at the divider, rather than the picture
    magnified into blocks (1.3.1 owner report)."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    tiles = []
    page.on('request', lambda request: tiles.append(request.url) if '/map-tile?' in request.url else None)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-tool-compare')
    expect(page.locator('#btn-map-split')).to_have_attribute('aria-pressed', 'true')
    page.locator('#map-tools-menu > summary').click()
    expect(page.locator('#btn-tool-compare')).to_have_attribute('aria-pressed', 'true')
    page.locator('#map-tools-menu > summary').click()
    page.get_by_label('Second map view', exact=True).select_option('biomes')
    page.wait_for_function("document.querySelector('.map-split-img').complete && document.querySelector('.map-split-img').naturalWidth")
    # At the fit the compared picture is as fine as the screen.
    assert page.locator('.map-split-sharp .map-sharp-tile').count() == 0
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function("document.querySelectorAll('.map-split-sharp .map-sharp-tile').length > 0", timeout=90_000)
    page.wait_for_function("!document.querySelector('.map-split-sharp').hidden")
    placed = page.evaluate("""() => {
      // Laid where the map's own sharp layer lies: the same world, cut.
      const layer = document.querySelector('.map-split-sharp').getBoundingClientRect();
      const picture = document.querySelector('.map-sharp-layer').getBoundingClientRect();
      return {clip: document.querySelector('.map-split-sharp').style.clipPath,
              off: Math.max(...['left', 'top', 'width', 'height'].map(k => Math.abs(layer[k] - picture[k])))};
    }""")
    assert placed['clip'].startswith('inset(') and placed['off'] < 1.5, placed
    assert any('view=biomes' in url for url in tiles)
    # The map's own drawing is untouched: still its layer, its tiles.
    assert page.evaluate("state.mapViewportDrawing?.view") == page.evaluate("state.activeLayer")
    page.locator('#map-viewport').screenshot(path=str(tmp_path / 'compare-zoom6.png'))
    page.get_by_role('button', name='Close split view', exact=True).click()
    expect(page.locator('.map-split-sharp')).to_have_count(0)
    expect(page.locator('#btn-tool-compare')).to_have_attribute('aria-pressed', 'false')


def test_climate_comparison_review_and_erosion_preview_preserve_saved_ground(atlas_page, tmp_path):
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
    page.screenshot(path=str(tmp_path / f"erosion-{atlas_page.viewport['name']}.png"))
    atlas_page.open_world_tool('#btn-planet-advisor')
    expect(page.locator('#erosion-lab-panel')).to_be_hidden()
    expect(overlay).to_be_hidden()
    expect(page.locator('#planet-advisor-body')).not_to_be_empty()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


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


