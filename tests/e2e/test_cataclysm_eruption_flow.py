"""Waking a volcano in the Cataclysm Lab (web/cataclysm-lab.js and
web/cataclysm-scene.js): the Lab opens on the vent, plays the eruption over
the map in hours, names what befell the towns, and keeps it in the
Chronicle."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e,
              pytest.mark.viewports('desktop', 'minimum',
                                    reason='the scene and the panel share the map at both sizes')]

# A stratovolcano on the fixture's eastern land, 80 km upwind of Eastmere.
VOLCANO = {'id': 'V901', 'name': 'Mount Testfire', 'kind': 'stratovolcano',
           'lat': -3.75, 'lon': 33.0}


def test_a_woken_volcano_plays_over_the_map_and_is_kept(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("typeof cataclysmLabDomain !== 'undefined' && Boolean(cataclysmLabDomain.wake)")
    page.evaluate("site => cataclysmLabDomain.wake(site)", VOLCANO)
    panel = page.locator('#cataclysm-lab-panel')
    expect(panel).to_be_visible()
    # The vent and its kind of eruption are the volcano's.
    expect(page.locator('#cataclysm-controls select').first).to_contain_text('Mount Testfire')
    page.wait_for_function("() => cataclysmLabDomain.reading()?.scene", timeout=120_000)
    # On a small window the playing panel folds to its scrubber, and stays
    # folded when paused, until the author asks for the details.
    page.wait_for_function("() => (cataclysmLabDomain.sceneHours() ?? 0) > 0")
    details = page.locator('#btn-cataclysm-details')
    if details.is_visible():
        details.click()
    # The fixture has no volcano of its own, so the vent reads its magma
    # from the ground: the author makes it blow apart and plays it again.
    page.locator('select[data-cataclysm-choice="style"]').select_option('explosive')
    page.locator('#btn-cataclysm-run').click()
    page.wait_for_function("() => cataclysmLabDomain.reading()?.facts?.style === 'explosive'",
                           timeout=120_000)
    reading = page.evaluate("cataclysmLabDomain.reading()")
    assert reading['unit'] == 'hours' and reading['facts']['vei'] == 5
    # It plays over the map, an hour at a time.
    scene = page.locator('#cataclysm-scene')
    expect(scene).to_be_visible()
    page.wait_for_function("() => (cataclysmLabDomain.sceneHours() ?? 0) > 0")
    expect(page.locator('#cataclysm-time')).to_contain_text('Hour')
    play = page.locator('#btn-cataclysm-play')
    slider = page.locator('#cataclysm-frame')
    small = page.evaluate("innerWidth < 1200 || innerHeight < 800")
    if small and play.get_attribute('aria-pressed') == 'true':
        # On a small window the panel folds to its scrubber while it
        # plays, and unfolds on asking.
        expect(panel).to_have_class(re.compile(r'\bis-compact\b'))
        expect(slider).to_be_visible()
        expect(play).to_be_visible()
        details = page.locator('#btn-cataclysm-details')
        expect(details).to_be_visible()
        details.click()
        expect(panel).not_to_have_class(re.compile(r'\bis-compact\b'))
    if play.get_attribute('aria-pressed') == 'true':
        play.click()
    expect(play).to_have_attribute('aria-pressed', 'false')
    # Scrubbed to the end, the ash is down and the vent's square is on screen.
    slider.focus()
    page.keyboard.press('End')
    page.wait_for_function(
        "() => cataclysmLabDomain.sceneHours() >= cataclysmLabDomain.reading().scene.end_h - 0.01")
    layout = page.evaluate("cataclysmLabDomain.sceneLayout()")
    assert layout and 0 <= layout['vent']['x'] <= layout['view']['width']
    painted = page.evaluate("""() => { const c = document.getElementById('cataclysm-scene');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 10) n += 1; return n; }""")
    assert painted > 500
    # The town downwind is named with what befell it, in plain words.
    fate = page.locator('#cataclysm-places li.cataclysm-fate').filter(has_text='Eastmere')
    expect(fate).to_be_visible()
    assert fate.get_attribute('data-fate') in {'dusted', 'spoiled', 'cut_off', 'buried'}
    expect(fate).to_contain_text('ash')
    # Kept: one dated entry in the Chronicle.
    page.locator('#cataclysm-year').fill('412')
    expect(page.locator('#cataclysm-title')).to_have_value('The waking of Mount Testfire')
    page.locator('#btn-cataclysm-keep').click()
    expect(page.locator('#cataclysm-status')).to_contain_text('Kept in the Chronicle', timeout=30_000)
