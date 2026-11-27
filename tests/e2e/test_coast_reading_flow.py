"""One town is on the coast and not a port in Find places, its dossier and Travel."""
import json

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def test_find_places_the_dossier_and_travel_give_one_coast_reading(atlas_page):
    page, world = atlas_page.page, atlas_page.server.world_dir
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    # Its cell touches the sea, the nearest sea cell's centre a cell away,
    # and it has no harbour of its own: Jarlefjordr's record.
    summary['cradles'][0].update(port=False, coast_distance_km=106.5, shore_distance_km=0.0)
    path.write_text(json.dumps(summary))
    name = summary['names']['cities']['C1']

    atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search', timeout=30000)
    if page.locator('#finder-filter-toggle').is_visible():
        page.locator('#finder-filter-toggle').click()
    page.locator('#finder-kind').select_option('cities')
    page.locator('#finder-search').click()
    row = page.locator('#finder-results .finder-place[data-place-id="cities:C1"]')
    expect(row).to_be_visible()
    # The readings fold under each result (Find places is a finder now).
    row.locator('.finder-readings > summary').click()
    evidence = row.locator('dl div').filter(has_text='Distance to sea')
    expect(evidence).to_contain_text('on the coast')
    # Its basis is the reading's tooltip (ui-hints keeps it as data-tip).
    assert 'cells are about' in evidence.locator('dd').evaluate("el => el.title || el.dataset.tip || ''")
    expect(row.locator('dl div').filter(has_text='Port')).to_contain_text('No')
    page.keyboard.press('Escape')

    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'gazetteer')
    page.locator('#gazetteer-search').fill(name)
    page.locator('#gazetteer-results [data-gazetteer-id="cities:C1"]').click()
    article = page.locator('.gazetteer-article')
    expect(article).to_contain_text('no sheltered harbour of its own; not a port')
    expect(article).to_contain_text('on the coast')
    assert 'halyards' not in article.inner_text()

    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    expect(page.locator('#travel-start-name')).to_contain_text('on the coast, not a port')
    clipped = [row for row in scan(page) if 'travel' in row['selector']]
    assert not clipped, format_rows(clipped)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
