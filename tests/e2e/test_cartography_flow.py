"""Use cartographic controls, share a recipe and render its actual export."""
import json
from pathlib import Path

import pytest

from conftest import open_section

pytestmark = pytest.mark.e2e


def _open_render(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    page.locator('#render-recipe option[value="political"]').wait_for(state='attached')
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    return page


def reach(page, target):
    """Reach a Render Studio control the way an author does, and return it.

    0.9.8 sorts Render Studio into Look, Layers, Artwork and Export task tabs and
    folds Save now, Save a copy, Undo, Redo and saved versions into the "Map
    document & saved versions" disclosure. A control can be in the page yet behind
    a task nobody selected, and a preview switches to Export by itself. This selects
    the task that owns the control through its own aria wiring and opens every
    disclosure around it (not the control's own), like conftest's reveal() but for
    any Locator, so get_by_label and get_by_text targets work too.
    """
    locator = page.locator(target) if isinstance(target, str) else target
    locator.wait_for(state='attached')
    locator.evaluate("""el => {
      for (let node = el.parentElement; node; node = node.parentElement) {
        if (node.getAttribute('role') === 'tabpanel' && node.id) {
          const tab = document.querySelector(`[role="tab"][aria-controls="${node.id}"]`);
          if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
        }
        if (node.tagName === 'DETAILS' && !node.open) node.open = true;
      }
    }""")
    locator.wait_for(state='visible')
    return locator


def test_cartography_recipe_roundtrip_and_export(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('political')
    assert page.locator('#render-palette').input_value() == 'fantasy'
    assert page.locator('[data-render-layer="realms"]').is_checked()
    # Layer styles live in the Layers task, behind each row's Style disclosure.
    row = page.locator('[data-layer-id="realms"]')
    opacity = reach(page, row.get_by_label('Realm colors opacity', exact=True))
    opacity.fill('0.4')
    opacity.press('Tab')
    assert page.locator('#render-recipe').input_value() == 'custom'
    page.get_by_role('button', name='Move Realm colors up', exact=True).click()
    reach(page, '#render-filter').select_option('sepia')
    page.locator('#render-settlement-density').fill('0.5')
    page.locator('#render-settlement-density').press('Tab')
    labels = page.locator('[data-layer-id="labels"]')
    reach(page, labels.get_by_label('Labels halo width', exact=True)).fill('0')
    labels.get_by_label('Labels halo width', exact=True).press('Tab')
    reach(page, '#render-recipe-name').fill('My <kingdoms>')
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

    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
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
    page.wait_for_function("document.querySelector('#render-progress a[download]')", timeout=60000)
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
        atlas_page.open_world_tool('#btn-open-render')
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
    open_section(page, 'Titles and captions')
    page.locator('#btn-render-add-caption').click()
    caption = page.get_by_label('Caption 1 caption', exact=True)
    caption.fill('The <Kingdoms> & Isles')
    caption.press('Tab')
    page.get_by_label('Caption 1 text size', exact=True).fill('1.5')
    page.get_by_label('Caption 1 text size', exact=True).press('Tab')
    symbols = page.locator('[data-layer-id="settlements"]')
    reach(page, symbols.get_by_label('Settlement symbols symbol', exact=True)).select_option('diamond')
    labels = page.locator('[data-layer-id="labels"]')
    reach(page, labels.get_by_label('Labels typeface', exact=True)).select_option('italic')
    page.locator('#btn-render-preview').click()
    preview = page.locator('#render-preview-img')
    preview.wait_for(state='visible')
    page.locator('#render-position-target').select_option('caption:0')
    compact = atlas_page.viewport['name'] == 'compact'
    if compact:
        assert page.locator('#render-preview-stage').is_hidden()
        assert page.locator('#render-preview-dock #render-preview-img').is_visible()
        page.wait_for_function("document.getElementById('render-preview-img').naturalWidth > 0")
        preview.scroll_into_view_if_needed()
        assert preview.evaluate('''image => {
          const box = image.getBoundingClientRect();
          return image.complete && image.naturalWidth > 0 && box.width > 0
            && box.left >= 0 && box.right <= innerWidth
            && document.elementFromPoint(box.left + box.width * .4,
                                         box.top + box.height * .3) === image;
        }''')
    bounds = preview.bounding_box()
    preview.click(position={'x': bounds['width'] * .4, 'y': bounds['height'] * .3})
    assert abs(float(page.get_by_label('Caption 1 horizontal (%)', exact=True).input_value()) - 40) < 1
    assert abs(float(page.get_by_label('Caption 1 vertical (%)', exact=True).input_value()) - 30) < 1
    page.locator('#btn-render-preview').click()
    preview.wait_for(state='visible')
    page.locator('#render-position-target').select_option('compass')
    bounds = preview.bounding_box()
    preview.click(position={'x': bounds['width'] * .75, 'y': bounds['height'] * .25})
    if compact:
        reach(page, '#btn-render-preview-large').click()
        stage = page.locator('#render-preview-stage')
        stage.locator('#render-preview-img').wait_for(state='visible')
        assert stage.evaluate('''element => {
          const rect = element.getBoundingClientRect();
          const map = document.getElementById('map-viewport').getBoundingClientRect();
          return Math.abs(rect.left - map.left) <= 1 && Math.abs(rect.right - map.right) <= 1;
        }''')
        stage.locator('#btn-render-preview-stage-close').click()
        stage.wait_for(state='hidden')
        assert page.locator('#render-preview-dock #render-preview-img').is_visible()
    reach(page, '#render-recipe-name').fill('Positioned captions')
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
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    assert page.get_by_label('Caption 1 caption', exact=True).input_value() == 'The <Kingdoms> & Isles'
    assert page.locator('[data-render-layer="captions"]').is_checked()
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')", timeout=60000)
    manifests = list((atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json'))
    manifest = json.loads(max(manifests, key=lambda p: p.stat().st_mtime).read_text())
    assert manifest['appearance']['page_labels'] == appearance['page_labels']
    assert manifest['appearance']['layer_styles']['compass'] == appearance['layer_styles']['compass']


def test_repeated_renders_remain_listed_viewable_and_downloadable(atlas_page):
    import hashlib
    from io import BytesIO
    from urllib.parse import urljoin
    from PIL import Image

    def pixel_hash(response):
        return hashlib.sha256(Image.open(BytesIO(response.body())).tobytes()).digest()

    page = _open_render(atlas_page)
    saved = {}
    for recipe in ('landmass', 'blueprint', 'blueprint'):
        if not page.locator('#render-studio').evaluate('element => element.open'):
            atlas_page.open_world_tool('#btn-open-render')
        page.locator('#render-recipe').select_option(recipe)
        page.locator('#render-resolution').select_option('1k')
        page.locator('#btn-render-bundle').click()
        page.wait_for_function("document.querySelector('#render-progress a[download]')", timeout=60000)
        page.wait_for_function('(count) => document.querySelectorAll("#render-list [data-render-view]").length === count', arg=len(saved)+1)
        names = page.locator('#render-list [data-render-view]').evaluate_all('nodes => nodes.map(n => n.dataset.renderView)')
        new = set(names) - set(saved)
        assert len(new) == 1
        name = new.pop()
        assert name.startswith('full-1024px-')
        # Capture the delivered image, not just the manifest. Later jobs must
        # neither overwrite its pixels nor redirect the View URL to a new run.
        response = page.request.get(urljoin(page.url, f'/api/worlds/{atlas_page.server.world_dir.name}/render-studio/view?name={name}'))
        assert response.ok
        saved[name] = pixel_hash(response)
    assert len(set(saved.values())) == 2  # two styles, one repeated unchanged

    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    page.wait_for_function('() => document.querySelectorAll("#render-list [data-render-view]").length === 3')
    assert set(page.locator('#render-list [data-render-view]').evaluate_all('nodes => nodes.map(n => n.dataset.renderView)')) == set(saved)
    for name, pixels in saved.items():
        # Saved renders are listed in the Export task.
        row = reach(page, page.locator('#render-list .render-list-row').filter(has=page.locator(f'[data-render-view="{name}"]')))
        response = page.request.get(urljoin(page.url, f'/api/worlds/{atlas_page.server.world_dir.name}/render-studio/view?name={name}'))
        assert response.ok
        assert pixel_hash(response) == pixels
        download = page.request.get(urljoin(page.url, row.get_by_role('link', name='Download .zip').get_attribute('href')))
        assert download.ok
        assert download.body().startswith(b'PK')
        row.get_by_role('button', name='View', exact=True).click()
        # Each saved render opens its own image on the map stage.
        page.wait_for_function('(name) => [...document.images].some(image => image.src.includes("render-studio/view?name=" + name) && image.naturalWidth === 1024)', arg=name)
        atlas_page.open_world_tool('#btn-open-render')


def test_individual_place_label_edits_roundtrip_and_reset(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('physical')
    open_section(page, 'Place label editing')
    page.locator('#render-place-select option').first.wait_for(state='attached')
    original = page.locator('#render-place-text').input_value()
    selected = page.locator('#render-place-select').input_value()
    page.locator('#render-place-text').fill('The <Silver> Capital')
    page.locator('#render-place-font').select_option('italic')
    page.locator('#render-place-size').fill('1.5')
    page.locator('#render-place-position').select_option('manual')
    page.locator('#render-place-x').fill('40')
    page.locator('#render-place-y').fill('30')
    page.locator('#btn-render-place-apply').click()
    page.locator('#btn-render-preview').click()
    preview = page.locator('#render-preview-img')
    preview.wait_for(state='visible')
    page.locator('#render-position-target').select_option('place')
    box = preview.bounding_box()
    preview.click(position={'x': box['width']*.6, 'y': box['height']*.4})
    assert abs(float(page.locator('#render-place-x').input_value()) - 60) < 1
    reach(page, '#render-recipe-name').fill('Silver capital lettering')
    page.locator('#btn-render-save-recipe').click()
    with page.expect_download() as download:
        page.locator('#btn-render-export-recipe').click()
    path = tmp_path/'place-labels.json'
    download.value.save_as(path)
    recipe = json.loads(path.read_text())
    edits = recipe['settings']['appearance']['label_edits']
    assert edits['world'] == atlas_page.server.world_dir.name
    assert edits['items'][0]['id'] == selected
    assert edits['items'][0]['text'] == 'The <Silver> Capital'
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    page.locator('#render-place-select option').first.wait_for(state='attached')
    open_section(page, 'Place label editing')
    page.locator('#render-place-select').select_option(selected)
    assert page.locator('#render-place-text').input_value() == 'The <Silver> Capital'
    # Hidden state is recoverable, and reset recovers the canonical name.
    open_section(page, 'Place label editing')
    page.locator('#render-place-hidden').check()
    page.locator('#btn-render-place-apply').click()
    # Render warnings are read in the Export task.
    reach(page, page.locator('#render-warnings').get_by_text('1 hidden', exact=False))
    reach(page, '#btn-render-place-reset').click()
    page.locator('#text-input-modal').get_by_role(
        'button', name='Reset label', exact=True).click()
    assert page.locator('#render-place-text').input_value() == original
    assert not page.locator('#render-place-hidden').is_checked()
    reach(page, '#render-import-recipe').set_input_files(path)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.', exact=True).wait_for()
    assert page.locator('#render-place-text').input_value() == 'The <Silver> Capital'
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')", timeout=60000)
    manifests = list((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'))
    manifest = json.loads(max(manifests, key=lambda p:p.stat().st_mtime).read_text())
    assert manifest['appearance']['label_edits'] == edits
    # Sharing a style with another world must not rename an unrelated C1.
    foreign = json.loads(path.read_text())
    foreign['settings']['appearance']['label_edits']['world'] = 'different-world'
    if not page.locator('#render-studio').evaluate('element => element.open'):
        atlas_page.open_world_tool('#btn-open-render')
    reach(page, '#render-import-recipe').set_input_files({'name':'foreign.json','mimeType':'application/json','buffer':json.dumps(foreign).encode()})
    reach(page, page.locator('#render-place-status').get_by_text('1 place label edits were ignored', exact=False))
    assert page.locator('#render-place-text').input_value() == original
    page.locator('#btn-render-place-clear').click()
    page.locator('#text-input-modal').get_by_role(
        'button', name='Reset all labels', exact=True).click()
    page.wait_for_function("!document.querySelector('#render-place-status').textContent.includes('ignored')")
    assert page.locator('#render-place-text').input_value() == original
