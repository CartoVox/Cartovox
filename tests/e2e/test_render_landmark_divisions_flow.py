"""Individual saved landmarks remain styled through recipe export and reload."""
import json

import pytest

from test_cartography_flow import _open_render, reach

pytestmark = pytest.mark.e2e


def test_individual_landmark_style_and_divisions_recipe(atlas_page, atlas_server, tmp_path):
    target = atlas_server.data_root / 'worlds' / 'world_professionalization' / 'overrides.json'
    original = target.read_text() if target.exists() else None
    data = json.loads(original) if original else {}
    data['custom_pois'] = [*(data.get('custom_pois') or []), {'id': 'render_style_pin', 'name': 'Render style pin', 'lat': 20, 'lon': 10}]
    target.write_text(json.dumps(data))
    try:
        page = _open_render(atlas_page)
        reach(page, page.get_by_label('Individual landmark', exact=True)).select_option('render_style_pin')
        selector = '[data-landmark-style="render_style_pin"]'
        size = reach(page, page.locator(selector + '[data-style-key="size"]'))
        size.fill('2'); size.press('Tab')
        symbol = reach(page, page.locator(selector + '[data-style-key="symbol"]'))
        symbol.select_option('square')
        visible = reach(page, page.locator(selector + '[data-style-key="visible"]'))
        visible.uncheck()
        reach(page, '[data-render-layer="divisions"]').check()
        page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
        page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
        atlas_page.reload()
        page = _open_render(atlas_page)
        reach(page, page.get_by_label('Individual landmark', exact=True)).select_option('render_style_pin')
        assert reach(page, page.locator(selector + '[data-style-key="size"]')).input_value() == '2'
        assert not reach(page, page.locator(selector + '[data-style-key="visible"]')).is_checked()
        assert reach(page, '[data-render-layer="divisions"]').is_checked()
        reach(page, '#btn-render-export-recipe')
        with page.expect_download() as downloaded:
            page.locator('#btn-render-export-recipe').click()
        recipe = tmp_path / 'landmarks.json'; downloaded.value.save_as(recipe)
        saved = json.loads(recipe.read_text())['settings']
        assert saved['appearance']['landmark_styles']['render_style_pin'] == {'size': 2, 'symbol': 'square', 'visible': False}
        assert 'divisions' in saved['layers']
    finally:
        if original is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(original)


def test_every_division_style_control_reaches_the_exported_recipe(atlas_page, atlas_server, tmp_path):
    """Each control in the region and division picker is kept, a colour's
    first choice included, and the export carries exactly what was set."""
    target = atlas_server.data_root / 'worlds' / 'world_professionalization' / 'overrides.json'
    original = target.read_text() if target.exists() else None
    data = json.loads(original) if original else {}
    data['region_briefs'] = [*(data.get('region_briefs') or []), {
        'id': 'render_style_region', 'text': 'Render style region', 'lat': 10, 'lon': 20,
        'radius_km': 800, 'shape': 'circle', 'enabled': True}]
    target.write_text(json.dumps(data))
    try:
        page = _open_render(atlas_page)
        reach(page, page.get_by_label('Individual region or division', exact=True)).select_option('render_style_region')
        selector = '[data-division-style="render_style_region"]'

        def control(key):
            return reach(page, page.locator(f'{selector}[data-style-key="{key}"]'))

        # Plain words, not the recipe's keys.
        labels = page.locator(f'label:has({selector})')
        assert [text.strip() for text in labels.all_inner_texts()] == [
            'Visible', 'Fill colour', 'Boundary colour', 'Fill opacity', 'Boundary width']
        control('fill').fill('#ff0000')
        opacity = control('opacity')
        opacity.fill('0.9'); opacity.press('Tab')
        control('fill').fill('#00ff00')
        control('color').fill('#0000ff')
        width = control('width')
        width.fill('3'); width.press('Tab')
        control('visible').uncheck()
        reach(page, '#btn-render-export-recipe')
        with page.expect_download() as downloaded:
            page.locator('#btn-render-export-recipe').click()
        recipe = tmp_path / 'divisions.json'; downloaded.value.save_as(recipe)
        saved = json.loads(recipe.read_text())['settings']['appearance']['division_styles']
        assert saved['render_style_region'] == {
            'fill': '#00ff00', 'opacity': 0.9, 'color': '#0000ff', 'width': 3, 'visible': False}
    finally:
        if original is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(original)
