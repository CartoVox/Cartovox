"""Saved snow storage and accumulation remain distinct in actual inspectors."""
import hashlib
import numpy as np
import pytest

from world.windows_safe import replace_file

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['cartovox-dark', 'parchment-light'])
def test_new_snow_readings_and_legacy_missing_gain_are_honest(atlas_page, tmp_path, theme):
    world = atlas_page.server.world_dir
    archive = world / 'world_data.npz'
    staged = tmp_path / archive.name

    def publish_fixture():
        # Background map requests can still read the saved archive.
        np.savez_compressed(staged, **fields)
        replace_file(staged, archive)

    with np.load(archive, allow_pickle=False) as data: fields = dict(data)
    shape = fields['land'].shape
    fields.update(snow_model_version=np.array(2, np.int16),
                  snowpack_mm=np.full(shape, 51000., np.float32),
                  snowpack_initial_mm=np.full(shape, 1000., np.float32),
                  snow_accumulation_mm_yr=np.full(shape, 50000., np.float32))
    publish_fixture()
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate('theme => atlasAppSettings.set({appearance: {theme}})', theme)
    assert page.locator('html').get_attribute('data-app-theme') == theme
    page.evaluate('() => inspectMapCell(-3.75,-116.25)')
    panel = page.locator('#cell-inspector')
    panel.wait_for(state='visible')
    runoff = page.locator('#cell-section-runoff')
    values = runoff.evaluate('(el) => Object.fromEntries([...el.querySelectorAll(".cell-reading")].map(row => [row.querySelector("span").textContent,row.querySelector("strong").textContent]))')
    # Measurements group digits with a no-break space (c99416e9, 227578f6).
    assert values['End-of-year snow storage'] == '51\u00a0000 mm'
    assert values['Annual snow accumulation'] == '50\u00a0000 mm'
    assert 'not a repeating annual snowpack' in runoff.inner_text()
    runoff.get_by_text('Annual snow accumulation', exact=True).scroll_into_view_if_needed()
    assert runoff.get_by_text('Annual snow accumulation', exact=True).is_visible()
    page.screenshot(path=str(tmp_path / f'snow-storage-{theme}.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before
    page.locator('#btn-close-cell-inspector').click()
    del fields['snow_model_version']; del fields['snowpack_initial_mm']; del fields['snow_accumulation_mm_yr']
    publish_fixture()
    page.evaluate('() => inspectMapCell(-3.75,-116.25)')
    panel.wait_for(state='visible')
    assert runoff.get_by_text('Annual snow accumulation', exact=True).count() == 0
    assert runoff.get_by_text('End-of-year snow storage', exact=True).count() == 1
