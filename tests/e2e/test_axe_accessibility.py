"""WCAG A/AA accessibility of the actual workspace surfaces, without waivers."""
from __future__ import annotations

from tests.e2e.map_shell import open_world_export_formats
import os
from pathlib import Path
import re

import pytest

from axe_probe import audit
from e2e.selection import rotation_seed
from e2e.candidate_helpers import candidate_grid  # noqa: F401

pytestmark = pytest.mark.e2e
SURFACES = ('library', 'create', 'map', 'codex', 'travel', 'campaign',
            'chronicle', 'manuscript', 'settings', 'city-builder', 'continent', 'disc-sheet')
#: What Delta V16 added or changed, each opened in its fullest resting state:
#: the palette and App settings with a search made, the Library as a list
#: with a card's More menu open, the shortcut sheet, the World map's Tools
#: grid, the Name forge, Measure's instruments, a data view's key with its
#: histogram and the Compare divider, the Labs, the campaign table with its
#: bestiary, calendars and board clocks, the arms editor, the Outline's
#: corkboard with Read aloud, a tongue card's letter chart, and Scene
#: Studio's Room tool and stamps.
V16_SURFACES = ('palette', 'settings-find', 'library-list', 'shortcut-sheet', 'map-tools',
                'name-forge', 'measure', 'compare-key', 'climate-lab', 'erosion-lab',
                'campaign-open', 'calendars', 'board-clocks', 'arms', 'corkboard',
                'tongue-chart', 'scene-room')

CONTINENT_WORLD_ID = 'world_axe_continent'

#: Both themes on release day and in a plain `pytest` run (every layout); a
#: rotated gate run audits one theme, the other on the next rotation. Only
#: colour-contrast findings differ between themes.
_ROTATION = rotation_seed()
THEMES = ['dark', 'light'] if _ROTATION is None else [['dark', 'light'][_ROTATION % 2]]


