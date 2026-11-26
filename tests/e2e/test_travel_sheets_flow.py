"""The Journey Lab's From-town sheets: reach on the map, the distance chart and the pointcrawl."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_reach_bands_lie_on_the_map_and_the_chart_and_pointcrawl_open_beside_it(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()

    page.locator('#travel-open-reach').click()
    panel = page.locator('#travel-sheet')
    expect(panel).to_be_visible()
    expect(panel.locator('.travel-reach-bands li').first).to_be_visible()
    # The bands are laid on the Journey Lab's own map, beneath nothing else.
    page.wait_for_function(
        "() => { const img = document.querySelector('#travel-reach-layer');"
        " return img && !img.hidden && img.complete && img.naturalWidth > 0; }")

    panel.get_by_role('tab', name='Distance chart').click()
    expect(panel.locator('.travel-distance-chart')).to_be_visible()
    assert page.locator('#travel-reach-layer').is_hidden()

    panel.get_by_role('tab', name='Pointcrawl').click()
    page.wait_for_function(
        "() => document.querySelector('#travel-sheet-body')?.textContent.includes('numbered links')"
        " || document.querySelector('#travel-sheet-body')?.textContent.includes('No recorded road')")

    panel.get_by_role('tab', name='News spread').click()
    expect(panel.locator('#travel-sheet-body table')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button', name='Close travel sheets').click()
    expect(panel).to_be_hidden()


def test_the_contagion_map_plays_a_plague_on_the_map_and_logs_it_in_the_chronicle(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()

    page.locator('#travel-open-contagion').click()
    panel = page.locator('#travel-contagion')
    expect(panel).to_be_visible()
    panel.get_by_role('button', name='Let it spread').click()
    expect(panel.locator('#travel-contagion-body table')).to_be_visible()
    # The reached towns are drawn on the Journey Lab's own map.
    page.wait_for_function("() => document.querySelectorAll('#travel-contagion-overlay circle').length > 1")
    reached = page.locator('#travel-contagion-overlay .travel-contagion-town').count()
    page.locator('#travel-contagion-frame').fill('0')
    page.wait_for_function(
        f"() => document.querySelectorAll('#travel-contagion-overlay .travel-contagion-town').length < {reached}"
        f" || {reached} === 1")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

    panel.get_by_role('button', name='Log it in the Chronicle').click()
    expect(panel.locator('#travel-contagion-status')).to_contain_text('Written into the Chronicle')
    page.get_by_role('button', name='Close contagion map').click()
    expect(panel).to_be_hidden()
    assert page.locator('#travel-contagion-overlay circle').count() == 0
