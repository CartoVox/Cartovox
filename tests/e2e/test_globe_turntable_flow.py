"""Export › Spinning globe: the Planet card's globe turned once round into a
GIF that loops without a seam."""
from io import BytesIO
from urllib.parse import urljoin
from urllib.request import urlopen

from PIL import Image, ImageChops
import pytest

from map_shell import open_world_export_formats

pytestmark = pytest.mark.e2e


def test_world_export_controls_receive_pointer_input(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'studio')
    open_world_export_formats(page)
    page.locator('#btn-dl-planet-turntable').click()
    globe = page.locator('#globe-turntable')

    def change_control(field, key, expected):
        # A locator's fill/select_option can change even a control whose
        # mousedown was swallowed by the map. Use the actual pointer and focus.
        field.click()
        assert field.evaluate('el => el === document.activeElement')
        page.keyboard.press(key)
        if field.evaluate("el => el.tagName === 'SELECT'"):
            page.keyboard.press('Enter')
        assert field.input_value() == expected

    change_control(globe.locator('[data-turntable="format"]'), 'g', 'gif')
    change_control(globe.locator('[data-turntable="fps"]'), '2', '24')
    change_control(globe.locator('[data-turntable="seconds"]'), 'ArrowUp', '9')

    intro = globe.locator('.continent-export-intro')
    intro.hover()
    before = page.evaluate('() => [state.mapPan.x, state.mapPan.y, state.mapZoom]')
    point = intro.bounding_box()
    page.mouse.down()
    try:
        assert not page.evaluate('state.isPanning')
        page.mouse.move(point['x'] + 10, point['y'] + 10)
    finally:
        page.mouse.up()
    intro.evaluate("""el => {
        window.exportPanelWheel = new Promise(resolve => window.addEventListener(
            'wheel', event => resolve(event.defaultPrevented), {once: true}));
    }""")
    page.mouse.wheel(0, 120)
    assert not page.evaluate('window.exportPanelWheel')
    assert page.evaluate('() => [state.mapPan.x, state.mapPan.y, state.mapZoom]') == before

    open_world_export_formats(page)
    page.locator('#btn-dl-large-map').click()
    large = page.locator('#world-large-map')
    large.wait_for(state='visible')
    assert globe.is_hidden()
    change_control(large.locator('#large-map-format'), 's', 'svg')
    open_world_export_formats(page)
    page.locator('#btn-dl-planet-turntable').click()
    assert large.is_hidden()
    change_control(globe.locator('[data-turntable="format"]'), 'm', 'mp4')


def test_spinning_globe_exports_a_seamless_gif(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'studio')
    if page.locator('#btn-fold-planet').get_attribute('aria-expanded') == 'false':
        page.locator('#btn-unfold-planet').click()
    page.wait_for_function("""() => planetGlobe?.material?.map?.image?.src?.includes('globe=1')""",
                           timeout=60000)
    # The turn's last step comes back to its first: a frame drawn a whole
    # turn on is the first frame again, pixel for pixel.
    same = page.evaluate("""async () => {
        const session = await planetGlobe.turntable({width: 320, height: 180, tilt: 23});
        const bytes = async blob => Array.from(new Uint8Array(await blob.arrayBuffer()));
        const first = await bytes(await session.frame(AtlasGlobeTurntable.angle(0, 96)));
        const whole = await bytes(await session.frame(AtlasGlobeTurntable.angle(96, 96)));
        const half = await bytes(await session.frame(AtlasGlobeTurntable.angle(48, 96)));
        session.finish();
        const equal = (a, b) => a.length === b.length && a.every((value, i) => value === b[i]);
        return {seamless: equal(first, whole), turned: !equal(first, half), card: planetGlobe.turntableActive};
    }""")
    assert same == {'seamless': True, 'turned': True, 'card': False}

    open_world_export_formats(page)
    page.locator('#btn-dl-planet-turntable').click()
    panel = page.locator('#globe-turntable')
    panel.wait_for(state='visible')
    panel.locator('[data-turntable="format"]').select_option('gif')
    # A clear sky is offered for GIF; 4K is not.
    assert panel.locator('[data-turntable="size"] option[value="4k"]').evaluate('option => option.disabled')
    assert not panel.locator('[data-turntable="background"] option[value="transparent"]').evaluate(
        'option => option.disabled')
    panel.locator('[data-turntable="seconds"]').fill('4')
    panel.locator('[data-turntable="fps"]').select_option('24')
    panel.locator('[data-turntable="size"]').select_option('720p')
    panel.locator('[data-turntable="title"]').fill('Meridian')
    panel.locator('[data-turntable-start]').click()
    download = panel.locator('[data-turntable-download]')
    download.wait_for(state='visible', timeout=180000)
    url = urljoin(page.url, download.get_attribute('href'))
    with urlopen(url) as response:
        data = response.read()
    with Image.open(BytesIO(data)) as gif:
        assert gif.n_frames == 96 and gif.size == (1280, 720) and gif.info.get('loop') == 0
        frames = []
        for index in (0, 24, 95):
            gif.seek(index)
            frames.append(gif.convert('RGB'))
    for index, picture in zip((0, 24, 95), frames):
        picture.save(tmp_path / f'turntable-{index}.png')
    # A quarter turn moves the ground; the last frame is one step short of
    # the first, so it is close to it but not the same.
    quarter = ImageChops.difference(frames[0], frames[1]).getbbox()
    assert quarter is not None
    assert panel.locator('[data-turntable-start]').is_enabled()
    assert not page.evaluate('planetGlobe.turntableActive')
