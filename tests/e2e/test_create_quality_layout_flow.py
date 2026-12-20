"""Create controls stay readable and operable in short and narrow authoring windows."""
import re

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape
from clipped_text import format_rows, scan
from test_brief_describe_choices_flow import _describe

pytestmark = pytest.mark.e2e


def _read_menu(page, menu):
    menu.scroll_into_view_if_needed()
    rows = [row for row in scan(page) if row['selector'] == '#' + menu.get_attribute('id')]
    assert not rows, format_rows(rows)


@pytest.mark.viewports("desktop", reason="resizes the same disc form and keeps its selected options")
def test_both_disc_faces_and_lighting_choices_fit_in_every_language(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'disc')
    faces = page.locator('#disc-face-count')
    faces.select_option('two')
    light = page.locator('#disc-light')
    for width, height in ((1280, 800), (390, 844)):
        page.set_viewport_size({'width': width, 'height': height})
        for lang in ('de', 'fr', 'es', 'pt', 'pl', 'en'):
            page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", lang)
            expect(page.locator('html')).to_have_attribute('lang', lang)
            _read_menu(page, faces)
            for value in ('flip', 'edge'):
                light.select_option(value)
                _read_menu(page, light)


@pytest.mark.viewports("desktop", reason="resizes the same brief to laptop and docked widths")
def test_land_and_peoples_menus_have_room_in_the_brief(atlas_page):
    page = _describe(atlas_page)
    for width, height, lang, section, menu_id in (
        (960, 640, 'en', 'land', 'brief-land'),
        (1280, 800, 'de', 'peoples', 'brief-lore'),
    ):
        page.set_viewport_size({'width': width, 'height': height})
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", lang)
        expect(page.locator('html')).to_have_attribute('lang', lang)
        page.locator(f'#brief-tab-{section}').click()
        _read_menu(page, page.locator('#' + menu_id))


@pytest.mark.viewports("compact", reason="the compact workshop scrolls as one dialog")
@pytest.mark.parametrize('shape,dialog_id', [('flat','flat-world'), ('torus','torus'), ('ringworld','ringworld')])
def test_advancing_a_scrolled_workshop_shows_the_new_step_heading(atlas_page, shape, dialog_id):
    page = atlas_page.page
    open_library_shape(page, shape)
    dialog = page.locator(f'#{dialog_id}-dialog')
    # Read all of the step, including its preview, then continue by keyboard.
    dialog.evaluate('sheet => {sheet.scrollTop = sheet.scrollHeight}')
    next_step = dialog.locator('.ringworld-footer button').filter(has_text='Next:')
    next_step.focus()
    next_step.press('Enter')
    heading = dialog.locator('.ring-steps-intro h3')
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport(ratio=1)


@pytest.mark.viewports("desktop", reason="keyboard focus is independent of viewport")
def test_keyboard_ring_switch_keeps_focus_on_the_selected_ring(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=ring_arrangement]').select_option('system')
    other = dialog.locator('.ring-system-tab[aria-pressed=false]').first
    index = other.get_attribute('data-ring-index')
    other.press('Enter')
    selected = dialog.locator(f'.ring-system-tab[data-ring-index="{index}"]')
    expect(selected).to_have_attribute('aria-pressed', 'true')
    expect(selected).to_be_focused()


@pytest.mark.viewports("desktop", reason="uses a docked window and a physical wheel")
def test_drawn_earth_region_build_buttons_are_reachable_by_scrolling(atlas_page):
    page = _describe(atlas_page)
    page.set_viewport_size({'width': 960, 'height': 640})
    page.locator('#btn-create-earth').click()
    card = page.locator('#create-earth-card')
    card.locator('[data-earth-region]').select_option('box')
    image = card.locator('[data-earth-box-image]')
    expect(image).to_be_visible()
    # A Playwright click would scroll even overflow:hidden into view. An
    # author with a mouse needs an actual scroll container.
    frame = card.locator('[data-earth-box-layer]').bounding_box()
    page.mouse.move(frame['x'] + 30, frame['y'] + 25)
    page.mouse.wheel(0, 1200)
    tier = card.locator('[data-earth-tier=quick]')
    expect(tier).to_be_in_viewport(ratio=1)
    assert tier.evaluate("""button => {
        const box = button.getBoundingClientRect();
        return button.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
    }""")


