"""The Deep Time viewer on a saved history: the cycle chart and its story,
the other views, plate motions and past names over the frame, the ground
probe, the comparison divider and the era step buttons."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_saved_history_reads_back_its_cycle_views_motions_names_and_ground(atlas_page):
    from studio_routes.geologic_history import dispatch_history_route
    from tests.test_geologic_history_jobs import wait_for_history
    worlds = atlas_page.server.data_root / 'worlds'
    response = dispatch_history_route('POST', '/api/geologic-history/run', worlds_root=str(worlds),
        body={'seed': 17, 'height': 48, 'duration_myr': 200, 'step_myr': 10,
              'snapshot_interval_myr': 25, 'n_plates': 5})
    wait_for_history(worlds, response)
    page = atlas_page.page
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    page.locator('#history-result').wait_for(state='visible')
    page.wait_for_function("document.querySelector('#history-frame').complete"
                           " && document.querySelector('#history-frame').naturalWidth > 0")

    # The cycle: one band per era, the kept era marked, and a sentence.
    expect(page.locator('#history-cycle-chart')).to_be_visible()
    eras = page.evaluate('state.activeGeologicHistory.snapshots.length')
    assert page.locator('#history-cycle-chart .history-cycle-band').count() == eras
    expect(page.locator('#history-cycle-chart .history-cycle-kept')).to_have_count(1)
    expect(page.locator('#history-cycle-story')).to_contain_text('million years')

    # Plate motions and past names draw over the frame from the era route.
    page.locator('#history-show-motions').check()
    page.wait_for_function(
        "document.querySelectorAll('#history-frame-overlay .history-motion-arrow').length > 5")
    page.locator('#history-show-names').check()
    page.wait_for_function(
        "document.querySelectorAll('#history-frame-overlay .history-past-name').length > 0")
    expect(page.locator('#history-frame-key')).to_contain_text('Plate motion, 5 cm a year')

    # A click on the map says what that ground is.
    box = page.locator('#history-frame').bounding_box()
    page.mouse.click(box['x'] + box['width'] * 0.5, box['y'] + box['height'] * 0.55)
    expect(page.locator('#history-probe')).to_be_visible()
    expect(page.locator('#history-probe')).to_contain_text('Carried by plate')
    # Dragged, the probe's marker follows the pointer at once; the arrow
    # keys move it once the map has the focus.
    marker = page.locator('#history-frame-overlay .history-probe-marker')
    before = marker.get_attribute('cx')
    x0, y0 = box['x'] + box['width'] * 0.5, box['y'] + box['height'] * 0.55
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x0 + box['width'] * 0.08, y0, steps=4)
    assert float(marker.get_attribute('cx')) > float(before)
    page.mouse.up()
    page.locator('#history-frame').focus()
    with page.expect_request(lambda request: '/era/' in request.url and 'x=' in request.url):
        page.keyboard.press('ArrowLeft')
    expect(page.locator('#history-probe')).to_contain_text('Carried by plate')

    # Another view swaps the picture; comparing shows the divider.
    with page.expect_response('**/view/rock-age') as view:
        page.locator('[data-history-view="rock-age"]').click()
    assert view.value.status == 200
    expect(page.locator('#history-frame-key')).to_contain_text('New ocean floor')
    # The crust's record drawn: old seas' fossils and limestone, and ore belts.
    with page.expect_response('**/view/fossils') as view:
        page.locator('[data-history-view="fossils"]').click()
    assert view.value.status == 200
    expect(page.locator('#history-frame-key')).to_contain_text('Limestone of a warm sea')
    with page.expect_response('**/view/ores') as view:
        page.locator('[data-history-view="ores"]').click()
    assert view.value.status == 200
    expect(page.locator('#history-frame-key')).to_contain_text('Copper: old volcanic arc')
    page.locator('[data-history-view="rock-age"]').click()
    page.locator('#history-compare').select_option('first')
    expect(page.locator('#history-frame-compare')).to_be_visible()
    expect(page.locator('#history-compare-split')).to_be_visible()
    page.wait_for_function(
        "document.querySelectorAll('#history-frame-overlay .history-compare-divider').length === 1")

    # One era at a time, and back to the kept era.
    start = page.evaluate('state.activeGeologicSnapshot')
    page.locator('#history-step-earlier').click() if start > 0 else page.locator('#history-step-later').click()
    assert page.evaluate('state.activeGeologicSnapshot') != start
    page.locator('#history-step-kept').click()
    assert page.evaluate('state.activeGeologicSnapshot') == start
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')

    # The history prints as a booklet on the paper chosen.
    page.locator('#history-booklet-export summary').click()
    page.locator('#history-booklet-paper').select_option('letter')
    with page.expect_download() as download:
        page.locator('#history-booklet-download').click()
    assert download.value.suggested_filename.endswith('.pdf')
    with open(download.value.path(), 'rb') as booklet:
        assert booklet.read(5) == b'%PDF-'
