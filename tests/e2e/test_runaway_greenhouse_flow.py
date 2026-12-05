"""Browser journey: Create › Planet's runaway-greenhouse switch.

Starlight pushed past the runaway-greenhouse edge in Create's planet panel
makes the panel warn and the Setup checks offer the switch
(world/create_setup_checks.py ``_runaway_checks``); turned on from the
check's Advanced row, the planet panel shows its stage choice, and nothing
in the panel is clipped.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def test_starlight_past_the_edge_offers_the_runaway_switch(atlas_page):
    page = open_create(atlas_page)
    page.locator('#brief-tab-planet').click()
    designer = page.locator('#celestial-designer')
    if not designer.evaluate('el => el.open'):
        designer.locator(':scope > summary').click()
    switch = page.locator('[data-celestial-setting="runaway_greenhouse"]')
    stage = page.locator('[data-celestial-setting="runaway_greenhouse_stage"]')
    switch.scroll_into_view_if_needed()
    expect(switch).not_to_be_checked()
    expect(stage).to_be_hidden()

    # 0.8 AU from a Sun-like star: about 1.56 times Earth's sunlight.
    distance = page.locator('[data-celestial-setting="orbital_distance_au"]')
    distance.fill('0.8')
    distance.dispatch_event('change')
    page.wait_for_function('Number(state.settingsValues.orbital_distance_au) === 0.8')
    warning = page.locator('[data-celestial-warnings]')
    expect(warning).to_contain_text('runaway-greenhouse edge', timeout=20_000)
    expect(warning).to_contain_text('Let the seas boil away')

    # The Setup checks offer the switch, and their control opens it.
    page.locator('#brief-tab-story').click()
    check = page.locator('[data-setup-check="runaway_edge"]')
    expect(check).to_be_visible(timeout=20_000)
    expect(check).to_contain_text('Let the seas boil away')
    # The check's control opens the switch's own row in Advanced.
    check.locator('[data-setup-review-setting]').click()
    row = page.locator('[data-setting-row="runaway_greenhouse"]')
    expect(row).to_be_visible()
    row.locator('input[data-setting="runaway_greenhouse"]').check()
    page.wait_for_function('state.settingsValues.runaway_greenhouse === true')
    # The planet panel follows: its switch is on and the stage choice shows.
    page.locator('#brief-tab-planet').click()
    if not designer.evaluate('el => el.open'):
        designer.locator(':scope > summary').click()
    expect(switch).to_be_checked()
    expect(stage).to_be_visible()
    assert page.evaluate('collectWorldRecipe().overrides.runaway_greenhouse') is True
    # With the switch on, the check says what the build makes of the world.
    page.locator('#brief-tab-story').click()
    expect(page.locator('[data-setup-check="runaway_greenhouse"]')).to_be_visible(timeout=20_000)
    expect(page.locator('[data-setup-check="runaway_edge"]')).to_have_count(0)
    page.locator('#brief-tab-planet').click()
    stage.scroll_into_view_if_needed()
    clipped = [row for row in scan(page) if 'celestial' in row['selector'] or 'setup-check' in row['selector']]
    assert not clipped, format_rows(clipped)
