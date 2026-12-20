"""Round trips preserve the work in progress and do not publish it."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_travel_scene_returns_to_the_solved_journey_and_zoom(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option('horse')
    with page.expect_response(lambda r: '/travel/route' in r.url):
        page.locator('#travel-solve').click()
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    page.locator('#travel-zoom-in').click()
    stage = page.locator('#travel-map-stage')
    # The map fits the available space. Compare the same point in map units.
    camera = """node => {
        const m = new DOMMatrix(node.style.transform);
        const box = document.getElementById('travel-map-canvas').getBoundingClientRect();
        return [m.a, m.e / box.width, m.f / box.height];
    }"""
    position = stage.evaluate(camera)
    page.locator('#travel-write-scene').click()
    expect(page.locator('#scene-start-confirm')).to_be_enabled()
    page.locator('#scene-start-book').select_option('')
    page.locator('#scene-start-book-new').fill("Travellers " + atlas_page.viewport['name'])
    page.locator('#scene-start-chapter-new').fill('Arrival')
    page.locator('#scene-start-confirm').click()
    expect(page.locator('#scene-start-modal')).to_be_hidden()
    for reload in (False, True):
        if reload:
            atlas_page.reload()
            atlas_page.open_fixture_world()
            atlas_page.open_workspace('write', 'manuscript')
        menu = page.locator('#write-chapter-menu')
        if menu.count() and not menu.evaluate('node => node.open'):
            menu.locator(':scope > summary').click()
        back = page.locator('#manuscript-source-return')
        expect(back).to_have_text('Back to Travel')
        back.click()
        expect(page.locator('#travel-write-scene')).to_be_enabled()
        expect(page.locator('#travel-mode')).to_have_value('horse')
        expect(page.locator('#travel-start')).to_have_value('C1')
        expect(page.locator('#travel-end')).to_have_value('s1')
        assert stage.evaluate(camera) == pytest.approx(position, abs=0.002)


@pytest.mark.parametrize("shared", [False, True])
def test_journey_audience_matches_preview_and_download(atlas_page, shared):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'travel')
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    expect(page.locator('#travel-result-heading')).to_have_text('Suggested route')
    page.locator('#travel-edit-route').click()
    expect(page.locator('#travel-start')).to_be_focused()
    with page.expect_response(lambda r: '/travel/route' in r.url):
        page.locator('#travel-solve').click()
    expect(page.locator('#travel-result-heading')).to_have_text('Journey result')
    page.locator('#travel-export summary').click()
    for fmt in ('csv', 'gpx'):
        with page.expect_download() as download:
            page.locator('#travel-download-' + fmt).click()
        assert download.value.suggested_filename.endswith('.' + fmt)
    page.locator('#travel-save-campaign').click()
    share = page.locator('#journey-share')
    expect(share).not_to_be_checked()
    expect(page.locator('#journey-visibility')).to_contain_text('GM only')
    share.check()
    page.keyboard.press('Escape')
    page.locator('#travel-save-campaign').click()
    expect(share).not_to_be_checked()
    title = f"Waymark {shared} {atlas_page.viewport['name']}"
    if shared:
        share.check()
    page.locator('#text-input-value').fill(title)
    page.locator('#text-input-submit').click()
    expect(page.locator('#tab-campaign.active')).to_be_visible()
    expect(page.locator('#text-input-title')).to_contain_text('Move the clock')
    page.keyboard.press('Escape')
    expect(page.locator('#campaign-audience')).to_have_text('GM view')
    expect(page.locator('#campaign-tracks')).to_contain_text(title)
    page.locator('#campaign-player-exports > summary').click()
    expect(page.locator('#campaign-player-exports .campaign-audience-summary')).to_contain_text('Journeys')
    with page.expect_download() as download:
        page.locator('#campaign-handout').click()
    assert (title in download.value.path().read_text()) is shared
    page.locator('#campaign-present').click()
    expect(page.locator('#campaign-audience')).to_have_text('Player preview')
    assert (title in page.locator('#campaign-tracks').inner_text()) is shared
    if shared:
        page.locator('#campaign-exit-present').click()
    else:
        page.locator('#app-back').click()
    expect(page.locator('#tab-campaign.active')).to_be_visible()
    expect(page.locator('#campaign-audience')).to_have_text('GM view')
    expect(page.locator('#campaign-tracks')).to_contain_text(title)


def test_redraw_only_this_plate_keeps_lettering_and_zoom(atlas_page):
    from atlas_helpers import stamp_atlas

    page = atlas_page.page
    root = atlas_page.server.world_dir
    stamp_atlas(str(root))
    config_path = root / 'world_config.json'
    config = json.loads(config_path.read_text())
    config.update(atlas_ground_softness=0.5, plate_width_world=480, atlas_supersample=1)
    config_path.write_text(json.dumps(config))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    page.get_by_role('button', name='No labels', exact=True).click()
    expect(page.locator('#atlas-sheet-status')).to_contain_text('No labels · Needs refresh.')
    page.wait_for_function("""() => {
        const image = document.getElementById('atlas-plate-img');
        return image.complete && image.naturalWidth && image.src.includes('unlabelled');
    }""")
    # The stamped plate is 192 px wide, so Fit already sits at the 300% cap
    # and Zoom in has nowhere to go: the view stayed at Fit, which rightly
    # re-fits the redrawn plate (taller than the stamp). Zoom out is a zoom
    # of the reader's own at every window size; the readout is its level.
    zoom = page.locator('#atlas-zoom-label')
    fitted = zoom.text_content()
    page.locator('#atlas-zoom-out').click()
    expect(zoom).not_to_have_text(fitted)
    level = zoom.text_content()
    with page.expect_response(lambda r: '/atlas/render-variants' in r.url) as started:
        page.locator('#atlas-sheet-redraw').click()
    assert started.value.request.post_data_json['plates'] == ['00-world']
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
    """, timeout=60_000)
    page.locator('#btn-view-generated-world').click()
    atlas_page.open_workspace('world', 'atlas')
    expect(page.locator('#atlas-sheet-status')).to_contain_text('No labels · Current.')
    expect(page.locator('#atlas-sheet-redraw')).to_be_hidden()
    expect(zoom).to_have_text(level)
