"""Compare elliptical flat worlds and build the selected terrain into the Library."""
import json
import shutil

import numpy as np
import pytest

from browser_helpers import open_library_shape, open_world_shape, ring_step, show_flat_world_card

pytestmark = pytest.mark.e2e


def test_search_and_build_flat_world(atlas_page, atlas_server, tmp_path):
    page = atlas_page.page
    open_library_shape(page, 'flat')
    dialog = page.locator('#flat-world-dialog')
    dialog.get_by_role('button', name='Close Flat world').click()
    open_world_shape(page, 'flat')
    dialog.get_by_role('combobox', name='Preset', exact=True).select_option('twins')
    assert dialog.locator('[name=flat_outline]').input_value() == 'ellipse'
    page.wait_for_function("() => document.querySelector('#flat-world-flat-edge option[value=wrap]').disabled")
    assert dialog.locator('[name=detail] option[value=full]').count() == 1
    ring_step(dialog, 'build')
    dialog.locator('[name=civilisation]').select_option('none')
    dialog.locator('[name=generated_languages]').select_option('no')
    dialog.locator('[name=name]').fill('Twin basin test')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('4450')
    with page.expect_response(lambda r: '/api/flat-world/candidate' in r.url) as first:
        dialog.get_by_role('button', name='Find candidates', exact=True).click()
    assert first.value.ok, first.value.text()
    candidates = dialog.locator('.ringworld-cards article')
    candidates.nth(2).wait_for(timeout=120000)
    candidate = candidates.filter(has_text='4451')
    displayed = candidate.locator('dd').all_text_contents()
    candidate.get_by_role('button', name='Favourite').click()
    dialog.get_by_role('button', name='Shortlist').click()
    assert candidates.count() == 1
    candidate.get_by_role('button', name='Select', exact=True).click()
    dialog.get_by_label('Preview', exact=True).select_option('outline')
    page.wait_for_function("() => document.querySelector('#flat-world-dialog .ringworld-inspect img')?.naturalWidth > 0")
    ring_step(dialog, 'light')
    greenhouse = dialog.locator('[name=atmospheric_greenhouse_c]')
    greenhouse.fill('12.123')
    assert greenhouse.evaluate('field => field.validity.valid')
    ring_step(dialog, 'build')
    assert '4451' in dialog.locator('.ringworld-footer output').inner_text()
    dialog.screenshot(path=tmp_path / 'flat-workshop.png')
    with page.expect_response(lambda r: '/api/flat-world/build' in r.url) as started:
        dialog.get_by_role('button', name='Build the flat world').click()
    assert started.value.ok, started.value.text()
    world_dir = atlas_server.world_dir.parent / started.value.json()['world_id']
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert (cfg['seed'], cfg['flat_outline'], cfg['flat_sun']) == (4451, 'ellipse', 'twin')
        assert cfg['atmospheric_greenhouse_c'] == 12.123 and cfg['generated_languages'] is False
        assert cfg['civilisation'] == 'none'
        with np.load(world_dir / 'flat_world.npz') as data:
            land, inside = data['land'], data['inside']
            coast = np.sum((land[1:] != land[:-1]) & inside[1:] & inside[:-1])
            coast += np.sum((land[:, 1:] != land[:, :-1]) & inside[:, 1:] & inside[:, :-1])
            assert displayed == [f'{land[inside].mean() * 100:.1f}%',
                                 f"{round(coast * cfg['flat_width_km'] / land.shape[1]):,} km",
                                 f"{round(float(data['elevation'][inside].max())):,} m"]
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_dir.name}"]').click()
        show_flat_world_card(page)
        # World › 3D terrain draws the flat sheet, not an empty canvas.
        atlas_page.open_world_tool('#btn-open-voxels')
        page.wait_for_function(
            "() => document.getElementById('voxel-dialog')?.dataset.ready === 'true'",
            timeout=120_000)
        stats = page.locator('#voxel-stats').inner_text()
        assert 'Whole world' in stats and '0 triangles' not in stats, stats
        assert page.evaluate(
            'document.querySelector("#voxel-surface option[value=planet]").hidden')
        page.locator('#voxel-close').click()
        page.wait_for_function("() => !document.getElementById('voxel-dialog').open")
        page.get_by_role('button', name='New flat world from these settings').click()
        variant = page.locator('#flat-world-variant-dialog')
        assert variant.locator('[name=seed]').input_value() == '4451'
        assert variant.locator('[name=atmospheric_greenhouse_c]').input_value() == '12.123'
        assert variant.locator('[name=generated_languages]').input_value() == 'no'
        assert variant.locator('[name=name]').input_value() == ''
        variant.get_by_role('button', name='Close Flat world').click()
    finally:
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir)
