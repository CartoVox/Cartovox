"""The cell inspector leads with the place in brief and folds its readings
into task groups the author opens, remembered between cells.

A tester's river cell ran to some 4,400 px of sections: they asked for a
concise place summary (name, height, climate class, biome, water, nearest
place) followed by Terrain, Climate, Water, Life and Story disclosures that
keep the full depth, with Why here? and Explain this cell kept.
"""
import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

GROUPS_KEY = 'cartovox.cellInspectorGroups.v1'


@pytest.mark.viewports('desktop', reason='the folding is the same at every width')
def test_the_inspector_opens_on_a_summary_and_remembers_its_open_groups(atlas_page):
    page = atlas_page.page
    with np.load(atlas_page.server.world_dir / 'world_data.npz', allow_pickle=False) as saved:
        land = saved['land'] & ~saved['lake']
    row, col = map(int, np.argwhere(land)[len(np.argwhere(land)) // 2])
    lat = 90 - (row + 0.5) * 180 / land.shape[0]
    lon = -180 + (col + 0.5) * 360 / land.shape[1]
    # A first run: the author has opened nothing yet.
    page.evaluate('key => localStorage.removeItem(key)', GROUPS_KEY)
    atlas_page.open_fixture_world()

    def inspect(**options):
        page.evaluate('([lat, lon, options]) => inspectMapCell(lat, lon, options)', [lat, lon, options])
        page.locator('#cell-section-summary').wait_for(state='visible')

    inspect()
    summary = page.locator('#cell-section-summary')
    labels = summary.locator('.cell-reading > span').all_inner_texts()
    assert labels[0] == 'Place' and labels[2:] == ['Climate', 'Biome', 'Water', 'Nearest place']
    assert labels[1] in ('Elevation', 'Ground below sea level', 'Ground under the ice')
    groups = page.locator('#cell-inspector-body details.cell-group')
    keys = groups.evaluate_all('rows => rows.map(row => [row.dataset.cellGroup, row.open])')
    assert [key for key, _open in keys if key != 'why'] == ['terrain', 'climate', 'water', 'life', 'story']
    assert all(is_open == (key == 'why') for key, is_open in keys)
    expect(page.locator('#cell-section-water')).to_be_hidden()
    # Explain this cell stays outside the groups.
    expect(page.locator('#cell-why-run')).to_be_visible()

    water = page.locator('details.cell-group[data-cell-group="water"] > summary')
    water.click()
    expect(page.locator('#cell-section-water')).to_be_visible()
    inspect()
    expect(page.locator('#cell-section-water')).to_be_visible()
    assert 'water' in page.evaluate('key => JSON.parse(localStorage.getItem(key))', GROUPS_KEY)

    # A reading asked for by name opens its group to land there, and that
    # is not taken as the author's choice.
    inspect(focusSection='cell-section-soil')
    expect(page.locator('#cell-section-soil')).to_be_visible()
    assert page.evaluate('document.activeElement.id') == 'cell-section-soil'
    assert 'terrain' not in page.evaluate('key => JSON.parse(localStorage.getItem(key))', GROUPS_KEY)

    page.locator('details.cell-group[data-cell-group="water"] > summary').click()
    inspect()
    expect(page.locator('#cell-section-water')).to_be_hidden()
