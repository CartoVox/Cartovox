"""The stepped ringworld workshop (web/ringworld-create.js, RD13 item 4):
Size & air, Light, Terrain, Candidates and Build beside the ring itself
(web/ringworld-stage.js).

One ring is built end to end through the steps from a saved globe wrapped
whole onto the belt, its seam placed by a click on the small globe. Every
step keeps what was typed, Next checks the step's own fields, and the build
sends the keys the one-page form sent (the defaults' set is pinned below,
from that form).

The stage: the 3D band, drawn only when something it shows changes, wears
the server's candidate relief once there is one; it gives way to the
true-scale cross-section alone under reduced motion, Safe graphics, no
WebGL 2 or a software renderer (headless Chromium is one, so the 3D journey
names its SwiftShader device a hardware one to reach that path)."""
import json
import shutil

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

#: What the one-page form sent for a ring built with every default
#: (captured from origin/main's form before the steps replaced it).
DEFAULT_KEYS = {
    'civilisation', 'craton_warp', 'day_length_hours', 'flat_height_km', 'flat_width_km', 'flat_wind_turn_deg',
    'generated_languages', 'generated_lore', 'gravity', 'max_orogeny_m', 'realm_source', 'ring_air_holder',
    'ring_daylight', 'ring_globe', 'ring_lamp_offset_deg', 'ring_lamp_swing_deg', 'ring_landform',
    'ring_light_source', 'ring_physics_note', 'ring_rim_height_m', 'ring_rim_sea_percent', 'ring_screens',
    'ring_spill_mountains', 'ring_transit_kmh', 'rotation_direction', 'stellar_irradiance_wm2',
    'target_land_fraction'}
#: A globe as the source turns off the landform, the land share and the
#: generated relief's two shapes, and sends the globe's own three.
WRAPPED_KEYS = (DEFAULT_KEYS - {'ring_landform', 'target_land_fraction', 'craton_warp', 'max_orogeny_m'}) | {
    'ring_globe_mode', 'ring_globe_phase_deg', 'ring_globe_land_mode'}

#: Report a hardware renderer, so a SwiftShader browser reaches the 3D band.
HARDWARE = """
(() => {
  const real = WebGL2RenderingContext.prototype.getParameter;
  WebGL2RenderingContext.prototype.getParameter = function (key) {
    const value = real.call(this, key);
    return typeof value === 'string' && /SwiftShader/i.test(value) ? 'ANGLE (Test GPU)' : value;
  };
})();
"""


def _current(dialog):
    return dialog.locator('.ring-steps-bar [data-step-state="current"]').get_attribute('data-ring-step')


def _draws(page):
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    return int(page.locator('#ringworld-dialog .ring-stage-canvas').get_attribute('data-draws'))


@pytest.mark.viewports('desktop', 'laptop', 'compact')
def test_every_ring_step_explains_controls_without_hover(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=controls]').select_option('advanced')
    for step in ('size', 'light', 'terrain', 'candidates', 'build'):
        ring_step(dialog, step)
        if step == 'candidates':
            dialog.locator('.ringworld-filters summary').click()
        controls = dialog.locator('label > [aria-description]:visible')
        assert controls.count(), step
        for control in controls.all():
            hint = control.locator('..').locator('.planar-hint')
            expect(hint).to_be_visible()
            description = control.get_attribute('aria-description')
            assert description and description != 'undefined'
            expect(hint).to_have_text(description)
        assert dialog.evaluate('node => node.scrollWidth <= node.clientWidth + 1'), step
        rows = scan(page, '.planar-hint')
        assert not rows, format_rows(rows)


