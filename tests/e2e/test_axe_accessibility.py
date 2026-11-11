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


def _open(atlas_page, surface):
    page = atlas_page.page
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


@pytest.mark.parametrize('surface', SURFACES)
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_workspaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    atlas_page.set_theme(theme)
    _open(atlas_page, surface)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(atlas_page.page, directory / name / 'axe.json')
