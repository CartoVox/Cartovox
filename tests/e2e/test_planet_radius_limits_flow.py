"""Opt-in, real creation and sculpt rebuild at both authored planet radius limits."""

import json
import math
import xml.etree.ElementTree as ET

import pytest
from playwright.sync_api import expect

from e2e.conftest import opened_world_id
from e2e.test_create_expansion_flow import _describe
from e2e.test_sculpt_protection_flow import place, raise_sculptor
from e2e.test_vector_map_flow import _open_setup
from world.config import LIMITS
from world.manifest import load_manifest

pytestmark = [pytest.mark.e2e, pytest.mark.capacity, pytest.mark.viewports('desktop')]


def _create(atlas_page, radius, detail, name):
    page = _describe(atlas_page)
    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-search').fill('radius')
    setting = page.locator('#settings-body input[data-setting="radius_km"]')
    setting.fill(str(radius))
    setting.press('Tab')
    page.wait_for_function('r => Number(state.settingsValues.radius_km) === r', arg=radius)
    atlas_page.open_create_step('build')
    page.locator('#create-world-name').fill(name)
    page.locator('#header-seed-input').fill('11')
    page.locator(f'.create-make-option:has(#create-make-{detail})').click()
    with page.expect_response('**/api/generate') as started:
        page.locator('#btn-generate-full').click()
    assert started.value.ok, started.value.text()
    original = started.value.json()['world_id']
    page.locator('#btn-view-generated-world').click(timeout=900_000)
    expect(page.locator('#generation-modal')).to_be_hidden()
    world_id = opened_world_id(page, original, timeout=120_000)
    return world_id, atlas_page.server.world_dir.parent / world_id


def _open_library_world(atlas_page, world_id):
    atlas_page.open_workspace('home', 'archive')
    page = atlas_page.page
    card = page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]')
    card.click()
    page.wait_for_function('id => state.activeWorldId === id', arg=world_id)
    atlas_page.wait_for_map_ready(timeout=180_000)


def _inspect_maps_sky_and_export(atlas_page):
    page = atlas_page.page
    atlas_page.open_map_library()
    atlas_page.select_map_group('life_society')
    page.locator('#generated-map-library [data-layer="biomes"]').click()
    expect(page.locator('#active-map-view-title')).to_have_text('Biomes')
    atlas_page.wait_for_map_ready(timeout=180_000)
    page.locator('#btn-close-map-library').click()
    atlas_page.open_world_tool('#btn-weather-year')
    page.locator('#btn-sky-observatory').click()
    page.wait_for_function("document.querySelector('#sky-map')?.naturalWidth > 0", timeout=120_000)
    expect(page.locator('#sky-status')).to_have_text('')
    page.get_by_role('button', name='Close sky & planet', exact=True).click()
    page.locator('#btn-close-weather-year').click()
    modal = _open_setup(page)
    page.locator('#vector-map-format').select_option('svg')
    with page.expect_download(timeout=180_000) as saved:
        page.locator('#btn-vector-map-export').click()
    assert ET.parse(saved.value.path()).getroot().tag == '{http://www.w3.org/2000/svg}svg'
    modal.wait_for(state='hidden')


def _sculpt_and_rebuild(atlas_page, world_dir, radius):
    page = atlas_page.page
    before = load_manifest(world_dir)['active_revision']
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    # A similarly sized angular footprint on both planets, in the slider's
    # logarithmic travel between 10 and 1,500 km.
    brush = min(1500., radius * .018)
    slider = round(1000 * math.log(brush / 10) / math.log(1500 / 10))
    page.locator('#editor-radius-slider').fill(str(slider))
    page.locator('#btn-minimize-sculptor').click()
    place(page)
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#btn-apply-resimulate').click()
    expect(page.locator('#text-input-eyebrow')).to_have_text('Rebuild review', timeout=180_000)
    with page.expect_response(lambda response: response.url.endswith('/resimulate'), timeout=60_000) as started:
        page.locator('#text-input-submit').click()
    assert started.value.ok, started.value.text()
    page.wait_for_function('!state.isGenerating', timeout=900_000)
    if page.locator('#generation-modal').is_visible():
        page.locator('#btn-view-generated-world').click(timeout=120_000)
        expect(page.locator('#generation-modal')).to_be_hidden()
    assert load_manifest(world_dir)['active_revision'] != before, page.locator('#generation-step-text').inner_text()
    assert json.loads((world_dir / 'world_config.json').read_text())['radius_km'] == radius


@pytest.mark.parametrize('edge, detail', [(0, 'sketch'), (1, 'full')], ids=['smallest', 'largest'])
def test_planet_radius_limits_create_open_map_sculpt_export_and_rebuild(atlas_page, edge, detail):
    radius = LIMITS['radius_km'][edge]
    name = f'Planet Radius {int(radius)}'
    atlas_page.failures.ignore_navigation_aborts = True
    world_id, world_dir = _create(atlas_page, radius, detail, name)
    assert json.loads((world_dir / 'world_config.json').read_text())['radius_km'] == radius
    _open_library_world(atlas_page, world_id)
    _inspect_maps_sky_and_export(atlas_page)
    _sculpt_and_rebuild(atlas_page, world_dir, radius)
    _open_library_world(atlas_page, world_id)
