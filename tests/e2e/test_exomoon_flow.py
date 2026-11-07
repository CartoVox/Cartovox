"""Browser journey: a moon of a giant planet, from Create's switch to its sky.

The audit's Elaris is the moon of a gas giant, and CartoVox could only
build a planet. Exomoon mode (world/exomoon.py) lets the author say so in
Create: the host then sets the day, year and tilt, which the panel shows
locked, and Sky & planet shows the host hanging fixed over the near side.
The search is the fixture's twelve cards (routed); the build is real.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.candidate_helpers import BUILD_TIMEOUT, candidate_packet  # noqa: F401
from e2e.clipped_text import format_rows, scan
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
ARTIFACTS = Path('/tmp/cvx-v12-exomoon/e2e')


def test_a_moon_of_a_giant_is_built_and_its_host_is_in_the_sky(atlas_page, candidate_packet):
    from world.exomoon import derived_fields
    page = open_create(atlas_page)
    name = atlas_page.viewport['name']
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

    # Create: Planet & climate, Star, orbit & moon, the switch.
    page.locator('#brief-tab-planet').click()
    designer = page.locator('#celestial-designer')
    if not designer.evaluate('el => el.open'):
        designer.locator(':scope > summary').click()
    switch = page.locator('[data-celestial-setting="exomoon_enabled"]')
    switch.scroll_into_view_if_needed()
    expect(page.locator('[data-celestial-setting="host_mass_jupiter"]')).to_be_hidden()
    switch.check()
    assert page.evaluate('state.settingsValues.exomoon_enabled') is True
    expect(page.locator('[data-celestial-setting="host_mass_jupiter"]')).to_be_visible()
    host = page.locator('[data-celestial-host]')
    expect(host).to_be_visible(timeout=20_000)
    expect(host).to_contain_text('h day')
    expect(page.locator('#celestial-summary-chip')).to_contain_text('Moon of a gas giant')
    # Where the giant hangs, and the tilt's wobble over the node's turn.
    expect(page.locator('[data-celestial-setting="exomoon_sub_host_lon_deg"]')).to_be_visible()
    expect(page.locator('[data-celestial-host-node]')).to_contain_text('wobbles between')
    # The host sets the day, year and tilt: shown, and locked.
    values = page.evaluate('state.settingsValues')
    expected = derived_fields(values)
    for field in ('day_length_hours', 'year_length_days', 'axial_tilt_deg'):
        control = page.locator(f'[data-celestial-setting="{field}"]')
        expect(control).to_be_disabled()
        assert float(control.input_value()) == pytest.approx(expected[field], rel=1e-3), field
    expect(page.locator('#permanent-light-toggle')).to_be_disabled()
    host.scroll_into_view_if_needed()
    page.screenshot(path=str(ARTIFACTS / f'create-host-{name}.png'))
    clipped = [row for row in scan(page) if 'celestial' in row['selector']]
    assert not clipped, format_rows(clipped)
    assert page.evaluate('collectWorldRecipe().overrides.exomoon_enabled') is True

    # Candidates (the fixture's), Choose, a real Quick build.
    page.route('**/api/search', lambda route: route.fulfill(json=candidate_packet))
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    page.locator('#btn-roll-batch').click()
    atlas_page.answer_suggestions('without')
    page.locator('#seed-grid .candidate-card').first.wait_for(state='visible')
    page.locator('#seed-grid .candidate-pick').first.click()
    page.locator('#btn-create-to-choose').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    page.locator('.create-make-option:has(#create-make-quick)').click()
    generate = page.get_by_role('button', name='Create Quick world', exact=True)
    with page.expect_response(lambda response: response.url.endswith('/api/generate'),
                              timeout=60_000) as started:
        generate.click()
    assert started.value.request.post_data_json['overrides']['exomoon_enabled'] is True
    world_id = started.value.json()['world_id']
    view = page.locator('#btn-view-generated-world')
    view.wait_for(state='visible', timeout=BUILD_TIMEOUT)
    world_id = page.evaluate('id => window.AtlasWorldFolder.current(id)', world_id)
    page.wait_for_function('id => state.activeWorldId === id', arg=world_id, timeout=60_000)
    view.click()
    page.locator('#generation-modal').wait_for(state='hidden')

    # Saved as a moon: the host's day, year and tilt, and no moon of its own.
    world_dir = atlas_page.server.world_dir.parent / world_id
    saved = json.loads((world_dir / 'world_config.json').read_text())
    assert saved['exomoon_enabled'] is True and saved['moon_mass_lunar'] == 0.0
    assert saved['day_length_hours'] == pytest.approx(
        derived_fields(saved)['day_length_hours'])
    forcing = json.loads((world_dir / 'orbital_forcing.json').read_text())
    assert forcing['exomoon']['approximations']
    assert forcing['model_scope']['host_locked_moon_is_approximation'] is True

    # Sky & planet: the host, fixed overhead on the near side.
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option')")
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('', timeout=60_000)
    reading = page.locator('#sky-report .sky-body-reading').filter(has_text='Giant host')
    expect(reading).to_be_visible()
    expect(reading).to_contain_text('fixed in the sky')
    expect(page.locator('[data-sky-host-notes]')).to_contain_text('never rises on the far side')
    expect(page.locator('#sky-limits')).to_contain_text('approximations')
    page.locator('#sky-layer').select_option('stars')
    expect(page.locator('#sky-status')).to_have_text('', timeout=60_000)
    page.locator('#sky-observatory').screenshot(path=str(ARTIFACTS / f'sky-host-{name}.png'))
    clipped = [row for row in scan(page) if 'sky' in row['selector']]
    assert not clipped, format_rows(clipped)
    # At the near side's noon the host stands in front of the sun.
    noon = page.evaluate('''([id, hour]) => fetch(
        `/api/worlds/${encodeURIComponent(id)}/observatory?day=0&hour=${hour}&lat=0&lon=0&layer=eclipse`)
        .then(r => r.json())''', [world_id, saved['day_length_hours'] / 2])
    assert noon['host']['local_solar_eclipse'] == 'total'
    far = page.evaluate('''id => fetch(
        `/api/worlds/${encodeURIComponent(id)}/observatory?day=0&hour=0&lat=0&lon=180`)
        .then(r => r.json())''', world_id)
    assert far['host']['visible'] is False