@pytest.mark.viewports('desktop', reason='one ring build; the compact layout is checked by the ring journey')
def test_a_ring_is_built_through_the_steps(atlas_page, atlas_server):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    form = dialog.locator('form')
    back = dialog.get_by_role('button', name='Back', exact=True)
    steps = dialog.locator('.ring-steps-bar li')
    expect(steps).to_have_count(5)
    assert _current(dialog) == 'size'
    expect(back).to_be_hidden()
    expect(dialog.get_by_role('button', name='Next: Light →')).to_be_visible()
    # Headless Chromium draws in software, so the stage is the section alone
    # and says why.
    stage = dialog.locator('.ring-stage')
    expect(stage).to_have_attribute('data-mode', 'section')
    expect(stage).to_have_attribute('data-reason', 'software')
    expect(stage.locator('.ring-stage-reason')).to_contain_text('without a graphics processor')
    section = stage.locator('svg.ring-section-svg')
    assert 'rim walls 50 km' in section.get_attribute('aria-label')
    rows = scan(page)
    assert not rows, format_rows(rows)

    # The one-page form's keys, for a ring built with every default. The
    # request is read and answered in the page, so nothing is built.
    page.evaluate('''() => {
      const real = window.fetch;
      window.fetch = async (url, init) => {
        if (!String(url).endsWith('/api/flat-world/build')) return real(url, init);
        window.fetch = real;
        window.__ringBuildBody = JSON.parse(init.body);
        return new Response(JSON.stringify({error: 'Checked, not built.'}),
          {status: 400, headers: {'Content-Type': 'application/json'}});
      };
    }''')
    ring_step(dialog, 'build')
    dialog.get_by_role('button', name='Build ringworld', exact=True).click()
    expect(dialog.locator('.ring-steps-status')).to_have_text('Checked, not built.')
    assert set(page.evaluate('() => Object.keys(window.__ringBuildBody.settings)')) == DEFAULT_KEYS
    ring_step(dialog, 'size')

    # Size & air: the section follows the walls, to scale.
    rim = form.locator('[name=ring_rim_height_m]')
    rim.fill('4000')
    expect(section).to_have_attribute('aria-label', 'Cross-section to scale: floor 2,000 km, rim walls 4 km, '
                                      'spin axis 1,910 km above the floor')
    rim.fill('50000')
    # Next checks this step's own fields; going back keeps what was typed.
    width = form.locator('[name=flat_height_km]')
    width.fill('9000')
    dialog.get_by_role('button', name='Next: Light →').click()
    assert _current(dialog) == 'size'
    expect(width).to_be_focused()
    width.fill('1500')
    rim.press('Enter')
    assert _current(dialog) == 'light'
    expect(back).to_be_visible()
    form.locator('[name=ring_daylight]').select_option('custom')
    form.locator('[name=custom_daylight]').fill('0.4')
    back.click()
    assert _current(dialog) == 'size'
    expect(width).to_have_value('1500')
    ring_step(dialog, 'light')
    expect(form.locator('[name=custom_daylight]')).to_have_value('0.4')
    rows = scan(page)
    assert not rows, format_rows(rows)

    # Terrain: a saved globe; two points on the small globe pick the line.
    ring_step(dialog, 'terrain')
    form.locator('[name=ring_globe]').select_option(atlas_server.world_dir.name)
    picker = dialog.locator('.ring-picker-canvas')
    expect(picker).to_be_visible()
    page.wait_for_function("() => Number(document.querySelector('#ringworld-dialog .ring-picker-canvas').dataset.draws) > 0")
    box = picker.bounding_box()
    centre = (box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.click(centre[0] - box['width'] * 0.25, centre[1] + box['height'] * 0.1)
    page.mouse.click(centre[0] + box['width'] * 0.2, centre[1] - box['height'] * 0.3)
    inclination = float(form.locator('[name=ring_inclination_deg]').input_value())
    node = float(form.locator('[name=ring_node_deg]').input_value())
    assert 0 < inclination < 180 and -180 <= node <= 180
    expect(dialog.locator('.ring-picker-reading')).to_contain_text('The belt runs from A')
    # The whole globe: a click sets the seam, here the globe's middle, so the
    # seam falls on longitude 0 (phase -180 puts the map's edge there).
    form.locator('[name=ring_globe_mode]').select_option('full_wrap')
    expect(form.locator('[name=ring_inclination_deg]')).to_be_hidden()
    expect(dialog.get_by_role('button', name='Place point A')).to_be_hidden()
    expect(dialog.locator('.field-note', has_text='Stretched to fit')).to_be_visible()
    page.mouse.click(*centre)
    expect(form.locator('[name=ring_globe_phase_deg]')).to_have_value('-180')
    expect(dialog.locator('.ring-picker-reading')).to_contain_text('Seam at 0° longitude')
    rows = scan(page)
    assert not rows, format_rows(rows)

    # Candidates: the planar workshop's own search, on its own step.
    ring_step(dialog, 'candidates')
    form.locator('[name=seed]').fill('761')
    form.locator('[name=detail]').select_option('sketch')
    with page.expect_response(lambda response: '/api/ringworld/candidate' in response.url) as first:
        dialog.get_by_role('button', name='Find candidates', exact=True).click()
    assert first.value.ok, first.value.text()
    cards = dialog.locator('.ringworld-cards article')
    expect(cards).to_have_count(3, timeout=180_000)
    cards.filter(has_text='Seed 762').get_by_role('button', name='Select', exact=True).click()
    expect(dialog.locator('.ringworld-footer output')).to_contain_text('762')

    # Build: what each step chose, a way back to each, and the build itself.
    ring_step(dialog, 'build')
    summary = dialog.locator('.ring-summary')
    expect(summary.locator('dt')).to_have_text(['Size & air', 'Light', 'Terrain', 'Candidates'])
    expect(summary).to_contain_text('The whole globe, stretched onto the belt')
    expect(summary).to_contain_text('Selected seed 762')
    summary.get_by_role('button', name='Change Light').click()
    assert _current(dialog) == 'light'
    ring_step(dialog, 'build')
    form.locator('[name=name]').fill('Stepped Ring')
    form.locator('[name=civilisation]').select_option('none')
    rows = scan(page)
    assert not rows, format_rows(rows)
    with page.expect_response(lambda response: response.url.endswith('/api/flat-world/build')) as started:
        dialog.get_by_role('button', name='Build ringworld', exact=True).click()
    assert started.value.ok, started.value.text()
    body = json.loads(started.value.request.post_data)
    assert set(body['settings']) == WRAPPED_KEYS
    world_dir = atlas_server.world_dir.parent / started.value.json()['world_id']
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300_000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert (cfg['seed'], cfg['ring_globe'], cfg['ring_globe_mode'], cfg['ring_globe_phase_deg'],
                cfg['flat_height_km'], cfg['ring_daylight']) == (
            762, atlas_server.world_dir.name, 'full_wrap', -180.0, 1500, 0.4)
        assert (world_dir / 'ring-globe-source.npz').is_file()
    finally:
        atlas_page.leave()
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir)


