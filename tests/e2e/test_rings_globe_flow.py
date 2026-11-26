"""Browser journey: rings on the 3D globe, and Create's switch for them.

A world saved with rings opens with them on the Planet card's globe,
tipped toward the camera, and a spinning-globe frame draws them too.
Create › Planet › Rings turns rings on and says where their winter shadow
falls (world/planetary_system.py ring_reading).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
ARTIFACTS = Path('/tmp/cvx-rb/e2e')


def test_rings_are_drawn_on_the_globe_and_set_in_create(atlas_page):
    page = atlas_page.page
    name = atlas_page.viewport['name']
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

    # A world saved with rings: the fixture, given them on disk before it opens.
    config_path = atlas_page.server.world_dir / 'world_config.json'
    saved = json.loads(config_path.read_text())
    saved.update(rings_enabled=True, ring_inner_radii=1.4, ring_outer_radii=2.3,
                 ring_colour='#e0c890')
    config_path.write_text(json.dumps(saved))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'studio')
    if page.locator('#btn-fold-planet').get_attribute('aria-expanded') == 'false':
        page.locator('#btn-unfold-planet').click()
    page.wait_for_function("() => planetGlobe?.material?.map?.image?.src?.includes('globe=1')",
                           timeout=60_000)
    page.wait_for_function('() => Boolean(planetGlobe.ringMesh)', timeout=30_000)
    drawn = page.evaluate('''() => ({
        rings: planetGlobe.rings, onPlanet: planetGlobe.ringMesh.parent === planetGlobe.sphere,
        camera: planetGlobe.camera.position.z, tipped: planetGlobe.sphere.rotation.x})''')
    assert drawn['rings']['outer_radii'] == pytest.approx(2.3)
    assert drawn['rings']['colour'] == '#e0c890'
    assert drawn['onPlanet'] and drawn['tipped'] > 0.3
    # Far enough back for the rings: their reach fits the view.
    assert drawn['camera'] > 2.45
    page.locator('#globe-container').screenshot(path=str(ARTIFACTS / f'globe-rings-{name}.png'))

    # A spinning-globe frame draws them as well.
    frame = page.evaluate('''async () => {
        const session = await planetGlobe.turntable({width: 480, height: 270, tilt: 0});
        const blob = await session.frame(0);
        session.finish();
        return {size: blob.size, rings: Boolean(planetGlobe.ringMesh)};
    }''')
    assert frame['size'] > 0 and frame['rings']

    # Create: Planet & climate, Star, orbit & moon, the rings' switch.
    page = open_create(atlas_page)
    page.locator('#brief-tab-planet').click()
    designer = page.locator('#celestial-designer')
    if not designer.evaluate('el => el.open'):
        designer.locator(':scope > summary').click()
    switch = page.locator('[data-celestial-setting="rings_enabled"]')
    switch.scroll_into_view_if_needed()
    if switch.is_checked():
        switch.uncheck()
    expect(page.locator('[data-celestial-setting="ring_outer_radii"]')).to_be_hidden()
    switch.check()
    assert page.evaluate('state.settingsValues.rings_enabled') is True
    expect(page.locator('[data-celestial-setting="ring_outer_radii"]')).to_be_visible()
    rings = page.locator('[data-celestial-rings]')
    expect(rings).to_be_visible(timeout=20_000)
    expect(rings).to_contain_text('winter hemisphere')
    rings.scroll_into_view_if_needed()
    page.screenshot(path=str(ARTIFACTS / f'create-rings-{name}.png'))
    clipped = [row for row in scan(page) if 'celestial' in row['selector']]
    assert not clipped, format_rows(clipped)
    assert page.evaluate('collectWorldRecipe().overrides.rings_enabled') is True
