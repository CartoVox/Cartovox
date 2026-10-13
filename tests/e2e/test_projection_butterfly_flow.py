"""Butterfly maps and a landscape Mercator: the sheet takes the projection's
shape, overlays land where the sheet puts them, and the grid follows the folds."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

GRID = """() => {
  const svg = document.querySelector('#map-container .map-grid-overlay');
  return {lines: Boolean(svg.querySelector('.map-grid-lines')), pattern: Boolean(svg.querySelector('pattern'))};
}"""


def _project(page, projection):
    page.locator('#map-projection-select').select_option(projection)
    page.wait_for_function(f"""() => window.AtlasMapProjection.activeId() === '{projection}'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection={projection}')
        && document.querySelector('#active-map-img').complete
        && document.querySelector('#active-map-img').naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
        && !state.mapDetailPending && !state.mapDetailDebounceTimer
        && document.querySelector('#map-container .map-grid-lines')?.getAttribute('d')?.length > 0
        && !document.querySelector('#map-container .map-grid-overlay pattern')""", timeout=60000)
    return page.evaluate("""() => { const img = document.getElementById('active-map-img');
      return img.naturalWidth / img.naturalHeight; }""")


def test_butterflies_and_mercator_take_their_own_shape(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    page.locator('#map-view-menu > summary').click()
    for projection, aspect in (("cahill", 1.732), ("waterman", 1.616), ("mercator", 1.5)):
        assert abs(_project(page, projection) - aspect) < 0.05, projection
        grid = page.evaluate(GRID)
        assert grid["lines"] and not grid["pattern"], (projection, grid)
        # A point on the world goes to the sheet and comes back.
        back = page.evaluate("""() => { const p = window.AtlasMapProjection;
          const f = p.activeToFraction(40, -20); return p.activeFromFraction(f.x, f.y); }""")
        assert abs(back["lon"] - 40) < 1e-6 and abs(back["lat"] + 20) < 1e-6
        page.locator("#map-container").screenshot(path=str(tmp_path / f"{projection}.png"))
    # Hexes on a butterfly are clipped to its faces.
    _project(page, "waterman")
    page.evaluate("document.querySelector('#map-viewport .map-grid-mode').click()")
    assert page.evaluate("document.querySelectorAll('#map-container .map-grid-overlay clipPath polygon').length") == 32