def _continent_world():
    """A Sketch world with its smallest continent generated, built once a session."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / CONTINENT_WORLD_ID
    if not (world_dir / 'world_data.npz').exists():
        cfg, _ = enforce_studio_quality(get_preset_config('balanced'), tier='sketch')
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=CONTINENT_WORLD_ID, seed=11,
                        name='Axe Continent World', project_status='completed')
        record_revision(str(world_dir), kind='generate', label='Sketch',
                        resolved_config=read_json(str(world_dir / 'world_config.json'), {}))
    rows = list_continents(str(world_dir))['continents']
    smallest = min(rows, key=lambda row: (row['levels']['standard']['tile_count'], row['area_km2']))
    if smallest['status'] != 'generated':
        generate(str(world_dir), smallest['number'])
    rebuild_index()
    return smallest['number']


def _settle(page):
    # The pointer leaves what it pressed and colours finish changing: axe
    # reads a colour mid-transition as low contrast.
    page.mouse.move(1, 1)
    page.wait_for_function('() => document.getAnimations().every(a => a.playState !== "running")')
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')


def _save_measurement(atlas_page):
    from world import map_measurements
    world = str(atlas_page.server.world_dir)
    current = {k: v for k, v in map_measurements.read(world).items() if k != 'exists'}
    map_measurements.save(world, {**current, 'sequence': 1, 'items': [
        {'id': 'm1', 'number': 1, 'name': 'Old road', 'colour': 0, 'closed': False, 'hidden': False,
         'points': [{'lat': 10.0, 'lon': 10.0}, {'lat': 12.0, 'lon': 14.0}]}]})


def _open_world_v16(atlas_page, surface):
    page = atlas_page.page
    if surface == 'measure':
        _save_measurement(atlas_page)
    atlas_page.open_fixture_world()
    if surface == 'map-tools':
        page.locator('#map-tools-menu > summary').click()
        page.locator('#btn-name-forge').wait_for(state='visible')
    elif surface == 'name-forge':
        atlas_page.open_world_tool('#btn-name-forge')
        page.locator('#name-forge-list li').first.wait_for(state='visible')
    elif surface == 'measure':
        atlas_page.open_world_tool('#btn-map-measure')
        # Below 900 px the instruments fold behind Profile and view
        # (63e71bc3d); unfold them so axe reads them on a phone too.
        fold = page.locator('#btn-measure-instruments')
        if fold.is_visible():
            fold.click()
        page.locator('#map-measure-instruments').wait_for(state='visible')
    elif surface == 'compare-key':
        # Rainfall, so the key carries its histogram strip, compared with
        # another world-map drawing at the divider.
        page.evaluate("""() => {
          const views = (state.mapCatalog || []).filter(view => view.available && view.layout === 'world-map');
          const data = views.find(view => /rain|precip/i.test(view.id)) || views[1];
          selectMapView(data.id);
        }""")
        atlas_page.wait_for_map_ready()
        page.evaluate("""() => AtlasMapCompareController.show(
          AtlasMapCompare.comparable(state.mapCatalog, state.activeLayer)[0].id)""")
        # Compare with opens Split view, the World map's one comparison.
        page.locator('.map-split-labels').wait_for(state='visible')
    else:
        atlas_page.open_world_tool(f'#btn-{surface}')
        page.locator(f'#{surface}-panel:not(.hidden)').wait_for(state='visible')
        if surface == 'erosion-lab':
            # The panel opens before the catalogue and its help targets arrive.
            page.locator('label[for="erosion-control-glacial"] > .hint-mark').wait_for(state='visible')


def _open_campaign_v16(atlas_page, surface):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    if surface == 'campaign-open':
        # Every disclosure open: the bestiary, the clock's calendar, the
        # session sheet's tools and the rest.
        page.evaluate("""() => document.querySelectorAll('#tab-campaign details').forEach(
          node => { node.open = true; })""")
        page.locator('#campaign-bestiary').wait_for(state='visible')
    elif surface == 'calendars':
        page.get_by_role('button', name='Design calendars', exact=True).click()
        page.locator('#calendar-designer').wait_for(state='visible')
    else:
        page.locator('#campaign-play-tab').click()
        page.locator('#campaign-board-open').click()
        page.locator('#campaign-board-lanes [data-card-add]').first.click()
        page.locator('#campaign-board-editor [data-card-field="clock_segments"]').select_option('6')
        page.locator('#campaign-board-lanes [data-clock-tick]').first.wait_for(state='visible')


def _open_corkboard(atlas_page):
    from e2e.browser_helpers import open_book_menu
    from world.manuscript import create_book, create_chapter
    page = atlas_page.page
    world = atlas_page.server.world_dir
    book = 'Axe corkboard'
    if not (world / 'codex' / 'novels' / book).exists():
        create_book(str(world), book)
        create_chapter(str(world), book, 'The Ford', markdown='Ilse crossed at dawn.\n')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ford').wait_for()
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-outline-corkboard').click()
    page.locator('.ms-cork-card').first.wait_for(state='visible')


def _open_v16(atlas_page, surface):
    page = atlas_page.page
    if surface == 'palette':
        page.keyboard.press('ControlOrMeta+k')
        page.locator('.cmdk:not([hidden]) .cmdk-input').first.fill('map')
    elif surface == 'settings-find':
        page.locator('[data-app-settings-launcher]:visible').first.click()
        page.locator('#app-settings').wait_for(state='visible')
        page.locator('#app-settings-find').fill('motion')
        page.wait_for_function("document.getElementById('app-settings-find-count').textContent.trim()")
    elif surface == 'library-list':
        page.locator('[data-library-layout="list"]').click()
        page.locator('#archive-grid.is-list').wait_for(state='visible')
        page.locator('#archive-grid [data-card-more]').first.click()
        page.locator('#archive-grid .card-more-menu:not([hidden])').first.wait_for(state='visible')
    elif surface == 'shortcut-sheet':
        page.keyboard.press('?')
        page.locator('.cmdk-cheat:not([hidden])').wait_for(state='visible')
    elif surface in ('map-tools', 'name-forge', 'measure', 'compare-key', 'climate-lab', 'erosion-lab'):
        _open_world_v16(atlas_page, surface)
    elif surface in ('campaign-open', 'calendars', 'board-clocks'):
        _open_campaign_v16(atlas_page, surface)
    elif surface == 'arms':
        from test_write_flow import _open_lore_section
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'dossier')
        _open_lore_section(page, 'Realm details')
        page.locator('#le-realm-select').select_option('realm_0')
        _open_lore_section(page, 'Arms')
        page.wait_for_function("document.getElementById('le-arms-image')?.naturalWidth > 0")
    elif surface == 'corkboard':
        _open_corkboard(atlas_page)
    elif surface == 'tongue-chart':
        page.evaluate("switchTab('explorer')")
        page.locator('#tab-explorer.active').wait_for(state='visible')
        page.evaluate("tonguesDomain.add({name: 'Strakish', flavours: {norse: 2}})")
        card = page.locator('.tongue-card').last
        sounds = card.locator('details.tongue-sounds')
        if not sounds.evaluate('el => el.open'):
            sounds.locator('summary').click()
        card.locator('[data-tongue-chart-toggle]').click()
        card.locator('.tongue-chart-rows').wait_for(state='visible')
    elif surface == 'scene-room':
        import shutil
        from test_standalone_scene_flow import navigating
        shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
        with navigating(atlas_page):
            page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
        page.get_by_role('button', name='Create scene', exact=True).click()
        page.wait_for_function(
            "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
        page.locator('#render-object-canvas').focus()
        page.keyboard.press('r')
        page.wait_for_function("document.getElementById('render-object-mode').value === 'room'")
        # Focusing the canvas scrolled the tools under the page's sticky
        # header; an author reads them from the top.
        page.evaluate('() => document.scrollingElement.scrollTo(0, 0)')
    _settle(page)


def _open(atlas_page, surface):
    page = atlas_page.page
    if surface in V16_SURFACES:
        return _open_v16(atlas_page, surface)
    if surface == 'library':
        return
    if surface == 'city-builder':
        from test_standalone_scene_flow import navigating
        with navigating(atlas_page):
            page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
        page.wait_for_function('!!window.CartoVoxCityBuilder')
        page.locator('#city-settings-toggle').click()
        page.locator('#city-population').fill('3000')
        page.get_by_role('button', name='Generate city', exact=True).click()
        page.wait_for_function('() => document.getElementById("city-status").textContent.startsWith("Planned ")',
                               timeout=120_000)
        # The pointer leaves the button it pressed, and its colours finish
        # changing: axe reads a colour mid-transition as low contrast.
        page.mouse.move(1, 1)
        page.wait_for_function('() => document.getAnimations().every(a => a.playState !== "running")')
        return
    if surface == 'continent':
        number = _continent_world()
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{CONTINENT_WORLD_ID}"]').click()
        page.locator('#tab-studio.active').wait_for(state='visible', timeout=240_000)
        atlas_page.wait_for_map_ready()
        page.wait_for_function('() => window.AtlasContinentMaps?.instance')
        page.evaluate('number => AtlasContinentMaps.instance.openContinent(number)', number)
        page.wait_for_function("""() => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
        }""", timeout=60_000)
        return
    if surface == 'disc-sheet':
        atlas_page.open_workspace('create', 'explorer')
        page.locator('#create-start-question').filter(
            has_text='How do you want to begin?').wait_for(state='visible')
        # A disc opens on its own sheet: no purpose is asked (d1505f1db).
        page.get_by_role('button', name='A disc world').first.click()
        page.locator('#create-region[data-region-shape="disc"]').wait_for(state='visible')
        page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        return
    if surface == 'create':
        atlas_page.open_workspace('create', 'explorer')
    elif surface == 'settings':
        page.evaluate("openAdvancedSettings()")
        page.locator('#tab-explorer.active').wait_for(state='visible')
        page.locator('#brief-section-advanced').wait_for(state='visible')
    elif surface == 'manuscript':
        atlas_page.open_fixture_world()
        page.evaluate("switchTab('manuscript')")
        page.locator('#tab-manuscript.active').wait_for(state='visible')
    else:
        atlas_page.open_fixture_world()
        tabs = {'map': 'studio', 'codex': 'dossier', 'travel': 'travel',
                'campaign': 'campaign', 'chronicle': 'chronicle'}
        page.evaluate('tab=>switchTab(tab)', tabs[surface])
        page.locator(f'#tab-{tabs[surface]}.active').wait_for(state='visible')
        if surface == 'travel':
            page.locator('.travel-alternative.active').wait_for(state='visible')
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')


@pytest.mark.parametrize('surface', SURFACES + V16_SURFACES)
@pytest.mark.parametrize('theme', THEMES)
def test_workspaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    atlas_page.set_theme(theme)
    _open(atlas_page, surface)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(atlas_page.page, directory / name / 'axe.json')


#: What landed late in Delta V16, each opened where an author meets it: the
#: lore sets' page preview, the campaign starters, an inn's card, a journey
#: of two legs with its road rolled, the treasure map and game engine pack
#: dialogs, a Compendium page with its More menu open, Chronicle lifelines,
#: the Outline's threads, a research picture beside its chapter, a line said
#: in a tongue, Scene Studio's room key and animated battle map, and Render
#: Studio's symbol packs, coast styles and Decorate the seas.
V16_LATE_SURFACES = ('lore-starters', 'campaign-starters', 'inn-card', 'travel-legs', 'treasure-map',
                     'engine-pack', 'compendium-more', 'lifelines', 'threads', 'research-shelf',
                     'say-it-in', 'room-key', 'render-symbols')
PNG_DOT = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=='


def _late_book(atlas_page, title, chapters):
    from world.manuscript import create_book, create_chapter
    world = atlas_page.server.world_dir
    if not (world / 'codex' / 'novels' / title).exists():
        create_book(str(world), title)
        for name, text in chapters:
            create_chapter(str(world), title, name, markdown=text)
    return world


def _late_manuscript(atlas_page, book, first):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text=first).wait_for()
    return page


def _late_writing(atlas_page, surface):
    import base64
    import json
    from compendium_helpers import open_compendium_section
    from e2e.browser_helpers import open_book_menu
    from e2e.browser_helpers import open_manuscript_panel
    page = atlas_page.page
    world = atlas_page.server.world_dir
    if surface == 'lifelines':
        from world.manuscript.characters import create_character
        create_character(str(world), 'Mara Venn', {'born': 'Year 2', 'house': 'Venn'})
        (world / 'historical_map.json').write_text(json.dumps({'schema_version': 1, 'active_era_id': 'early', 'eras': [
            {'id': 'early', 'title': 'Early', 'start_year': 0, 'end_year': 40, 'events': [
                {'id': 'fair', 'title': 'First Fair', 'year': 12, 'type': 'politics', 'participants': ['Mara Venn'],
                 'geometry': {'type': 'point', 'coordinates': [0, 0]}}]}]}))
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'dossier')
        atlas_page.open_tab('chronicle')
        page.locator('#chronicle-date-views > summary').click()
        page.locator('#chronicle-date-view').select_option('lifelines')
        page.locator('#chronicle-date-content .date-lifelines > li').first.wait_for(state='visible')
    elif surface == 'threads':
        from world.manuscript.books import update_manuscript
        _late_book(atlas_page, 'Axe threads', [
            ('Door', 'The <!-- atlas:note id=n1 -->door was locked<!-- /atlas:note -->.\n'),
            ('Key', 'The key turned.\n')])
        update_manuscript(str(world), {'action': 'set_note', 'book': 'Axe threads', 'chapter': 'Door', 'note': 'n1',
                                       'text': '', 'thread': 'Locked door', 'role': 'setup'})
        _late_manuscript(atlas_page, 'Axe threads', 'Door')
        open_book_menu(page)
        page.locator('#manuscript-outline-toggle').click()
        page.locator('#manuscript-outline-threads').click()
        page.locator('.ms-thread-lane .ms-thread-mark').first.wait_for(state='visible')
    elif surface == 'research-shelf':
        _late_book(atlas_page, 'Axe research', [('Opening', 'She studied the harbour.\n')])
        _late_manuscript(atlas_page, 'Axe research', 'Opening')
        open_manuscript_panel(page, 'draft')
        box = page.locator('#manuscript-research')
        picture = atlas_page.server.data_root / 'Harbour sketch.png'
        picture.write_bytes(base64.b64decode(PNG_DOT))
        box.locator('[data-research-input]').set_input_files(str(picture))
        box.locator('.ms-research-item [data-research-open]').first.click()
        page.locator('#manuscript-research-viewer .ms-research-picture').wait_for(state='visible')
    elif surface == 'say-it-in':
        path = world / 'world_summary.json'
        summary = json.loads(path.read_text())
        summary['names']['tongues'] = {'vahlen': {'label': 'Vahlen', 'hearth_names': ['Westhaven'], 'loans': []}}
        path.write_text(json.dumps(summary))
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'dossier')
        open_compendium_section(page, 'gazetteer')
        page.locator('#gazetteer-search').fill('Vahlen')
        page.locator('#gazetteer-results [data-gazetteer-id="tongues:vahlen"]').click()
        box = page.locator('[data-tongue-say="vahlen"]')
        box.locator('[data-tongue-say-text]').fill('We guard the road of Westhaven')
        box.get_by_role('button', name='Say it').click()
        page.wait_for_function("""() => { const img = document.querySelector('[data-tongue-say-result] .ms-tongue-figure img');
          return img && img.complete && img.naturalWidth > 0; }""")
    elif surface == 'compendium-more':
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'dossier')
        open_compendium_section(page, 'gazetteer')
        page.locator('#gazetteer-results [data-gazetteer-id]').first.click()
        page.locator('#gazetteer-more-button').click()
        page.locator('#gazetteer-more-items [role="menuitem"]').first.wait_for(state='visible')
    else:
        # The lore sets, offered to a Compendium of generated pages only,
        # with the GM's world book's pages previewed.
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'dossier')
        open_compendium_section(page, 'lore')
        panel = page.locator('#lore-starters')
        panel.locator('[data-lore-starter-set="gm_world_book"]').click()
        panel.locator('[data-lore-starter-item]').first.wait_for(state='visible')


def _late_table(atlas_page, surface):
    import json
    page = atlas_page.page
    if surface == 'campaign-starters':
        (atlas_page.server.world_dir / 'campaigns.json').unlink(missing_ok=True)
        atlas_page.open_fixture_world()
        atlas_page.open_tab('campaign')
        page.locator('#campaign-starters [data-campaign-starter]').first.wait_for(state='visible')
    elif surface == 'inn-card':
        atlas_page.open_fixture_world()
        path = atlas_page.world_dir_now() / 'world_summary.json'
        summary = json.loads(path.read_text(encoding='utf-8'))
        summary.setdefault('names', {})['languages'] = {'C1': 'vahlen', 'C2': 'vahlen'}
        path.write_text(json.dumps(summary), encoding='utf-8')
        page.wait_for_function('Boolean(globalThis.AtlasTownServices)')
        page.evaluate("AtlasTownServices.open({place: {id: 'C1', name: 'Westhaven'}})")
        page.locator('#town-services [data-town-inn]').first.click()
        page.locator('#town-services-body').filter(has_text='Bill of fare').wait_for(state='visible')
    elif surface == 'travel-legs':
        # Two legs by way of a stop, the journal shown and its road rolled.
        atlas_page.open_fixture_world()
        atlas_page.open_fixture_journey_setup()
        page.locator('#travel-start').select_option('C1')
        page.locator('#travel-end').select_option('C1')
        page.locator('#travel-mode').select_option('foot')
        page.locator('#travel-itinerary > summary').click()
        page.locator('#travel-add-stop').click()
        page.locator('#travel-stops [data-travel-stop-place]').select_option('s1')
        page.locator('#travel-solve').click()
        page.locator('.travel-itinerary-legs tr').first.wait_for(state='visible')
        page.locator('#travel-open-journal:enabled').click()
        page.locator('#travel-journal [data-travel-roll-road]').check()
        page.locator('#travel-journal [data-travel-road-reroll]').first.wait_for(state='visible')
    else:
        atlas_page.open_fixture_world()
        open_world_export_formats(page)
        page.locator('#export-dropdown-menu').wait_for(state='visible')
        if surface == 'treasure-map':
            page.locator('#btn-dl-treasure-map').click()
            page.locator('#treasure-map-download:enabled').wait_for(timeout=30_000)
        else:
            page.locator('#btn-dl-engine-pack').click()
            page.locator('#engine-pack').wait_for(state='visible')


def _late_studios(atlas_page, surface):
    page = atlas_page.page
    if surface == 'room-key':
        import shutil
        from conftest import reveal
        from test_standalone_scene_flow import navigating
        shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
        with navigating(atlas_page):
            page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
        page.get_by_role('button', name='Create scene', exact=True).click()
        page.wait_for_function(
            "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
        for selector in ('#scene-vtt', '#scene-room-key'):
            reveal(page, selector)
            page.locator(selector).evaluate('el => { el.open = true; }')
        page.wait_for_function("document.getElementById('scene-room-key-status').textContent.trim()")
        page.evaluate('() => document.scrollingElement.scrollTo(0, 0)')
    else:
        from test_cartography_flow import _open_render, reach
        _open_render(atlas_page)
        reach(page, '#symbol-packs-panel').evaluate('el => { el.open = true; }')
        page.wait_for_function("document.getElementById('symbol-pack-status').textContent.trim()")
        reach(page, '#btn-paint-decorate-seas')
        # The coastline's own style, with its coast and line pattern choices.
        coast = page.locator('[data-layer-style="coastline"][data-style-key="coast_style"]')
        if coast.count():
            reach(page, coast)


def _open_late(atlas_page, surface):
    if surface in ('lore-starters', 'compendium-more', 'lifelines', 'threads', 'research-shelf', 'say-it-in'):
        _late_writing(atlas_page, surface)
    elif surface in ('campaign-starters', 'inn-card', 'travel-legs', 'treasure-map', 'engine-pack'):
        _late_table(atlas_page, surface)
    else:
        _late_studios(atlas_page, surface)
    _settle(atlas_page.page)


@pytest.mark.viewports('desktop', reason='the late V16 surfaces are audited at one layout')
@pytest.mark.parametrize('surface', V16_LATE_SURFACES)
@pytest.mark.parametrize('theme', THEMES)
def test_late_v16_surfaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    atlas_page.set_theme(theme)
    _open_late(atlas_page, surface)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(atlas_page.page, directory / name / 'axe.json')


@pytest.mark.viewports('desktop', reason='focus order does not change with the layout')
def test_late_v16_surfaces_keep_the_keyboard_focus(atlas_page):
    """Where the focus goes when one of the late V16 surfaces opens, redraws
    or closes from the keyboard: never to the page itself."""
    from compendium_helpers import open_compendium_section
    from playwright.sync_api import expect
    page = atlas_page.page
    # An inn's card goes back to the town on the inn's own button.
    _late_table(atlas_page, 'inn-card')
    page.locator('#town-services-back').focus()
    page.keyboard.press('Enter')
    expect(page.locator('#town-services [data-town-inn]').first).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator('#town-services')).to_be_hidden()
    # The treasure map dialog, opened from the Export menu, closes back to Export.
    open_world_export_formats(page)
    page.locator('#btn-dl-treasure-map').click()
    page.locator('#treasure-map-download:enabled').wait_for(timeout=30_000)
    page.keyboard.press('Escape')
    expect(page.locator('#treasure-map-dialog')).to_be_hidden()
    expect(page.locator('#btn-export-dropdown')).to_be_focused()
    # A stop added is the next thing chosen; removed, the focus goes to Add.
    atlas_page.open_fixture_journey_setup()
    if not page.locator('#travel-itinerary').evaluate('el => el.open'):
        page.locator('#travel-itinerary > summary').click()
    page.locator('#travel-add-stop:enabled').focus()
    page.keyboard.press('Enter')
    expect(page.locator('#travel-stops [data-travel-stop-place]').last).to_be_focused()
    page.locator('#travel-stops [data-travel-stop-remove]').last.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#travel-add-stop')).to_be_focused()
    # A Compendium page's More menu: Escape goes back to More, Enter opens
    # it on its first item, which is out of the Tab order as menu items are.
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'gazetteer')
    page.locator('#gazetteer-results [data-gazetteer-id]').first.click()
    page.locator('#gazetteer-more-button').click()
    page.keyboard.press('Escape')
    expect(page.locator('#gazetteer-more-items')).to_be_hidden()
    expect(page.locator('#gazetteer-more-button')).to_be_focused()
    page.keyboard.press('Enter')
    first = page.locator('#gazetteer-more-items [role="menuitem"]').first
    expect(first).to_be_focused()
    assert first.get_attribute('tabindex') == '-1'


#: The 1.0.2 studios, labs and dialogs, each opened where an author meets it.
V102_SURFACES = {
    'realm-dashboard': ("AtlasRealmDashboard.open({document, worldId: state.activeWorldId, realm: 'C1', name: 'Westreach'})",
                        '#realm-dashboard'),
    'food-web': ("AtlasFoodWeb.open({document, worldId: state.activeWorldId})", '#food-web'),
    'props-studio': ("AtlasPropsStudio.open({document, worldId: state.activeWorldId, kind: 'broadsheet'})", '#props-studio'),
    'sky-dates': ("AtlasSkyDates.open({document, worldId: state.activeWorldId, mode: 'convert'})", '#sky-dates'),
    'print-tiles': ("AtlasPrintTiles.open({document, worldId: state.activeWorldId, scope: 'world'})", '#print-tiles'),
    'style-packs': ("document.querySelector('.map-style-packs-open').click()", '#style-packs'),
    'stamp-sketcher': ("document.querySelector('.map-stamp-sketcher-open').click()", '#stamp-sketcher'),
    'cataclysm-lab': ("document.getElementById('btn-cataclysm-lab').click()", '#cataclysm-lab-panel'),
    'contagion-map': ("document.getElementById('btn-contagion-map').click()", '#travel-contagion'),
}


@pytest.mark.viewports('desktop', reason='the 1.0.2 dialogs are audited at one layout')
@pytest.mark.parametrize('surface', sorted(V102_SURFACES))
@pytest.mark.parametrize('theme', THEMES)
def test_the_1_0_2_dialogs_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    page = atlas_page.page
    opener, selector = V102_SURFACES[surface]
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    page.wait_for_function('Boolean(globalThis.AtlasRealmDashboard && globalThis.AtlasSkyDates)')
    page.evaluate(f'() => {{ {opener}; }}')
    page.locator(selector).wait_for(state='visible')
    page.wait_for_function("""selector => {
      const layer = document.querySelector(selector);
      return layer && !layer.querySelector('.cell-loading, [aria-busy="true"]');
    }""", arg=selector)
    _settle(page)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(page, directory / name / 'axe.json', include=selector)


# The desktop review changed both the narrow and wide arrangements. Exercise the
# actual controls, including dialogs over dialogs and the worker-backed run.
UX_LAYOUTS = pytest.mark.viewports('desktop', 'minimum', reason='wide and narrow desktop arrangements')
UX_PANELS = ('library-details', 'review-update', 'export-cards', 'settings', 'all-planets',
             'start-help', 'start-issue', 'start-locate', 'empire-confirm')


def _ux_panel(app, surface, review_audit=None):
    """Return the panel and the control that should get focus back on Escape."""
    from test_title_screen_flow import launch

    page = app.page
    find = page.locator
    if surface == 'library-details':
        opener = find('#library-continue [data-world-details]')
        opener.press('Enter')
        panel = find('#library-details')
    elif surface == 'review-update':
        card = find('#archive-grid article').first
        opener = card.locator('[data-card-more]')
        opener.press('Enter')
        card.get_by_role('menuitem', name='Review update', exact=True).press('Enter')
        panel = find('#text-input-modal')
        panel.locator('.modal-foot .btn-primary').wait_for()
    elif surface == 'export-cards':
        app.open_fixture_world()
        if review_audit:
            # Export folds the map grid into its own status line.
            toggle = find('#map-view-menu > summary')
            toggle.click()
            find('#btn-map-grid').click()
            if find('#map-view-menu[open]').count():
                toggle.click()
            grid = find('#map-viewport > .map-grid-card:not(.continent-grid)')
            grid.locator('button.map-grid-mode').first.click()
            grid.locator('select.map-grid-pick').first.select_option('1000')
        opener = find('#btn-export-dropdown')
        opener.press('Enter')
        panel = find('#export-dropdown-menu')
        panel.locator('.export-intent summary').first.wait_for()
    elif surface == 'settings':
        opener = find('#app-settings-launcher')
        opener.press('Enter')
        panel = find('#app-settings')
    elif surface == 'all-planets':
        from test_brief_describe_choices_flow import _describe
        _describe(app)
        find('#brief-tab-planet').press('Enter')
        opener = find('#planet-show-all')
        opener.wait_for()
        if review_audit:
            review_audit(page, 'planet-shortlist')
        opener.press('Enter')
        panel = find('#planet-sheet')
    elif surface == 'tabletop-confirm':
        from test_tabletop_flow import open_table
        from world import scene_projects

        open_table(app, scene_projects.create('Hidden arena')['id'])
        find('#tabletop-to-vision').press('Enter')
        opener = find('#tabletop-reveal-all')
        opener.press('Enter')
        panel = find('#tabletop-confirm')
    elif surface == 'start-locate':
        page.evaluate("""() => {
          const id = 'world_moved';
          localStorage.setItem('fantasymap.activeWorldId', id);
          localStorage.setItem('cartovox.titleWorld.v1', JSON.stringify({id, name:'South Reach'}));
        }""")
        launch(app, reduced=True)
        opener = find('[data-title-action="continue"]')
        opener.press('Enter')
        panel = find('#title-missing')
    elif surface in ('start-help', 'start-issue'):
        launch(app, reduced=True)
        opener = find('[data-title-action="help"]')
        opener.press('Enter')
        panel = find('#title-help')
        if surface == 'start-issue':
            opener = find('#title-report')
            opener.press('Enter')
            panel = find('#title-issue')
    else:
        assert surface == 'empire-confirm'
        from test_standalone_scene_flow import studio_frame
        app.open_fixture_world()
        find('#map-viewport').click(button='right')
        page.get_by_role('menuitem', name='Grow empires here').click()
        frame = studio_frame(app, 'empire')
        frame.locator('#status-line').filter(has_text='Ready').wait_for(timeout=60_000)
        frame.locator('#btn-seed-cradles').press('Enter')
        frame.get_by_role('button', name='Pause', exact=True).press('Enter')
        opener = frame.locator('.run-menu summary')
        opener.press('Enter')
        frame.locator('#btn-reset').press('Enter')
        panel = frame.locator('#run-confirm')
    panel.wait_for()
    return panel, opener


@pytest.fixture
def review_audit(request):
    from contextlib import nullcontext

    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    node = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    # The release runner (pytest 9) can report failures for several sibling
    # views. Source installs on pytest 8 stop at the first failed assertion.
    subtests = request.getfixturevalue('subtests') if pytest.version_tuple >= (9,) else None

    def check(page, name):
        with subtests.test(view=name) if subtests else nullcontext():
            # Wait for the colours to settle, without waiting on decorative loops.
            page.wait_for_function("""() => document.fonts.status === 'loaded' &&
              !document.getAnimations().some(a => a instanceof CSSTransition && a.playState === 'running')""")
            audit(page, directory / node / name / 'axe.json', csp_safe=True)
    return check


@UX_LAYOUTS
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('surface', UX_PANELS + ('campaign', 'write-choice', 'scene', 'city', 'tabletop'))
def test_review_surfaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, review_audit):
    from test_standalone_scene_flow import navigating

    app = atlas_page
    page = app.page
    app.set_theme(theme)
    if surface in UX_PANELS:
        panel, _ = _ux_panel(app, surface, review_audit)
        if surface == 'review-update':
            panel.locator('#version-update-notes summary').press('Enter')
            panel.locator('.version-update-release').first.wait_for()
        if surface == 'all-planets':
            review_audit(page, surface)
            page.keyboard.press('Escape')
            page.locator('#brief-tab-advanced').click()
            radius = page.locator('#settings-body [data-setting="radius_km"]')
            radius.press('ArrowUp')
            radius.press('Tab')
            page.locator('#brief-tab-land').click()
            page.locator('#brief-tab-advanced').click()
            page.locator('#settings-changed-only:checked').wait_for()
            review_audit(page, 'advanced-changed-only')
            return
        if surface == 'export-cards':
            page.locator('.map-export-grid').wait_for()
            review_audit(page, 'export-cards')
            for mode in ('poster', 'share', 'table', 'engine', 'backup', 'formats'):
                card = panel.locator(f'summary[aria-labelledby="export-intent-{mode}"]')
                card.press('Enter')
                panel.locator('#export-sheet-back').wait_for()
                review_audit(page, mode)
                if mode == 'formats':
                    panel.locator('#export-search').fill('geojson')
                    panel.locator('#geojson-features').wait_for()
                    review_audit(page, 'export-search')
                panel.locator('#export-sheet-back').press('Enter')
            return
        if surface == 'settings':
            for tab in ('customise', 'workspace', 'editing'):
                panel.locator(f'[data-settings-section="{tab}"]').click()
                panel.locator(f'#settings-panel-{tab}').wait_for()
                page.mouse.move(1, 1)
                review_audit(page, tab)
                if tab == 'customise':
                    panel.locator('#customise-search').fill('planet')
                    panel.locator('[data-customise-show="panel:world-planet"]').wait_for()
                    review_audit(page, 'customise-search')
            return
        if surface == 'empire-confirm':
            # axe in the parent cannot inspect a separate browsing context.
            page = page.locator('#empire-frame').element_handle().content_frame()
    elif surface == 'campaign':
        app.open_fixture_world()
        app.open_tab('campaign')
        page.locator('#campaign-player-summary').wait_for()
        page.locator('#campaign-prepare-tab').press('Home')
        for tab in ('prepare', 'play', 'share'):
            if tab != 'prepare':
                page.keyboard.press('ArrowRight')
            page.locator(f'#campaign-{tab}-tab:focus[aria-selected=true]').wait_for()
            page.locator(f'#campaign-{tab}').wait_for()
            page.mouse.move(1, 1)
            review_audit(page, tab)
        return
    elif surface == 'write-choice':
        page.locator('.workspace-btn[data-workspace=write]').press('Enter')
        for tab in ('dossier', 'manuscript', 'chronicle'):
            page.locator(f'.tab-btn[data-tab="{tab}"]').press('Enter')
            page.locator(f'#tab-{tab}.active .write-choice [data-write-open]').wait_for()
            review_audit(page, tab)
        return
    elif surface == 'city':
        with navigating(app):
            page.goto(app.server.url.rstrip('/') + '/city-builder.html')
        page.wait_for_function('!!window.CartoVoxCityBuilder')
        page.locator('.studio-head').wait_for()
        review_audit(page, 'city-new')
        page.locator('#city-quick-close').click()
        page.locator('#city-expert summary').first.click()
        page.locator('#city-farming').wait_for()
        review_audit(page, 'city-fine-tune')
        page.locator('#city-population').fill('3000')
        page.locator('#city-generate').press('Enter')
        page.locator('#city-status').filter(has_text='Planned ').wait_for(timeout=120_000)
        page.locator('#city-save').wait_for()
    else:
        from world import scene_projects
        from test_tabletop_flow import open_table, player_window

        scene = scene_projects.create('Moonlit arena')['id']
        if surface == 'scene':
            with navigating(app):
                page.goto(app.server.url.rstrip('/') + '/scene-studio.html?scene=' + scene)
            page.locator('#scene-open-tabletop').wait_for()
        else:
            open_table(app, scene)
            players, errors = player_window(page)
            try:
                page.bring_to_front()
                page.locator('#tabletop-monitor[data-state=blank]').wait_for()
                review_audit(page, 'tabletop-blank')
                page.locator('#tabletop-to-vision').click()
                page.locator('#tabletop-reveal-all').click()
                page.locator('#tabletop-confirm').wait_for()
                review_audit(page, 'tabletop-confirm')
                page.locator('#tabletop-confirm [value=accept]').click()
                page.locator('#tabletop-monitor[data-state=ready] canvas').wait_for()
                page.mouse.move(1, 1)
                review_audit(page, 'tabletop-live')
                assert not errors
            finally:
                players.close()
            return
    review_audit(page, surface)


@UX_LAYOUTS
@pytest.mark.parametrize('theme', THEMES)
def test_review_candidate_grid_and_shortlist(atlas_page, candidate_grid, theme, review_audit):
    from e2e.candidate_helpers import choose_fourth

    page, _ = candidate_grid
    atlas_page.set_theme(theme)
    # axe reports a prohibited label on a paragraph as a manual check.
    seed = page.locator('#candidate-search-seed')
    seed.wait_for()
    assert seed.get_attribute('aria-label') is None
    review_audit(page, 'candidates')
    choose_fourth(page)
    for index in (0, 5):
        page.locator('#seed-grid .candidate-card').nth(index).locator('.compare-choice').click()
    page.mouse.move(1, 1)
    review_audit(page, 'shortlist')
    page.locator('#btn-open-compare').press('Enter')
    page.locator('#candidate-compare').wait_for()
    review_audit(page, 'compare')


def _assert_tab_loop(page, panel):
    from playwright.sync_api import expect

    expect(panel.locator(':focus')).to_have_count(1)
    stops = panel.locator(
        'button:enabled:visible, input:enabled:visible, select:enabled:visible, '
        'textarea:enabled:visible, a[href]:visible, summary:visible, [tabindex="0"]:visible'
    ).and_(panel.locator(':not([tabindex="-1"])'))
    # Exercise both boundaries with real key events, even in a long settings panel.
    for start, key, end in ((stops.last, 'Tab', stops.first), (stops.first, 'Shift+Tab', stops.last)):
        start.focus()
        page.keyboard.press(key)
        expect(end).to_be_focused()


@UX_LAYOUTS
@pytest.mark.parametrize('surface', UX_PANELS + ('tabletop-confirm',))
def test_review_panels_keep_and_return_keyboard_focus(atlas_page, surface):
    from playwright.sync_api import expect

    page = atlas_page.page
    panel, opener = _ux_panel(atlas_page, surface)
    _assert_tab_loop(page, panel)
    if surface == 'settings':
        for tab in ('customise', 'workspace', 'editing'):
            panel.locator(f'[data-settings-section="{tab}"]').press('Enter')
            panel.locator(f'#settings-panel-{tab}').wait_for()
            _assert_tab_loop(page, panel)
    elif surface == 'export-cards':
        for card in panel.locator('summary[data-export-fold]').all():
            card.press('Enter')
            panel.locator('#export-sheet-back').wait_for()
            _assert_tab_loop(page, panel)
            # Back returns to the card; Escape puts the whole menu away.
            panel.locator('#export-sheet-back').press('Enter')
            expect(card).to_be_focused()
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    expect(opener).to_be_focused()
