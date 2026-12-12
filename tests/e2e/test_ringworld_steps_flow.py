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

from browser_helpers import open_library_shape, ring_step, show_flat_world_card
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


@pytest.mark.viewports('desktop')
def test_ring_au_and_advanced_inputs_reach_candidates_and_build(atlas_page, atlas_server):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=scale]').select_option(label='1 AU ring')
    expect(dialog.get_by_label('Mapped belt length (km)')).to_have_value('40000')
    expect(dialog.locator('.ring-stage-reading')).to_contain_text('Mapped stretch 40,000 km')
    expect(dialog.locator('.ring-stage-reading')).to_contain_text('physical circumference 940,000,000 km')
    dialog.locator('[name=controls]').select_option('advanced')
    expect(dialog.get_by_role('spinbutton', name='Physical radius (km)', exact=True)).to_have_value('149597870.7')

    ring_step(dialog, 'light')
    expect(dialog.locator('[name=atmospheric_greenhouse_c]')).to_have_value('0')
    light_readout = dialog.locator('fieldset[data-step=light] .field-note[data-warning]')
    expect(light_readout).not_to_contain_text('Greenhouse offset')
    dialog.locator('[name=atmospheric_greenhouse_c]').fill('12.5')
    expect(light_readout).to_contain_text('Greenhouse offset +12.5 °C')

    ring_step(dialog, 'terrain')
    trench = dialog.get_by_label('Ocean trench relief (m)')
    trench.fill('14000')
    catchment = dialog.get_by_label('River catchment size (km²)')
    catchment.fill('25000')
    page.locator('html').evaluate("(node) => node.setAttribute('data-unit-system', 'imperial')")
    imperial = dialog.get_by_label('River catchment size (mi²)')
    expect(imperial).to_be_visible()
    assert float(imperial.input_value()) == pytest.approx(25000 * 0.386102158542446)
    imperial.fill('8000')

    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('761')
    with page.expect_response(lambda r: r.url.endswith('/api/ringworld/candidate')) as preview:
        dialog.get_by_role('button', name='Find candidates').click()
    assert preview.value.ok
    expect(dialog.locator('.ringworld-cards article')).to_have_count(3, timeout=30_000)
    preview_settings = preview.value.request.post_data_json['settings']
    assert preview_settings['ring_radius_km'] == 149597870.7
    assert preview_settings['ring_spin_hours'] == 0
    assert preview_settings['flat_width_km'] == 40000
    assert preview_settings['trench_depth_m'] == -14000
    assert preview_settings['river_threshold_km2'] == pytest.approx(8000 / 0.386102158542446)
    assert preview_settings['atmospheric_greenhouse_c'] == 12.5

    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_globe]').select_option(atlas_server.world_dir.name)
    expect(trench).to_be_disabled()
    expect(trench).to_be_hidden()
    dialog.locator('[name=ring_globe]').select_option('')
    expect(trench).to_have_value('14000')
    ring_step(dialog, 'build')
    expect(dialog.locator('.ring-summary')).to_contain_text('physical circumference')
    dialog.locator('[name=name]').fill('One AU Test Ring')
    dialog.locator('[name=civilisation]').select_option('none')
    with page.expect_response(lambda r: r.url.endswith('/api/flat-world/build')) as built:
        dialog.get_by_role('button', name='Build ringworld').click()
    assert built.value.ok, built.value.text()
    assert built.value.request.post_data_json['settings'] == {**preview_settings, 'civilisation': 'none'}
    world_dir = atlas_server.world_dir.parent / built.value.json()['world_id']
    try:
        open_world = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        open_world.wait_for(timeout=180_000)
        config = json.loads((world_dir / 'world_config.json').read_text())
        for key, value in preview_settings.items():
            if key != 'civilisation':
                assert config[key] == value, key
        open_world.click()
        show_flat_world_card(page)
        facts = page.locator('#flat-world-card-facts')
        for label in ('Mapped stretch', 'Physical circumference', 'Ocean trench relief',
                      'River catchment size', 'Greenhouse temperature offset'):
            expect(facts.get_by_text(label, exact=True)).to_be_visible()
        expect(facts).to_contain_text('Across the mapped stretch in')
    finally:
        atlas_page.leave()
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir)


