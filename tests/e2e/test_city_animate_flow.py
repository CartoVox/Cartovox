"""Export › Animation (TT-7): a coast town as a 10 second 1080p film with its clouds,
water, waves, smoke and the day passing into night; the same seed draws the same frames;
the frames stream to the encoder, so neither the page nor the server holds the clip; and
the dialog's controls fit at 1440x1000, 1280x800 and 960x640 in German."""
import os
import resource
import time

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_export_flow import BUILDER, tiles_settled
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

SIZES = ((1440, 1000), (1280, 800), (960, 640))


def _coast_town(atlas_page, population='15000', name='Saltmere'):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-name').fill(name)
    page.locator('#city-population').fill(population)
    page.locator('#city-water').select_option('coast')
    page.locator('#city-generate').click()
    # In any language: the town's document is the one asked for, and its tiles are drawn.
    page.wait_for_function(f'{BUILDER}.state?.doc?.header?.name==={name!r}', timeout=120000)
    tiles_settled(page)
    return page


def _open_animation(page):
    page.locator('#city-export-open').click()
    page.locator('#city-export').wait_for()
    page.locator('#city-export-format').select_option('animate')
    expect(page.locator('#city-animate')).to_be_visible()


def _animate(page, *, fmt='mp4', size='1080p', fps='30', seconds='10', weather='clear', seed='1',
             off=(), area='city', timeout=600000):
    _open_animation(page)
    page.locator('#city-export-area').select_option(area)
    page.locator('#city-animate-format').select_option(fmt)
    page.locator('#city-animate-size').select_option(size)
    page.locator('#city-animate-fps').select_option(fps)
    page.locator('#city-animate-seconds').fill(seconds)
    page.locator('#city-animate-weather').select_option(weather)
    page.locator('#city-animate-seed').fill(seed)
    for key in off:
        page.locator(f'#city-animate-{key}').uncheck()
    with page.expect_download(timeout=timeout) as event:
        page.locator('#city-export-go').click()
    path = event.value.path()
    page.wait_for_function('document.getElementById("city-export-note").textContent.startsWith("Saved ")',
                           timeout=60000)
    page.locator('#city-export [data-panel-close]').click()
    page.locator('#city-export').wait_for(state='detached')
    info = page.evaluate(f'{BUILDER}.view.lastExport')
    info['download_name'] = event.value.suggested_filename
    keep = os.environ.get('CVX_TT7_KEEP')
    if keep:
        # Kept for a person to watch: CVX_TT7_KEEP=/var/tmp/... names the folder.
        import shutil
        os.makedirs(keep, exist_ok=True)
        shutil.copy(path, os.path.join(keep, f"{weather}-{size}-{seconds}s-seed{seed}.{fmt}"))
    return path, info


def _frames(path):
    import cv2
    capture = cv2.VideoCapture(str(path))
    try:
        count = 0
        size = None
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            size = (frame.shape[1], frame.shape[0])
            count += 1
        return count, size
    finally:
        capture.release()


@pytest.mark.solo
def test_a_coast_town_animates_to_a_10_second_1080p_film(atlas_page):
    page = _coast_town(atlas_page)
    peak_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    started = time.monotonic()
    path, info = _animate(page)
    seconds = time.monotonic() - started
    peak_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    assert info['download_name'] == 'Saltmere (Animation).mp4', info
    count, size = _frames(path)
    assert (count, size) == (300, (1920, 1080)), (count, size)
    assert info['frames'] == 300 and info['bytes'] == os.path.getsize(path)
    # What the page keeps is the frame's two pictures and its masks, not the clip.
    assert info['sceneBytes'] < 64 * 1024**2, info
    print('TT-7 1080p 10 s MP4:', {k: info[k] for k in ('totalMs', 'picturesMs', 'frameMs', 'sceneBytes', 'peakHeap', 'bytes')},
          f'wall {seconds:.1f} s, server process peak +{(peak_after - peak_before) / 1024:.0f} MB')

    # A clip six times shorter holds the same: memory does not grow with the length.
    short_path, short = _animate(page, seconds='2', fmt='webm', size='1080p', fps='24', weather='storm')
    assert _frames(short_path) == (48, (1920, 1080))
    assert abs(short['sceneBytes'] - info['sceneBytes']) < 16 * 1024**2, (short, info)
    if info['peakHeap'] and short['peakHeap']:
        assert info['peakHeap'] < short['peakHeap'] * 1.5 + 64 * 1024**2, (short, info)


def test_the_same_seed_draws_the_same_frames(atlas_page):
    page = _coast_town(atlas_page, population='3000', name='Gullwick')
    first, _ = _animate(page, fmt='gif', size='720p', fps='10', seconds='2', weather='snow', seed='3')
    again, _ = _animate(page, fmt='gif', size='720p', fps='10', seconds='2', weather='snow', seed='3')
    other, _ = _animate(page, fmt='gif', size='720p', fps='10', seconds='2', weather='snow', seed='4')
    a, b, c = (p.read_bytes() for p in (first, again, other))
    assert a[:6] == b'GIF89a' and a == b and a != c
    from PIL import Image
    with Image.open(first) as gif:
        assert gif.n_frames == 20 and gif.size == (1280, 720) and gif.info.get('loop') == 0


@pytest.mark.viewports('desktop')
def test_the_animation_controls_fit_and_explain_themselves(atlas_page):
    # German, the longest of the six languages.
    atlas_page.page.evaluate("""() => atlasAppSettings.set({appearance:{language:'de'}})""")
    page = _coast_town(atlas_page, population='2000', name='Kleinhafen')
    expect(page.locator('#city-export-open')).not_to_have_text('Export')
    for width, height in SIZES:
        page.set_viewport_size({'width': width, 'height': height})
        _open_animation(page)
        assert scan(page) == [], (width, height, format_rows(scan(page)))
        if os.environ.get('CVX_TT7_KEEP'):
            page.screenshot(path=os.path.join(os.environ['CVX_TT7_KEEP'], f'dialog-de-{width}x{height}.png'))
        # Every control says what it does on hover (ui-hints.js moves a title
        # into data-tip for the page's own tooltip).
        for key in ('format', 'size', 'fps', 'seconds', 'weather', 'seed'):
            assert page.locator(f'#city-animate-{key}').get_attribute('data-tip'), key
        for key in ('clouds', 'shimmer', 'waves', 'smoke', 'night', 'loop'):
            assert page.locator(f'#city-animate-{key}').locator('xpath=..').get_attribute('data-tip'), key
        # The export button stays reachable at the smallest window.
        page.locator('#city-export-go').scroll_into_view_if_needed()
        expect(page.locator('#city-export-go')).to_be_in_viewport()
        page.locator('#city-export [data-panel-close]').click()
        page.locator('#city-export').wait_for(state='detached')
    # A GIF is offered at 720p and 1080p, at the slower rates.
    _open_animation(page)
    page.locator('#city-animate-format').select_option('gif')
    assert page.locator('#city-animate-fps option').evaluate_all('o=>o.map(x=>x.value)') == ['10', '12', '15']
    assert page.locator('#city-animate-size option[value="4k"]').evaluate('o=>o.disabled')
    page.locator('#city-animate-format').select_option('mp4')
    assert page.locator('#city-animate-fps').input_value() == '30'
