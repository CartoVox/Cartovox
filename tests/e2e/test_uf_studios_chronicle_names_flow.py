"""Browser journeys for the Studios, Chronicle and Naming studio feedback."""
import json

import pytest
from playwright.sync_api import expect

from name_meaning_helpers import submit_name
from compendium_helpers import open_compendium_section
from test_world_authoring_flow import open_tool, prepare, saved_lore

pytestmark = pytest.mark.e2e


def test_studios_opens_trees_and_creates_a_faith_and_cult(atlas_page):
    page = atlas_page.page
    world = prepare(atlas_page)
    open_tool(page, 'lineages')
    expect(page.locator('#le-tree-name')).to_have_value('Old Faith', timeout=5000)
    jump = page.get_by_role('combobox', name='Jump to a Lore editor section')
    jump.select_option(label='Story hooks')
    open_tool(page, 'lineages')
    expect(page.locator('#le-tree-name')).to_be_visible(timeout=5000)
    for name, kind in [('The Harbour Faith of the Rolling Hills and the Thousand Silver Harbours', 'Faith'), ('Cult of the Tide', 'Cult')]:
        page.locator('#le-tree-new').click()
        page.locator('#le-tree-name').fill(name)
        page.locator('#le-tree-type').select_option(kind)
        expect(page.locator('#le-tree-current-type')).to_have_text(kind)
        if kind == 'Cult':
            page.locator(f'[data-tree-parent="{faith["id"]}"]').check()
        page.locator('#le-tree-save').click()
        expect(page.locator('#le-tree-status')).to_have_text(f'Saved {name}.')
        mark = page.locator('#le-tree-diagram [data-tree-node]').filter(has_text=name).first
        # The title remains full and the on-card lines stay within the card.
        expect(mark).to_be_attached()
        assert mark.evaluate("""group => {
          const card = group.querySelector('rect').getBBox();
          return [...group.querySelectorAll('tspan')].every(line => {
            const box = line.getBBox();
            return box.x + box.width <= card.width && box.y + box.height <= card.height;
          });
        }""")
        expect(page.locator('#le-tree-current')).to_have_text(name)
        saved = next(row for row in saved_lore(world)['religions'] if row['name'] == name)
        assert saved['kind'] == kind
        if kind == 'Faith':
            faith = saved
        else:
            assert saved['parent_ids'] == [faith['id']]


@pytest.mark.viewports('desktop', 'compact', 'wide')
@pytest.mark.parametrize('pixel_ratio', [1, 2])
def test_chronicle_point_matches_click_and_opens_event(atlas_page, pixel_ratio):
    page = atlas_page.page
    # At 2560 x 1440 each projection can need over a hundred detail tiles.
    map_timeout = 90_000 if atlas_page.viewport['name'] == 'wide' else None
    atlas_page.open_fixture_world(map_timeout=map_timeout)
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('mollweide')
    page.wait_for_function("""() => state.mapCatalog.find(view => view.id === 'style_realms')
        ?.projection?.id === 'mollweide'""")
    page.locator('#map-view-menu > summary').click()
    atlas_page.wait_for_map_ready(timeout=map_timeout)
    atlas_page.open_workspace('write', 'chronicle')
    page.locator('#chronicle-events [data-chronicle-edit-event]').first.wait_for()
    atlas_page.open_chronicle_event_editor()
    page.locator('#chronicle-event-type').select_option('politics')
    page.locator('#chronicle-event-geometry').select_option('point')
    page.locator('#chronicle-event-title').fill('The Harbour Charter')
    page.locator('#chronicle-start-drawing').click()
    overlay = page.locator('#chronicle-map-overlay')
    overlay.scroll_into_view_if_needed()
    # Exercise a fractional CSS zoom and pan on the plate as well as the
    # different browser viewport sizes and physical pixel ratios.
    page.locator('#chronicle-map').evaluate("""map => {
      for (const layer of map.querySelectorAll(':scope > img, :scope > svg')) {
        layer.style.transform = 'translate(11.75px, -5.5px) scale(1.2, 1.35)';
      }
    }""")
    box = overlay.bounding_box()
    x, y = round(box['x'] + box['width'] * .63), round(box['y'] + box['height'] * .46)
    page.mouse.click(x, y)
    dot = overlay.locator('.chronicle-draft-point')
    expect(dot).to_be_visible()
    drawn = dot.bounding_box()
    actual = drawn['x'] + drawn['width'] / 2, drawn['y'] + drawn['height'] / 2
    assert actual == pytest.approx((x, y), abs=.15)

    page.locator('#chronicle-save-event').click()
    expect(page.locator('#chronicle-status')).to_contain_text('Historical event saved')
    mark = overlay.locator('[data-chronicle-marker]').filter(has_text='The Harbour Charter')
    circle = mark.locator('circle')
    # The wide and compact layouts have different panel positioning. Check
    # both positions, and prove the SVG itself hits at the drawn centre.
    for turn in range(2):
        circle.scroll_into_view_if_needed()
        hit = circle.evaluate("""circle => {
          const drawn = new DOMPoint(circle.cx.baseVal.value, circle.cy.baseVal.value)
            .matrixTransform(circle.getScreenCTM());
          const target = document.elementFromPoint(drawn.x, drawn.y);
          return {x: drawn.x, y: drawn.y, hit: target === circle};
        }""")
        assert hit['hit'], hit
        page.mouse.click(hit['x'], hit['y'])
        # A point chosen in Read reads its event first, above the map, and
        # leaves the panel as it was; the second turn has it folded.
        expect(page.locator('#chronicle-connection-heading')).to_have_text('The Harbour Charter')
        if turn == 0:
            page.locator('#chronicle-panel > .panel-collapse-bar button').click()


