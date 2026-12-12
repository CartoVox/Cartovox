"""Build a doughnut planet from the Library, then loop its strip both ways and
turn it in the doughnut view (docs/design/torus-worlds.md)."""
import json
import shutil

import pytest

from browser_helpers import open_library_shape, open_world_shape, ring_step

pytestmark = pytest.mark.e2e


# One build is enough: the strip, its loop and the doughnut view lay out as
# the ringworld's do, which the ringworld journeys hold at every size.
@pytest.mark.viewports('desktop')
def test_build_a_doughnut_planet_and_loop_it(atlas_page, atlas_server, tmp_path):
    page = atlas_page.page
    open_library_shape(page, 'torus')
    dialog = page.locator('#torus-dialog')
    form = dialog.locator('form')
    close = dialog.locator('header').get_by_role('button', name='Close Doughnut planet workshop', exact=True)
    assert close.bounding_box()['x'] > dialog.bounding_box()['x'] + dialog.bounding_box()['width'] / 2
    close.click()
    open_world_shape(page, 'torus')
    # Each control says what it does in a line under it, not a hover tip.
    assert dialog.locator('.ringworld-brief [name]:not([type=hidden])').evaluate_all("""controls =>
      controls.every(c => c.name === 'controls'
        || (c.closest('label').querySelector('.planar-hint') && c.getAttribute('aria-description')))""")
    form.locator('[name=torus_preset]').select_option('thin')
    assert form.locator('[name=torus_aspect]').input_value() == '8'
    assert 'Dyson' in dialog.locator('.ringworld-engineering').inner_text()
    reading = dialog.locator('.torus-reading').inner_text()
    assert 'day 7.633 h' in reading and 'tube 6% wider than tall' in reading, reading
    ring_step(dialog, 'build')
    form.locator('[name=name]').fill('Ouroboros')
    ring_step(dialog, 'candidates')
    form.locator('[name=seed]').fill('7')
    form.locator('[name=count]').select_option('3')
    with page.expect_response(lambda r: '/api/torus/candidate' in r.url) as first:
        form.get_by_role('button', name='Find candidates', exact=True).click()
    assert first.value.ok, first.value.text()
    cards = form.locator('.ringworld-cards article')
    cards.nth(2).wait_for(timeout=120000)
    facts = cards.first.locator('dd').all_text_contents()
    assert facts[3] == '7.63 h' and facts[4].endswith(' g'), facts
    cards.filter(has_text='Seed 7').get_by_role('button', name='Select', exact=True).click()
    form.get_by_role('combobox', name='Preview', exact=True).select_option('portrait')
    page.wait_for_function("() => document.querySelector('.ringworld-inspect img')?.naturalWidth === 600")
    dialog.screenshot(path=tmp_path / 'torus-workshop.png')
    ring_step(dialog, 'build')
    with page.expect_response(lambda response: response.url.endswith('/api/flat-world/build')) as started:
        form.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert (cfg['flat_edge'], cfg['seed'], cfg['torus_major_km']) == ('torus', 7, 6366)
        export = page.request.get(f'{atlas_server.url}api/worlds/{world_id}/export/geojson?features=outline')
        assert export.ok
        crs = export.json()['coordinate_system']
        assert crs['edge'] == 'torus' and None not in crs['wrap_period_km'] and crs['torus']['minor_radius_km'] > 0
        svg = page.request.get(f'{atlas_server.url}api/worlds/{world_id}/export/svg')
        assert svg.ok and 'Inner equator' in svg.text()
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        page.get_by_role('heading', name='Doughnut planet', exact=True).wait_for()
        page.wait_for_function("() => document.querySelector('#ringworld-portrait')?.naturalWidth > 0")
        assert 'Earth masses' in page.locator('#flat-world-card-facts').inner_text()
        # World › 3D terrain draws the doughnut's own sheet (its strip), not
        # a globe and not an empty canvas.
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
        page.wait_for_function("() => document.querySelectorAll('#torus-key-overlay .torus-key-line').length === 5")
        page.locator('#map-view-menu > summary').click()
        loop = page.locator('#ringworld-loop-toggle')
        assert loop.is_checked()
        assert page.locator('#ringworld-loop-label').text_content() == 'Loop the doughnut map both ways'
        page.locator('#map-view-menu > summary').click()
        surface = page.locator('#map-viewport')
        surface.focus()
        for _ in range(2):
            surface.press('Shift+ArrowRight')
        surface.press('ArrowUp')
        surface.press('Shift+ArrowUp')
        assert page.evaluate('AtlasMapProjection.centreLongitude()') == 90
        assert page.evaluate('AtlasMapProjection.centreLatitude()') == 50
        sheet = page.locator('.map-turned-sheet')
        assert sheet.is_visible()
        assert sheet.evaluate('el => el.style.backgroundRepeat') == 'repeat'
        # Round past the inner equator and back: the seam is gone.
        surface.press('Shift+ArrowUp')
        assert page.evaluate('AtlasMapProjection.centreLatitude()') == pytest.approx(-85)
        centre = page.evaluate('''() => {
          const image = document.getElementById('active-map-img');
          const rect = AtlasMapGeometry.geoRectForImage(image, null);
          return AtlasMapGeometry.pointToLatLon(rect, rect.left + rect.width / 2, rect.top + rect.height / 2);
        }''')
        assert centre['lon'] == pytest.approx(90, abs=1) and centre['lat'] == pytest.approx(-85, abs=1)
        page.screenshot(path=tmp_path / 'torus-strip-turned.png')
        # The key's inner equator follows the turn off the edges.
        assert page.locator('#torus-key-overlay .torus-key-inner').count() == 1
        page.locator('#map-view-menu > summary').click()
        page.locator('#torus-doughnut-view').click()
        doughnut = page.locator('#torus-doughnut')
        doughnut.locator('canvas').wait_for()
        # The thin ring's hole is at the middle: look for paint anywhere.
        page.wait_for_function("""() => {
          const canvas = document.querySelector('#torus-doughnut canvas');
          const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
          let lit = 0;
          for (let i = 3; i < data.length; i += 4) if (data[i]) lit += 1;
          return lit > 10000;
        }""", timeout=30000)
        doughnut.screenshot(path=tmp_path / 'torus-doughnut-view.png')
        before = doughnut.locator('output').inner_text()
        box = doughnut.locator('canvas').bounding_box()
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.mouse.down()
        page.mouse.move(box['x'] + box['width'] / 2 + 120, box['y'] + box['height'] / 2 + 60, steps=6)
        page.mouse.up()
        page.wait_for_function("before => document.querySelector('#torus-doughnut output').textContent !== before", arg=before)
        doughnut.get_by_role('button', name='Close Doughnut view', exact=True).click()
        assert page.locator('#torus-doughnut').count() == 0
        # Explore in 3D flies over the doughnut itself, and Home stands off
        # over a pole of its tube to see it whole.
        page.locator('#map-tools-menu > summary').click()
        page.locator('#btn-flat-explore3d').click()
        page.locator('#flythrough-dialog').wait_for(state='visible', timeout=60000)
        page.wait_for_function("() => document.getElementById('flythrough-dialog').dataset.ready === 'true'",
                               timeout=180000)
        fly = page.evaluate('AtlasFlythrough.current().state()')
        assert fly['torus'] and not fly['ring'], fly
        page.locator('#flythrough-dialog [data-fly="canvas"]').focus()
        page.keyboard.press('Home')
        page.wait_for_function("() => AtlasFlythrough.current().state().camera.y > 1e7")
        page.locator('#flythrough-dialog [data-fly="close"]').click()
        page.locator('#flythrough-dialog').wait_for(state='hidden')
        page.locator('#map-view-menu > summary').click()
        loop.uncheck()
        assert page.evaluate('[AtlasMapProjection.centreLongitude(), AtlasMapProjection.centreLatitude()]') == [0, 0]
        assert not page.locator('.map-turned-sheet').is_visible()
    finally:
        atlas_page.leave()
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir, ignore_errors=True)
