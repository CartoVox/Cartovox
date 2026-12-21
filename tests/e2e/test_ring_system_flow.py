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
from compendium_helpers import open_compendium_section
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
    first_caption = cards.nth(1).locator('p').inner_text()
    cards.nth(1).get_by_role('button', name='Select').click()
    land_keys = ('ring_landform', 'ring_sectors', 'ring_pattern_strength', 'target_land_fraction')
    def selected_land():
        return {key: dialog.locator(f'[name="{key}"]').input_value() for key in land_keys}
    first_land = selected_land()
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

    vary = dialog.locator('[name=vary_land]')
    vary.uncheck()
    dialog.locator('.ring-system-tab').nth(0).click()
    expect(vary).to_be_checked()
    expect(cards.nth(1).locator('p')).to_have_text(first_caption)
    assert selected_land() == first_land
    dialog.locator('.ring-system-tab').nth(1).click()
    expect(vary).not_to_be_checked()
    vary.check()
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    expect(cards).to_have_count(3, timeout=180_000)
    cards.first.get_by_role('button', name='Select', exact=True).click()
    second_land = selected_land()
    assert first_land != second_land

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
    # Each ring builds its own chosen seed and terrain.
    assert [r['seed'] for r in sent['rings']] == [int(picked.removeprefix('select')), 202]
    assert [r['settings']['ring_keel_thickness_km'] for r in sent['rings']] == [0.5, 2.0]

    for ring, expected in zip(sent['rings'], (first_land, second_land)):
        assert ring['settings']['ring_landform'] == expected['ring_landform']
        for key in land_keys[1:]:
            assert ring['settings'][key] == float(expected[key])

    world_id = built.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        open_world = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        open_world.wait_for(timeout=300_000)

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
        for cfg, selected in zip(ring_cfgs, (first_land, second_land)):
            assert cfg['ring_landform'] == selected['ring_landform']
            for key in land_keys[1:]:
                assert cfg[key] == float(selected[key])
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
        assert ring_btns.evaluate_all("buttons => buttons.every(b => b.dataset.tip || b.title)")
        expect(ring_btns.nth(0)).to_have_text('Solaris Inner')
        expect(ring_btns.nth(0)).to_have_attribute('aria-pressed', 'true')
        expect(ring_btns.nth(1)).to_have_text('Aurelia Outer')
        expect(ring_btns.nth(1)).to_have_attribute('aria-pressed', 'false')

        # A fresh ring system opens on its System view (44ad68f5a), which parks
        # the map dock since b4802df36: leave it for the active ring's own map.
        def leave_system_view():
            system_toggle = page.locator('#btn-ring-system-view')
            if system_toggle.get_attribute('aria-pressed') == 'true':
                system_toggle.click()
            expect(page.locator('#ring-system-view')).to_be_hidden()

        leave_system_view()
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

        # World › 3D terrain reads the ring picked on the map, not the root
        # (which holds no terrain archive) and not the previous ring.
        with page.expect_request(lambda r: f'/api/worlds/{world_id}/voxels' in r.url) as voxel_read:
            atlas_page.open_world_tool('#btn-open-voxels')
        assert 'ring=ring-2' in voxel_read.value.url
        voxel = page.locator('#voxel-dialog')
        expect(voxel).to_have_attribute('data-ready', 'true', timeout=120_000)
        expect(page.locator('#voxel-stats')).to_contain_text('Whole world')
        page.locator('#voxel-close').click()
        expect(voxel).not_to_be_visible()

        # Active ring choice persists across a page reload, and the Library
        # card displays the ring system summary.
        page.reload()
        card = page.locator('#archive-grid .world-card', has_text='Solaris System')
        expect(card).to_be_visible(timeout=30_000)
        page.locator('[data-library-layout=list]').click()
        expect(card).to_contain_text('Ring system · 2 rings')
        expect(card).to_contain_text('Solaris Inner, Aurelia Outer')
        summaries = [json.loads((world_dir / 'rings' / rid / 'world_summary.json').read_text())
                     for rid in ('ring-1', 'ring-2')]
        counts = [sum(row['area_km2'] >= 2e6 for row in summary['landmasses']) for summary in summaries]
        details = card.locator('.card-details').first
        expect(details).to_contain_text(f'{sum(counts)} continent')
        peoples = sum(len(summary['names']['peoples']) for summary in summaries)
        nations = sum(summary['peoples']['realms'] for summary in summaries)
        cities = sum(summary['peoples'][kind] for summary in summaries
                     for kind in ('capitals', 'regional_centres', 'towns'))
        expect(details).to_contain_text(f'{peoples:,} peoples · {nations:,} nations · {cities:,} cities')
        card.locator('.card-record').click()
        for name, count in zip(('Solaris Inner', 'Aurelia Outer'), counts):
            expect(page.locator('#library-details .card-ring-facts').filter(has_text=name)).to_contain_text(f'{name} · {count} continent')
        page.locator('[data-close-details]').click()
        search = page.locator('#library-search')
        search.fill('Aurelia Outer')
        expect(card).to_be_visible()
        search.fill('No such ring')
        expect(card).to_have_count(0)
        search.fill('')
        card.locator('.card-media-open').click()
        expect(page.locator('#ring-system-picker')).to_be_visible(timeout=30_000)
        expect(page.locator('#ring-system-picker .ring-system-picker-btn').nth(1)).to_have_attribute('aria-pressed', 'true')

        # Variant round-trip opens Create pre-loaded with the system.
        leave_system_view()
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
            shutil.rmtree(world_dir, ignore_errors=True)


