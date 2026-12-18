"""The current tour opens the controls it describes, without starting work."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

# Each card's Show me, and where it lands. A studio that runs in its own page
# (City builder, Scene Studio) outlines its frame.
DESTINATIONS = {
    'shape': '#btn-candidate-shape, #btn-roll-batch',
    'rivers': '#editor-river-line-mode',
    'atlas': '#map-style-select',
    'weather': '#weather-year-layer',
    'planet': '#planet-whatif-tilt, #planet-whatif-unavailable',
    'trade': '#trade-run',
    'underworld': '#underworld-tool',
    'towns': '#settlement-frame',
    'inside': '#settlement-frame',
    'iso': '#settlement-frame',
    'vtt': '#scenes-frame',
}
# Inside a studio's frame, the control to start with is outlined too.
FRAME_CONTROLS = {
    'towns': '#city-quick-sites, #city-quick-return',
    'inside': '.city-tool[data-tool="select"]',
    'iso': '#city-view-more',
    'vtt': 'label:has(#scene-vtt-import)',
}


def test_release_tour_destinations(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    for position, (feature, targets) in enumerate(DESTINATIONS.items()):
        if position:
            atlas_page.reload()
            atlas_page.open_fixture_world()
        page.evaluate("document.querySelector('[data-open-whats-new]').click()")
        modal = page.locator('#whats-new-modal')
        expect(modal).to_be_visible()
        tabs = modal.locator('[role=tab]')
        expect(tabs).to_have_count(len(DESTINATIONS))
        if tabs.nth(position).is_visible():
            tabs.nth(position).click()
        else:
            for _ in range(position):
                modal.locator('#whats-new-next').click()
        figure = modal.locator('#whats-new-figure')
        expect(figure).to_have_attribute('data-feature', feature)
        # Every card shows its picture, taken from a world built in CartoVox.
        picture = figure.locator('img')
        expect(picture).to_have_count(1)
        expect(picture).to_have_js_property('complete', True)
        assert picture.evaluate('img => img.naturalWidth > 0'), feature
        modal.locator('#whats-new-show').click()
        expect(modal).to_be_hidden()
        highlighted = page.locator(', '.join(selector.strip() + '.route-highlight:visible'
                                             for selector in targets.split(',')))
        expect(highlighted.first, f'{feature} should point to {targets}').to_be_visible(timeout=12_000)
        if feature in FRAME_CONTROLS:
            frame = page.frame_locator(targets)
            inner = FRAME_CONTROLS[feature]
            expect(frame.locator(', '.join(s.strip() + '.route-highlight' for s in inner.split(','))).first
                   ).to_be_attached(timeout=12_000)
