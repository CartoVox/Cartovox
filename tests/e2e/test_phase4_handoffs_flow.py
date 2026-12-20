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
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'campaign')
    expect(page.locator('#campaign-tracks')).to_contain_text(title)
    page.locator('#campaign-share-tab').click()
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
    expect(page.locator('#atlas-sheet-status')).to_contain_text('No labels · Needs redraw.')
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


@pytest.mark.viewports('desktop', 'minimum')
def test_print_preview_and_route_cursor_keep_their_sources(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    cost = page.locator('#atlas-generate-cost')
    expect(cost).to_contain_text('reference computer')
    initial = cost.text_content()
    page.locator('.atlas-generate summary').click()
    page.locator('#atlas-generate-quality').select_option('draft')
    expect(cost).not_to_have_text(initial)
    expect(cost).to_contain_text('reference computer')
    page.locator('#atlas-poster-group summary').click()
    expect(page.locator('#atlas-paper-preview canvas')).to_have_count(4)
    page.locator('#atlas-poster-pages').select_option('3x3')
    expect(page.locator('#atlas-paper-count')).to_contain_text('pages')
    assert 'across=3' in page.locator('#atlas-poster').get_attribute('href')
    assert page.locator('#atlas-paper-preview canvas').count() == int(page.locator('#atlas-paper-count').inner_text().split()[0])
    atlas_page.open_workspace('world', 'travel')
    chart = page.locator('#travel-map-foot [role=slider]')
    chart.press('End')
    expect(chart).to_have_attribute('aria-valuenow', chart.get_attribute('aria-valuemax'))
    marker = page.locator('#travel-route-overlay .travel-position')
    expect(marker).to_have_count(1)
    end = marker.get_attribute('cx')
    chart.press('Home')
    assert marker.get_attribute('cx') != end
    chart.hover()
    assert chart.get_attribute('aria-valuenow') != '0'
    page.locator('#travel-setup-toggle').click()
    expect(page.locator('#travel-solve')).to_be_visible()
    expect(page.locator('#travel-route-overlay .travel-route-line').first).to_be_attached()
    page.locator('#travel-result-toggle').click()
    expect(page.locator('#travel-result-heading')).to_be_visible()


@pytest.mark.viewports('desktop', 'minimum')
def test_campaign_tasks_and_player_scope_survive_reopening(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'campaign')
    page.locator('[data-campaign-jump=campaign-name]').click()
    expect(page.locator('#campaign-name')).to_be_focused()
    page.locator('#campaign-name').fill('GM PRIVATE')
    page.locator('#campaign-player-title').fill('')
    page.locator('#campaign-player-summary').fill('A public introduction')
    with page.expect_response(lambda r: '/campaigns' in r.url and r.request.method == 'PATCH'):
        page.locator('#campaign-save').click()
    expect(page.locator('#campaign-summary')).to_have_text('A public introduction')
    atlas_page.open_workspace('world', 'atlas')
    atlas_page.open_workspace('world', 'campaign')
    page.locator('#campaign-play-tab').click()
    expect(page.locator('#campaign-board-open')).to_be_visible()
    expect(page.locator('#campaign-invitation')).to_be_hidden()
    page.locator('#campaign-play-tab').press('ArrowRight')
    expect(page.locator('#campaign-share-tab')).to_be_focused()
    page.locator('#campaign-invitation > summary').click()
    scope = page.locator('#campaign-invitation .campaign-audience-detail')
    scope.locator('summary').click()
    expect(scope).to_contain_text('The known world')
    expect(scope).to_contain_text('A public introduction')
    expect(scope).not_to_contain_text('GM PRIVATE')
    with page.expect_download() as preview:
        scope.locator('#campaign-invite-handout').click()
    preview_text = preview.value.path().read_text()
    assert 'GM PRIVATE' not in preview_text and 'A public introduction' in preview_text
    expect(page.locator('#campaign-invite-start')).to_be_visible()
    page.keyboard.press('Escape')
    page.locator('#campaign-player-exports > summary').click()
    with page.expect_download() as download:
        page.locator('#campaign-handout').click()
    content = download.value.path().read_text()
    assert 'GM PRIVATE' not in content and 'A public introduction' in content
    page.locator('#campaign-present').click()
    expect(page.locator('#campaign-tasks')).to_be_hidden()
    expect(page.locator('#campaign-title')).to_have_text('The known world')


@pytest.mark.viewports('desktop', 'minimum')
def test_a_barrier_keeps_both_places_and_offers_another_way(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option('ship')
    # The fixture ports normally connect. Give this crossing an inland barrier.
    page.evaluate("""() => {
      const fetch = window.fetch;
      window.fetch = (url, options) => {
        if (!String(url).includes('/travel/route')) return fetch(url, options);
        window.fetch = fetch;
        const error = 'No route connects these ports through reachable marine shore access';
        return Promise.resolve(Response.json({error}, {status: 400}));
      };
    }""")
    page.locator('#travel-solve').click()
    expect(page.locator('#travel-note')).to_contain_text('marine shore access')
    page.locator('#travel-note button').click()
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    expect(page.locator('#travel-mode')).to_have_value('foot')
    expect(page.locator('#travel-start')).to_have_value('C1')
    expect(page.locator('#travel-end')).to_have_value('s1')
