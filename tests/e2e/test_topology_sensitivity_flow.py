"""Measured coastline stress is visible without replacing the preview facts."""
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def test_native_detail_shows_measured_narrow_coastline_stress(atlas_page):
    page = open_create(atlas_page)
    atlas_page.open_create_step('build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    page.locator('#header-seed-input').fill('60613')
    page.wait_for_function("""() => {
      const detail = candidateViewDomain.sharpFor(60613);
      return detail?.preview?.tier === 'sketch'
        && detail?.preview?.coastline_sensitivity?.sensitive;
    }""", timeout=120_000)
    shown = page.evaluate('candidateViewDomain.sharpFor(60613)')
    diagnostic = shown['preview']['coastline_sensitivity']
    assert diagnostic['resolution'] == [360, 180]
    assert diagnostic['split_landmass_count'] > 0
    expect(page.locator('#create-choose-checks')).to_contain_text(diagnostic['note'])
    # The displayed figures/checks still belong to the measured native detail.
    assert shown['metrics']['largest_land_share'] > 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