def test_naming_suggestion_wraps_and_previews_before_saving(atlas_page):
    from world.naming import write_name_registry

    page = atlas_page.page
    world = atlas_page.server.world_dir
    summary = json.loads((world / 'world_summary.json').read_text())
    registry = write_name_registry(str(world), summary['names'], 20260830)
    name = 'Waters of Azureunderneath and the Thousand Silver Harbours'
    record = next(row for row in registry['records'] if row['id'] == 'cities:C1')
    record['scope'] = 'major'
    record['alternatives'] = [{'name': name, 'gloss': 'Where the silver rivers meet the open sea'}]
    (world / 'name_registry.json').write_text(json.dumps(registry))
    summary['name_registry'] = registry
    (world / 'world_summary.json').write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'names')
    choice = page.locator('.name-alternatives button').filter(has_text=name).first
    expect(choice).to_be_visible()
    choice.scroll_into_view_if_needed()
    assert choice.evaluate("""button => [...button.children].every(label =>
        label.scrollWidth <= label.clientWidth + 1)""")
    dialog = page.locator('#name-preview-dialog')
    canonical = page.locator('.name-record h3').filter(has_text='Westhaven')
    active_map = page.locator('#active-map-img').get_attribute('src')
    page.locator('#active-map-img').evaluate("""image => {
      window.namePreviewMapLoads = 0;
      image.addEventListener('load', () => { window.namePreviewMapLoads += 1; });
    }""")
    changes = []
    page.on('request', lambda request: changes.append(request) if
            request.method == 'PATCH' and request.url.endswith('/names') else None)

    choice.click()
    expect(dialog).to_be_visible()
    expect(dialog.locator('#name-preview-dossier h3')).to_have_text(name)
    label = dialog.locator('#name-preview-map-label')
    expect(label).to_be_visible()
    expect(label).to_have_text(name)
    pin = dialog.locator('.name-preview-pin').bounding_box()
    plate = dialog.locator('#name-preview-map-image').bounding_box()
    place = summary['cradles'][0]
    assert pin['x'] + pin['width'] / 2 == pytest.approx(
        plate['x'] + plate['width'] * (place['lon'] + 180) / 360, abs=.15)
    assert pin['y'] + pin['height'] / 2 == pytest.approx(
        plate['y'] + plate['height'] * (90 - place['lat']) / 180, abs=.15)
    assert not changes
    expect(canonical.first).to_contain_text('Westhaven')
    dialog.get_by_role('button', name='Cancel', exact=True).click()
    expect(dialog).to_be_hidden()
    expect(choice).to_be_focused()
    assert not changes
    expect(canonical.first).to_contain_text('Westhaven')

    choice.click()
    expect(dialog.locator('#name-preview-map-label')).to_be_visible()
    submit_name(page, dialog.get_by_role('button', name='Apply', exact=True))
    expect(dialog).to_be_hidden()
    expect(page.locator('.name-record h3').filter(has_text=name).first).to_be_visible()
    assert len(changes) == 1
    saved = json.loads((world / 'name_choices.json').read_text())
    assert saved['entities']['cities:C1']['selected'] == name
    atlas_page.finish_label_refresh()
    assert page.locator('#active-map-img').get_attribute('src') == active_map
    assert page.evaluate("window.namePreviewMapLoads") == 0
