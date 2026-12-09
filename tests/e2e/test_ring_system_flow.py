"""Ring systems (K11 Phase 1): Create-a-system in the stepped Ringworld
workshop (presets, per-ring settings, shared star, costed-jobs estimate),
build one system folder with per-ring sheets, Library card, and switch
between rings on the World map with zero clipped text."""
import json
import re
import shutil

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step, show_flat_world_card
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop')
def test_create_ring_system_build_and_switch_rings(atlas_page, atlas_server):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')

    # Single-ring mode stays the default and hides all system-only controls.
    expect(dialog.locator('[name=ring_arrangement]')).to_have_value('single')
    expect(dialog.locator('.ring-system-bar')).to_be_hidden()
    expect(dialog.locator('.ring-system-overview')).to_be_hidden()

    # Switch to Ring system mode and verify all three built-in presets.
    dialog.locator('[name=ring_arrangement]').select_option('system')
    expect(dialog.locator('.ring-system-bar')).to_be_visible()
    expect(dialog.locator('.ring-system-overview')).to_be_visible()
    expect(dialog.locator('.ring-system-tab')).to_have_count(3)

    dialog.locator('[name=system_preset]').select_option('crossed')
    expect(dialog.locator('.ring-system-tab')).to_have_count(5)
    expect(dialog.locator('[name=system_ring_count]')).to_have_value('5')

    dialog.locator('[name=system_preset]').select_option('roles')
    expect(dialog.locator('.ring-system-tab')).to_have_count(4)
    role_tabs_text = dialog.locator('.ring-system-tabs').inner_text()
    for role_word in ('Primary', 'Inner', 'Middle', 'Outer'):
        assert role_word in role_tabs_text

    # Configure a 2-ring system with distinct names, sizes, tilts and terrain.
    dialog.locator('[name=system_preset]').select_option('coplanar')
    dialog.locator('[name=system_ring_count]').select_option('2')
    expect(dialog.locator('.ring-system-tab')).to_have_count(2)

    # Ring 1
    dialog.locator('.ring-system-tab').nth(0).click()
    dialog.locator('[name=ring_member_name]').fill('Solaris Inner')
    dialog.locator('[name=ring_member_role]').select_option('primary')
    dialog.locator('[name=flat_width_km]').fill('12000')
    dialog.locator('[name=flat_height_km]').fill('1500')
    dialog.locator('[name=ring_plane_tilt_deg]').fill('0')
    # Each ring keeps its own keel; the section is the active ring's.
    dialog.locator('[name=controls]').select_option('advanced')
    dialog.locator('[name=ring_keel_thickness_km]').fill('0.5')
    expect(dialog.locator('.ring-layer-key')).to_contain_text('Keel 500 m thick')
    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_landform]').select_option('spine')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=detail]').select_option('sketch')
    dialog.locator('[name=seed]').fill('101')
    # Owner 9 Dec: a ring's candidates and its choice survive a visit to another ring.
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    cards = dialog.locator('.ringworld-cards article')
    expect(cards).to_have_count(3, timeout=180_000)
    cards.nth(1).get_by_role('button', name='Select').click()
    expect(cards.nth(1)).to_have_attribute('data-selected', 'true')
    picked = cards.nth(1).get_by_role('button', name='Selected').get_attribute('data-control')
    dialog.locator('.ring-system-tab').nth(1).click()
    expect(cards).to_have_count(0)
    dialog.locator('.ring-system-tab').nth(0).click()
    expect(cards).to_have_count(3)
    expect(dialog.locator(f'[data-control="{picked}"]')).to_have_attribute('aria-pressed', 'true')

    # Ring 2
    ring_step(dialog, 'size')
    dialog.locator('.ring-system-tab').nth(1).click()
    dialog.locator('[name=ring_member_name]').fill('Aurelia Outer')
    dialog.locator('[name=ring_member_role]').select_option('outer')
    dialog.locator('[name=flat_width_km]').fill('20000')
    dialog.locator('[name=flat_height_km]').fill('2400')
    dialog.locator('[name=ring_plane_tilt_deg]').fill('24')
    dialog.locator('[name=ring_keel_thickness_km]').fill('2')
    expect(dialog.locator('.ring-layer-key')).to_contain_text('Keel 2 km thick')
    dialog.locator('.ring-system-tab').nth(0).click()
    expect(dialog.locator('.ring-layer-key')).to_contain_text('Keel 500 m thick')
    dialog.locator('.ring-system-tab').nth(1).click()
    expect(dialog.locator('.ring-layer-key')).to_contain_text('Keel 2 km thick')
    ring_step(dialog, 'light')
    expect(dialog.locator('fieldset[data-step=light]').first).to_contain_text('share this star')
    ring_step(dialog, 'terrain')
    dialog.locator('[name=ring_landform]').select_option('archipelago')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=detail]').select_option('sketch')
    dialog.locator('[name=seed]').fill('202')
    expect(dialog.get_by_role('button', name='Use this detail for every ring')).to_be_visible()

    clipped_size = scan(page)
    assert not clipped_size, format_rows(clipped_size)

    # Build step: name the system, verify live costed-jobs estimate & summary.
    ring_step(dialog, 'build')
    expect(dialog.locator('.ring-summary')).to_contain_text('Solaris Inner')
    expect(dialog.locator('.ring-summary')).to_contain_text('Aurelia Outer')
    cost_note = dialog.locator('.ring-system-cost')
    expect(cost_note).to_be_visible()
    expect(cost_note).not_to_contain_text('Estimating', timeout=15_000)
    expect(cost_note).not_to_be_empty()
    dialog.locator('[name=name]').fill('Solaris System')

    clipped_build = scan(page)
    assert not clipped_build, format_rows(clipped_build)

    with page.expect_response(lambda r: r.url.endswith('/api/flat-world/build') and r.request.method == 'POST') as built:
        dialog.get_by_role('button', name='Build ring system').click()
    assert built.value.ok, built.value.text()
    sent = built.value.request.post_data_json
    assert sent['kind'] == 'ring_system'
    assert sent['name'] == 'Solaris System'
    assert sent['shared_story'] is False
    assert [r['name'] for r in sent['rings']] == ['Solaris Inner', 'Aurelia Outer']
    assert [r['plane']['tilt_deg'] for r in sent['rings']] == [0, 24]
    # Ring 1 builds the candidate chosen for it; ring 2 its typed seed.
    assert [r['seed'] for r in sent['rings']] == [int(picked.removeprefix('select')), 202]
    assert [r['settings']['ring_keel_thickness_km'] for r in sent['rings']] == [0.5, 2.0]

    world_id = built.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        open_world = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        open_world.wait_for(timeout=180_000)

        # Verify chosen on-disk layout: one world folder, ring_system.json, per-ring sheets, no root .npz copies.
        assert (world_dir / 'ring_system.json').is_file()
        assert (world_dir / 'rings' / 'ring-1' / 'flat_world.json').is_file()
        assert (world_dir / 'rings' / 'ring-2' / 'flat_world.json').is_file()
        assert not (world_dir / 'world_data.npz').exists()
        assert not (world_dir / 'flat_world.npz').exists()
        # Each ring's own sheet carries its own keel and hoop reading.
        ring_cfgs = [json.loads((world_dir / 'rings' / rid / 'world_config.json').read_text())
                     for rid in ('ring-1', 'ring-2')]
        assert [cfg['ring_keel_thickness_km'] for cfg in ring_cfgs] == [0.5, 2.0]
        ring_specs = [json.loads((world_dir / 'rings' / rid / 'flat_world.json').read_text())['ringworld']
                      for rid in ('ring-1', 'ring-2')]
        assert [spec['keel_thickness_km'] for spec in ring_specs] == [0.5, 2.0]
        assert ring_specs[1]['keel_thickness_km'] > ring_specs[0]['keel_thickness_km']

        # Open on the World map and verify the Ring Picker + Ring 1 card.
        open_world.click()
        picker = page.locator('#ring-system-picker')
        expect(picker).to_be_visible(timeout=30_000)
        expect(picker.locator('#ring-system-picker-name')).to_have_text('Solaris System')
        ring_btns = picker.locator('.ring-system-picker-btn')
        expect(ring_btns).to_have_count(2)
        expect(ring_btns.nth(0)).to_have_text('Solaris Inner')
        expect(ring_btns.nth(0)).to_have_attribute('aria-pressed', 'true')
        expect(ring_btns.nth(1)).to_have_text('Aurelia Outer')
        expect(ring_btns.nth(1)).to_have_attribute('aria-pressed', 'false')

        show_flat_world_card(page)
        expect(page.locator('#flat-world-card-title')).to_have_text('Solaris Inner')
        expect(page.locator('#flat-world-card .flat-world-badge')).to_have_text('2 rings')
        facts = page.locator('#flat-world-card-facts')
        expect(facts).to_contain_text('Solaris System')
        expect(facts).to_contain_text('Primary')
        expect(facts).to_contain_text(re.compile(r'12[,\s\u00a0]000 km'))
        expect(page.locator('#ringworld-portrait')).to_have_attribute('src', f'/api/worlds/{world_id}/file/maps/ringworld.png?ring=ring-1')
        expect(page.locator('#active-map-img')).to_have_attribute('src', re.compile(r'ring=ring-1'))

        clipped_map = scan(page)
        assert not clipped_map, format_rows(clipped_map)

        # Switch to Ring 2 via the World map ring picker.
        with page.expect_response(lambda r: r.url.endswith(f'/api/worlds/{world_id}/ring-system') and r.request.method == 'PATCH') as switched:
            ring_btns.nth(1).click()
        assert switched.value.ok
        expect(ring_btns.nth(1)).to_have_attribute('aria-pressed', 'true', timeout=20_000)
        expect(ring_btns.nth(0)).to_have_attribute('aria-pressed', 'false')
        expect(page.locator('#flat-world-card-title')).to_have_text('Aurelia Outer')
        expect(facts).to_contain_text('Outer')
        expect(facts).to_contain_text('24.0')
        expect(facts).to_contain_text(re.compile(r'20[,\s\u00a0]000 km'))
        expect(page.locator('#ringworld-portrait')).to_have_attribute('src', f'/api/worlds/{world_id}/file/maps/ringworld.png?ring=ring-2')
        expect(page.locator('#active-map-img')).to_have_attribute('src', re.compile(r'ring=ring-2'))

        # Active ring choice persists across a page reload, and the Library
        # card displays the ring system summary.
        page.reload()
        card = page.locator('#archive-grid .world-card', has_text='Solaris System')
        expect(card).to_be_visible(timeout=30_000)
        expect(card).to_contain_text('Ring system · 2 rings')
        card.locator('.card-media-open').click()
        expect(page.locator('#ring-system-picker')).to_be_visible(timeout=30_000)
        expect(page.locator('#ring-system-picker .ring-system-picker-btn').nth(1)).to_have_attribute('aria-pressed', 'true')

        # Variant round-trip opens Create pre-loaded with the system.
        show_flat_world_card(page)
        page.locator('#ringworld-new-from-settings').click()
        variant = page.locator('#ringworld-variant-dialog')
        expect(variant).to_be_visible()
        expect(variant.locator('[name=ring_arrangement]')).to_have_value('system')
        expect(variant.locator('.ring-system-tab')).to_have_count(2)
        variant.locator('[data-panel-close]').click()
    finally:
        atlas_page.leave()
        if world_dir.exists():
            shutil.rmtree(world_dir)