@pytest.mark.viewports('desktop')
@pytest.mark.parametrize(('from_globe', 'holder', 'edge', 'wear'), [
    (False, 'terraces', 'shelves', 'weathered'),
    (True, 'dome', 'spillways', 'ancient'),
    (True, 'field', 'natural', 'none'),
])
def test_every_saved_ring_setting_round_trips_through_the_variant(
        atlas_page, atlas_server, tmp_path, from_globe, holder, edge, wear):
    from studio_routes.flat_worlds import generate_body
    from world import ringworld
    from world.composition import compose
    from world.config import PlanetConfig, write_world_config
    from world.flat_library import library_card, record

    bends = [7.125, 0, -2, 0, 1, 0] if holder == 'dome' else []
    authored = dict(
        flat_width_km=40000, flat_height_km=7000, gravity=8.8, ring_rim_height_m=12003.41,
        ring_rim_sea_percent=5.1, ring_daylight=0.3141592, day_length_hours=37.1234,
        stellar_irradiance_wm2=1212.3456, target_land_fraction=.42,
        ring_spin_hours=12.34567891234567 if from_globe else 0.0,
        ring_radius_km=0.0 if from_globe else 149597870.7,
        ring_inclination_deg=37, ring_node_deg=-61, ring_globe_phase_deg=17,
        ring_lamp_offset_deg=-13, ring_lamp_swing_deg=27, ring_physics_note='Gravity from the floor',
        ring_globe=atlas_server.world_dir.name if from_globe else '',
        ring_pattern_strength=.66, craton_warp=.27, max_orogeny_m=7200.5, flat_wind_turn_deg=-89,
        flat_spin_gradient=.72, flat_sun_height_km=3320, flat_sun_reach=1.4, flat_season_swing=.39,
        trench_depth_m=-12500.5, river_threshold_km2=10001.2345678912,
        atmospheric_greenhouse_c=-13.123456, global_mean_precip_mm=777.7, year_length_days=263.24,
        dry_line_scale=1.24, coastal_erosion=1.23, ring_landform='engineered',
        ring_light_source='orbital' if from_globe else 'central', ring_air_holder=holder,
        ring_edge_treatment=edge, ring_wall_wear=wear, ring_keel_thickness_km=1.25,
        ring_globe_mode='great_circle' if bends else 'full_wrap', ring_path_offsets=bends,
        ring_globe_land_mode='adjusted', ring_globe_biomes=from_globe,
        rotation_direction='retrograde',
        generated_lore='none', civilisation='authored', realm_source='authored', ring_sectors=7,
        ring_screens=8, generated_languages=False, ring_spill_mountains=not from_globe,
        ring_transit_kmh=3600.5, fantasy_enabled=False,
    )
    # The compact config stores the biome choice together with the coast mode.
    assert authored.keys() == set(ringworld.WORKSHOP_FIELDS) | {'ring_globe_biomes'}
    cfg = PlanetConfig(seed=17491, width=720, **ringworld.settings(authored))
    saved = write_world_config(tmp_path, cfg)
    (tmp_path / 'flat_world.json').write_text(json.dumps({
        'seed': cfg.seed, 'edge': 'ring', 'outline': 'rectangle', 'ringworld': ringworld.properties(cfg),
    }))
    card = record(str(tmp_path))
    assert card['ringworld']['keel_thickness_km'] == 1.25
    assert card['ringworld']['mapped_length_km'] == 40000
    if not from_globe:
        assert card['ringworld']['physical_circumference_km'] == pytest.approx(939951143.167)
        assert library_card(str(tmp_path))['mapped_stretch'] is True
    recipe = card['workshop']
    # Neutral choices are deliberately absent from a saved config and payload.
    omitted = {'ring_edge_treatment', 'ring_wall_wear'} if holder == 'field' else set()
    if not bends:
        omitted.add('ring_path_offsets')
    assert omitted.isdisjoint(saved)
    expected = {key: saved[key] for key in set(ringworld.WORKSHOP_FIELDS) - omitted}
    if from_globe:
        assert saved['ring_globe_land_mode'] == 'adjusted_biomes'
        expected.update(ring_globe_land_mode='adjusted', ring_globe_biomes=True)
    assert recipe['settings'] == expected
    page = atlas_page.page
    page.locator('html').evaluate("(node) => node.setAttribute('data-unit-system', 'imperial')")
    page.evaluate('(recipe) => window.AtlasRingworldCreate.open(recipe)', recipe)
    dialog = page.locator('#ringworld-variant-dialog')
    expect(dialog.locator('[name=physics]')).to_have_value('override')
    expect(dialog.locator('[name=ring_keel_thickness_km]')).to_have_value('1.25')
    page.evaluate('''() => {
      const real = window.fetch;
      window.fetch = async (url, init) => {
        if (!String(url).endsWith('/api/flat-world/build')) return real(url, init);
        window.__variantBuild = JSON.parse(init.body);
        return Response.json({error: 'Checked, not built.'}, {status: 400});
      };
    }''')

    def build_payload():
        ring_step(dialog, 'build')
        page.evaluate('window.__variantBuild = null')
        dialog.get_by_role('button', name='Build ringworld').click()
        page.wait_for_function('window.__variantBuild')
        return page.evaluate('window.__variantBuild')

    ring_step(dialog, 'terrain')
    biome_source = dialog.locator('[name=ring_globe_biomes]')
    expect(biome_source).to_have_value('yes' if from_globe else 'no')
    body = build_payload()
    assert body['settings'] == expected
    request = generate_body(body)
    assert request['seed'] == 17491 and request['tier'] == 'quick'
    assert request['overrides'] == ringworld.settings(authored)
    built = compose(None, None, request['overrides'], preset=request['preset'])['config']
    assert all(getattr(built, key) == getattr(cfg, key) for key in ringworld.WORKSHOP_FIELDS)

    if from_globe:
        # Editing an inherited variant must clear the saved opt-in in the merged payload.
        ring_step(dialog, 'terrain')
        biome_source.select_option('no')
        expected.pop('ring_globe_biomes')
        climate_body = build_payload()
        assert climate_body['settings'] == expected
        assert generate_body(climate_body)['overrides']['ring_globe_land_mode'] == 'adjusted'
        ring_step(dialog, 'terrain')
        biome_source.select_option('yes')
        dialog.locator('[name=ring_globe]').select_option('')
        procedural = build_payload()
        assert 'ring_path_offsets' not in procedural['settings']
        assert 'ring_globe_biomes' not in procedural['settings']
        assert generate_body(procedural)['overrides']['ring_globe'] == ''

    if holder != 'field':
        ring_step(dialog, 'terrain')
        dialog.locator('[name=ring_edge_treatment]').select_option('natural')
        ring_step(dialog, 'size')
        if holder == 'terraces':
            dialog.locator('[name=ring_wall_wear]').select_option('none')
        else:
            dialog.locator('[name=ring_air_holder]').select_option('field')
        dialog.locator('[name=ring_keel_thickness_km]').fill('0')
        reset = build_payload()
        cleared = {'ring_edge_treatment', 'ring_wall_wear', 'ring_keel_thickness_km'}
        assert cleared.isdisjoint(reset['settings'])
        assert cleared.isdisjoint(generate_body(reset)['overrides'])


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
    # The step Back lives in the form; the app-wide Back (#app-back) also
    # rides over open dialogs, so scope to the form.
    back = form.get_by_role('button', name='Back', exact=True)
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
    # The same canvas switches to the rim wedge only when requested.
    ring_step(dialog, 'size')
    dialog.locator('[name=controls]').select_option('advanced')
    keel = dialog.locator('[name=ring_keel_thickness_km]')
    expect(keel).to_have_value('0')
    expect(stage.locator('.ring-layer-key')).not_to_contain_text('Keel')
    keel.fill('1.25')
    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_edge_treatment]').select_option('shelves')
    legend = stage.locator('.ring-layer-key')
    expect(legend).to_contain_text('Keel 1.25 km thick')
    expect(legend).to_contain_text('Shelf 160 km wide, 60 m deep')
    expect(legend).to_contain_text('Air thins by half every 5.846 km')
    expect(legend).to_contain_text('Terrain 60 m deep below the floor')
    # The keel's mass is part of the floor's hoop reading, not a footnote.
    expect(stage.locator('.ringworld-engineering')).to_contain_text(
        'The 1.25 km keel adds 125% to the hoop load the floor carries.')
    cutaway = stage.get_by_role('button', name='3D cutaway', exact=True)
    expect(cutaway).to_have_attribute('aria-pressed', 'false')
    before_cutaway = _draws(page)
    cutaway.click()
    expect(stage).to_have_attribute('data-view', 'cutaway')
    expect(cutaway).to_have_attribute('aria-pressed', 'true')
    expect(canvas).to_have_attribute('aria-describedby', legend.get_attribute('id'))
    wedge = _draws(page)
    assert wedge > before_cutaway
    page.wait_for_timeout(250)
    assert _draws(page) == wedge
    cutaway.click()
    expect(stage).to_have_attribute('data-view', 'band')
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
        expect(stage.get_by_role('button', name='3D cutaway', include_hidden=True)).to_be_hidden()
        expect(stage.locator('svg.ring-section-svg')).to_be_visible()
        expect(stage.locator('.ring-section-inset')).to_be_visible()
        expect(stage.locator('.ring-stage-reason')).to_be_visible()
        dialog.locator('[data-panel-close]').click()
        page.evaluate("() => { delete window.pywebview; }")


