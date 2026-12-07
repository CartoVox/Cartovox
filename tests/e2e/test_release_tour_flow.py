"""The current tour opens the controls it describes, without starting work."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_release_tour_destinations(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    destinations = {
        'create': '#btn-brief-set',
        'history': '#history-duration',
        'age': '#history-age-world > summary',
        'follow': '#history-follow-continent, #history-saved, #history-duration',
        'film': '#history-animation-export > summary, #history-saved, #history-duration',
        'moons': '#sky-setup [data-sky-add="moons"], #sky-setup-section > summary',
        'detail': '#btn-zoom-in',
        'islands': '#continents-title',
        'zoom': '#btn-region-lens',
        'names': '#map-name-size',
        'chart': '#vector-map-format',
        'privacy': '#settings-usage-report-on, [data-settings-section="data"]',
    }
    for position, (feature, targets) in enumerate(destinations.items()):
        if position:
            atlas_page.reload()
            atlas_page.open_fixture_world()
        page.evaluate("document.querySelector('[data-open-whats-new]').click()")
        modal = page.locator('#whats-new-modal')
        expect(modal).to_be_visible()
        tabs = modal.locator('[role=tab]')
        expect(tabs).to_have_count(len(destinations))
        if tabs.nth(position).is_visible():
            tabs.nth(position).click()
        else:
            for _ in range(position):
                modal.locator('#whats-new-next').click()
        figure = modal.locator('#whats-new-figure')
        expect(figure).to_have_attribute('data-feature', feature)
        if figure.locator('img').count():
            expect(figure.locator('img')).to_have_js_property('complete', True)
            assert figure.locator('img').evaluate('img => img.naturalWidth > 0')
        modal.locator('#whats-new-show').click()
        expect(modal).to_be_hidden()
        highlighted = page.locator(', '.join(selector.strip() + '.route-highlight:visible'
                                             for selector in targets.split(',')))
        expect(highlighted.first, f'{feature} should point to {targets}').to_be_visible(timeout=12_000)
