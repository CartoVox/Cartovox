"""The Coast Lab: what the sea did to the coasts, a depth view, a
cross-section on click, and a try of other settings that asks before it
rebuilds anything.

A tester asked for "an erosion preview that shows more of a depth visual of
the changing coasts". The lab opens from the dock's Tools, draws the depth
view, follows the sea-level slider, draws a cross-section across the coast
that is clicked, and offers a try only to apply after a confirmation that
says what is rebuilt and roughly how long it takes.
"""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_coast_lab_reads_draws_tries_and_asks_before_rebuilding(atlas_page):
    page = atlas_page.page
    config = atlas_page.server.world_dir / 'world_config.json'
    before = config.read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-coast-lab')

    depth = page.locator('#coast-lab-depth')
    page.wait_for_function("""() => {
      const image = document.getElementById('coast-lab-depth');
      return image.src.includes('/coast-lab/image') && image.complete && image.naturalWidth > 0;
    }""")
    assert 'per cell, single fjords and cays are drawn in closer maps' in \
        page.locator('#coast-lab-scale').inner_text()
    counts = page.locator('#coast-lab-counts')
    expect(counts.locator('tbody th').filter(has_text='Shoreline')).to_be_visible()
    expect(counts.locator('thead th').filter(has_text='As built')).to_be_visible()

    # Lowering the sea redraws the depth view at the lowstand.
    page.evaluate("""() => {
      const slider = document.getElementById('coast-lab-sea-level');
      slider.value = '-60';
      slider.dispatchEvent(new Event('input', {bubbles: true}));
    }""")
    page.wait_for_function(
        "document.getElementById('coast-lab-depth').src.includes('sea_level=-60')")
    assert page.locator('#coast-lab-sea-level-value').inner_text() == '60 m lower'

    # The fixture's continent ends at 146° W on the equator: a click just
    # off it draws the cross-section of that coast.
    # On a compact screen the saved-source notes can put the image below
    # the drawer's fold; bring it into view before choosing its coordinates.
    depth.scroll_into_view_if_needed()
    box = depth.bounding_box()
    depth.click(position={'x': box['width'] * (30 / 360), 'y': box['height'] * 0.5})
    page.locator('#coast-lab-section svg.coast-section-svg').wait_for(state='visible')
    section = page.locator('#coast-lab-section').inner_text()
    assert 'From inland out to sea' in section

    # Dragged along the coast, the line follows the pointer while pressed,
    # and the arrow keys move it once the view has the focus.
    marker = page.locator('#coast-lab-marker')
    left = marker.evaluate("el => el.style.left")
    x0, y0 = box['x'] + box['width'] * (30 / 360), box['y'] + box['height'] * 0.5
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x0 + box['width'] * 0.05, y0 + box['height'] * 0.1, steps=4)
    assert marker.evaluate("el => el.style.left") != left
    page.mouse.up()
    page.locator('#coast-lab-section svg.coast-section-svg').wait_for(state='visible')
    depth.focus()
    with page.expect_request(lambda request: '/coast-lab/section' in request.url):
        page.keyboard.press('ArrowDown')
    page.locator('#coast-lab-section svg.coast-section-svg').wait_for(state='visible')

    # Try a harder wear: the tried column appears, and only then the apply.
    apply = page.locator('#btn-coast-lab-apply')
    assert not apply.is_visible()
    page.locator('[data-coast-mode="try"]').click()
    page.locator('#coast-lab-control-wear').wait_for(state='visible')
    page.evaluate("""() => {
      const slider = document.getElementById('coast-lab-control-wear');
      slider.value = '1.2';
      slider.dispatchEvent(new Event('input', {bubbles: true}));
    }""")
    page.locator('#btn-coast-lab-try').click()
    apply.wait_for(state='visible')
    expect(counts.locator('thead th').filter(has_text='Tried')).to_be_visible()
    assert 'approximate' in page.locator('#coast-lab-counts-note').inner_text()

    launches = []
    page.on('request', lambda request: launches.append(json.loads(request.post_data or '{}'))
            if request.url.endswith('/coast-lab/apply') else None)
    apply.click()
    dialog = page.locator('#text-input-modal:not(.hidden)')
    dialog.wait_for(state='visible')
    assert 'rebuild the world' in page.locator('#text-input-title').inner_text()
    description = page.locator('#text-input-description').inner_text()
    assert 'Coast: wave wear 0.6 → 1.2.' in description
    assert 'restore point' in description and 'About ' in description
    dialog.locator('button.btn[data-cancel-text-input]').click()
    dialog.wait_for(state='hidden')

    # Only the preview was asked for; the world is as it was.
    assert launches == [{'settings': {'wear': 1.2}, 'preview': True}]
    assert config.read_bytes() == before