@pytest.mark.viewports("desktop", reason="the brief and candidate use the same built-in geography checks")
def test_default_geography_checks_follow_the_interface_language(atlas_page):
    page = _describe(atlas_page)
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    checks = page.locator('#brief-reading .thesis-search-contract .thesis-checklist')
    expect(checks).to_contain_text('Vielfalt der Großkontinente')
    expect(checks).to_contain_text('≥ 3 und ≤ 7')
    expect(checks).to_contain_text('Keine übermächtige Landmasse')


@pytest.mark.viewports("desktop", reason="per-ring candidates survive changes to the number of rings")
def test_resizing_the_system_preserves_the_surviving_rings_candidates(atlas_page):
    from browser_helpers import ring_step

    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=ring_arrangement]').select_option('system')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('8616')
    dialog.locator('[name=count]').select_option('3')
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    cards = dialog.locator('.ringworld-cards article')
    expect(cards).to_have_count(3, timeout=90000)
    cards.nth(1).get_by_role('button', name='Select', exact=True).click()
    ring_step(dialog, 'size')
    dialog.locator('[name=system_ring_count]').select_option('4')
    ring_step(dialog, 'candidates')
    expect(cards).to_have_count(3)
    expect(cards.nth(1).get_by_role('button', name='Selected', exact=True)).to_have_attribute('aria-pressed', 'true')


@pytest.mark.viewports("desktop", reason="open the German workshop at laptop width")
def test_shared_detail_button_fits_the_german_ring_workshop(atlas_page):
    from browser_helpers import ring_step
    page = atlas_page.page
    page.set_viewport_size({'width': 1280, 'height': 800})
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    atlas_page.reload()
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=ring_arrangement]').select_option('system')
    ring_step(dialog, 'candidates')
    button = dialog.get_by_role('button', name='Diesen Detailgrad für alle Ringe übernehmen')
    button.scroll_into_view_if_needed()
    assert not [row for row in scan(page) if row['text'] == button.inner_text()]


@pytest.mark.viewports("desktop", reason="the docked brief shares width with its live reading")
def test_docked_planet_tiles_and_simulation_help_fit(atlas_page):
    page = _describe(atlas_page)
    page.set_viewport_size({'width': 960, 'height': 640})
    for section, selector in [('planet', '#planet-pills'), ('advanced', '.setting-help')]:
        page.locator(f'#brief-tab-{section}').click()
        page.locator(selector).first.wait_for(state='attached')
        rows = [row for row in scan(page) if selector in row['selector']]
        assert not rows, format_rows(rows)
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    page.locator('#brief-tab-planet').click()
    expect(page.locator('#planet-pills')).to_contain_text('Treibhausozean')
    rows = [row for row in scan(page) if '#planet-pills' in row['selector']]
    assert not rows, format_rows(rows)


@pytest.mark.viewports("desktop", reason="hover help follows the active candidate and brush controls")
def test_workshop_candidate_and_draw_controls_explain_their_effects(atlas_page):
    from browser_helpers import ring_step
    page = atlas_page.page

    def explains(control):
        assert control.evaluate("el => Boolean(AtlasUiHints.instance.explanationFor(el).trim())")

    open_library_shape(page, 'flat')
    dialog = page.locator('#flat-world-dialog')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=count]').select_option('3')
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    card = dialog.locator('.ringworld-cards article').first
    card.wait_for(timeout=90000)
    for selector in ('.planar-preview-button', '[data-control^=select]', '[data-control^=keep]'):
        explains(card.locator(selector))
    dialog.locator('[data-panel-close]').click()
    atlas_page.open_workspace('create', 'explorer')
    page.locator('[data-route-choice=import]').click()
    purpose = page.locator('[data-route-choice=writing]')
    if purpose.is_visible():
        purpose.click()
    page.locator('#btn-draw-world').click()
    page.wait_for_function('worldCanvasDomain.state.field')
    # Use the seeded Starting shape action so Apply is enabled. A blank
    # canvas offers the separate disabled reason until it has usable land.
    page.evaluate('worldCanvasDomain.scatterContinents(8616)')
    expect(page.locator('#world-canvas-apply')).to_be_enabled()
    for field in ('radius', 'strength', 'hardness', 'wrap', 'save-format', 'download', 'apply'):
        explains(page.locator('#world-canvas-' + field))


