"""Comparison stays labelled and parameterized through map, key and clear."""
from pathlib import Path
import pytest
from e2e.environment_atlas_helpers import _environment_fields, _open, _shows

pytestmark = pytest.mark.e2e


def test_two_species_comparison_journey(atlas_page):
    page = atlas_page.page
    before = _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    _open(atlas_page, 'species_ranges', 'life_society')
    legend = page.locator('#map-layer-legend')
    assert legend.locator('[data-map-variant="difference"]').is_disabled()
    legend.locator('[data-map-parameter="species"]').select_option('coffee')
    _shows(page, 'species_ranges', species='coffee')
    legend.locator('[data-map-parameter="compare_species"]').select_option('reindeer')
    _shows(page, 'species_ranges', compare_species='reindeer')
    legend.locator('[data-map-variant="difference"]').check()
    _shows(page, 'species_ranges', variant='difference', species='coffee', compare_species='reindeer')
    assert 'second species more suitable' in legend.inner_text()
    assert 'Coffee compared with Reindeer' in legend.inner_text()
    image = page.locator('#active-map-img')
    if atlas_page.viewport['name'] != 'compact':
        box = image.bounding_box()
        # Land a little east of the middle, which the key covers at 960 x 640.
        east = box['x'] + box['width'] * .55
        page.mouse.move(east, box['y'] + box['height']/2)
        page.wait_for_function("() => document.querySelector('#map-hover-reading')?.textContent?.includes('first − second')")
        legend.locator('[data-map-parameter="compare_species"]').select_option('tea')
        _shows(page, 'species_ranges', compare_species='tea', variant='difference')
        assert page.locator('#map-hover-reading').is_hidden()
        page.mouse.move(east + 2, box['y'] + box['height']/2)
        page.wait_for_function("() => document.querySelector('#map-hover-reading')?.textContent?.includes('Tea:')")
        assert 'Reindeer:' not in page.locator('#map-hover-reading').inner_text()
        legend.locator('[data-map-parameter="compare_species"]').select_option('reindeer')
        _shows(page, 'species_ranges', compare_species='reindeer', variant='difference')
    page.locator('#map-key-toggle').click()
    page.wait_for_function("() => new URL(document.querySelector('#active-map-img').src).searchParams.get('key') === '1'")
    page.locator('#map-key-toggle').click()
    _shows(page, 'species_ranges', variant='difference', compare_species='reindeer')
    legend.locator('[data-map-variant="overlap"]').check()
    _shows(page, 'species_ranges', variant='overlap')
    marine = 'cod'
    legend.locator('[data-map-parameter="compare_species"]').select_option(marine)
    _shows(page, 'species_ranges', variant='overlap', compare_species=marine)
    assert 'incomparable: no cells coloured' in legend.inner_text()
    folder = Path('/tmp/cartovox-v9-tenth-species'); folder.mkdir(exist_ok=True)
    page.screenshot(path=str(folder / f'comparison-{atlas_page.viewport["name"]}.png'))
    legend.locator('[data-map-parameter="compare_species"]').select_option('none')
    _shows(page, 'species_ranges', variant='suitability', species='coffee')
    assert legend.locator('[data-map-variant="difference"]').is_disabled()
    assert (atlas_page.server.world_dir / 'world_data.npz').read_bytes() == before