@pytest.mark.parametrize('graphics', ['safe', 'motion'])
@pytest.mark.viewports('desktop', reason='compare the picker strip and the server candidate under each static graphics setting')
def test_globe_strip_follows_the_picker_and_matches_the_candidate(atlas_page, atlas_server, graphics):
    page = atlas_page.page
    if graphics == 'safe':
        page.add_init_script(HARDWARE)
        atlas_page.reload()
        page.evaluate("window.pywebview = {api: {graphics_settings: async () => ({ok: true, supported: true, safe: true})}}")
    else:
        page.emulate_media(reduced_motion='reduce')
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    expect(dialog.locator('.ring-stage')).to_have_attribute('data-reason', graphics)
    ring_step(dialog, 'terrain')
    source = dialog.locator('[name=ring_globe]')
    strip = dialog.locator('.ring-globe-strip img')
    expect(strip).to_be_hidden()
    source.select_option(atlas_server.world_dir.name)
    expect(strip).to_be_visible(timeout=60_000)
    assert strip.evaluate('image => image.complete && image.naturalWidth > 0')
    first = strip.get_attribute('src')
    picker = dialog.locator('.ring-picker-canvas')
    box = picker.bounding_box()
    picker.click(position={'x': box['width'] * .35, 'y': box['height'] * .3})
    expect(strip).not_to_have_attribute('src', first, timeout=60_000)
    great_circle = strip.get_attribute('src')
    dialog.locator('[name=ring_globe_mode]').select_option('full_wrap')
    expect(strip).not_to_have_attribute('src', great_circle, timeout=60_000)
    wrapped = strip.get_attribute('src')
    picker.click(position={'x': box['width'] * .5, 'y': box['height'] * .5})
    expect(strip).not_to_have_attribute('src', wrapped, timeout=60_000)
    with page.expect_response(lambda response: '/api/ringworld/candidate' in response.url
                              and json.loads(response.request.post_data)['settings'].get('ring_globe_biomes') is True) as preview:
        dialog.locator('[name=ring_globe_biomes]').select_option('yes')
    assert preview.value.ok, preview.value.text()
    expected = preview.value.json()['image']
    expect(strip).to_have_attribute('src', expected)
    # With a blank seed, the first random candidate also uses the preview's rim noise.
    ring_step(dialog, 'candidates')
    with page.expect_response(lambda response: '/api/ringworld/candidate' in response.url) as candidate:
        dialog.get_by_role('button', name='Find candidates', exact=True).click()
    assert candidate.value.ok, candidate.value.text()
    assert candidate.value.json()['seed'] == preview.value.json()['seed']
    assert candidate.value.json()['image'] == expected
    expect(dialog.locator('.ringworld-cards article')).to_have_count(3, timeout=120_000)
    ring_step(dialog, 'terrain')
    source.select_option('')
    expect(strip).to_be_hidden()
    expect(dialog.locator('[name=ring_globe_biomes]')).to_be_hidden()


