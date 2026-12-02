"""Build a ringworld from the Library, then reopen its inner belt."""
import json
import shutil

import numpy as np

import pytest

pytestmark = pytest.mark.e2e


def test_build_and_reopen_ringworld(atlas_page, atlas_server, tmp_path):
    page = atlas_page.page
    page.locator('[data-open-ringworld]').click()
    form = page.locator('#ringworld-dialog form')
    form.get_by_role('button', name='Cancel').click()
    page.locator('[data-create-segment="ringworld"]:visible, [data-route-door="ringworld"]:visible').first.click()
    form.locator('[name=name]').fill('Meridian Ring')
    form.locator('[name=seed]').fill('2144')
    form.locator('[name=recipe]').select_option('ocean')
    assert form.locator('[name=ring_landform]').input_value() == 'archipelago'
    form.locator('[name=ring_sectors]').fill('6')
    form.locator('[name=ring_daylight]').select_option('0.75')
    form.locator('[name=ring_screens]').fill('4')
    form.locator('[name=rotation_direction]').select_option('retrograde')
    with page.expect_response(lambda r: '/api/ringworld/candidate' in r.url) as first:
        form.get_by_role('button', name='Find candidates', exact=True).click()
    assert first.value.ok, first.value.text()
    cards = form.locator('.ringworld-cards article')
    cards.nth(2).wait_for(timeout=120000)
    form.locator('.ringworld-filters summary').click()
    minimum = form.get_by_label('Minimum peak elevation (m)', exact=True)
    minimum.fill('999999')
    assert cards.count() == 0
    minimum.fill('')
    assert cards.count() == 3
    form.locator('.ringworld-filters summary').click()
    second = cards.filter(has_text='2145')
    second.get_by_role('button', name='Favourite').click()
    form.get_by_role('button', name='Shortlist', exact=True).click()
    assert cards.count() == 1
    second.get_by_role('button', name='Select', exact=True).click()
    assert '2145' in form.locator('.ringworld-footer output').inner_text()
    form.get_by_role('combobox', name='Preview', exact=True).select_option('portrait')
    page.wait_for_function("() => document.querySelector('.ringworld-inspect img')?.naturalWidth === 600")
    form.get_by_role('button', name='Shortlist', exact=True).click()
    page.locator('#ringworld-dialog').screenshot(path=tmp_path / 'ringworld-workshop.png')
    form.locator('[name=generated_lore]').select_option('none')
    measures = second.locator('dd').all_text_contents()
    form.get_by_role('button', name='Cancel').click()
    page.locator('[data-create-segment="ringworld"]:visible, [data-route-door="ringworld"]:visible').first.click()
    assert '2145' in form.locator('.ringworld-footer output').inner_text()
    with page.expect_response(lambda response: response.url.endswith('/api/flat-world/build')) as started:
        form.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert (cfg['seed'], cfg['ring_landform'], cfg['ring_sectors']) == (2145, 'archipelago', 6)
        with np.load(world_dir / 'flat_world.npz') as terrain:
            land = terrain['land']
            coast_edges = np.count_nonzero(land != np.roll(land, 1, axis=1)) + np.count_nonzero(land[1:] != land[:-1])
            assert measures == [f'{land.mean() * 100:.1f}%', f'{round(coast_edges * 12000 / land.shape[1]):,} km',
                                f"{round(float(terrain['elevation'].max())):,} m"]
        export = page.request.get(f'{atlas_server.url}api/worlds/{world_id}/export/geojson?features=outline')
        assert export.ok
        document = export.json()
        assert document['features']
        assert document['coordinate_system']['wrap_period_km'] == [12000, None]
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        page.get_by_role('heading', name='Ringworld', exact=True).wait_for()
        assert page.locator('#flat-world-card-title').inner_text() == 'Ringworld'
        page.wait_for_function("""() => document.querySelector('#ringworld-portrait')?.naturalWidth > 0""")
        (tmp_path / 'ringworld.png').write_bytes((world_dir / 'maps' / 'ringworld.png').read_bytes())
        facts = page.locator('#flat-world-card-facts').inner_text()
        assert '0.75' in facts and 'Retrograde' in facts
        assert page.locator('#flat-world-card-facts dt', has_text='Shadow screens').locator(
            'xpath=following-sibling::dd[1]').inner_text() == '4'
    finally:
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir)
