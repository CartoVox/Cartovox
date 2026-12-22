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
    # A small window folds the panel while the eruption plays; the value
    # boxes live in its details.
    details = page.locator('#btn-cataclysm-details')
    if details.is_visible():
        details.click()
    # Type an exact volume: the log slider follows, three significant
    # figures are kept, and an out-of-range number is clamped with a word.
    volume_box = page.locator('[data-cataclysm-value-box="volume_km3"]')
    volume_slider = page.locator('[data-cataclysm-control="volume_km3"]')
    expect(volume_box).to_be_visible()
    expect(volume_box).to_have_attribute('aria-label', 'Erupted volume (km³)')
    expect(volume_box).to_have_attribute('data-tip', re.compile('Type an exact value'))
    expect(page.locator('label[for="cataclysm-control-volume_km3"]')).to_have_text('Erupted volume')
    before = int(volume_slider.input_value())
    volume_box.fill('2500')
    volume_box.press('Enter')
    expect(page.locator('[data-cataclysm-value="volume_km3"]')).to_contain_text(re.compile(r'2[\s,]?500\s*km³'))
    assert int(volume_slider.input_value()) != before
    volume_box.fill('99999')
    volume_box.press('Enter')
    expect(page.locator('#cataclysm-status')).to_contain_text('Value clamped to')
    expect(volume_box).to_have_value('5000')
    volume_box.fill('1')
    volume_box.press('Enter')
    current = volume_box.input_value()
    volume_box.fill('321')
    volume_box.press('Escape')
    expect(volume_box).to_have_value(current)
    volume_box.fill('2')
    volume_box.press('Tab')
    expect(page.locator('[data-cataclysm-value="volume_km3"]')).to_contain_text('2')
    volume_box.fill('1')
    volume_box.press('Enter')
    # One arrow is one of the four thousand log steps; Shift takes a
    # coarse step of forty.
    volume_slider.focus()
    before = int(volume_slider.input_value())
    page.keyboard.press('ArrowRight')
    after = int(volume_slider.input_value())
    assert after == before + 1
    box_before = volume_box.input_value()
    page.keyboard.press('Shift+ArrowRight')
    assert int(volume_slider.input_value()) == after + 40
    expect(volume_box).not_to_have_value(box_before)
    # Every kind's setup has its value box (3 impact, 1 quake, 1 sea,
    # 1 volume).
    for kind, count in (('impact', 3), ('megathrust', 1), ('flood', 1), ('eruption', 1)):
        page.evaluate("kind => cataclysmLabDomain.setKind(kind)", kind)
        expect(page.locator('[data-cataclysm-value-box]')).to_have_count(count)
    if page.viewport_size['width'] < 1100:
        assert page.locator('#cataclysm-controls').evaluate(
            "el => el.scrollWidth <= el.clientWidth + 1")
    # Imperial reads the volume box in cubic miles and turns the typed
    # number back into the canonical value.
    page.evaluate("() => atlasAppSettings.set({appearance:{units:'imperial'}})")
    expect(page.locator('html')).to_have_attribute('data-unit-system', 'imperial')
    page.evaluate("cataclysmLabDomain.setKind('eruption')")
    expect(page.locator('.cataclysm-value-unit')).to_have_text('mi³')
    volume_box = page.locator('[data-cataclysm-value-box="volume_km3"]')
    volume_slider = page.locator('[data-cataclysm-control="volume_km3"]')
    volume_box.fill('100')
    volume_box.press('Enter')
    expect(page.locator('[data-cataclysm-value="volume_km3"]')).to_contain_text('mi³')
    assert int(volume_slider.input_value()) != 0
    page.evaluate("() => atlasAppSettings.set({appearance:{units:'metric'}})")
    expect(page.locator('html')).to_have_attribute('data-unit-system', 'metric')
    page.evaluate("cataclysmLabDomain.setKind('eruption')")
    volume_box = page.locator('[data-cataclysm-value-box="volume_km3"]')
    volume_box.fill('1')
    volume_box.press('Enter')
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


def test_ash_pointed_on_the_map_blows_that_way(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("typeof cataclysmLabDomain !== 'undefined' && Boolean(cataclysmLabDomain.setPlace)")
    page.evaluate("document.querySelector('#btn-cataclysm-lab').click()")
    expect(page.locator('#cataclysm-lab-panel')).to_be_visible()
    page.evaluate("([lat, lon]) => { cataclysmLabDomain.setKind('eruption'); cataclysmLabDomain.setPlace(lat, lon); }",
                  [VOLCANO['lat'], VOLCANO['lon']])
    page.locator('#cataclysm-ash').select_option('sent')
    button = page.locator('#btn-cataclysm-ash')
    button.click()
    expect(button).to_have_attribute('aria-pressed', 'true')
    # Clicked north-east of the vent, clear of the panel.
    plate = page.locator('#active-map-img').bounding_box()
    page.mouse.click(plate['x'] + plate['width'] * (VOLCANO['lon'] + 50 + 180) / 360,
                     plate['y'] + plate['height'] * (90 - VOLCANO['lat'] - 20) / 180)
    expect(button).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#cataclysm-status')).to_contain_text('Ash will blow toward the')
    toward = int(page.locator('#cataclysm-ash-toward').input_value())
    assert 0 < toward < 90
    expect(page.locator('#cataclysm-marker .cataclysm-ash-arrow')).to_be_visible()
    with page.expect_response(lambda response: '/cataclysm?' in response.url, timeout=120_000) as answered:
        page.locator('#btn-cataclysm-run').click()
    reading = answered.value.json()
    east, north = reading['scene']['drift_kmh']
    assert reading['event']['ash_toward'] == toward and east > 0 and north > 0
