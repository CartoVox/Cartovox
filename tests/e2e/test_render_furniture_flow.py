"""Map furniture chosen in Render Studio saves with the map and exports with the recipe."""
import json

import pytest

from test_cartography_flow import _open_render, reach

pytestmark = pytest.mark.e2e


def test_cartouche_and_legend_designs_save_and_export(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    reach(page, '[data-render-layer="cartouche"]').check()
    reach(page, '[data-render-layer="legend"]').check()
    style = '[data-layer-style="cartouche"]'
    reach(page, page.locator('[data-layer-id="cartouche"] > details > summary')).click()
    design = reach(page, page.locator(style + '[data-style-key="design"]'))
    assert design.locator('option').count() == 6
    design.select_option('scroll')
    title = reach(page, page.locator(style + '[data-style-key="title"]'))
    title.fill('The Northmarch'); title.press('Tab')
    reach(page, page.locator('[data-layer-id="legend"] > details > summary')).click()
    reach(page, page.locator('[data-layer-style="legend"][data-style-key="columns"]')).select_option('2')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    assert reach(page, '[data-render-layer="cartouche"]').is_checked()
    reach(page, page.locator('[data-layer-id="cartouche"] > details > summary')).click()
    assert reach(page, page.locator(style + '[data-style-key="design"]')).input_value() == 'scroll'
    assert reach(page, page.locator(style + '[data-style-key="title"]')).input_value() == 'The Northmarch'
    reach(page, '#btn-render-export-recipe')
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    recipe = tmp_path / 'furniture.json'
    downloaded.value.save_as(recipe)
    saved = json.loads(recipe.read_text())['settings']
    assert saved['appearance']['layer_styles']['cartouche'] == {'design': 'scroll', 'title': 'The Northmarch'}
    assert saved['appearance']['layer_styles']['legend'] == {'columns': 2}
    assert {'cartouche', 'legend'} <= set(saved['layers'])

    # Parametric cartouche designer opens from the cartouche layer and applies its design.
    reach(page, page.locator('[data-furniture-layer="cartouche"]')).click()
    dialog = page.locator('#compass-designer[open]')
    dialog.wait_for(state='visible')
    assert dialog.locator('#compass-designer-kind').input_value() == 'cartouche'
    dialog.locator('[data-design-key="frame"]').select_option('strapwork')
    dialog.locator('[data-design-key="arms"]').check()
    dialog.locator('#compass-designer-use').click()
    dialog.wait_for(state='hidden')
    assert reach(page, page.locator(style + '[data-style-key="design"]')).input_value() == 'custom'
