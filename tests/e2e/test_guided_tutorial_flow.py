"""Your first world in ten minutes, walked on the fixture world.

The fixture is already built, so the Create steps are skipped the way a
reader with a world would skip them; the World steps are done for real, and
the card has to notice each one. Closing keeps the place, and Help's Resume
the tutorial brings it back there.
"""
from urllib.parse import urlsplit

import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_first_world_tutorial_waits_for_each_step_and_resumes(atlas_page):
    page = atlas_page.page
    page.evaluate("localStorage.removeItem('cartovox.tutorialProgress.v1')")
    atlas_page.open_fixture_world()

    page.locator('.header-actions [data-open-manual]').click()
    page.locator('#manual-modal [data-start-tutorial="first-world"]').click()
    card = page.locator('#guided-tutorial')
    expect(card).to_be_visible()
    expect(card).to_have_attribute('data-step', 'describe')
    expect(page.locator('#manual-modal')).to_be_hidden()

    # A reader with a world already skips the Create steps.
    for step in ('candidate', 'sketch', 'view'):
        card.locator('#guided-tutorial-skip').click()
        expect(card).to_have_attribute('data-step', step)

    # Show me goes to the map; the views above it are what is outlined.
    card.locator('#guided-tutorial-show').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    expect(page.locator('#layer-bar.tutorial-target')).to_be_visible()
    other = page.locator(
        '#layer-bar .layer-btn:is([data-layer="relief"], [data-layer="natural_colour"]):not(.active)'
    ).first
    other.click()
    expect(card).to_have_attribute('data-step', 'place')
    expect(card.locator('#guided-tutorial-status')).not_to_be_empty()

    atlas_page.wait_for_map_ready()
    with np.load(atlas_page.server.world_dir / 'world_data.npz', allow_pickle=False) as saved:
        land = saved['land'] & (saved['elevation'] > 0)
        if 'lake' in saved:
            land &= ~saved['lake']
    height, width = land.shape
    places = [[90 - (row + 0.5) * 180 / height, -180 + (col + 0.5) * 360 / width]
              for row, col in np.argwhere(land)]
    point = page.wait_for_function("""places => {
      const img = document.getElementById('active-map-img');
      const frame = AtlasEditorBridge.currentGeoFrame();
      const rect = AtlasMapGeometry.geoRectForImage(img, frame);
      if (!rect || !state.mapViewportDrawing || state.mapDetailPending) return false;
      for (const [lat, lon] of places) {
        const point = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
        if (point && document.elementFromPoint(point.x, point.y) === img) return point;
      }
      return false;
    }""", arg=places).json_value()
    with page.expect_response(lambda response: response.request.method == 'GET'
                              and urlsplit(response.url).path.endswith('/cell')) as reading:
        page.mouse.dblclick(point['x'], point['y'])
    assert reading.value.ok and reading.value.json()['surface']['kind'] == 'land'
    expect(page.locator('#cell-inspector')).to_be_visible()
    expect(card).to_have_attribute('data-step', 'sculpt')

    # Closing keeps the place; Help offers to resume it.
    card.locator('[data-panel-close]').click()
    expect(card).to_be_hidden()
    expect(page.locator('.tutorial-target')).to_have_count(0)
    page.locator('.header-actions [data-open-manual]').click()
    resume = page.locator('#manual-modal [data-resume-tutorial]')
    expect(resume).to_be_visible()
    resume.click()
    expect(card).to_be_visible()
    expect(card).to_have_attribute('data-step', 'sculpt')
    expect(card.locator('#guided-tutorial-progress')).to_have_text('Step 6 of 9')


@pytest.mark.viewports('desktop', reason='the card and its steps are the same at every width')
def test_the_game_master_combat_step_hears_initiative_rolled_on_the_tabletop(atlas_page):
    from world import scene_projects as scenes
    from test_standalone_scene_flow import studio_frame

    page = atlas_page.page
    page.evaluate("localStorage.removeItem('cartovox.tutorialProgress.v1')")
    atlas_page.open_fixture_world()
    identifier = scenes.create('Tutorial skirmish')['id']

    page.locator('.header-actions [data-open-manual]').click()
    page.locator('#manual-modal [data-start-tutorial="game-master"]').click()
    card = page.locator('#guided-tutorial')
    for step in ('calendar', 'today', 'combat'):
        card.locator('#guided-tutorial-skip').click()
        expect(card).to_have_attribute('data-step', step)

    # Show me goes to Scene Studio, where battle maps are drawn.
    card.locator('#guided-tutorial-show').click()
    page.locator('#tab-scenes.active').wait_for(state='visible')

    # Opening the table, or a token on it, is not yet a fight.
    page.evaluate("id => CartoVoxTabletop.open({scene: id})", identifier)
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
    # The table's controls are on the right; the card keeps to the left.
    expect(card).to_have_attribute('data-corner', 'bottom-left')
    expect(card.locator('#guided-tutorial-status')).to_have_text(
        'Waiting for initiative or a turn on the tabletop…')
    gm.locator('#tabletop-new-token').click()
    gm.locator('#tabletop-token-name').fill('Bandit')
    gm.locator('#tabletop-token-save').click()
    expect(gm.locator('#tabletop-status')).to_have_text('Token saved.')
    expect(card).to_have_attribute('data-step', 'combat')

    # Rolling initiative starts one, and the card hears it from the table.
    gm.get_by_role('button', name='Turns & dice', exact=True).click()
    gm.locator('#tabletop-initiative-rest').click()
    expect(card).to_have_attribute('data-step', 'sheet')


def test_the_first_step_leads_back_from_region_world(atlas_page):
    # Show me opened Create as it was left, on Region world: the box the step
    # names is not on that page, and nothing was outlined.
    page = atlas_page.page
    page.evaluate("switchTab('explorer')")
    page.get_by_role('button', name='A region as its own world').click()
    region = page.locator('.create-route-segment[data-create-segment="region"]')
    expect(region).to_have_attribute('aria-pressed', 'true')
    page.locator('.header-actions [data-open-manual]').click()
    page.locator('#manual-modal [data-start-tutorial="first-world"]').click()
    card = page.locator('#guided-tutorial')
    card.locator('#guided-tutorial-show').click()
    expect(card.locator('#guided-tutorial-status')).to_have_text('Choose Generate at the top of Create.')
    generate = page.locator('.create-route-segment[data-create-segment="generate"].tutorial-target')
    expect(generate).to_be_visible()
    generate.click()
    expect(page.locator(':is(#brief-thesis, #create-start-choices, #create-start-choices *).tutorial-target')).to_be_visible()
    expect(card).to_have_attribute('data-step', 'describe')
