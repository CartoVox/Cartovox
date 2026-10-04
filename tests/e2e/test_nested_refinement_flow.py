"""A county opened in the UI inherits edited parent ground and annotations."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def drawn(page):
    page.wait_for_function("""() => {
      const image = document.getElementById('region-project-image');
      return image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)


def test_nested_county_inherits_parent_reopens_and_reviews_stale_ground(atlas_page):
    from test_county_lens_flow import _full_grid
    page = atlas_page.page
    world = atlas_page.server.world_dir
    _full_grid(world)
    atlas_page.open_fixture_world()
    parent = page.evaluate("""async () => {
      const overlay = await (await fetch('/api/worlds/world_professionalization/lore-map')).json();
      const city = overlay.features.find(row => row.id === 'C1');
      await regionalProjectsDomain.command({action:'create',title:'Edited parent reach',lat:city.lat,lon:city.lon,radius_km:450});
      const parent = regionalProjectsDomain.active().id;
      await regionalProjectsDomain.command({action:'save_pin',project_id:parent,
        pin:{id:'border-stone',title:'Border stone',lat:city.lat,lon:city.lon}});
      await regionalProjectsDomain.command({action:'save_route',project_id:parent,
        route:{id:'old-track',title:'Old track',coordinates:[[city.lon-0.4,city.lat],[city.lon+0.4,city.lat]]}});
      switchTab('region-project');
      return parent;
    }""")
    drawn(page)
    county = page.locator('[data-region-project-tool="county"]')
    expect(county).to_be_disabled()
    page.locator('#region-project-refine-factor').select_option('4')
    page.locator('#region-project-refine').click()
    expect(page.locator('#region-project-refine-note')).to_contain_text('4× finer', timeout=60_000)
    drawn(page)
    page.evaluate("""async () => {
      const project = regionalProjectsDomain.active();
      await regionalProjectsDomain.command({action:'sculpt',project_id:project.id,
        edit:{tool:'raise',radius_km:120,delta_m:900,strength:1,
          path:[[project.center.lon,project.center.lat]]}});
    }""")
    drawn(page)
    payload = json.loads((world / 'regional_projects.json').read_text())
    original = next(row for row in payload['projects'] if row['id'] == parent)
    expect(county).to_be_enabled()
    county.click()
    overlay = page.locator('#region-project-overlay')
    overlay.click(position={'x':overlay.bounding_box()['width'] / 2,
                            'y':overlay.bounding_box()['height'] / 2})
    page.wait_for_function("""parent => {
      const project = regionalProjectsDomain.active();
      return project?.parent_project_id === parent && project.refinement && !project.refinement.stale;
    }""", arg=parent, timeout=60_000)
    drawn(page)
    child = page.evaluate('regionalProjectsDomain.active().id')
    note = page.locator('#region-project-refine-note')
    expect(note).to_contain_text('Inherited from Edited parent reach')
    drawn(page)
    expect(note).to_contain_text('effective limit remains 16×')
    expect(page.locator('[data-regional-inherited-pin="border-stone"]')).to_have_count(1)
    inherited_route = page.locator('[data-regional-inherited-route="old-track"]')
    expect(inherited_route).to_have_count(1)
    expect(inherited_route.locator('.regional-route-handle')).to_have_count(0)
    payload = json.loads((world / 'regional_projects.json').read_text())
    saved = next(row for row in payload['projects'] if row['id'] == child)
    assert saved['refinement']['source_project_id'] == parent
    assert saved['refinement']['source_factor'] == 4
    assert saved['refinement']['factor'] == 16
    assert next(row for row in payload['projects'] if row['id'] == parent) == original
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.evaluate("switchTab('region-project')")
    expect(page.locator('#region-project-select')).to_have_value(child)
    expect(note).to_contain_text('Inherited from Edited parent reach')
    drawn(page)
    page.evaluate("""async parent => {
      await regionalProjectsDomain.command({action:'clear_sculpt',project_id:parent});
    }""", parent)
    expect(note).to_contain_text('parent has changed')
    drawn(page)
    expect(page.locator('[data-region-project-tool="sculpt"]')).to_be_disabled()
    page.locator('#region-project-refine').click()
    expect(note).to_contain_text('Inherited from Edited parent reach', timeout=60_000)
    drawn(page)
    expect(page.locator('[data-region-project-tool="sculpt"]')).to_be_enabled()
    page.locator('#region-project-back').click()
    expect(page.locator('#region-project-select')).to_have_value(parent)
