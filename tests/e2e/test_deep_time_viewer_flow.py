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

    # A click on the map says what that ground is. At 960x640 the frame sits
    # below the fold of the scrolled stage (the 1.2 stage head wraps,
    # 705363218), and ticking the overlays scrolled it off the top: bring
    # it back before clicking into it, as a reader would.
    page.locator('#history-frame').scroll_into_view_if_needed()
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


def test_author_follows_named_land_through_a_split_and_merge(atlas_page):
    import base64
    import io
    from PIL import Image
    from tests.test_geologic_lineage import save_lineage_fixture

    image = io.BytesIO()
    Image.new('RGB', (240, 184), '#23333f').save(image, format='PNG')
    frame = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode('ascii')
    source = atlas_page.server.data_root / 'worlds/.geologic-history/history_lineage'
    save_lineage_fixture(source, frame)
    before = (source / 'history.json').read_bytes()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    page = atlas_page.page
    surface = page.locator('#history-frame')
    expect(surface).to_be_visible()
    page.wait_for_function("document.querySelector('#history-frame').naturalWidth > 0")
    button = page.locator('#history-follow-continent')
    button.click()
    label = page.locator('#history-follow-caption')
    expect(label).to_contain_text('arrow keys')
    box = surface.bounding_box()
    scale = min(box['width'] / 240, box['height'] / 184)
    x = box['x'] + (box['width'] - 240 * scale) / 2 + 60 * scale
    y = box['y'] + (box['height'] - 184 * scale) / 2 + 124 * scale
    # Sea has nothing to follow: the route says so without an error, and the
    # choice stays open for land.
    with page.expect_response('**/lineage?*') as sea:
        page.mouse.click(box['x'] + (box['width'] - 240 * scale) / 2 + 4 * scale,
                         box['y'] + (box['height'] - 184 * scale) / 2 + 180 * scale)
    assert sea.value.ok, sea.value.text()
    expect(label).to_have_text('Choose a continent on the map to follow.')
    with page.expect_response('**/lineage?*') as pending:
        page.mouse.click(x, y)
    assert pending.value.ok, pending.value.text()
    expect(label).to_contain_text('Following')
    overlay = page.locator('#history-frame-overlay .history-follow-shape')
    expect(overlay).to_have_count(1)
    old_shape = overlay.get_attribute('d')
    page.locator('#history-step-later').click()
    expect(label).to_have_text('Following ' + ', '.join(pending.value.json()['eras'][1]['names']))
    assert overlay.get_attribute('d') != old_shape
    page.locator('#history-step-later').click()
    expect(label).to_have_text('Following ' + pending.value.json()['eras'][2]['names'][0])
    page.locator('#history-step-later').click()
    expect(label).to_have_text('No matching land in this era.')
    expect(overlay).to_have_count(0)
    page.locator('#history-step-kept').click()
    expect(overlay).to_have_count(1)
    button.click()
    expect(label).to_be_hidden()
    expect(overlay).to_have_count(0)
    # The same selection works without a pointer. Esc returns to its opener.
    button.press("Enter")
    expect(surface).to_be_focused()
    surface.press("Escape")
    expect(button).to_be_focused()
    button.press("Enter")
    surface.press("Shift+ArrowLeft")
    surface.press("Enter")
    expect(label).to_contain_text("Following")
    button.press("Enter")
    events = page.locator("#history-timeline-events")
    events.locator("summary").press("Enter")
    event_filter = events.locator('[data-history-event-filter="supercontinent"]')
    event_filter.press("Enter")
    expect(event_filter).to_have_attribute("aria-pressed", "true")
    entry = page.locator("#history-event-list button").last
    entry.press("Enter")
    expect(entry).to_have_attribute("aria-current", "true")
    expect(entry).to_be_focused()
    assert (source / 'history.json').read_bytes() == before
