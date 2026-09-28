"""The offline interactive map: a clicked pin opens the place's whole dossier,
and its neighbours and related places are links to their own pins."""
from __future__ import annotations

import shutil

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_clicked_pin_opens_its_dossier_and_a_neighbour_link_goes_there(atlas_page):
    world = atlas_page.server.world_dir
    (world / 'projection_sources').mkdir(exist_ok=True)
    shutil.copyfile(world / '01_relief.png', world / 'projection_sources' / '01_relief.png')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    response = page.request.get(atlas_page.server.url.rstrip('/')
                                + '/api/worlds/world_professionalization/export/interactive?source=relief')
    assert response.ok
    viewer = page.context.new_page()
    viewer.set_viewport_size(atlas_page.viewport and {'width': atlas_page.viewport['width'],
                                                      'height': atlas_page.viewport['height']})
    viewer.set_content(response.text())
    viewer.locator('.pin[aria-label^="Westhaven"]').click()
    detail = viewer.locator('#detail')
    expect(detail.locator('h2')).to_have_text('Westhaven')
    folds = detail.locator('.dossier details')
    expect(folds.first.locator('summary')).to_have_text('The place')
    # The first two sections open, the rest folded until asked for.
    assert folds.count() >= 5
    assert [folds.nth(n).evaluate('d => d.open') for n in range(3)] == [True, True, False]
    expect(detail.locator('.dossier dt').first).to_be_visible()
    folds.filter(has_text='Story material').locator('summary').click()
    expect(folds.filter(has_text='Story material').locator('li').first).to_be_visible()
    # A long dossier scrolls inside its panel rather than pushing the list away.
    assert detail.evaluate('d => getComputedStyle(d).overflowY') == 'auto'
    neighbour = folds.filter(has_text='Neighbours').get_by_role('button', name='Eastmere')
    neighbour.scroll_into_view_if_needed()
    neighbour.click()
    expect(detail.locator('h2')).to_have_text('Eastmere')
    expect(viewer.locator('.pin.chosen')).to_have_attribute('aria-label', 'Eastmere, Settlement')
    assert detail.evaluate('d => d.scrollTop') == 0
    viewer.close()
