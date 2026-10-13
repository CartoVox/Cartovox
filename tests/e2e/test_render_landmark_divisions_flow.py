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
        reach(page, '#btn-map-document-save').click()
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
