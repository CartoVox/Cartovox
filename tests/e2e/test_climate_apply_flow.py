"""A Climate Lab comparison can be applied to the world, after a confirmation.

A tester asked where to change the global temperature: the Climate Lab only
previewed a change. Now the comparison offers "Apply to this world", which
asks first, saying what is rebuilt and roughly how long it takes, and nothing
is written until the author confirms.
"""
import json

import pytest

pytestmark = pytest.mark.e2e


def test_global_temperature_compares_then_asks_before_rebuilding(atlas_page):
    page = atlas_page.page
    config = atlas_page.server.world_dir / 'world_config.json'
    before = config.read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-climate-lab')
    parameter = page.locator('#climate-lab-parameter')
    page.wait_for_function(
        "document.querySelector('#climate-lab-parameter option[value=global_temperature_change_c]')")
    # The global temperature leads, and its line shows the whole label.
    assert parameter.input_value() == 'global_temperature_change_c'
    assert parameter.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    apply = page.locator('#btn-climate-apply')
    assert not apply.is_visible()

    page.locator('#climate-lab-value').fill('5')
    page.locator('#btn-climate-compare').click()
    apply.wait_for(state='visible', timeout=120_000)
    assert 'Global temperature +5 °C' in page.locator('#climate-lab-compare').inner_text()

    launches = []
    page.on('request', lambda request: launches.append(json.loads(request.post_data or '{}'))
            if request.url.endswith('/climate-apply') else None)
    apply.click()
    dialog = page.locator('#text-input-modal:not(.hidden)')
    dialog.wait_for(state='visible')
    assert 'rebuild the world' in page.locator('#text-input-title').inner_text()
    description = page.locator('#text-input-description').inner_text()
    assert 'Climate: global temperature +5 °C.' in description
    assert 'restore point' in description and 'About ' in description
    dialog.locator('button.btn[data-cancel-text-input]').click()
    dialog.wait_for(state='hidden')

    # Only the preview was asked for; the world is as it was.
    assert launches == [{'changes': {'global_temperature_change_c': 5}, 'preview': True}]
    assert config.read_bytes() == before
    # A different value is not what was compared, so it is not offered.
    page.locator('#climate-lab-value').fill('3')
    assert not apply.is_visible()
