"""Use cartographic controls, share a recipe and render its actual export."""
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e


def _open_render(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    if not page.locator('#render-studio').evaluate('element => element.open'):
        page.locator('#btn-open-render').click()
    page.locator('#render-recipe option[value="political"]').wait_for(state='attached')
    return page


def test_cartography_recipe_roundtrip_and_export(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('political')
    assert page.locator('#render-palette').input_value() == 'fantasy'
    assert page.locator('[data-render-layer="realms"]').is_checked()
    row = page.locator('[data-layer-id="realms"]')
    row.locator('summary').click()
    opacity = row.get_by_label('Realm colors opacity', exact=True)
    opacity.fill('0.4')
    opacity.press('Tab')
    assert page.locator('#render-recipe').input_value() == 'custom'
    page.get_by_role('button', name='Move Realm colors up', exact=True).click()
    page.locator('#render-filter').select_option('sepia')
    page.locator('#render-settlement-density').fill('0.5')
    page.locator('#render-settlement-density').press('Tab')
    labels = page.locator('[data-layer-id="labels"]')
    labels.locator('summary').click()
    labels.get_by_label('Labels halo width', exact=True).fill('0')
    labels.get_by_label('Labels halo width', exact=True).press('Tab')
    page.locator('#render-recipe-name').fill('My <kingdoms>')
    page.locator('#btn-render-save-recipe').click()
    assert 'Saved My <kingdoms>' in page.locator('#render-recipe-status').inner_text()

    with page.expect_download() as download_info:
        page.locator('#btn-render-export-recipe').click()
    download = download_info.value
    target = tmp_path / 'recipe.json'
    download.save_as(target)
    recipe = json.loads(target.read_text())
    assert recipe['settings']['appearance']['layer_styles']['realms']['opacity'] == .4
    assert recipe['settings']['appearance']['filter'] == 'sepia'
    assert recipe['settings']['appearance']['settlement_density'] == .5
    assert recipe['settings']['appearance']['layer_styles']['labels']['halo_width'] == 0
    order = recipe['settings']['layer_order']
    assert order.index('realms') > order.index('relief')

    atlas_page.reload()
    page = _open_render(atlas_page)
    assert page.locator('#render-filter').input_value() == 'sepia'
    page.locator('#render-recipe').select_option('landmass')
    page.locator('#render-import-recipe').set_input_files(target)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.', exact=True).wait_for()
    assert page.locator('#render-filter').input_value() == 'sepia'
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    preview = page.locator('#render-preview-img')
    preview.wait_for(state='visible')
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth === 1024")

    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=60000)
    manifests = list((atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json'))
    assert manifests
    manifest = json.loads(max(manifests, key=lambda p: p.stat().st_mtime).read_text())
    assert manifest['appearance']['filter'] == 'sepia'
    assert manifest['appearance']['layer_styles']['realms']['opacity'] == .4
    assert manifest['composite_order'].index('realms') > manifest['composite_order'].index('land')
    # Save a reviewable screenshot for both desktop and compact layouts.
    artifact = Path('out/test-artifacts/cartography') / atlas_page.viewport['name']
    artifact.mkdir(parents=True, exist_ok=True)
    if not page.locator('#render-studio').evaluate('element => element.open'):
        page.locator('#btn-open-render').click()
    page.locator('#render-studio').screenshot(path=str(artifact / 'controls.png'))


def test_bad_recipe_does_not_replace_current_composition(atlas_page):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('blueprint')
    page.locator('#render-import-recipe').set_input_files({
        'name': 'broken.json', 'mimeType': 'application/json',
        'buffer': b'{"format":"atlas-cartography-recipe","version":999}'})
    page.get_by_text('Recipe was not loaded:', exact=False).wait_for()
    assert page.locator('#render-palette').input_value() == 'blueprint'
    assert page.locator('[data-render-layer="contours"]').is_checked()


def test_caption_marker_and_furniture_controls(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('physical')
    page.locator('summary').filter(has_text='Titles and captions').click()
    page.locator('#btn-render-add-caption').click()
    caption = page.get_by_label('Caption 1 caption', exact=True)
    caption.fill('The <Kingdoms> & Isles')
    caption.press('Tab')
    page.get_by_label('Caption 1 text size', exact=True).fill('1.5')
    page.get_by_label('Caption 1 text size', exact=True).press('Tab')
    symbols = page.locator('[data-layer-id="settlements"]')
    symbols.locator('summary').click()
    symbols.get_by_label('Settlement symbols symbol', exact=True).select_option('diamond')
    labels = page.locator('[data-layer-id="labels"]')
    labels.locator('summary').click()
    labels.get_by_label('Labels typeface', exact=True).select_option('italic')
    page.locator('#btn-render-preview').click()
    preview = page.locator('#render-preview-img')
    preview.wait_for(state='visible')
    page.locator('#render-position-target').select_option('caption:0')
    bounds = preview.bounding_box()
    preview.click(position={'x': bounds['width'] * .4, 'y': bounds['height'] * .3})
    assert abs(float(page.get_by_label('Caption 1 horizontal (%)', exact=True).input_value()) - 40) < 1
    assert abs(float(page.get_by_label('Caption 1 vertical (%)', exact=True).input_value()) - 30) < 1
    page.locator('#btn-render-preview').click()
    preview.wait_for(state='visible')
    page.locator('#render-position-target').select_option('compass')
    bounds = preview.bounding_box()
    preview.click(position={'x': bounds['width'] * .75, 'y': bounds['height'] * .25})
    page.locator('#render-recipe-name').fill('Positioned captions')
    page.locator('#btn-render-save-recipe').click()
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    target = tmp_path/'positioned.json'
    downloaded.value.save_as(target)
    appearance = json.loads(target.read_text())['settings']['appearance']
    assert appearance['page_labels'][0]['text'] == 'The <Kingdoms> & Isles'
    assert appearance['layer_styles']['labels']['font'] == 'italic'
    assert appearance['layer_styles']['settlements']['symbol'] == 'diamond'
    assert abs(appearance['layer_styles']['compass']['x'] - 75) < 1
    atlas_page.reload()
    page = _open_render(atlas_page)
    assert page.get_by_label('Caption 1 caption', exact=True).input_value() == 'The <Kingdoms> & Isles'
    assert page.locator('[data-render-layer="captions"]').is_checked()
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=60000)
    manifests = list((atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json'))
    manifest = json.loads(max(manifests, key=lambda p: p.stat().st_mtime).read_text())
    assert manifest['appearance']['page_labels'] == appearance['page_labels']
    assert manifest['appearance']['layer_styles']['compass'] == appearance['layer_styles']['compass']
