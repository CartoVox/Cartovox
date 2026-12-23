"""Build a ringworld from the Library, then reopen its inner belt."""
import json
import math

import numpy as np

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, open_world_shape, ring_step, show_flat_world_card
from conftest import _remove_fixture_tree

pytestmark = pytest.mark.e2e


def test_build_and_reopen_ringworld(atlas_page, atlas_server, tmp_path):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    form = page.locator('#ringworld-dialog form')
    dialog = page.locator('#ringworld-dialog')
    assert dialog.get_by_role('button', name='Cancel', exact=True).count() == 0
    close = dialog.locator('header').get_by_role('button', name='Close Ringworld workshop', exact=True)
    assert close.bounding_box()['x'] > dialog.bounding_box()['x'] + dialog.bounding_box()['width'] / 2
    close.click()
    open_world_shape(page, 'ringworld')
    # Size & air, then each step in turn from the step bar.
    assert not form.locator('[name=rpm]').is_visible()
    form.locator('[name=controls]').select_option('advanced')
    form.locator('[name=physics]').select_option('override')
    form.locator('[name=period]').fill('48')
    form.locator('[name=ring_physics_note]').fill('Gravity generators under the floor')
    form.locator('[name=recipe]').select_option('ocean')
    assert form.locator('[name=ring_landform]').input_value() == 'archipelago'
    form.locator('[name=rotation_direction]').select_option('retrograde')
    ring_step(dialog, 'light')
    form.locator('[name=ring_light_source]').select_option('orbital')
    assert not form.locator('[name=day_length_hours]').is_visible()
    # A ring round a star starts where its floor gets Earth's light; at
    # Earth's own distance the Light step says it is near freezing over.
    assert form.locator('[name=stellar_irradiance_wm2]').input_value() == '1512'
    light_note = dialog.locator('.field-note', has_text='The floor gets')
    expect(light_note).to_have_text('The floor gets 340 W/m² of light, averaged over day and night; Earth averages 340.')
    form.locator('[name=brightness]').select_option('1361')
    expect(light_note).to_contain_text('only 5% above the 290 W/m²')
    form.locator('[name=brightness]').select_option('1000')
    expect(light_note).to_contain_text('so this ring freezes over')
    assert form.locator('[name=stellar_irradiance_wm2]').input_value() == '1000'
    form.locator('[name=ring_light_source]').select_option('distributed')
    form.locator('[name=ring_daylight]').select_option('0.75')
    form.locator('[name=ring_screens]').fill('4')
    ring_step(dialog, 'terrain')
    form.locator('[name=ring_sectors]').fill('6')
    form.locator('[name=ring_globe]').select_option(atlas_server.world_dir.name)
    form.locator('[name=ring_inclination_deg]').fill('60')
    form.locator('[name=ring_node_deg]').fill('23')
    ring_step(dialog, 'build')
    form.locator('[name=name]').fill('Meridian Ring')
    ring_step(dialog, 'candidates')
    form.locator('[name=seed]').fill('2144')
    with page.expect_response(lambda r: '/api/ringworld/candidate' in r.url) as first:
        form.get_by_role('button', name='Find candidates', exact=True).click()
    assert first.value.ok, first.value.text()
    cards = form.locator('.ringworld-cards article')
    cards.nth(2).wait_for(timeout=120000)
    form.locator('.ringworld-filters summary').click()
    minimum = form.get_by_role('spinbutton', name='Minimum peak elevation (m)', exact=True)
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
    ring_step(dialog, 'build')
    form.locator('[name=generated_lore]').select_option('none')
    measures = second.locator('dd').all_text_contents()
    dialog = page.locator('#ringworld-dialog')
    assert dialog.get_by_role('button', name='Cancel', exact=True).count() == 0
    close = dialog.locator('header').get_by_role('button', name='Close Ringworld workshop', exact=True)
    assert close.bounding_box()['x'] > dialog.bounding_box()['x'] + dialog.bounding_box()['width'] / 2
    close.click()
    open_world_shape(page, 'ringworld')
    assert '2145' in form.locator('.ringworld-footer output').inner_text()
    with page.expect_response(lambda response: response.url.endswith('/api/flat-world/build')) as started:
        form.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=300000)
        cfg = json.loads((world_dir / 'world_config.json').read_text())
        assert (cfg['seed'], cfg['ring_globe'], cfg['ring_inclination_deg'], cfg['ring_node_deg']) == (
            2145, atlas_server.world_dir.name, 60, 23)
        assert (world_dir / 'ring-globe-source.npz').is_file()
        # The candidate is the quick prototype on the globe's saved cells; the
        # build reads the belt at the ring's own detail (RD49), so it follows
        # the candidate's land closely with a longer, finer coast.
        with np.load(world_dir / 'ring-globe-detail.npz') as kept:
            assert int(kept['scale']) > 1 and str(kept['kind']) == 'resimulated'
        with np.load(world_dir / 'flat_world.npz') as terrain:
            land = terrain['land']
            coast_edges = np.count_nonzero(land != np.roll(land, 1, axis=1)) + np.count_nonzero(land[1:] != land[:-1])
            share, coast, peak = measures
            assert abs(float(share.rstrip('%')) - land.mean() * 100) < 3.0
            assert coast_edges * 12000 / land.shape[1] > 0.9 * float(coast.removesuffix(' km').replace(',', ''))
            assert peak == f"{round(float(terrain['elevation'].max())):,} m"
        with np.load(world_dir / 'world_data.npz') as data:
            assert not data['landmass_id'][[0, -1]].any()
        export = page.request.get(f'{atlas_server.url}api/worlds/{world_id}/export/geojson?features=outline')
        assert export.ok
        document = export.json()
        assert document['features']
        assert document['coordinate_system']['wrap_period_km'] == [12000, None]
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        show_flat_world_card(page)
        page.get_by_role('heading', name='Ringworld', exact=True).wait_for()
        assert page.locator('#flat-world-card-title').inner_text() == 'Ringworld'
        page.wait_for_function("""() => document.querySelector('#ringworld-portrait')?.naturalWidth > 0""")
        (tmp_path / 'ringworld.png').write_bytes((world_dir / 'maps' / 'ringworld.png').read_bytes())
        night_group = page.locator('#flat-world-night')
        night_group.locator(':scope > summary').click()
        page.locator('#flat-night-show').check()
        # A ring's night is drawn in the page as a one-pixel strip of the
        # shadow screens' bands (flat-world-map.js ringNightUrl), not asked
        # of the server like a flat world's.
        page.wait_for_function('''() => {
            const night = document.querySelector('#flat-night-overlay');
            return night && !night.hidden && night.style.backgroundImage.startsWith('url("data:image/png');
        }''')
        unturned_night = page.locator('#flat-night-overlay').get_attribute('data-src')
        # The Chronicle's map keeps the belt's own length: it was squeezed
        # to two by one.
        from world.historical_maps import update_historical_map
        update_historical_map(str(world_dir), {'action': 'add_era', 'era': {
            'id': 'belt', 'title': 'The first years', 'start_year': 1, 'end_year': 100}})
        atlas_page.open_workspace('write', 'chronicle')
        page.wait_for_function('''() => {
            const image = document.getElementById('chronicle-map-image');
            return image.complete && image.naturalWidth > 5 * image.naturalHeight;
        }''')
        belt = page.locator('#chronicle-map').bounding_box()
        assert belt['width'] / belt['height'] == pytest.approx(6, abs=0.2)
        atlas_page.open_workspace('world', 'studio')
        page.locator('#map-view-menu > summary').click()
        loop = page.locator('#ringworld-loop-toggle')
        assert loop.is_checked()
        launcher = page.locator('#ringworld-folded-view')
        launcher.hover()
        expect(page.locator('.ui-tip.is-visible')).to_contain_text('Select a sector')
        launcher.click()
        folded = page.locator('#folded-belt')
        cells = folded.locator('.belt-sector')
        # The saved grid can round the belt width down by a fraction of a cell.
        # Include the final partial column when the stretch does not divide evenly.
        stretch, belt_width = json.loads((world_dir / 'flat_world.json').read_text())['sheet_km']
        rows = math.ceil(belt_width / 2000)
        columns = math.ceil(stretch / (belt_width / rows))
        assert cells.count() == columns * rows
        cells.nth(2).hover()
        expect(folded.locator('.ui-tip.is-visible')).to_contain_text('inspect its size')
        cells.nth(2).click()
        assert 'Sector 3' in folded.locator('output').inner_text()
        assert not list((world_dir / 'regions').glob('*/region.json'))
        folded.get_by_role('button', name='Choose sector detail').click()
        page.locator('#region-maps-body [data-region-map]').first.wait_for()
        assert len(list((world_dir / 'regions').glob('*/region.json'))) == 1
        page.locator('#btn-close-continents').click()
        if not page.locator('#ringworld-folded-view').is_visible():
            page.locator('#map-view-menu > summary').click()
        page.locator('#ringworld-folded-view').click()
        folded.get_by_role('button', name='Open on map').click()
        if not loop.is_visible():
            page.locator('#map-view-menu > summary').click()
        loop.check()
        assert page.evaluate("window.atlasAppSettings.get().appearance.ringworldLoop")
        page.locator('#map-view-menu > summary').click()
        surface = page.locator('#map-viewport')
        surface.focus()
        for _ in range(9):
            surface.press('Shift+ArrowRight')
        assert page.evaluate('AtlasMapProjection.centreLongitude()') == 45
        assert page.locator('.map-turned-sheet').is_visible()
        def inspect_belt():
            return page.evaluate('''() => {
              const image = document.getElementById('active-map-img');
              const geo = AtlasMapGeometry;
              const rect = geo.geoRectForImage(image, null);
              const x = rect.left + rect.width / 2;
              return [geo.pointToLatLon(rect, x, rect.top + rect.height / 2).lon,
                geo.pointToLatLon(rect, x, rect.top - 10),
                getComputedStyle(document.getElementById('map-container')).clipPath];
            }''')
        centre, outside, clip = inspect_belt()
        assert centre == 45 and outside is None and clip.startswith('inset(')
        # The strip is redrawn turned with the map rather than slid along.
        assert page.locator('#flat-night-overlay').get_attribute('data-src') != unturned_night
        # A sideways wheel can cross arbitrarily many seams in one event.
        surface.evaluate('''el => {
            const width = AtlasMapGeometry.geoRectForImage(document.querySelector('#active-map-img'), null).width;
            el.dispatchEvent(new WheelEvent('wheel', {deltaX: 3.25 * width, bubbles: true, cancelable: true}));
        }''')
        assert page.evaluate('AtlasMapProjection.centreLongitude()') == pytest.approx(135)
        for _ in range(3):
            surface.press('Shift+ArrowLeft')
        assert page.evaluate('AtlasMapProjection.centreLongitude()') == pytest.approx(0, abs=1e-9)
        surface.press('ArrowLeft')
        assert page.locator('.map-turned-sheet').is_visible()
        page.locator('#map-view-menu > summary').click()
        loop.uncheck()
        assert page.evaluate('AtlasMapProjection.centreLongitude()') == 0
        assert not page.locator('.map-turned-sheet').is_visible()
        facts = page.locator('#flat-world-card-facts').inner_text()
        assert '0.75' in facts and 'Retrograde' in facts
        assert page.locator('#flat-world-card-facts dt', has_text='Shadow screens').locator(
            'xpath=following-sibling::dd[1]').inner_text() == '4'
        page.locator('#map-view-menu > summary').click()
        page.locator('#ringworld-new-from-settings').click()
        variant = page.locator('#ringworld-variant-dialog')
        assert variant.locator('[name=period]').input_value() == '48'
        assert variant.locator('[name=ring_physics_note]').input_value() == 'Gravity generators under the floor'
        assert variant.locator('[name=seed]').input_value() == '2145'
        assert variant.locator('[name=ring_globe]').input_value() == atlas_server.world_dir.name
        assert variant.locator('[name=generated_lore]').input_value() == 'none'
        assert variant.locator('[name=ring_rim_sea_percent]').input_value() == '2'
        variant.get_by_role('button', name='Close Ringworld workshop', exact=True).click()
    finally:
        atlas_page.leave()
        if (world_dir / 'flat_world.json').exists():
            _remove_fixture_tree(world_dir)


