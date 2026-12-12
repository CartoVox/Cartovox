"""A Chronicle event point is dragged along the Gantt's years to move it in
time; the arrows nudge a focused event, and Undo takes the move back."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _events(folder):
    return {row['id']: row for row in json.loads((folder / 'historical_map.json').read_text())['eras'][0]['events']}


def test_a_chronicle_event_is_dragged_and_nudged_in_time(atlas_page):
    page = atlas_page.page
    folder = atlas_page.server.world_dir
    historical = {'schema_version': 1, 'active_era_id': 'early', 'eras': [{
        'id': 'early', 'title': 'Early', 'start_year': 0, 'end_year': 40, 'events': [
            {'id': 'fair', 'title': 'First Fair', 'year': 5, 'type': 'politics',
             'geometry': {'type': 'point', 'coordinates': [0, 0]}},
            {'id': 'war', 'title': 'Salt War', 'year': 10, 'end_year': 20, 'type': 'war',
             'geometry': {'type': 'area', 'coordinates': [[0, 0], [1, 0], [0, 1]]}},
        ]}]}
    (folder / 'historical_map.json').write_text(json.dumps(historical))
    original = (folder / 'historical_map.json').read_bytes()

    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    atlas_page.open_tab('chronicle')
    # A closed event browser does not render every event behind the map.
    assert page.locator('#chronicle-date-content').inner_html() == ''
    page.locator('#chronicle-date-views > summary').click()
    content = page.locator('#chronicle-date-content')
    expect(content).to_contain_text('First Fair')
    page.locator('#chronicle-date-view').select_option('gantt')
    expect(content.locator('.gantt-point[data-chronicle-gantt-event="fair"]')).to_have_count(1)
    expect(content.locator('.gantt-bar[data-chronicle-gantt-event="war"]')).to_have_count(1)
    # Reading the dated views writes nothing.
    assert (folder / 'historical_map.json').read_bytes() == original

    marker = content.locator('[data-chronicle-gantt-event="fair"]')
    track = marker.locator('xpath=..')
    track.scroll_into_view_if_needed()
    box = track.bounding_box()
    marker_box = marker.bounding_box()
    page.mouse.move(marker_box['x'] + marker_box['width'] / 2, marker_box['y'] + marker_box['height'] / 2)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * 0.75, marker_box['y'] + marker_box['height'] / 2, steps=8)
    # The date shows while the event is in hand, snapped to a whole year.
    date_label = content.locator('.gantt-drag-date')
    expect(date_label).to_be_visible()
    expect(date_label).to_contain_text('Year')
    # The date is never cut off by the view it is read in.
    label_box = date_label.bounding_box()
    views_box = page.locator('#chronicle-date-views').bounding_box()
    assert label_box['x'] >= views_box['x'] - 1
    assert label_box['x'] + label_box['width'] <= views_box['x'] + views_box['width'] + 1
    page.mouse.up()
    expect(page.locator('#chronicle-status')).to_contain_text('Moved “First Fair” to year')
    moved = _events(folder)['fair']
    assert moved['year'] > 5 and moved['title'] == 'First Fair'
    assert 'year' in moved and moved['geometry']['coordinates'] == [0, 0]

    # Undo names the event and puts its year back, like any date edit.
    page.locator('#chronicle-undo').click()
    expect(page.locator('#chronicle-status')).to_contain_text('Undid')
    assert _events(folder)['fair']['year'] == 5

    # A focused event moves a year with the arrows, in the Gantt...
    entry = content.locator('.date-gantt [data-chronicle-edit-event="fair"]')
    entry.focus()
    page.keyboard.press('ArrowRight')
    expect(page.locator('#chronicle-status')).to_contain_text('Moved “First Fair” to year 6')
    assert _events(folder)['fair']['year'] == 6
    # ...and from its point on the map (UF7's focused markers).
    map_point = page.locator('#chronicle-map-overlay [data-chronicle-marker="fair"]')
    map_point.focus()
    page.keyboard.press('ArrowLeft')
    expect(page.locator('#chronicle-status')).to_contain_text('Moved “First Fair” to year 5')
    assert _events(folder)['fair']['year'] == 5
    assert page.locator('#chronicle-date-views').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
