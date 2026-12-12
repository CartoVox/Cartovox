"""A saved world can draw new atlas formats through the visible controls."""
import json
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_selected_atlas_formats_draw_without_resimulation(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    config_path = root / "world_config.json"
    config = json.loads(config_path.read_text())
    config.update(plate_width_world=480, plate_width_continent=480,
                  atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(config))
    fields = (root / "world_data.npz").read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    # A planet world's atlas hides the Region collection (58e4faeba).
    tabs = page.locator('#atlas-collections [role="tab"]:not([hidden])')
    boxes = [tab.bounding_box() for tab in tabs.all()]
    assert len(boxes) == 3
    assert max(box['y'] for box in boxes) - min(box['y'] for box in boxes) < 1
    assert page.locator('#atlas-collections').bounding_box()['height'] <= 64
    tabs.first.focus()
    page.keyboard.press('ArrowRight')
    expect(page.locator('#atlas-collection-panel-styles')).to_be_visible()
    page.keyboard.press('ArrowLeft')
    expect(page.locator('#atlas-collection-panel-plates')).to_be_visible()
    form = page.locator('#atlas-generate-form')
    page.locator('.atlas-generate > summary').click()
    expect(form).to_be_visible()
    for theme in ('dark', 'light'):
        atlas_page.set_theme(theme)
        page.evaluate("document.documentElement.style.fontSize='125%'")
        boxes = form.locator('select, button').evaluate_all('''nodes => nodes.map(node => {
          const r=node.getBoundingClientRect(); return {left:r.left,right:r.right};
        })''')
        assert all(b['left'] >= 0 and b['right'] <= atlas_page.viewport['width']+1 for b in boxes)
    page.evaluate("document.documentElement.style.fontSize=''")
    page.locator('#atlas-generate-world').uncheck()
    page.locator('#atlas-generate-continents').uncheck()
    expect(page.locator('#atlas-generate-world-format')).to_be_disabled()
    page.locator('#atlas-generate-submit').click()
    expect(page.locator('#atlas-generate-status')).to_contain_text('Choose at least one')
    page.locator('#atlas-generate-world').check()
    page.locator('#atlas-generate-world-format').select_option('both')
    page.locator('#atlas-generate-projection').select_option('robinson')
    page.locator('#atlas-generate-lettering').select_option('both')
    page.locator('#atlas-generate-quality').select_option('draft')
    with page.expect_response(lambda response: '/atlas/render-variants' in response.url
                              and response.request.method == 'POST') as started:
        page.locator('#atlas-generate-submit').click()
    assert started.value.status == 200
    body = started.value.request.post_data_json
    assert body['atlas_options'] == dict(
        include_world=True, include_continents=False, include_regions=False,
        world_format='both', projection='robinson')
    assert body['label_output'] == 'both'
    page.wait_for_function('''() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
      && !state.isGenerating
    ''', timeout=60_000)
    page.locator('#btn-close-modal').click()
    image = page.locator('#atlas-plate-img')
    expect(image).to_be_visible()
    expect(image).to_have_attribute('src', re.compile('00-world-rectangular'))
    page.wait_for_function('''() => {
      const image=document.getElementById('atlas-plate-img');
      return image.complete && image.naturalWidth > 0;
    }''')
    expect(page.locator('[data-atlas-lettering="unlabelled"]')).to_be_enabled()
    page.locator('[data-atlas-lettering="unlabelled"]').click()
    expect(image).to_have_attribute('src', re.compile('rectangular-unlabelled'))
    assert (root / 'world_data.npz').read_bytes() == fields
    summary = json.loads((root / 'world_summary.json').read_text())
    assert summary['atlas_render']['selection']['world_format'] == 'both'
    assert {p['projection'] for p in summary['atlas_plates']} == {'robinson', 'equirectangular'}


@pytest.mark.viewports('desktop', 'minimum')
def test_flat_and_disc_worlds_hide_the_projected_world_shape(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    page.locator('.atlas-generate > summary').click()
    field = page.locator('#atlas-generate-projection-field')
    expect(field).to_be_visible()
    for sheet in ('flat-world-open', 'disc-world-open'):
        page.evaluate("name => document.body.classList.add(name)", sheet)
        expect(field).to_be_hidden()
        page.evaluate("name => document.body.classList.remove(name)", sheet)
        expect(field).to_be_visible()


@pytest.mark.viewports('minimum')
def test_the_plate_list_cue_brings_the_stacked_list_into_view(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    cue = page.locator('#atlas-plates-cue')
    expect(cue).to_be_visible()
    collections = page.locator('#atlas-collections')
    assert collections.bounding_box()['y'] >= page.viewport_size['height']
    cue.click()
    expect(collections).to_be_visible()
    box = collections.bounding_box()
    assert 0 <= box['y'] < page.viewport_size['height']


@pytest.mark.viewports('desktop', reason='The stacked tablet places the collections below the plate')
def test_collections_are_reachable_below_the_docked_atlas(atlas_page):
    page = atlas_page.page
    page.set_viewport_size({'width': 960, 'height': 640})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    collections = page.locator('#atlas-collections')
    for tab in collections.get_by_role('tab').all():
        tab.click()
        expect(tab).to_have_attribute('aria-selected', 'true')
