"""WCAG A/AA accessibility of the actual workspace surfaces, without waivers."""
from __future__ import annotations

import os
from pathlib import Path
import re

import pytest

from axe_probe import audit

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


def _continent_world():
    """A Sketch world with its smallest continent generated, built once a session."""
    import dataclasses
    from generate import build_world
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
        page.get_by_role('button', name='A disc world').first.click()
        page.locator('#create-start-question').filter(
            has_text='What is this world for?').wait_for(state='visible')
        page.get_by_role('button', name='Writing and world building').click()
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
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')


@pytest.mark.parametrize('surface', SURFACES + V16_SURFACES)
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_workspaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    atlas_page.set_theme(theme)
    _open(atlas_page, surface)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(atlas_page.page, directory / name / 'axe.json')
