"""Preflight offers a bounded profile on a simulated 8 GB machine."""
import os
from pathlib import Path

import pytest
from axe_probe import audit

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_profile_offer_selection_recovery_and_other_output_choices(atlas_page, monkeypatch, theme):
    from playwright.sync_api import expect
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (3 * 1024**3, 8 * 1024**3))
    page = atlas_page.page
    atlas_page.set_theme(theme)
    atlas_page.open_workspace('create', 'explorer')
    page.locator('[data-route-choice="generate"]').click()
    page.get_by_role('button', name='Writing and world building').click()
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('60613')
    page.locator('#create-step-build').click()
    page.locator('#create-build-details').wait_for(state='visible')
    page.locator('#create-cost-details > summary').click()
    page.get_by_role('button', name='Use Low memory profile', exact=True).click()
    profile = page.locator('#header-memory-profile')
    expect(profile).to_have_value('low_memory')
    assert page.locator('#header-tier-quick').is_checked()
    assert not page.locator('#header-atlas').is_checked()
    expect(page.locator('#create-generation-preflight')).to_contain_text('fixed 720 × 360')
    expect(page.locator('#create-generation-preflight')).to_contain_text('Server memory')
    from world.low_memory import measured_reference
    if measured_reference():
        expect(page.locator('#create-generation-preflight')).to_contain_text('Reference build and opened map:')
    else:
        expect(page.locator('#create-generation-preflight')).not_to_contain_text('Reference build and opened map:')
        from world.low_memory import measured_status
        expect(page.locator('#create-generation-preflight')).to_contain_text(measured_status()['text'])
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.generationOptions')).memoryProfile") == 'low_memory'
    path = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/cartovox-low-memory-artifacts'))
    path.mkdir(parents=True, exist_ok=True)
    page.locator('#create-generation-preflight').screenshot(
        path=str(path / f'profile-{theme}-{atlas_page.viewport["name"]}-preflight.png'))
    page.screenshot(path=str(path / f'profile-{theme}-{atlas_page.viewport["name"]}.png'))
    audit(page, path / f'profile-{theme}-{atlas_page.viewport["name"]}' / 'axe.json')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.locator('label.create-make-option:has(#create-make-full)').click()
    expect(profile).to_have_value('standard')
    profile.select_option('low_memory')
    expect(page.locator('#create-make-quick')).to_be_checked()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#create-build-details').wait_for(state='visible')
    expect(page.locator('#header-memory-profile')).to_have_value('low_memory')
    assert page.locator('#header-tier-quick').is_checked()
    assert not page.locator('#header-atlas').is_checked()