@pytest.mark.viewports("desktop", "compact", reason="the initial chooser shares the Earth card's space")
def test_opening_earth_from_start_puts_away_the_route_choices_until_closed(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    chooser = page.locator('#create-start')
    expect(chooser).to_be_visible()
    earth = page.locator('#create-start-earth')
    earth.click()
    expect(page.locator('#create-earth-card')).to_be_visible()
    expect(earth).to_have_accessible_name("← Back")
    expect(chooser.locator("#create-start-choices")).to_be_hidden()
    expect(page.locator('#brief-tab-planet')).to_be_hidden()
    earth.click()
    expect(earth).to_have_accessible_name("Start with Earth")
    expect(chooser).to_be_visible()
    expect(chooser.locator('[data-route-choice=generate]')).to_be_visible()


@pytest.mark.viewports("desktop", reason="the German Build field shares a docked window with the preview")
def test_docked_flat_build_shows_the_whole_lore_choice(atlas_page):
    from browser_helpers import ring_step
    page = atlas_page.page
    page.set_viewport_size({'width': 960, 'height': 640})
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    atlas_page.reload()
    open_library_shape(page, 'flat')
    dialog = page.locator('#flat-world-dialog')
    ring_step(dialog, 'build')
    _read_menu(page, dialog.locator('#flat-world-generated-lore'))


@pytest.mark.viewports("desktop", reason="record a history and reopen it in a docked window")
def test_docked_deep_time_shows_the_saved_run_description(atlas_page):
    from test_deep_time_jobs_flow import _editor
    page = _editor(atlas_page)
    page.locator('#history-resolution').select_option('120')
    page.locator('#history-duration').select_option('300')
    page.locator('#btn-run-history').click()
    expect(page.locator('#history-run-status')).to_contain_text('Recorded', timeout=90000)
    page.set_viewport_size({'width': 960, 'height': 640})
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    menu = page.locator('#history-saved')
    _read_menu(page, menu)
    expect(menu).to_be_in_viewport(ratio=1)


@pytest.mark.viewports("desktop", reason="the docked coastline preview and its options share the available width")
def test_docked_import_shows_the_recommended_reading(atlas_page):
    from test_import_candidates_flow import _coastline, _import
    page = _describe(atlas_page)
    page.set_viewport_size({'width': 960, 'height': 640})
    _import(page, 'islands.png', _coastline())
    menu = page.locator('[data-import-kind]')
    for lang in ('de', 'fr', 'es', 'pt', 'pl', 'en'):
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", lang)
        expect(page.locator('html')).to_have_attribute('lang', lang)
        expect(menu).to_have_value('auto')
        menu.scroll_into_view_if_needed()
        selected_text = menu.locator('option:checked').text_content()
        rows = [row for row in scan(page) if row['text'] == selected_text]
        assert not rows, format_rows(rows)


@pytest.mark.viewports("desktop", reason="a docked search and Build share space with their side panels")
def test_docked_candidate_cards_show_their_numbers_and_build_labels(atlas_page):
    page = _describe(atlas_page)
    page.set_viewport_size({'width': 960, 'height': 640})
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    page.locator('#btn-roll-batch').click()
    cards = page.locator('#seed-grid .candidate-pick')
    cards.first.click(timeout=120000)
    for selector in ('.candidate-pick', '.create-choose-neighbour'):
        if selector == '.create-choose-neighbour':
            page.locator('#btn-create-to-choose').click()
        for lang in ('en', 'de'):
            page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", lang)
            expect(page.locator('html')).to_have_attribute('lang', lang)
            page.locator(selector).first.scroll_into_view_if_needed()
            clipped = [r for r in scan(page) if selector in r['selector']]
            assert not clipped, format_rows(clipped)


@pytest.mark.viewports("desktop", reason="uses the Advanced sheet, then follows a real search into Build")
def test_question_filters_and_build_shortlist_explain_their_actions(atlas_page):
    page = _describe(atlas_page)
    page.locator('#brief-tab-advanced').click()
    chip = page.locator('[data-settings-question]').first
    if not chip.is_visible():
        page.locator('#btn-settings-questions').click()
    expect(chip).to_be_visible()
    assert 'Filter the settings' in chip.evaluate("e=>AtlasUiHints.instance.explanationFor(e)")
    chip.click()
    assert 'Clear this question' in chip.evaluate("e=>AtlasUiHints.instance.explanationFor(e)")
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    page.locator('#btn-roll-batch').click()
    page.locator('#seed-grid .candidate-pick').first.click(timeout=120000)
    page.locator('#btn-create-to-choose').click()
    neighbour = page.locator('#create-choose-strip button').first
    expect(neighbour).to_be_visible()
    assert 'map and build options' in neighbour.evaluate("e=>AtlasUiHints.instance.explanationFor(e)")


@pytest.mark.viewports("desktop", reason="the native placement and shortlist choices follow live language changes")
def test_import_placement_and_each_shortlist_length_explain_the_consequence(atlas_page):
    from test_import_candidates_flow import _coastline, _import
    page = _describe(atlas_page)
    _import(page, 'qa-islands.png', _coastline())
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-extent][value=region]').check()
    menu = page.locator('[data-import-fill]')
    expect(menu).to_be_visible()
    for lang in ('en', 'de', 'fr', 'es', 'pt', 'pl'):
        page.evaluate("lang=>atlasAppSettings.set({appearance:{language:lang}})", lang)
        expect(page.locator('html')).to_have_attribute('lang',lang)
        expected = page.evaluate("AtlasInterfaceLanguage.t('Fill the area beyond your map with ocean.')")
        expect(menu.locator('option[value=ocean]')).to_have_attribute('title',expected)
        assert menu.locator('option[value=generated]').get_attribute('title')
        for option in page.locator('#import-choices-count option').all():
            count = option.get_attribute('value')
            expected = page.evaluate("key=>AtlasInterfaceLanguage.t(key)",
                                     f'Compare up to {count} versions when you next search for candidates.')
            expect(option).to_have_attribute('title',expected)