@pytest.mark.viewports('desktop', reason='a WebGL view; the layout is not the point')
def test_the_ring_turns_in_3d_draws_only_on_change_and_steps_aside(atlas_page):
    page = atlas_page.page
    page.add_init_script(HARDWARE)
    atlas_page.reload()
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    stage = dialog.locator('.ring-stage')
    canvas = stage.locator('.ring-stage-canvas')
    expect(stage).to_have_attribute('data-mode', '3d')
    expect(canvas).to_be_visible()
    expect(stage.locator('.ring-stage-reason')).to_be_hidden()
    # The section stays beside the band, drawn to the same numbers.
    expect(stage.locator('svg.ring-section-svg')).to_be_visible()
    settled = _draws(page)
    assert settled >= 1
    page.wait_for_timeout(600)
    assert _draws(page) == settled, 'the band redrew with nothing changed'
    # A change it shows draws it again (a reading that grows a line can
    # resize it too); one it does not show, or a new step, draws nothing.
    dialog.locator('[name=ring_rim_height_m]').fill('20000')
    walls = _draws(page)
    assert walls > settled
    ring_step(dialog, 'light')
    ring_step(dialog, 'terrain')
    assert _draws(page) == walls
    ring_step(dialog, 'light')
    dialog.locator('[name=ring_screens]').fill('3')
    lit = _draws(page)
    assert lit > walls
    dialog.locator('[name=day_length_hours]').fill('30')
    assert _draws(page) == lit
    # A drag turns it, a frame a move at most, and stops with the pointer.
    box = canvas.bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.down()
    for step in range(1, 6):
        page.mouse.move(box['x'] + box['width'] / 2 + step * 12, box['y'] + box['height'] / 2)
    page.mouse.up()
    turned = _draws(page)
    assert lit < turned <= lit + 5
    page.wait_for_timeout(400)
    assert _draws(page) == turned
    canvas.focus()
    canvas.press('ArrowLeft')
    assert _draws(page) == turned + 1
    # The first candidate's relief is wrapped round the band.
    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('701')
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    expect(dialog.locator('.ringworld-cards article')).to_have_count(3, timeout=180_000)
    expect(canvas).to_have_attribute('aria-label', 'The ring in 3D, wrapped in the candidate’s terrain. '
                                     'Drag or use the arrow keys to turn it.')
    expect(stage.locator('.ring-stage-view figcaption')).to_have_text('The ring with the chosen candidate’s terrain')
    assert _draws(page) > turned + 1
    dialog.locator('[data-panel-close]').click()

    # Each reason to step aside leaves the section alone and says so.
    for reason, setup in (
            ('safe', "window.pywebview = {api: {graphics_settings: async () => ({ok: true, supported: true, safe: true})}}"),
            ('webgl', """(() => { const real = HTMLCanvasElement.prototype.getContext;
              HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
                return kind === 'webgl2' ? null : real.call(this, kind, ...rest); }; })()"""),
            ('motion', None)):
        page.evaluate("() => document.getElementById('ringworld-dialog')?.remove()")
        if setup:
            page.evaluate(setup)
        else:
            page.emulate_media(reduced_motion='reduce')
        page.evaluate('() => AtlasRingworldCreate.open()')
        expect(stage).to_have_attribute('data-reason', reason)
        expect(stage).to_have_attribute('data-mode', 'section')
        expect(canvas).to_be_hidden()
        expect(stage.locator('svg.ring-section-svg')).to_be_visible()
        expect(stage.locator('.ring-stage-reason')).to_be_visible()
        dialog.locator('[data-panel-close]').click()
        page.evaluate("() => { delete window.pywebview; }")
