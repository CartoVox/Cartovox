"""v0.8.2 compact controls and persistent coastline review regressions."""
import io
import json

import pytest
from PIL import Image, ImageDraw

pytestmark = pytest.mark.e2e


def open_create(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    if page.locator('#create-start').is_visible():
        page.get_by_role('button', name='Generate a new world').click()
        page.get_by_role('button', name='Writing and world building').click()
        # Answering the route lands on its next action, the brief's first
        # field, a moment later; that opens the Describe step, so a journey
        # that moves on must wait for it rather than race it.
        page.wait_for_function(
            "document.activeElement?.id === 'brief-thesis'", timeout=10_000)
    return page


def test_drawing_strength_scrolls_into_reach(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click(); page.locator('#btn-draw-world').click()
    for group in ('land', 'relief', 'water'):
        page.locator('#world-canvas-rail-' + group).click()
        strength = page.locator('#world-canvas-strength')
        if strength.is_visible():
            strength.scroll_into_view_if_needed()
            strength.click(trial=True)
            assert strength.evaluate('''el => {
              const r=el.getBoundingClientRect();
              return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;
            }''')
        if group == 'relief':
            page.screenshot(path=str(tmp_path / 'drawing-controls.png'))
    page.locator('#world-canvas-close').click()
    assert not page.locator('#world-canvas').is_visible()


def test_reading_keeps_coastline_controls_open(atlas_page):
    page = open_create(atlas_page)
    image = Image.new('RGB', (256, 128), (40, 100, 170))
    ImageDraw.Draw(image).ellipse((50, 20, 190, 110), fill=(190, 170, 90))
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    page.locator('#terrain-heightfield-file').set_input_files({
        'name': 'test.png', 'mimeType': 'image/png', 'buffer': stream.getvalue()})
    page.locator('.import-corrections summary').click()
    page.locator('.import-guidance summary').click()
    with page.expect_response('**/api/import-workshop/inspect'):
        page.locator('[data-import-ocean], [data-import-sea]').evaluate('''el => {
          el.value='0.3';el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
        }''')
    page.wait_for_function("document.querySelector('#import-workshop').getAttribute('aria-busy') !== 'true'")
    assert page.locator('.import-corrections').get_attribute('open') is not None
    assert page.locator('.import-guidance').get_attribute('open') is not None
    assert page.locator('#import-workshop').is_visible()
    page.locator('[data-import-trace]').first.click()
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')")
    page.locator('#import-viewer-apply').click()
    assert page.locator('#import-viewer').is_visible()
    page.locator('#import-viewer-close').click()
    page.locator('#import-viewer').wait_for(state='hidden')


def test_geojson_import_opens_inspection(atlas_page):
    page = open_create(atlas_page)
    data = {'type':'Polygon','coordinates':[[[-90,-40],[90,-40],[90,40],[-90,40],[-90,-40]]]}
    page.locator('#terrain-heightfield-file').set_input_files({
        'name':'land.geojson','mimeType':'application/geo+json','buffer':json.dumps(data).encode()})
    page.locator('[data-confirm-import]').wait_for()
    # Step 2 shows the coastline large; either preview, or Zoom & inspect,
    # opens the inspector.
    page.locator('[data-import-zoom]:visible').first.click()
    assert page.locator('#import-viewer').is_visible()
    page.locator('#import-viewer-close').click()


def test_candidate_more_menu_is_clickable_inside_card(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.evaluate('''() => {
      state.candidateWorlds = [{seed:42,preset:'continental',stats:{land_fraction_pct:40},metrics:{},contract:{checks:[]}}];
      renderSeedGrid(state.candidateWorlds);
      syncGenerationAction();
      window.AtlasCreateWorkspaceController.go('candidates');
      candidateResultsDomain.reveal();
    }''')
    more = page.locator('.candidate-more').first
    more.locator('summary').click()
    more.get_by_role('button', name='Add note').click(trial=True)
    more.get_by_role('button', name='Reject candidate').click(trial=True)
    page.screenshot(path=str(tmp_path / 'candidate-more.png'))
    assert more.evaluate('''el => {
      const card=el.closest('.candidate-card').getBoundingClientRect();
      const menu=el.querySelector('div').getBoundingClientRect();
      return menu.top>=card.top && menu.bottom<=card.bottom;
    }''')


def test_drawing_save_formats_download(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click(); page.locator('#btn-draw-world').click()
    for kind in ('geojson', 'stl', 'obj'):
        page.locator('#world-canvas-save-format').select_option(kind)
        with page.expect_download() as pending:
            page.locator('#world-canvas-download').click()
        assert pending.value.suggested_filename == 'drawn-world.' + kind


def test_import_review_can_replace_map_and_reselect_same_file(atlas_page):
    page = open_create(atlas_page)
    data = {'type': 'Polygon', 'coordinates': [[[-90, -40], [90, -40], [90, 40], [-90, 40], [-90, -40]]]}
    first = {'name': 'first.geojson', 'mimeType': 'application/geo+json', 'buffer': json.dumps(data).encode()}
    second = dict(first, name='replacement.geojson')
    page.locator('#terrain-heightfield-file').set_input_files(first)
    page.locator('[data-confirm-import]').wait_for()
    page.locator('[data-import-trace]').click()
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')")
    page.locator('#import-viewer-apply').click()
    page.locator('#import-viewer-close').click()
    page.wait_for_function('state.terrainImportUpload.interpretation !== null')
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    # A confirmed coastline opens Build; Build is how "ready" reads now.
    build = page.locator('#create-step-own-build')
    page.locator('#create-stage-build').wait_for(state='visible')
    assert build.get_attribute('aria-disabled') == 'false'
    assert page.evaluate('!!state.terrainImportTrace')
    atlas_page.open_create_step('review')

    # Cancelling the chooser must keep the existing trace and confirmation.
    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    chooser.value.set_files([])
    assert build.get_attribute('aria-disabled') == 'false'
    assert page.evaluate('!!state.terrainImportTrace')

    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    chooser.value.set_files(second)
    page.wait_for_function("state.terrainImportUpload.name === 'replacement.geojson' && state.terrainImportUpload.interpretation !== null")
    assert page.locator('.import-source-name').inner_text() == 'replacement.geojson'
    assert build.get_attribute('aria-disabled') == 'true'
    assert page.evaluate('state.terrainImportTrace === null && state.terrainImportOriginal === null')
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    atlas_page.open_create_step('review')

    # Choosing the same file again also starts an unconfirmed review.
    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    with page.expect_response('**/api/import-workshop/inspect'):
        chooser.value.set_files(second)
    page.wait_for_function("document.querySelector('#import-workshop').getAttribute('aria-busy') !== 'true'")
    assert build.get_attribute('aria-disabled') == 'true'
