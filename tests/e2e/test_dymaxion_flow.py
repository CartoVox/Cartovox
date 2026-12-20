"""Author the seams, reopen the world, and print the saved unfolding."""
import xml.etree.ElementTree as ET

import pytest
from PIL import Image

from tests.e2e.map_shell import open_world_export_formats

pytestmark = pytest.mark.e2e


def _open(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('dymaxion')
    edit = page.locator('#map-dymaxion-edit:enabled')
    edit.wait_for(state='visible', timeout=60000)
    assert edit.evaluate("el => AtlasUiHints.instance.explanationFor(el)") == page.evaluate(
        "AtlasInterfaceLanguage.t('Choose where to cut and unfold the Dymaxion map.')")
    edit.click(timeout=60000)
    page.wait_for_function("!document.querySelector('#dymaxion-save').disabled")
    return page


def _save(page):
    page.locator('#dymaxion-save').click()
    page.locator('#dymaxion-editor').wait_for(state='hidden', timeout=60000)
    page.wait_for_function("window.AtlasMapProjection.activeId().startsWith('dymaxion-')")
    return page.evaluate("window.AtlasMapProjection.activeId()")


def _drag(page, canvas, start, end, shift=False):
    box = page.locator(canvas).bounding_box()
    def at(point):
        return box['x'] + point[0]*box['width'], box['y'] + point[1]*box['height']
    page.mouse.move(*at(start))
    if shift:
        page.keyboard.down('Shift')
    page.mouse.down()
    page.mouse.move(*at(end), steps=4)
    page.mouse.up()
    if shift:
        page.keyboard.up('Shift')


def test_rotate_glass_globe_and_keep_land_whole(atlas_page):
    page = _open(atlas_page)
    def preview():
        return page.locator('#dymaxion-net').evaluate("c => c.toDataURL()")
    before = preview()
    page.locator('#dymaxion-snap').check()
    _drag(page, '#dymaxion-globe', (.5,.5), (.68,.39))
    assert preview() != before
    turned = preview()
    _drag(page, '#dymaxion-globe', (.45,.5), (.58,.5), shift=True)
    assert preview() != turned
    page.locator('#dymaxion-reset').click()
    page.wait_for_function('src => document.querySelector("#dymaxion-net").toDataURL() === src', arg=before)
    for button in ['rotate', 'auto']:
        with page.expect_response(lambda r: f'mode={button}&projection=' in r.url and r.status == 200):
            page.locator('#dymaxion-' + button).click()
        page.wait_for_function("!document.querySelector('#dymaxion-save').disabled")
    assert 'km of coastline' in page.locator('#dymaxion-readout').inner_text()
    saved = _save(page)
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function("id => window.AtlasMapProjection.activeId() === id", arg=saved, timeout=60000)


def test_drag_and_choose_hinges(atlas_page):
    page = _open(atlas_page)
    page.locator('#dymaxion-strip').click()
    page.locator('#dymaxion-fuller').click()
    page.locator('#dymaxion-strip').click()
    # Centres of two adjacent but separated northern faces on the strip.
    centres = page.evaluate("""() => {
      const p = window.AtlasMapProjection, c = document.querySelector('#dymaxion-net');
      const s = p.unfolded(0x01fff754), k = Math.min((c.width-20)/s.width,(c.height-20)/s.height);
      return [0,1].map(i => {
        const pts=s.faces[i].net, x=pts.reduce((t,v)=>t+v[0]/3,0), y=pts.reduce((t,v)=>t+v[1]/3,0);
        return [(.5*c.width+(x-s.left-s.width/2)*k)/c.width,(.5*c.height+(s.top-y-s.height/2)*k)/c.height];
      });
    }""")
    _drag(page, '#dymaxion-net', *centres)
    # The two faces now share a hinge and are absent from one another's cut choices.
    assert '1' not in page.locator('#dymaxion-target option').evaluate_all("opts => opts.map(o => o.value)")
    page.locator('#dymaxion-face').select_option('2')
    page.locator('#dymaxion-hinge').click()
    saved = _save(page)
    assert saved.split('-')[1] not in ('01fff754', '145ffd47')


@pytest.mark.parametrize('fmt', ['svg', 'png', 'pdf'])
def test_export_dymaxion(atlas_page, fmt):
    page = _open(atlas_page)
    page.locator('#dymaxion-globe').press('ArrowRight')
    if fmt == 'svg':
        page.locator('#dymaxion-export').click()
        page.locator('#polyhedral-map-modal').wait_for(state='visible')
    else:
        _save(page)
        open_world_export_formats(page)
        page.locator('#btn-dl-polyhedral-map').click()
    assert page.locator('#polyhedral-map-orientation').input_value() == 'dymaxion'
    page.locator('#polyhedral-map-format').select_option(fmt)
    page.locator('#polyhedral-map-land').select_option('bands')
    page.locator('#polyhedral-map-tabs').check()
    if fmt == 'png':
        page.locator('#polyhedral-map-pixels').select_option('2k')
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120000) as caught:
        page.locator('#btn-polyhedral-map-export').click()
    path = caught.value.path()
    if fmt == 'svg':
        root = ET.parse(path).getroot()
        assert 'Dymaxion (Fuller)' in list(root.itertext())
        assert 'Glue tabs' in str(ET.tostring(root))
    elif fmt == 'pdf':
        from pypdf import PdfReader
        assert 'Dymaxion' in PdfReader(path).pages[0].extract_text()
    else:
        with Image.open(path) as picture:
            assert picture.width == 2048 and picture.format == 'PNG'


@pytest.mark.parametrize("locale", ["en", "de", "es", "fr", "pl", "pt"])
def test_editor_controls_fit_all_six_languages(atlas_page, locale):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "studio")
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('#interface-language').select_option(locale)
    page.wait_for_function("locale => document.documentElement.lang === locale", arg=locale)
    page.locator('[data-app-settings-close]').click()
    if page.locator("#btn-fold-planet").get_attribute("aria-expanded") == "false":
        page.locator("#btn-unfold-planet").click()
    page.locator("#planet-dymaxion-edit").click()
    page.wait_for_function("!document.querySelector('#dymaxion-save').disabled")
    page.set_viewport_size({"width": 390, "height": 760})
    assert page.locator('#dymaxion-save').inner_text() == page.evaluate("AtlasInterfaceLanguage.t('Save world map')")
    overflow = page.locator('#dymaxion-editor').evaluate("""dialog => {
      const nodes = [dialog, ...dialog.querySelectorAll('button,p,output,label,fieldset,h2')];
      return nodes.filter(n => n.scrollWidth > n.clientWidth+1 ||
        (n.tagName === 'BUTTON' && n.scrollHeight > n.clientHeight+1)).map(n => n.id || n.textContent);
    }""")
    assert not overflow, (locale, overflow)
    page.locator('#dymaxion-close').click()