@pytest.mark.viewports('desktop', reason='real builds and their saved variants')
@pytest.mark.parametrize(('holder', 'edge', 'age', 'crest'), [
    ('terraces', 'shelves', 'weathered', 9000), ('dome', 'spillways', 'ancient', 7000),
])
def test_authored_rims_build_and_reopen(atlas_page, holder, edge, age, crest):
    from browser_helpers import show_flat_world_card
    from conftest import _remove_fixture_tree

    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    form = page.locator('#ringworld-dialog')
    form.locator('[name=ring_air_holder]').select_option(holder)
    form.locator('[name=ring_wall_wear]').select_option(age)
    form.locator('[name=ring_rim_height_m]').fill('10000')
    form.locator('[name=controls]').select_option('advanced')
    form.locator('[name=ring_keel_thickness_km]').fill('1.25')
    section = form.locator('svg.ring-section-svg')
    assert f'rim walls {crest // 1000} km' in section.get_attribute('aria-label')
    if holder == 'terraces':
        expect(section.locator(':scope > path.ring-layer-wall')).to_have_count(2)
    else:
        expect(form.locator('.ringworld-engineering')).to_contain_text('holds all the air')
        expect(section.locator('path.ring-section-field')).to_have_count(1)
    ring_step(form, 'terrain')
    shoreline = form.locator('[name=ring_edge_treatment]')
    shoreline.select_option(edge)
    expect(form.locator('.ring-section figcaption')).to_contain_text(shoreline.locator('option:checked').inner_text())
    ring_step(form, 'candidates')
    form.locator('[name=seed]').fill('761')
    ring_step(form, 'build')
    form.locator('[name=name]').fill(f'Rim test {holder}')
    with page.expect_response(lambda r: r.url.endswith('/api/flat-world/build')) as started:
        form.get_by_role('button', name='Build ringworld', exact=True).click()
    assert started.value.ok, started.value.text()
    world_dir = atlas_page.server.world_dir.parent / started.value.json()['world_id']
    try:
        open_world = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        open_world.wait_for(timeout=300_000)
        open_world.click()
        show_flat_world_card(page)
        saved = json.loads((world_dir / 'world_config.json').read_text())
        expected = {'ring_edge_treatment': edge, 'ring_air_holder': holder, 'ring_wall_wear': age,
                    'ring_keel_thickness_km': 1.25}
        assert {key: saved[key] for key in expected} == expected
        ring = json.loads((world_dir / 'flat_world.json').read_text())['ringworld']
        assert ring['rim_height_m'] == crest and ring['keel_thickness_km'] == 1.25
        expect(page.locator('#flat-world-card-facts')).to_contain_text('Keel thickness (km)')
        page.locator('#ringworld-new-from-settings').click()
        variant = page.locator('#ringworld-variant-dialog')
        for key, value in expected.items():
            expect(variant.locator(f'[name={key}]')).to_have_value(str(value))
        expect(variant.locator('[name=ring_rim_height_m]')).to_have_value('10000')
        variant.get_by_role('button', name='Close Ringworld workshop').click()
    finally:
        atlas_page.leave()
        if (world_dir / 'world_config.json').is_file():
            _remove_fixture_tree(world_dir)
