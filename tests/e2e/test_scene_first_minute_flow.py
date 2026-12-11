"""Scene Studio's first minute: a ready-made place and its time of day, at desk and laptop widths."""
import pytest
from clipped_text import format_rows, scan
from test_art_capacity_flow import open_scene

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


def test_a_ready_made_tavern_and_its_time_of_day_are_one_click(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    quick = page.locator('#scene-quick-start')
    assert quick.is_visible()
    assert page.locator('[data-scene-quick]').count() == 5

    page.locator('[data-scene-quick="tavern"]').click()
    page.wait_for_function("!document.querySelector('#render-object-count').textContent.startsWith('0 /')")
    assert not quick.is_visible()
    assert page.locator('#scene-time-of-day').input_value() == 'evening'
    state = page.evaluate("""() => {
      const p=window.CartoVoxSceneStudio.payload();
      return {objects:p.appearance.objects.length, lights:p.appearance.lighting.lights.length,
        enabled:p.appearance.lighting.enabled, sun:p.appearance.scene_sun.azimuth,
        layers:p.layers, hasRelief:p.layers.includes('scene_relief')};
    }""")
    assert state['objects'] >= 20 and state['lights'] >= 4 and state['enabled'] is True
    assert state['hasRelief'] is True and state['layers'].count('scene_relief') == 1

    page.set_viewport_size({'width': 1440, 'height': 900})
    page.wait_for_timeout(700)
    page.screenshot(path=str(tmp_path / 'scene-first-minute-1440.png'))
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 960, 'height': 640})
    page.wait_for_timeout(700)
    page.screenshot(path=str(tmp_path / 'scene-first-minute-960.png'))
    assert page.locator('#scene-time-of-day').is_visible()
    assert scan(page) == [], format_rows(scan(page))

    # Time of day is one scene-wide edit: it moves the sun and turns the room's
    # ambience off by day, while the four braziers stay as placed lights.
    page.locator('#scene-time-of-day').select_option('day')
    page.wait_for_function("document.querySelector('#scene-time-of-day').value === 'day'")
    day = page.evaluate("""() => {const p=window.CartoVoxSceneStudio.payload();
      return {sun:p.appearance.scene_sun.azimuth, lighting:p.appearance.lighting.enabled, lights:p.appearance.lighting.lights.length}; }""")
    assert day == {'sun': 180, 'lighting': False, 'lights': 4}, day