@pytest.mark.viewports("desktop", reason="tests drawing, playback and regional controls in the real application")
def test_regional_navigation_and_deep_time_actions_have_explanations(atlas_page):
    from test_deep_time_jobs_flow import _editor
    page = _editor(atlas_page)
    brush = page.locator('#history-brush')
    assert 'start of the cycle' in brush.evaluate("e=>AtlasUiHints.instance.explanationFor(e)")
    # Disabled actions have a separate explanation of what they are waiting for.
    # Their action text must remain available once enabled.
    controls = (
        'btn-region-back-to-describe','btn-region-back-to-candidates','btn-region-build','btn-disc-another',
        'btn-close-history-editor','history-brush-size','history-eraser','history-clear','history-clear-all',
        'history-undo','history-redo','history-generated','history-adopt-plates','history-saved',
        'history-timeline','history-play-toggle','history-play-speed','history-play-loop',
        'btn-select-era','btn-promote-era','btn-continue-history','btn-continue-history-200','btn-continue-history-400',
    )
    for control_id in controls:
        action = page.locator('#' + control_id).get_attribute('data-tip')
        assert action, control_id
    for option in page.locator('#history-play-speed option').all():
        assert option.get_attribute('title'), option.text_content()
    for button in page.locator('[data-history-event-filter]').all():
        assert button.evaluate("e=>Boolean(e.title || AtlasUiHints.instance.explanationFor(e))")


@pytest.mark.viewports("desktop", reason="the sizes are said by the server's messages, not laid out")
def test_create_and_real_earth_say_sizes_with_the_german_decimal_mark(atlas_page):
    """German read "14.1 GiB": the size was English text the page could not
    write again (QA116S turn 2)."""
    page = _describe(atlas_page)
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    english = re.compile(r'\d\.\d+\s*[GMK]iB')
    sizes = page.locator('[data-make-memory]')
    expect(sizes.first).to_contain_text('iB', timeout=15000)
    said = ' '.join(sizes.all_text_contents())
    assert not english.search(said), said
    page.locator('#btn-create-earth').click()
    card = page.locator('#create-earth-card')
    card.locator('[data-earth-tier=quick]').hover()
    status = card.locator('[data-earth-status]')
    expect(status).to_contain_text('GiB', timeout=15000)
    assert re.search(r'\d,\d GiB', status.text_content()), status.text_content()
    assert not english.search(status.text_content()), status.text_content()
