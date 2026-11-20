"""Shared seasons use actual saved wind sheets and remain scoped to a world."""
import numpy as np
import pytest

from e2e.browser_helpers import select_tiled_choice, wait_for_tiled_choice
from e2e.test_environment_atlas_flow import _open

pytestmark = pytest.mark.e2e


def test_named_wind_sheet_and_world_switch_season_preference(recovery_page):
    browser = recovery_page
    page = browser.page
    primary = browser.server.world_dir
    secondary = primary.parent / 'world_recovery_fixture'
    original = (primary / 'world_data.npz').read_bytes()
    wind_files = []
    try:
        for world in (primary, secondary):
            archive = world / 'world_data.npz'
            with np.load(archive, allow_pickle=False) as saved:
                fields = {key: np.asarray(saved[key]) for key in saved.files}
            shape = fields['elevation'].shape
            fields['canopy'] = np.full(shape, .5)
            for season in ('midwinter', 'spring', 'midsummer', 'autumn'):
                for field, value in (('temperature', 12.), ('pressure', 0.), ('wind_u', 3.), ('wind_v', 0.)):
                    fields[f'season_{season}_{field}'] = np.full((shape[0] // 2, shape[1] // 2), value)
            np.savez_compressed(archive, **fields)
        for number, season in enumerate(('midwinter', 'spring', 'midsummer', 'autumn'), 1):
            path = primary / f'15_winds_{number}_{season}.png'
            wind_files.append((path, path.read_bytes() if path.exists() else None))
            path.write_bytes((primary / '01_relief.png').read_bytes())
        primary_evidence = (primary / 'world_data.npz').read_bytes()
        secondary_evidence = (secondary / 'world_data.npz').read_bytes()
        browser.open_fixture_world()
        _open(browser, 'natural_colour', 'terrain')
        picker = page.locator('#map-layer-legend [data-map-parameter="season"]')
        select_tiled_choice(page, 'natural_colour', 'season', 'midsummer',
                            lambda: picker.select_option('midsummer'))
        browser.open_map_library()
        browser.select_map_group('water_air')
        page.locator('[data-layer="wind_spring"]').click()
        page.wait_for_function("state.activeLayer === 'wind_spring'")
        browser.wait_for_map_ready()
        # An explicit named sheet wins over the preceding common preference.
        assert page.locator('#map-layer-legend [data-map-season]').input_value() == 'spring'
        assert 'Spring winds' in page.locator('#active-map-view-title').inner_text()
        page.locator('#map-layer-legend [data-map-season]').select_option('autumn')
        page.wait_for_function("state.activeLayer === 'wind_autumn'")
        browser.wait_for_map_ready()
        assert '15_winds_4_autumn' in page.locator('#active-map-img').get_attribute('src')
        _open(browser, 'natural_colour', 'terrain')
        wait_for_tiled_choice(page, 'natural_colour', 'season', 'autumn')

        # Switch through the actual Library UI; an untouched world starts annual.
        page.locator('.workspace-btn[data-workspace="home"]').click()
        page.locator('#archive-grid button.card-media-open[data-world-id="world_recovery_fixture"]').click()
        page.wait_for_function("state.activeWorldId === 'world_recovery_fixture'")
        page.locator("#tab-studio.active").wait_for(state="visible")
        page.locator('#active-world-badge').wait_for(state='hidden')
        page.locator('#world-dashboard .eyebrow[data-active-revision="r0001"]').wait_for(state='attached')
        browser.wait_for_map_ready()
        _open(browser, 'natural_colour', 'terrain')
        wait_for_tiled_choice(page, 'natural_colour', 'season', 'annual')
        select_tiled_choice(page, 'natural_colour', 'season', 'midwinter',
                            lambda: picker.select_option('midwinter'))
        page.locator('.workspace-btn[data-workspace="home"]').click()
        browser.open_fixture_world()
        _open(browser, 'natural_colour', 'terrain')
        wait_for_tiled_choice(page, 'natural_colour', 'season', 'autumn')
        assert (primary / 'world_data.npz').read_bytes() == primary_evidence
        assert (secondary / 'world_data.npz').read_bytes() == secondary_evidence
    finally:
        (primary / 'world_data.npz').write_bytes(original)
        for path, before in wind_files:
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
