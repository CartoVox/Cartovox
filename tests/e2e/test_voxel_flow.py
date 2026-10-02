"""Real WebGL/worker voxel navigation, exports, recovery and responsive layout."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def ready(page):
    expect(page.locator('#voxel-dialog')).to_have_attribute('data-ready', 'true', timeout=30_000)
    expect(page.locator('#voxel-export')).to_be_enabled()


def test_voxel_exploration_layers_region_export_and_reopen(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    page.locator('#voxel-surface').select_option('voxel')
    ready(page)
    assert '48 × 24' in page.locator('#voxel-stats').inner_text()
    assert page.locator('#voxel-dialog').evaluate('(e) => e.scrollWidth <= e.clientWidth')
    page.locator('#voxel-mode').select_option('temperature')
    ready(page)
    expect(page.locator('#voxel-legend')).to_contain_text('−30 °C')
    page.locator('#voxel-mode').select_option('biomes')
    page.locator('#voxel-camera').select_option('orthographic')
    ready(page)
    page.locator('#voxel-top').click()
    canvas = page.locator('#voxel-canvas')
    box = canvas.bounding_box()
    canvas.click(position={'x': box['width'] * .47, 'y': box['height'] * .48})
    expect(page.locator('#voxel-region')).to_be_enabled()
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    page.locator('#voxel-region').click()
    ready(page)
    expect(page.locator('#voxel-stats')).to_contain_text('Regional view')
    page.locator('#voxel-whole').click()
    ready(page)
    page.locator('#voxel-opacity').fill('0')
    page.locator('#voxel-grid').uncheck()
    page.locator('#voxel-light').select_option('sunset')
    page.locator('#voxel-reset').click()
    with page.expect_download() as download:
        page.locator('#voxel-export').click()
    output = tmp_path / 'voxels.png'
    download.value.save_as(output)
    from PIL import Image, ImageStat
    image = Image.open(output).convert('RGB')
    assert image.width > 250 and image.height > 200
    assert max(ImageStat.Stat(image).stddev) > 10  # meaningful rendered terrain, not a blank canvas
    artifact = Path('out/test-artifacts/voxels')
    artifact.mkdir(parents=True, exist_ok=True)
    # Return to the stage after the narrow layout's settings scroll.
    canvas.scroll_into_view_if_needed()
    page.screenshot(path=str(artifact / f"viewer-{atlas_page.viewport['name']}.png"))
    page.locator('#voxel-close').click()
    expect(page.locator('#voxel-dialog')).not_to_be_visible()
    # Focus comes back to the Tools trigger, not to the button inside it:
    # the shell moved that button into a menu which closes behind the choice,
    # so returning focus there would leave a keyboard author on a hidden
    # control with no way back to the tool they had just used.
    expect(page.locator('#map-tools-menu > summary')).to_be_focused()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    canvas.focus()
    page.keyboard.press('ArrowLeft')
    page.keyboard.press('+')
    page.keyboard.press('Home')
    page.keyboard.press('Escape')
    expect(page.locator('#voxel-dialog')).not_to_be_visible()


def test_voxel_worker_rebuild_and_close_cannot_install_stale_result(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    page.locator('#voxel-detail').select_option('256')
    ready(page)
    # Rapidly supersede worker builds before the main thread can consume them.
    page.evaluate('''() => {
      const mode = document.querySelector('#voxel-mode');
      for (const value of ['elevation','temperature','rainfall','realms']) {
        mode.value=value; mode.dispatchEvent(new Event('change'));
      }
    }''')
    ready(page)
    expect(page.locator('#voxel-legend')).to_contain_text('Each territory')
    page.locator('#voxel-retry').click()
    ready(page)
    page.locator('#voxel-close').click()
    expect(page.locator('#voxel-export')).to_be_disabled()
    assert page.locator('#voxel-dialog').get_attribute('open') is None


@pytest.mark.parametrize("surface", ["smooth", "planet", "voxel"])
def test_voxel_keyboard_inspection_and_graphics_recovery(atlas_page, surface):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    page.locator('#voxel-surface').select_option(surface)
    ready(page)
    page.locator('#voxel-camera').select_option('orthographic')
    page.locator('#voxel-top').click()
    page.locator('#voxel-canvas').focus()
    page.keyboard.press('Enter')
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    expect(page.locator('#voxel-region')).to_be_enabled()
    # Exercise the actual WebGL context recovery event, not just a stubbed error.
    page.evaluate('''() => {
      const c=document.querySelector('#voxel-canvas');
      const gl=c.getContext('webgl2') || c.getContext('webgl');
      gl.getExtension('WEBGL_lose_context').loseContext();
    }''')
    expect(page.locator('#voxel-status')).to_contain_text('graphics context was lost')
    expect(page.locator('#voxel-export')).to_be_disabled()
    page.locator('#voxel-retry').click()
    ready(page)
    # Revision reloads close the modal and discard any selection and scene.
    page.evaluate("voxelViewer.syncWorld({id: 'another_world'})")
    expect(page.locator('#voxel-dialog')).not_to_be_visible()


def test_voxel_invalid_response_is_recoverable(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    def incomplete(route):
        route.fulfill(json={'schema_version': 1, 'world_id': 'world_professionalization',
                            'active_revision': 'r0001'})
    page.route('**/voxels?*', incomplete)
    atlas_page.open_world_tool('#btn-open-voxels')
    expect(page.locator('#voxel-status')).to_contain_text('Invalid voxel grid')
    expect(page.locator('#voxel-export')).to_be_disabled()
    page.unroute('**/voxels?*', incomplete)
    page.locator('#voxel-retry').click()
    ready(page)
    page.locator('#voxel-close').click()


def test_planet_navigation_region_and_presentation_controls(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    expect(page.locator('#voxel-surface')).to_have_value('smooth')
    page.locator('#voxel-surface').select_option('planet')
    ready(page)
    expect(page.locator('#voxel-top')).to_have_text('North pole')
    expect(page.locator('#voxel-step-label')).to_be_hidden()
    page.locator('#voxel-atmosphere').uncheck()
    page.locator('#voxel-shadows').uncheck()
    page.locator('#voxel-sun').fill('90')
    page.locator('#voxel-smoothing').fill('75')
    ready(page)
    page.locator('#voxel-texture').fill('80')
    # The globe's camera has no heading: its up vector is the planet's own
    # axis, so the pole always projects straight above the centre and the
    # arrow cannot turn however far the globe is dragged. It read as a frozen
    # compass. The indicator reports the thing dragging does change instead.
    place = re.compile(r'^(\d+)°([NS]) (\d+)°([EW])$')
    compass = page.locator('#voxel-view-centre')
    expect(compass).to_have_text(place)
    arrow = "document.getElementById('voxel-north-arrow').style.transform"
    assert page.evaluate(arrow) == 'rotate(0deg)'
    start = compass.inner_text()
    page.locator('#voxel-canvas').focus()
    page.keyboard.press('ArrowLeft')
    spun = compass.inner_text()
    assert spun != start, 'the compass must follow the globe'
    # Spinning is a change of longitude alone, and never of the arrow.
    assert spun.split()[0] == start.split()[0]
    assert page.evaluate(arrow) == 'rotate(0deg)'
    # Enter inspects the centre of the view, which is the place the compass
    # names, so the two readings agree to within a cell of this 48 × 24 world.
    page.keyboard.press('Enter')
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    named = place.match(spun)
    assert abs((1 if named.group(2) == 'N' else -1) * float(named.group(1))
               - float(page.locator('#voxel-inspection').inner_text()
                       .split('°')[0])) <= 8, f'{spun} is not the view centre'
    for _ in range(15):
        page.keyboard.press('ArrowUp')
    # Straight down the axis every meridian is underfoot, so none is invented.
    expect(compass).to_have_text('over the south pole')
    page.keyboard.press('Enter')
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    text = page.locator('#voxel-inspection').inner_text()
    assert float(text.split('°')[0]) < 0  # southern hemisphere remains reachable
    page.locator('#voxel-top').click()
    expect(compass).to_have_text('over the north pole')
    page.locator('#voxel-horizon').click()
    expect(compass).to_have_text(place)
    page.locator('#voxel-atmosphere').check()
    with page.expect_download() as download:
        page.locator('#voxel-export').click()
    assert '-planet-natural.png' in download.value.suggested_filename
    output = tmp_path / 'planet.png'
    download.value.save_as(output)
    from PIL import Image, ImageStat
    assert max(ImageStat.Stat(Image.open(output).convert('RGB')).stddev) > 10
    page.locator('#voxel-region').click()
    ready(page)
    expect(page.locator('#voxel-surface')).to_have_value('smooth')
    expect(page.locator('#voxel-stats')).to_contain_text('Regional view')
    # A planet always fetches the complete globe, never wraps a region into a sphere.
    page.locator('#voxel-surface').select_option('planet')
    ready(page)
    expect(page.locator('#voxel-stats')).to_contain_text('Whole world')
    expect(page.locator('#voxel-whole')).to_be_disabled()
    page.locator('#voxel-top').click()
    page.locator('#voxel-camera').select_option('orthographic')
    page.locator('#voxel-canvas').focus()
    page.keyboard.press('Enter')
    assert float(page.locator('#voxel-inspection').inner_text().split('°')[0]) > 80
    page.locator('#voxel-close').click()


def test_surface_switches_release_gpu_resources_and_preserve_detail(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate('''() => {
      const Renderer = THREE.WebGLRenderer;
      THREE.WebGLRenderer = function(options) {
        const r = new Renderer(options); window.terrainTestRenderer = r;
        return r;
      };
    }''')
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    page.locator('#voxel-detail').select_option('2048')
    ready(page)
    for _ in range(3):
        for surface in ['planet', 'voxel', 'smooth']:
            page.locator('#voxel-surface').select_option(surface)
            ready(page)
            page.locator('#voxel-reset').click()
            expect(page.locator('#voxel-detail')).to_have_value('2048')
            assert not page.locator('#voxel-detail option[value="2048"]').evaluate('(option) => option.disabled')
    # Every old scene is disposed; only the current surface and shadow map remain.
    assert page.evaluate('terrainTestRenderer.info.memory.geometries') <= 5
    assert page.evaluate('terrainTestRenderer.info.memory.textures') <= 2
    page.locator('#voxel-close').click()
    assert page.evaluate('terrainTestRenderer.info.memory.geometries') == 0
    assert page.evaluate('terrainTestRenderer.info.memory.textures') == 0


def test_terrain_without_worker_or_derivatives_remains_usable(atlas_page):
    if atlas_page.viewport['name'] != 'desktop':
        pytest.skip('Capability fallback is independent of viewport')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate('''() => {
      window.Worker = undefined;
      const Renderer = THREE.WebGLRenderer;
      THREE.WebGLRenderer = function(options) {
        const r = new Renderer({...options, context: options.canvas.getContext('webgl', {antialias:true})});
        const has = r.extensions.has.bind(r.extensions);
        r.extensions.has = key => ['OES_standard_derivatives', 'OES_element_index_uint'].includes(key) ? false : has(key);
        return r;
      };
    }''')
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    for surface in ['voxel', 'planet']:
        page.locator('#voxel-surface').select_option(surface)
        ready(page)
    page.locator('#voxel-close').click()


def test_high_end_presets_explain_native_resolution_and_keep_recovery(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    for surface in ['smooth', 'voxel', 'planet']:
        page.locator('#voxel-surface').select_option(surface)
        ready(page)
        for detail in ['768', '1024', '1536', '2048']:
            page.locator('#voxel-detail').select_option(detail)
            ready(page)
            expect(page.locator('#voxel-detail-note')).to_contain_text('Every source cell')
            # The sample count is the stats line's; the note keeps cost and limits.
            expect(page.locator('#voxel-stats')).to_contain_text('48 × 24')
    page.locator('#voxel-surface').select_option('voxel')
    ready(page)
    expect(page.locator('#voxel-detail')).to_have_value('2048')
    page.locator('#voxel-detail').select_option('384')
    ready(page)
    page.locator('#voxel-close').click()


@pytest.mark.parametrize('surface', ['planet', 'voxel'])
def test_maximum_detail_renders_and_can_be_replaced_with_low_detail(atlas_page, monkeypatch, surface):
    if atlas_page.viewport['name'] != 'desktop':
        pytest.skip('Maximum allocation is covered once on desktop')
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate('''() => {
      const Renderer=THREE.WebGLRenderer;
      THREE.WebGLRenderer=function(options) {
        const r=new Renderer(options); window.highDetailRenderer=r;
        const render=r.render.bind(r);
        r.render=(scene,camera)=>{
          const g=scene.getObjectByName('voxel-terrain')?.geometry;
          if(g)window.highDetailAttributes={normal:g.attributes.normal.normalized,
            color:g.attributes.color.normalized,index:g.index.array.constructor.name};
          return render(scene,camera);
        };
        return r;
      };
    }''')
    atlas_page.open_world_tool('#btn-open-voxels')
    ready(page)
    from world.voxels import voxel_data as saved_sample
    def high_detail(world_dir, **options):
        payload = saved_sample(world_dir, **options)
        if options.get('detail') != 2048:
            return payload
        w, h = 2048, 1024
        count = w * h
        payload.update(width=w, height=h, source_width=w, source_height=h,
                       window_width=w, window_height=h, source_rows=list(range(h)),
                       source_columns=list(range(w)), requested_detail=2048)
        payload['fields'] = {key: [values[0]] * count for key, values in payload['fields'].items()}
        # Deterministic latitude bands give the very large mesh meaningful relief.
        payload['fields']['elevation'] = [((z % 40) - 20) * 75 for z in range(h) for _ in range(w)]
        return payload
    # Use the real HTTP response path; a 100 MB mock response over the browser
    # debugging protocol adds unrelated copies and can exhaust the test driver.
    monkeypatch.setattr('world.voxels.voxel_data', high_detail)
    page.locator('#voxel-surface').select_option(surface)
    ready(page)
    page.locator('#voxel-detail').select_option('2048')
    expect(page.locator('#voxel-dialog')).to_have_attribute('data-ready', 'true', timeout=90_000)
    expect(page.locator('#voxel-stats')).to_contain_text('2048 × 1024 samples')
    expect(page.locator('#voxel-detail-note')).to_contain_text('Every source cell')
    minimum_triangles = 8_000_000 if surface == 'planet' else 4_000_000
    page.wait_for_function(f'highDetailRenderer.info.render.triangles > {minimum_triangles}', timeout=60_000)
    artifact = Path('out/test-artifacts/voxel-high-resolution')
    artifact.mkdir(parents=True, exist_ok=True)
    page.locator('#voxel-detail').scroll_into_view_if_needed()
    page.screenshot(path=str(artifact / f'{surface}-2048.png'))
    if surface == 'voxel':
        assert page.evaluate('highDetailAttributes') == {
            'normal': True, 'color': True, 'index': 'Uint32Array'}
    # Switching style must retain the loaded high-resolution sample without a
    # second request or a silent quality downgrade.
    if surface == 'voxel':
        page.route('**/api/worlds/*/voxels?*', lambda route: route.abort())
        for style in ['smooth', 'voxel']:
            page.locator('#voxel-surface').select_option(style)
            expect(page.locator('#voxel-dialog')).to_have_attribute('data-ready', 'true', timeout=90_000)
            expect(page.locator('#voxel-detail')).to_have_value('2048')
            expect(page.locator('#voxel-stats')).to_contain_text('2048 × 1024 samples')
        page.unroute('**/api/worlds/*/voxels?*')
    page.locator('#voxel-canvas').focus()
    page.keyboard.press('ArrowLeft')
    page.locator('#voxel-detail').select_option('96')
    ready(page)
    expect(page.locator('#voxel-stats')).to_contain_text('48 × 24 samples')
    assert page.evaluate('highDetailRenderer.info.memory.geometries') <= 4
    page.locator('#voxel-close').click()
    assert page.evaluate('highDetailRenderer.info.memory.geometries') == 0
