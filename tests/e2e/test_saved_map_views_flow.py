"""Saved map views are visible, portable across reloads, and restore real owners."""
import json

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import map_layer_search

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_save_return_rename_replace_and_delete_view(atlas_page, theme):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True  # This journey deliberately reloads the app.
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    show_tasks(page)
    # The new entry must leave the existing discovery control on screen.
    for selector in ('#btn-map-views', '#untried-tools-toggle', '#untried-tools-dismiss'):
        control = page.locator(selector)
        if control.is_visible():
            bounds = control.bounding_box()
            assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= atlas_page.viewport['width'] + 1
    page.locator('#btn-zoom-in').click(click_count=3)
    # Real pan gesture on the middle of the map, away from its controls.
    box = page.locator('#active-map-img').bounding_box()
    page.mouse.move(box['x'] + box['width'] * .55, box['y'] + box['height'] * .45)
    page.mouse.down(); page.mouse.move(box['x'] + box['width'] * .55 + 45, box['y'] + box['height'] * .45 + 20, steps=5); page.mouse.up()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-grid').click()
    page.locator('#map-view-menu > summary').click()
    camera = page.evaluate('mapInteractionsDomain.captureCamera()')
    page.locator('#btn-map-views').click()
    expect(page.locator('#saved-map-save')).to_be_enabled()
    assert page.locator('#saved-map-save, #saved-map-reload').evaluate_all(
        "buttons => buttons.every(b => b.dataset.tip || b.title)")
    page.locator('#saved-map-name').fill('Northern kingdoms')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    path = atlas_page.server.world_dir / 'map_views.json'
    saved = json.loads(path.read_text())['views'][0]
    assert saved['camera'] == pytest.approx(camera)
    assert saved['grid']['mode'] == 'square'
    assert page.locator('#saved-map-views').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape')
    expect(page.locator('#btn-map-views')).to_be_focused()
    page.reload(); atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-zoom-reset').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
    restored = page.evaluate('mapInteractionsDomain.captureCamera()')
    assert restored == pytest.approx(camera, abs=.001)
    assert page.evaluate('AtlasMapExtras.instance.captureGrid().mode') == 'square'
    # A view travels between window sizes without storing screen pixels.
    page.set_viewport_size({'width': 900, 'height': 760})
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
    assert page.evaluate('mapInteractionsDomain.captureCamera()') == pytest.approx(camera, abs=.001)
    page.set_viewport_size({key: atlas_page.viewport[key] for key in ('width', 'height')})
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="rename"]').click()
    page.locator('#saved-map-name').fill('North coast')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-list')).to_contain_text('North coast')
    page.keyboard.press('Escape')
    page.locator('#btn-zoom-reset').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="replace"]').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    assert json.loads(path.read_text())['views'][0]['camera']['zoom'] == 1
    page.locator('[data-view-action="delete"]').click()
    page.locator('[data-view-action="confirm-delete"]').click()
    expect(page.locator('#saved-map-status')).to_contain_text('View deleted')
    assert json.loads(path.read_text())['views'] == []


