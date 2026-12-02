"""Build a ringworld from the Library, then reopen its inner belt."""
import shutil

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
    form.locator('[name=ring_daylight]').select_option('0.75')
    form.locator('[name=ring_screens]').fill('4')
    form.locator('[name=rotation_direction]').select_option('retrograde')
    with page.expect_response(lambda response: response.url.endswith('/api/flat-world/build')) as started:
        form.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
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
