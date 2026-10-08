"""Flat land to sculpt on, from the Sculptor.

Two testers asked for it: "I want to flatten my generated map so I can add
my own chosen elevations, but when I apply flattening to a raised area and
press review and simulate, it doesn't change", and "is it possible to
simulate the world completely flat at first, then go back and edit the
elevation manually?" The Flatten brush started from the height where each
stroke began, so a stroke begun on a range levelled the range to its own
height; and there was no way to clear the land at once.
"""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def test_flatten_brings_raised_ground_down_and_level_land_clears_it_all(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)

    # Flatten levels to a low plain unless asked for the stroke's start.
    page.get_by_label('Sculpt tool', exact=True).select_option('flatten')
    assert page.locator('#editor-target-input').input_value() == '200'
    assert not page.locator('#editor-target-auto').is_checked()
    assert page.locator('#editor-strength-val').inner_text() == '100%'

    page.get_by_label('Sculpt tool', exact=True).select_option('level')
    assert 'Level all land' in page.locator('#sculpt-tool-name').inner_text()
    assert page.locator('[data-sculpt-control="intensity"]').is_hidden()
    assert page.locator('#editor-target-auto').is_hidden()
    page.wait_for_function('window.mapEditor.live?.ready')
    page.locator('#editor-target-input').fill('150')
    page.locator('#editor-target-input').dispatch_event('change')
    button = page.locator('#btn-sculpt-level')
    button.scroll_into_view_if_needed()
    button.click()

    page.wait_for_function(
        'window.mapEditor.live.summary()?.affected_cells > 0')
    summary = page.evaluate('window.mapEditor.live.summary()')
    assert summary['sea_to_land_cells'] == 0 and summary['land_to_sea_cells'] == 0
    assert summary['minimum_change_m'] < -500, 'the ranges came down'
    record = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.at(-1)')
    assert record['mode'] == 'level' and record['target_m'] == 150
    row = page.locator('#sculpt-pending-list [data-sculpt-operation="0"]')
    assert 'Level all land' in row.inner_text()
    assert '150' in row.inner_text()

    # Undo takes the whole levelling back in one step.
    page.locator('#btn-undo-edit').click()
    page.wait_for_function(
        'window.mapEditor.pendingEdits.elevation_nudges.length === 0')
    page.wait_for_function('(window.mapEditor.live.summary()?.affected_cells || 0) === 0')