@pytest.mark.viewports('desktop')
def test_inspect_workshop_settings_and_wide_candidates(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    for kind, launch, alternate in [
        ('ringworld', lambda: open_library_shape(page, 'ringworld'), 'portrait'),
        ('flat-world', lambda: open_world_shape(page, 'flat'), 'outline'),
    ]:
        launch()
        workshop = page.locator(f'#{kind}-dialog')
        width = workshop.locator('[name=flat_width_km]')
        assert workshop.locator('.ringworld-brief [name]:not([type=hidden])').evaluate_all("""controls =>
          controls.every(c => c.getAttribute('aria-description'))""")
        expect(workshop.locator('label:has([name=flat_width_km]) .planar-hint')).to_have_text(
            width.get_attribute('aria-description'))
        width.fill('18000')
        workshop.locator('[name=flat_height_km]').fill('1000')
        ring_step(workshop, 'candidates')
        workshop.locator('[name=seed]').fill('701')
        workshop.get_by_role('button', name='Find candidates', exact=True).click()
        cards = workshop.locator('.ringworld-cards article')
        expect(cards).to_have_count(3, timeout=120000)
        preview = workshop.get_by_role('combobox', name='Preview', exact=True)
        expect(preview).to_have_value('image')
        opener = cards.first.get_by_role('button', name='Enlarge candidate map for seed 701')
        opener.focus()
        opener.press('Enter')
        viewer = page.locator('.planar-map-viewer')
        image = viewer.locator('img')
        expect(viewer).to_be_visible()
        expect(viewer.get_by_role('button', name='Zoom in')).to_be_enabled()
        box = image.bounding_box()
        assert box['width'] > 4 * opener.bounding_box()['width']
        assert 17 < box['width'] / box['height'] < 19
        viewer.get_by_role('button', name='Zoom in').click()
        assert image.bounding_box()['width'] > 1.8 * box['width']
        stage = viewer.get_by_role('region')
        assert stage.evaluate('el => { el.scrollLeft = el.scrollWidth; return el.scrollLeft > 0; }')
        viewer.get_by_role('button', name='Fit map').click()
        assert image.bounding_box()['width'] == pytest.approx(box['width'], abs=1)
        page.keyboard.press('Escape')
        expect(viewer).to_have_count(0)
        expect(opener).to_be_focused()
        expect(cards.first.get_by_role('button', name='Select', exact=True)).to_be_visible()
        cards.first.get_by_role('button', name='Select', exact=True).click()
        preview.select_option(alternate)
        workshop.locator('.ringworld-inspect .planar-preview-button').click()
        expect(viewer.locator('img')).to_have_attribute('src', cards.first.locator('img').get_attribute('src'))
        viewer.get_by_role('button', name='Close', exact=True).click()
        expect(workshop.locator('.ringworld-footer output')).to_contain_text('701')
        workshop.locator('[data-panel-close]').click()


@pytest.mark.viewports("desktop")
def test_radius_and_mapped_length_follow_the_selected_physics(atlas_page):
    page = atlas_page.page
    open_library_shape(page, "ringworld")
    form = page.locator("#ringworld-dialog form")
    depth = form.locator('[name="controls"]')
    scale = form.locator('[name="scale"]')
    radius = form.locator('[name="radius"]')
    length = form.locator('[name="flat_width_km"]')
    physics = form.locator('[name="physics"]')

    assert radius.is_hidden()
    scale.select_option("habitat")
    depth.select_option("advanced")
    assert float(radius.input_value()) == pytest.approx(4.0)
    scale.select_option("ring")
    assert float(radius.input_value()) == pytest.approx(12000 / (2 * np.pi))
    scale.select_option("huge")
    assert float(radius.input_value()) == pytest.approx(40000 / (2 * np.pi))
    radius.fill("1000")
    assert float(length.input_value()) == pytest.approx(2000 * np.pi)
    length.fill("12000")
    assert float(radius.input_value()) == pytest.approx(12000 / (2 * np.pi))
    radius.fill("7000")
    assert length.evaluate("el => el.validity.rangeOverflow")
    assert radius.evaluate("el => el.validity.rangeOverflow")
    assert form.get_by_text("A linked ring can be at most", exact=False).is_visible()
    scale.select_option("ring")
    scale.select_option("huge")
    assert radius.evaluate("el => el.validity.valid")
    radius.fill("1000")

    physics.select_option("override")
    assert form.get_by_label("Mapped belt length (km)").is_visible()
    assert form.get_by_role("spinbutton", name="Physical radius (km)", exact=True).is_visible()
    assert form.get_by_text("The mapped length and physical radius are independent", exact=False).is_visible()
    radius.fill("10000")
    assert float(length.input_value()) == pytest.approx(2000 * np.pi)
    length.fill("10000")
    assert radius.input_value() == "10000"
    for preset, mapped in (("habitat", 25.1327412), ("ring", 12000), ("huge", 40000)):
        scale.select_option(preset)
        assert float(length.input_value()) == mapped
        assert radius.input_value() == "10000"
    depth.select_option("simple")
    assert radius.is_hidden()
    assert radius.input_value() == "10000"
    assert form.get_by_label("Mapped belt length (km)").is_visible()
    assert form.get_by_text("The mapped length and physical radius are independent", exact=False).is_visible()



@pytest.mark.viewports("desktop")
def test_ring_spill_mountains_are_named_in_the_workshop_and_map_key(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    open_library_shape(page, "ringworld")
    form = page.locator("#ringworld-dialog form")
    dialog = page.locator("#ringworld-dialog")
    form.locator('[name="controls"]').select_option("advanced")
    ring_step(dialog, "terrain")
    form.locator('[name="ring_spill_mountains"]').select_option("yes")
    spill = form.locator('[name="ring_spill_mountains"]')
    hint = "Spill mountains: sediment pumped from the seas and piled against the walls."
    assert spill.get_attribute("aria-description") == hint
    ring_step(dialog, "candidates")
    form.locator('[name="seed"]').fill("761")
    form.locator('[name="detail"]').select_option("sketch")
    ring_step(dialog, "build")
    form.locator('[name="name"]').fill("Alluvial Ring")
    form.locator('[name="civilisation"]').select_option("none")
    with page.expect_response(lambda r: r.url.endswith("/api/flat-world/build")) as started:
        form.locator('[type="submit"]').click()
    assert started.value.ok, started.value.text()
    open_world = page.locator("#generation-modal.is-revealed #btn-view-generated-world")
    open_world.wait_for(timeout=300_000)
    open_world.click()
    expect(page.locator("[data-spill-mountains]")).to_have_text(hint, timeout=60_000)



@pytest.mark.viewports("desktop")
def test_ringworld_transparent_field_exposes_the_open_edge(atlas_page):
    from playwright.sync_api import expect
    from tests.e2e.test_ringworld_3d_flow import _tool, _ready, _state

    page = atlas_page.page
    open_library_shape(page, "ringworld")
    form = page.locator("#ringworld-dialog form")
    choice = form.locator('[name="ring_air_holder"]')
    rim = form.locator('[name="ring_rim_height_m"]')
    spill = form.locator('[name="ring_spill_mountains"]')
    dialog = page.locator("#ringworld-dialog")
    expect(choice).to_have_value("walls")
    rim.fill("12345")
    ring_step(dialog, "terrain")
    spill.select_option("yes")
    ring_step(dialog, "size")
    choice.select_option("field")
    expect(rim).to_be_hidden()
    expect(spill).to_be_disabled()
    words = "A transparent field holds the air at both edges"
    expect(page.locator(".ringworld-engineering")).to_contain_text(words)
    assert "spills over" not in page.locator(".ringworld-engineering").inner_text()
    choice.select_option("walls")
    expect(rim).to_have_value("12345")
    expect(spill).to_have_value("yes")
    choice.select_option("field")
    ring_step(dialog, "candidates")
    form.locator('[name="seed"]').fill("761")
    form.locator('[name="detail"]').select_option("sketch")
    ring_step(dialog, "build")
    form.locator('[name="name"]').fill("Open Ring")
    form.locator('[name="civilisation"]').select_option("none")
    with page.expect_response(lambda r: r.url.endswith("/api/flat-world/build")) as started:
        form.locator('[type="submit"]').click()
    assert started.value.ok, started.value.text()
    world_id = started.value.json()["world_id"]
    open_world = page.locator("#generation-modal.is-revealed #btn-view-generated-world")
    open_world.wait_for(timeout=300_000)
    open_world.click()
    world_dir = atlas_page.server.world_dir.parent / world_id
    saved = json.loads((world_dir / "world_config.json").read_text())
    assert saved["ring_air_holder"] == "field" and not saved["ring_spill_mountains"]
    show_flat_world_card(page)
    expect(page.locator("#flat-world-card")).to_contain_text(words)
    _tool(page, "#btn-flat-explore3d")
    _ready(page)
    state = _state(page)
    assert state["ring"] and not state["rimWalls"] and not state["contextLost"]


@pytest.mark.viewports("desktop", "minimum")
def test_ringworld_field_set_in_from_the_edge(atlas_page):
    """RF-1: a field may stand in from each edge; walls never take it."""
    page = atlas_page.page
    open_library_shape(page, "ringworld")
    form = page.locator("#ringworld-dialog form")
    dialog = page.locator("#ringworld-dialog")
    holder = form.locator('[name="ring_air_holder"]')
    inset = form.locator('[name="ring_field_inset"]')
    expect(holder).to_have_value("walls")
    expect(inset).to_be_hidden()
    holder.select_option("field")
    expect(inset).to_be_visible()
    expect(inset).to_have_value("0")
    hint = ("How far the force field stands in from each edge of the belt. "
            "The ground outside it is exposed to space: airless, frozen and bare.")
    # The hover tip and the hint under the control.
    expect(inset).to_have_attribute("data-tip", hint)
    # A screen reader hears the same words once the control is in use: the
    # control opened disabled, and its own description comes back with it.
    expect(inset).to_be_enabled()
    expect(inset).to_have_attribute("aria-description", hint)
    expect(inset.locator("xpath=..").locator(".planar-hint")).to_have_text(hint)
    expect(form.get_by_text("Field set in from the edge (km)", exact=True)).to_be_visible()
    # At least a fifth of the belt stays in air: the most is 40% of its width.
    width = form.locator('[name="flat_height_km"]')
    width.fill("2000")
    expect(inset).to_have_attribute("max", "800")
    width.fill("1000")
    expect(inset).to_have_attribute("max", "400")
    inset.fill("150")
    section = dialog.locator(".ring-section-svg")
    expect(section).to_contain_text("Exposed to space")
    expect(section).to_contain_text("Field set in 150 km from each edge")
    # Walls hide it and leave it out of the build; the field sends it.
    holder.select_option("walls")
    expect(inset).to_be_hidden()
    holder.select_option("field")
    expect(inset).to_have_value("150")
    sent = []

    def capture(route):
        sent.append(route.request.post_data_json)
        route.fulfill(status=400, content_type="application/json", body='{"error": "captured"}')

    page.route("**/api/flat-world/build", capture)
    ring_step(dialog, "build")
    form.locator('[name="name"]').fill("Inset Ring")
    form.locator('[type="submit"]').click()
    for _ in range(100):
        if sent:
            break
        page.wait_for_timeout(100)
    assert sent, "the build request was not sent"
    assert sent[0]["settings"]["ring_field_inset_km"] == 150
    # The refused build was this test's own stand-in for the server.
    expect(dialog.get_by_text("captured")).to_be_visible()
    atlas_page.failures.console_errors[:] = [message for message in atlas_page.failures.console_errors
                                             if "status of 400" not in message]
    assert sent[0]["settings"]["ring_air_holder"] == "field"