def test_ring_system_controls_have_no_clipped_text_across_viewports(atlas_page):
    """5-ring Helios-like system in Create and 5-ring picker on the World map
    must show zero clipped text at desktop, laptop and compact viewports."""
    page = atlas_page.page

    # 1. World map: open the fixture world so the map stage is active, render
    #    a 5-ring picker on the real stage, and verify zero clipping.
    atlas_page.open_fixture_world()
    tiny_png = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
        b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    page.route(
        '**/api/worlds/layout-check/**',
        lambda route: route.fulfill(
            status=200,
            content_type='image/png' if route.request.url.split('?')[0].endswith('.png') else 'application/json',
            body=tiny_png if route.request.url.split('?')[0].endswith('.png') else '{}',
        ),
    )
    page.evaluate("""() => {
      const rings = [
        {id: 'ring-1', name: 'First Band', role: 'inner', plane: {tilt_deg: 54}},
        {id: 'ring-2', name: 'Second Band', role: 'middle', plane: {tilt_deg: 40}},
        {id: 'ring-3', name: 'Third Band', role: 'primary', plane: {tilt_deg: 26}},
        {id: 'ring-4', name: 'Fourth Band', role: 'middle', plane: {tilt_deg: 14}},
        {id: 'ring-5', name: 'Fifth Band', role: 'outer', plane: {tilt_deg: 0}},
      ];
      const sys = {
        name: 'Helios Five-Ring Array', active_ring_id: 'ring-3', ring_count: 5,
        active_ring: rings[2], rings,
      };
      window.AtlasFlatWorldMap?.instance?.worldOpened({
        id: 'layout-check', ring_system: sys,
        flat_world: {
          sheet_km: [26500, 1000], edge: 'ring', grid: {width: 360, height: 180, cell_km: 15},
          ringworld: {
            circumference_km: 26500, mapped_length_km: 26500, physical_circumference_km: 26500,
            width_km: 1000, radius_km: 4217.6, gravity_ms2: 9.81, rotation_hours: 1.15,
            rotation_direction: 'prograde', screens: 1, rim_height_m: 50000, lamp_wm2: 825,
            cycle_hours: 24, daylight_fraction: 0.5,
          },
          ring_system: sys,
        },
      });
    }""")
    expect(page.locator('#ring-system-picker')).to_be_visible()
    rows = scan(page)
    assert not rows, f'Clipped text on World map ring picker:\n{format_rows(rows)}'

    # 2. Create workshop: 5-ring crossed preset across all five Create steps.
    page.locator('.workspace-btn[data-workspace="home"]').click()
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=ring_arrangement]').select_option('system')
    dialog.locator('[name=system_preset]').select_option('crossed')
    expect(dialog.locator('.ring-system-tab')).to_have_count(5)

    for step in ('size', 'light', 'terrain', 'candidates', 'build'):
        ring_step(dialog, step)
        step_rows = scan(page)
        assert not step_rows, f'Clipped text on Create step {step}:\n{format_rows(step_rows)}'

    dialog.locator('[data-panel-close]').click()
    expect(dialog).to_be_hidden()