def test_ring_system_controls_have_no_clipped_text_across_viewports(atlas_page):
    """5-ring crossed-gimbal system in Create and 5-ring picker on the World map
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
        name: 'Gimbal Five-Ring Array', active_ring_id: 'ring-3', ring_count: 5,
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


@pytest.mark.viewports('desktop')
def test_ring_system_shared_story_eclipses_search_and_sheet(atlas_page, atlas_server):
    """K11 Phase 2 journey: Create a ring system with Shared story on, see an
    eclipse band and the syzygy in the almanac, search across rings, inspect
    the system dossier, and export a one-page system sheet."""
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')

    # 1. Create a 2-ring system with Shared story ON, eclipses active, and tilted rings.
    dialog.locator('[name=ring_arrangement]').select_option('system')
    dialog.locator('[name=system_preset]').select_option('coplanar')
    dialog.locator('[name=system_ring_count]').select_option('2')
    dialog.locator('[name=shared_story]').select_option('yes')

    # Ring 1 (inner, casts eclipse bands onto Ring 2)
    dialog.locator('.ring-system-tab').nth(0).click()
    dialog.locator('[name=ring_member_name]').fill('Dawn Inner')
    dialog.locator('[name=ring_member_role]').select_option('inner')
    dialog.locator('[name=flat_width_km]').fill('10000')
    dialog.locator('[name=flat_height_km]').fill('1500')
    dialog.locator('[name=ring_plane_tilt_deg]').fill('10')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=detail]').select_option('sketch')
    dialog.locator('[name=seed]').fill('303')

    # Ring 2 (outer primary, receives eclipse bands & orbital seasons)
    ring_step(dialog, 'size')
    dialog.locator('.ring-system-tab').nth(1).click()
    dialog.locator('[name=ring_member_name]').fill('Dusk Outer')
    dialog.locator('[name=ring_member_role]').select_option('primary')
    dialog.locator('[name=flat_width_km]').fill('18000')
    dialog.locator('[name=flat_height_km]').fill('2000')
    dialog.locator('[name=ring_plane_tilt_deg]').fill('22')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=detail]').select_option('sketch')
    dialog.locator('[name=seed]').fill('404')

    ring_step(dialog, 'build')
    dialog.locator('[name=name]').fill('Helion Array')
    expect(dialog.locator('.ring-summary')).to_contain_text('Dawn Inner')
    expect(dialog.locator('.ring-summary')).to_contain_text('Dusk Outer')
    clipped_create = scan(page)
    assert not clipped_create, format_rows(clipped_create)

    with page.expect_response(lambda r: r.url.endswith('/api/flat-world/build') and r.request.method == 'POST') as built:
        dialog.get_by_role('button', name='Build ring system').click()
    assert built.value.ok, built.value.text()
    sent = built.value.request.post_data_json
    assert sent['kind'] == 'ring_system'
    assert sent['shared_story'] is True

    world_id = built.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        open_world = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        open_world.wait_for(timeout=300_000)
        assert (world_dir / 'ring_system_story.json').is_file()
        from tests.test_structured_lore_editors import _save_structured
        for rid, title in [('ring-1', 'Ember Court'), ('ring-2', 'Azure Court')]:
            _save_structured(str(world_dir / 'rings' / rid), 'court', title,
                             {'kind': 'pantheon', 'deities': []})


        # 2. Open on World map, verify Shared story card facts & system sheet export.
        open_world.click()
        expect(page.locator('#ring-system-picker')).to_be_visible(timeout=30_000)
        show_flat_world_card(page)
        facts = page.locator('#flat-world-card-facts')
        expect(facts).to_contain_text('Shared across all rings')
        expect(facts).to_contain_text('360')

        sheet_link = page.locator('#ring-system-sheet-download')
        expect(sheet_link).to_be_visible()
        sheet_href = sheet_link.get_attribute('href')
        assert sheet_href and '/export/ring-system-sheet' in sheet_href
        sheet_resp = page.request.get(atlas_server.url.rstrip('/') + sheet_href)
        assert sheet_resp.status == 200
        disp = sheet_resp.headers.get('content-disposition', '')
        assert '_ring_system_sheet.svg' in disp
        svg_text = sheet_resp.text()
        assert '<svg' in svg_text
        assert 'Helion Array' in svg_text
        assert 'Dawn Inner' in svg_text and 'Dusk Outer' in svg_text
        assert '10.0' in svg_text and '22.0' in svg_text
        assert '360' in svg_text

        # Verify Import & export offers the ring picker and System sheet choice.
        page.locator('#btn-export-dropdown').click()
        page.locator('#export-all-formats > summary').click()
        expect(page.locator('#btn-dl-ring-system-sheet')).to_be_visible()
        page.locator('#btn-dl-layer-zip').click()
        ie_dialog = page.locator('#import-export-page')
        expect(ie_dialog).to_be_visible()
        ring_select = ie_dialog.locator('#import-export-ring-select')
        expect(ring_select).to_be_visible()
        expect(ring_select.locator('option')).to_have_count(2)
        expect(ie_dialog.locator('#import-export-ring-sheet-row')).to_be_visible()
        clipped_ie = scan(page)
        assert not clipped_ie, format_rows(clipped_ie)
        ie_dialog.locator('#export-layers-close').click()
        expect(ie_dialog).to_be_hidden()

        # 3. Search across rings in the Gazetteer & verify the Ring system dossier section.
        gaz_data = page.request.get(atlas_server.url.rstrip('/') + f'/api/worlds/{world_id}/gazetteer').json()
        r1_city = next(e for e in gaz_data['entries'] if e.get('ring_id') == 'ring-1' and e['kind'] == 'cities')
        r2_city = next(e for e in gaz_data['entries'] if e.get('ring_id') == 'ring-2' and e['kind'] == 'cities')

        atlas_page.open_workspace('write', 'dossier')
        open_compendium_section(page, 'gazetteer')
        search = page.locator('#gazetteer-search')
        # World dossier opens with the Ring system section & shared story.
        search.fill('Helion Array')
        page.locator('#gazetteer-results [data-gazetteer-id="world:world"]').first.click()
        world_article = page.locator('.gazetteer-article')
        expect(world_article).to_contain_text('Ring system', timeout=20_000)
        expect(world_article).to_contain_text('Dawn Inner')
        expect(world_article).to_contain_text('Dusk Outer')

        # Cross-ring search finds Ring 1 city while Ring 2 is active, naming Dawn Inner.
        search.fill(r1_city['name'])
        r1_hit = page.locator('#gazetteer-results [data-gazetteer-id]', has_text=r1_city['name']).first
        expect(r1_hit).to_be_visible(timeout=15_000)
        expect(r1_hit.locator('.gazetteer-ring-tag')).to_have_text('Dawn Inner')

        # Cross-ring search finds Ring 2 city, naming Dusk Outer.
        search.fill(r2_city['name'])
        r2_hit = page.locator('#gazetteer-results [data-gazetteer-id]', has_text=r2_city['name']).first
        expect(r2_hit).to_be_visible(timeout=15_000)
        expect(r2_hit.locator('.gazetteer-ring-tag')).to_have_text('Dusk Outer')
        clipped_gaz = scan(page)
        assert not clipped_gaz, format_rows(clipped_gaz)

        # 4. Open Ring 2 city's Almanac and verify eclipse band + system syzygy appear.
        r2_hit.click()
        article = page.locator('.gazetteer-article')
        expect(article.locator('header h3')).to_have_text(r2_city['name'], timeout=20_000)
        expect(article.locator('header')).to_contain_text('Dusk Outer')
        page.locator('#gazetteer-more-button').click()
        page.locator('[data-gazetteer-action="almanac"]').click()

        almanac = page.locator('#place-climate')
        expect(almanac).to_be_visible(timeout=20_000)
        sys_panel = almanac.locator('.place-climate-system')
        expect(sys_panel).to_be_visible(timeout=20_000)
        expect(sys_panel).to_contain_text('Dawn Inner')
        expect(sys_panel).to_contain_text('360')
        expect(almanac.locator('.place-climate-events')).to_contain_text('System syzygy')
        clipped_almanac = scan(page)
        assert not clipped_almanac, format_rows(clipped_almanac)
        almanac.locator('[data-panel-close]').click()

        # Browsing another ring's dossier does not move the map. Editing its
        # chart selects that ring even when the neighbour owns the same slug.
        from compendium_helpers import open_gazetteer_entry
        system_path = world_dir / 'ring_system.json'
        first = json.loads(system_path.read_bytes())['active_ring_id']
        other, title = ('ring-1', 'Ember Court') if first == 'ring-2' else ('ring-2', 'Azure Court')
        untouched = world_dir / 'rings' / first / 'lore_overrides.json'
        before = untouched.read_bytes()
        open_gazetteer_entry(page, f'ring:{other}:lore:note:court', title)
        expect(page.locator('.gazetteer-article header')).to_contain_text(title)
        assert json.loads(system_path.read_bytes())['active_ring_id'] == first
        page.locator('#gazetteer-more-button').click()
        page.locator('[data-gazetteer-action="edit"]').click()
        expect(page.locator('#ls-title')).to_have_value(title, timeout=60000)
        assert json.loads(system_path.read_bytes())['active_ring_id'] == other
        page.locator('#ls-summary').fill('At the dusk court.')
        page.locator('#ls-save').click()
        expect(page.locator('#lore-structured-editor')).to_be_hidden(timeout=30000)
        saved = json.loads((world_dir / 'rings' / other / 'lore_overrides.json').read_bytes())
        assert saved['note_meta']['court']['structured']['summary'] == 'At the dusk court.'
        assert untouched.read_bytes() == before
    finally:
        atlas_page.leave()
        if world_dir.exists():
            shutil.rmtree(world_dir, ignore_errors=True)