def test_view_restores_projection_dynamic_filters_and_borders(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    atlas_page.open_map_library()
    map_layer_search(page).fill('biomes')
    page.locator('#map-layer-search').press('Enter')
    page.wait_for_function("state.activeLayer === 'biomes' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    toggle = page.locator('[data-map-filter-action="collapse"]')
    if toggle.get_attribute('aria-expanded') != 'true':
        toggle.click()
    page.locator('[data-map-filter-action="none"]').click()
    page.locator('#world-task-rail [data-world-task="maps"]').click()
    page.locator('#map-view-menu > summary').click()
    page.locator('.map-political-fold > summary').click()
    page.locator('[data-political-layer="realm_borders"]').check()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function("document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Bare biomes with borders')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    path = atlas_page.server.world_dir / 'map_views.json'
    saved = json.loads(path.read_text())['views'][0]
    assert saved['filters']['selected'] == []
    assert saved['landmarks']['enabled'] and 'realm_borders' in saved['landmarks']['categories']
    page.keyboard.press('Escape')
    atlas_page.open_map_library()
    map_layer_search(page).fill('physical relief')
    page.locator('#map-layer-search').press('Enter')
    page.locator('#world-task-rail [data-world-task="maps"]').click()
    page.locator('#map-view-menu > summary').click()
    next_projection = 'robinson' if saved['presentation']['projection'] == 'equirectangular' else 'equirectangular'
    page.locator('#map-projection-select').select_option(next_projection)
    expect(page.locator('#map-projection-select')).to_be_enabled(timeout=90000)
    page.locator('[data-political-layer="realm_borders"]').uncheck()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=90000)
    assert page.evaluate('state.activeLayer') == 'biomes'
    assert page.evaluate('state.mapPresentation.projection') == saved['presentation']['projection']
    assert page.evaluate("Array.from(dynamicMapFilter(currentMapView()).selected)") == []
    assert page.evaluate("state.loreOverlayEnabled && state.loreOverlayCategories.has('realm_borders')")
    assert page.locator('#active-map-img').get_attribute('src').find('include=_none') >= 0
    assert json.loads(path.read_text())['views'][0] == saved

    # A layer removed by another build remains reviewable; no fallback map is opened.
    document = json.loads(path.read_text()); document['views'][0]['layer'] = 'gone'
    path.write_text(json.dumps(document))
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-status')).to_contain_text('no longer available')
    expect(page.locator('[data-view-action="open"]')).to_be_enabled()
    assert json.loads(path.read_text()) == document


def test_timeline_does_not_reappear_over_reopened_main_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Present-day map')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    page.keyboard.press('Escape')
    held = []
    pattern = '**/api/worlds/*/historical-map'
    page.route(pattern, lambda route: held.append((route, route.fetch())))
    try:
        page.locator('#map-view-menu > summary').click()
        page.locator('#btn-map-timeline').click()
        page.locator('#map-view-menu > summary').click()
        expect(page.locator('.map-timeline')).to_be_visible()
        page.locator('#btn-map-views').click()
        page.locator('#saved-map-name').fill('Unfinished timeline')
        page.locator('#saved-map-save').click()
        expect(page.locator('#saved-map-status')).to_contain_text('Close Time strip')
        page.locator('[data-view-action="open"]').click()
        expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
        assert held
    finally:
        for route, response in held:
            route.fulfill(response=response)
        page.unroute(pattern)
    # Give the fulfilled read and its rendering microtasks a chance to run;
    # checking immediately could miss a late overlay appearing next frame.
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    expect(page.locator('.map-timeline')).not_to_be_visible()
    expect(page.locator('.map-timeline-frame')).not_to_be_visible()
    expect(page.locator('.map-timeline-overlay')).not_to_be_visible()


def test_time_strip_writes_whole_names_apart_and_reads_the_history_again(atlas_page):
    """Four hundred-year eras ran into each other under the rail, cut short,
    and an era written since the strip was first opened never reached it."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    point = {'type': 'point', 'coordinates': [20, 10]}
    eras = [{'id': f'e{n}', 'title': f'Years {n}00–{n}99: the rise of Confederacy of Pomana',
             'year_label': f'{n}00–{n}99',
             'events': [{'id': f'v{n}', 'type': 'war', 'title': 'War', 'geometry': point}]} for n in range(1, 5)]
    page.route('**/api/worlds/*/historical-map', lambda route: route.fulfill(json={'eras': eras}))

    def open_strip():
        show_tasks(page)
        page.locator('#map-view-menu > summary').click()
        page.locator('#btn-map-timeline').click()
        page.locator('#map-view-menu > summary').click()
        expect(page.locator('.map-timeline')).to_be_visible()

    open_strip()
    expect(page.locator('.map-timeline-title')).to_have_text(eras[0]['title'])
    names = page.locator('.map-timeline-tick span')
    expect(names).to_have_text(['100–199', '200–299', '300–399', '400–499'])
    boxes = names.evaluate_all("""nodes => nodes.filter(node => getComputedStyle(node).visibility === 'visible')
      .map(node => { const box = node.getBoundingClientRect(); return [box.left, box.right]; })""")
    assert len(boxes) >= 3 and all(left[1] < right[0] for left, right in zip(boxes, boxes[1:]))
    ring = page.locator('.map-timeline-point').first.bounding_box()
    assert abs(ring['width'] - ring['height']) < 2

    eras.append({'id': 'mine', 'title': 'The Long Winter', 'year_label': '500', 'events': []})
    page.locator('.map-timeline-close').click()
    open_strip()
    expect(names).to_have_count(5)
    expect(names.last).to_have_text('The Long Winter')


def _sheet_and_continent(page, server, kind):
    from test_ring_system_view_flow import _build_fast_world
    from world import continents, continent_generation
    from world.flat_closer import sheet_for
    from world.planar_grid import measuring

    world_id = _build_fast_world(page, dict(kind=kind, name=f"Views {kind}", seed=5, detail="sketch",
                                           civilisation="none", generated_languages="no",
                                           settings={"generated_lore": "none"}))
    folder = server.world_dir.parent / world_id
    with measuring(sheet_for(str(folder))):
        number = continents.list_continents(str(folder))["continents"][-1]["number"]
        assert continent_generation.generate(str(folder), number, workers=1)["status"] == "generated"
    return folder, number


def _check_sheet_exports(page):
    from tests.e2e.map_shell import EXPORT, open_world_export_formats

    page.locator(EXPORT).click()
    for trigger, unavailable in (("share", ["world-website", "world-bible"]),
                                 ("table", ["fgu-module", "owlbear-pack", "roll20-pack"]),
                                 ("engine", ["gpkg", "engine-pack"])):
        if page.locator('#export-sheet-back').is_visible():
            page.locator('#export-sheet-back').click()
        page.locator(f"#export-intent-{trigger}").click()
        if trigger == "table":
            page.select_option('#export-table-audience', 'author')
        for key in unavailable:
            expect(page.locator(f'[data-export-format="btn-dl-{key}"]')).to_be_hidden()
    page.locator('[data-export-format="btn-dl-layer-zip"]').click()
    dialog = page.locator("#import-export-page")
    expect(dialog).to_be_visible()
    for key in ("gpkg", "fgu", "owlbear", "roll20", "website", "bible", "treasure", "engine"):
        box = dialog.locator(f'[data-kind="{key}"]')
        expect(box).to_be_disabled()
        expect(box.locator("..")).to_have_attribute("data-tip", "Not on flat worlds yet")
    page.keyboard.press("Escape")
    open_world_export_formats(page)
    for key in ("gpkg", "fgu-module", "owlbear-pack", "roll20-pack"):
        expect(page.locator(f"#btn-dl-{key}")).to_be_hidden()
    expect(page.locator("#btn-dl-foundry-module")).to_be_visible()
    page.keyboard.press("Escape")


@pytest.mark.viewports("desktop", "minimum", reason="sheet and closer-map dock actions at both window sizes")
@pytest.mark.parametrize("kind", ["ringworld", "flat"])
def test_sheet_views_restore_both_cameras_and_offer_only_supported_formats(atlas_page, atlas_server, kind):
    import shutil

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    folder, number = _sheet_and_continent(page, atlas_server, kind)

    def reopen():
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{folder.name}"]').click(timeout=20000)
        page.wait_for_function("id => state.activeWorldId === id", arg=folder.name)
        atlas_page.wait_for_map_ready()
        if page.locator("#btn-close-flat-world").is_visible():
            page.locator("#btn-close-flat-world").click()
        show_tasks(page)

    def save(name):
        page.locator("#btn-map-views").click()
        page.locator("#saved-map-name").fill(name)
        page.locator("#saved-map-save").click()
        expect(page.locator("#saved-map-status")).to_have_text("View saved with this world.")
        page.keyboard.press("Escape")

    def restore(name):
        page.locator("#btn-map-views").click()
        page.locator('[data-view-action="open"]').filter(has_text=name).click()
        expect(page.locator("#saved-map-views")).to_be_hidden(timeout=20000)

    closer = "AtlasContinentMaps.instance"
    try:
        reopen()
        _check_sheet_exports(page)
        page.locator("#btn-zoom-in").click(click_count=3)
        page.wait_for_function("mapInteractionsDomain.captureCamera().zoom > 1.6")
        camera = page.evaluate("mapInteractionsDomain.captureCamera()")
        save("Whole sheet")
        assert page.evaluate(f"{closer}.openContinent({number})")
        page.wait_for_function(f"{closer}.captureMap()")
        expect(page.locator("#continent-stage")).not_to_have_attribute("data-flying", "true")
        page.evaluate(f"{closer}.zoomBy(2)")
        detail = page.evaluate(f"{closer}.captureMap()")
        assert detail["zoom"] > 1
        save("On the coast")
        reopen()
        page.locator("#btn-zoom-reset").click()
        page.wait_for_function("mapInteractionsDomain.captureCamera().zoom < 1.1")
        before = page.locator("#active-map-img").bounding_box()
        restore("Whole sheet")
        assert page.evaluate("mapInteractionsDomain.captureCamera()") == pytest.approx(camera, abs=.001)
        assert page.locator("#active-map-img").bounding_box()["width"] > before["width"] * 1.5
        restore("On the coast")
        expect(page.locator("#continent-stage")).to_be_visible()
        expect(page.locator("#continent-stage")).not_to_have_attribute("data-flying", "true")
        actual = page.evaluate(f"{closer}.captureMap()")
        assert actual["number"] == number
        assert actual["zoom"] == pytest.approx(detail["zoom"], abs=.01)
    finally:
        atlas_page.leave()
        shutil.rmtree(folder)


def test_saved_views_status_keeps_a_readable_line_at_the_largest_text(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    page.evaluate("atlasAppSettings.set({appearance: {textScale: 1.25, language: 'de'}})")
    page.locator('#btn-map-views').click()
    expect(page.locator('#saved-map-save')).to_be_enabled()
    row = page.locator('.saved-map-status-row').bounding_box()
    status = page.locator('#saved-map-status').bounding_box()
    tour = page.locator('#saved-map-tour').bounding_box()
    assert status['width'] > 180, status
    assert tour['x'] + tour['width'] <= row['x'] + row['width'] + 1, (tour, row)
