"""Real Earth: a named region and a drawn box from Create (K5b).

The host is Real Earth at Quick, built by the ordinary generation job; when
it is ready the page frames the chosen region as the world's home map
through the ordinary region-world route. The two launches are stubbed at
the server's single job entry, as the one-click Earth journey stubs them;
the cost, payloads, region record and job hand-off are the real paths.
"""
import json
import re

import pytest
from playwright.sync_api import expect

from studio_routes import jobs
from studio_routes.parsers import JsonResponse

pytestmark = pytest.mark.e2e


def _stub_server(page, monkeypatch, tier='quick'):
    started = []

    def launch(_context, job):
        started.append(job)
        return JsonResponse({'world_id': 'earth-region-journey', 'status': 'started'})

    monkeypatch.setattr(jobs, '_launch', launch)
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    monkeypatch.setattr('world.region_maps.machine_room', lambda *_a, **_k: {
        'disk_free_bytes': 64 << 30, 'disk_total_bytes': 128 << 30,
        'memory_available_bytes': 32 << 30, 'memory_total_bytes': 32 << 30, 'cpus': 18})
    statuses = []

    def status(route):
        statuses.append(route.request.url)
        if len(statuses) == 1:
            route.fulfill(json={'world_id': 'earth-region-journey', 'status': 'completed',
                                'kind': 'generation', 'progress': 100, 'outputs': {}})
        else:
            route.fulfill(json={'world_id': 'earth-region-journey', 'status': 'running',
                                'kind': 'region_map', 'progress': 3})

    page.route(re.compile(r'.*/api/generate/status\?world_id=earth-region-journey.*'), status)
    regions = []

    def region(route):
        regions.append(json.loads(route.request.post_data))
        route.fulfill(json={'world_id': 'earth-region-journey', 'status': 'started',
                            'region': 'r0123456789', 'level': 'standard'})

    page.route(re.compile(r'.*/api/worlds/earth-region-journey/region-world$'), region)
    return started, regions


def _open_create(page, atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    card = page.locator('#create-earth-card')
    expect(card).to_be_hidden()
    opener = page.locator('#create-start-earth')
    opener.focus()
    page.keyboard.press('Enter')
    expect(card).to_be_visible()
    expect(page.locator('[data-earth-card="discover"]')).to_have_count(0)
    return card


def _wait_for(predicate, page, timeout=30_000):
    import time
    deadline = time.time() + timeout / 1000
    while not predicate() and time.time() < deadline:
        page.wait_for_timeout(100)
    return predicate()


@pytest.mark.viewports('desktop', 'minimum', 'laptop')
def test_region_feedback_follows_the_current_box_and_language(atlas_page):
    page = atlas_page.page
    card = _open_create(page, atlas_page)
    region = card.locator('[data-earth-region]')
    status = card.locator('[data-earth-status]')
    region.select_option('europe')
    card.locator('[data-earth-tier=quick]').focus()
    expect(status).to_contain_text('memory')
    region.select_option('africa')
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    expect(status).to_be_hidden()

    region.select_option('box')
    for key, value in dict(west='0', east='1', south='40', north='40.001').items():
        card.locator(f'[data-earth-edge={key}]').fill(value)
    reading = card.locator('[data-earth-box-reading]')
    limits = 'Each side of an Earth region must be between 10 and 8,000 km.'
    expect(reading).to_have_text(page.evaluate('key => AtlasInterfaceLanguage.t(key)', limits))
    requests = []
    page.on('request', lambda request: requests.append(request.url)
            if '/real-earth/build' in request.url else None)
    card.locator('[data-earth-tier=quick]').click()
    expect(status).to_have_text(reading.inner_text())
    assert not requests
    page.evaluate("atlasAppSettings.set({appearance:{language:'en'}})")
    expect(reading).to_have_text(limits)
    expect(reading).to_have_attribute('lang', 'en')
    card.locator('[data-earth-edge=north]').fill('41')
    expect(reading).to_contain_text('41°N')


@pytest.mark.viewports('desktop', 'minimum', 'laptop', 'compact', 'wide')
def test_real_earth_europe_from_create(atlas_page, monkeypatch, viewport):
    page = atlas_page.page
    card = _open_create(page, atlas_page)
    started, regions = _stub_server(page, monkeypatch)
    seen = []
    page.on('request', lambda request: seen.append(request.url))
    page.on('console', lambda message: seen.append('CONSOLE ' + message.text) if message.type == 'error' else None)
    select = card.locator('[data-earth-region]')
    observed = card.locator('[data-earth-mode][value="observed"]')
    observed.check()
    expect(card.locator('[data-earth-names]')).to_be_hidden()
    expect(select).to_have_value('')
    for control in card.locator('select, input, button').all():
        assert control.evaluate("""c => c.dataset.tip || c.title
            || c.closest('label')?.dataset.tip || c.closest('label')?.title""")
    select.select_option('europe')
    expect(card.locator('[data-earth-box]')).to_be_hidden()

    # Every language keeps the region menu and both tiers whole, not clipped.
    for index, language in enumerate(('de', 'es', 'fr', 'pl', 'pt', 'en')):
        atlas_page.set_theme('dark' if index % 2 else 'light')
        page.emulate_media(reduced_motion='reduce' if index % 2 else 'no-preference')
        page.evaluate("surface => atlasAppSettings.set({workspace:{surface}})",
                      'everything' if index % 2 else 'essentials')
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", language)
        expect(page.locator('html')).to_have_attribute('lang', language)
        europe = select.locator('option[value="europe"]')
        expect(europe).to_have_text(page.evaluate("AtlasInterfaceLanguage.t('Europe')"))
        # At minimum height only the form itself can scroll. Every control
        # inside it must still fit in full in each language.
        assert card.evaluate("""(el, minimum) => [el, ...el.querySelectorAll('label, select, button, strong, span')].every(
          node => (!node.clientWidth || node.scrollWidth <= node.clientWidth + 1)
            && (!node.clientHeight || node.scrollHeight <= node.clientHeight + 1
                || (minimum && node === el && getComputedStyle(el).overflowY === 'auto')))""",
                             viewport['name'] == 'minimum')

    card.locator('[data-earth-tier="quick"]').focus()
    expect(card.locator('[data-earth-status]')).to_contain_text('of memory')
    assert not started
    with page.expect_response(lambda res: res.url.endswith('/api/real-earth/build')) as reply:
        card.locator('[data-earth-tier="quick"]').click()
    payload = json.loads(reply.value.request.post_data)
    assert payload['region'] == 'europe' and payload['tier'] == 'quick'
    assert payload['physical_names'] is True
    assert payload['earth_mode'] == 'observed'
    assert len(started) == 1 and started[0].kind == 'generation'
    _wait_for(lambda: len(regions) == 1, page)
    assert len(regions) == 1, [url for url in seen if '/api/' in url][-20:]
    body = regions[0]
    assert body['lat'] == 52 and body['lon'] == 15
    assert body['width'] == 5000 and body['height'] == 3800
    assert body['unit'] == 'km' and body['level'] == 'standard'
    assert 'Europe' in body['name']
    expect(page.locator('#generation-modal')).to_be_visible()


@pytest.mark.viewports('desktop', 'minimum', 'compact')
def test_draw_a_box_on_real_earth(atlas_page, monkeypatch):
    page = atlas_page.page
    card = _open_create(page, atlas_page)
    started, regions = _stub_server(page, monkeypatch)
    card.locator('[data-earth-region]').select_option('box')
    box = card.locator('[data-earth-box]')
    expect(box).to_be_visible()
    image = box.locator('[data-earth-box-image]')
    image.scroll_into_view_if_needed()
    for edge, value in {'west': '-10', 'east': '30', 'south': '36', 'north': '60'}.items():
        box.locator(f'[data-earth-edge="{edge}"]').fill(value)
    expect(box.locator('[data-earth-box-reading]')).to_contain_text('10°W')
    expect(box.locator('[data-earth-box-rect]')).to_be_visible()
    box.locator('[data-earth-edge="south"]').fill('70')
    expect(box.locator('[data-earth-box-reading]')).to_contain_text('southern edge')
    box.locator('[data-earth-edge="south"]').fill('36.125')
    expect(box.locator('[data-earth-box-reading]')).to_contain_text('36.125°N')
    image.scroll_into_view_if_needed()
    frame = image.bounding_box()
    assert frame and frame['width'] > 200
    page.mouse.move(frame['x'] + frame['width'] * 0.40, frame['y'] + frame['height'] * 0.38)
    page.mouse.down()
    page.mouse.move(frame['x'] + frame['width'] * 0.52, frame['y'] + frame['height'] * 0.52,
                    steps=8)
    page.mouse.up()
    caption = box.locator('[data-earth-box-reading]')
    expect(caption).to_contain_text('Box:')
    assert '°W' in caption.inner_text() and '°N' in caption.inner_text()

    state = page.evaluate("""() => { const c = document.querySelector('[data-earth-card="create"]');
      return {box: c._earthBox, region: c.querySelector('[data-earth-region]').value,
              caption: c.querySelector('[data-earth-box-reading]').textContent,
              status: c.querySelector('[data-earth-status]').textContent}; }""")
    assert state['box'] and state['region'] == 'box'
    with page.expect_response(lambda res: res.url.endswith('/api/real-earth/build')) as reply:
        card.locator('[data-earth-tier="quick"]').click()
    payload = json.loads(reply.value.request.post_data)
    assert payload['box']['west'] < payload['box']['east']
    assert payload['box']['south'] < payload['box']['north']
    assert -180 <= payload['box']['west'] < payload['box']['east'] <= 180
    assert len(started) == 1
    _wait_for(lambda: len(regions) == 1, page)
    assert len(regions) == 1 and regions[0]['width'] > 10


@pytest.mark.viewports('desktop', 'minimum')
def test_denmark_without_summers_says_its_months_and_builds_them(atlas_page, monkeypatch):
    """The seasons are read back in plain words before anything is built, and
    reach the build beside the region."""
    page = atlas_page.page
    started, regions = _stub_server(page, monkeypatch)
    card = _open_create(page, atlas_page)
    card.get_by_role('radio', name='Observed Earth', exact=False).check()
    card.locator('[data-earth-region]').select_option(label='Denmark and southern Scandinavia')
    preset = card.locator('[data-season-preset]')
    expect(card).to_contain_text('the coldest month is about 2 °C and the warmest about 17.2 °C.')
    preset.select_option('no_summer')
    expect(card).to_contain_text('The days still lengthen and shorten')
    expect(card).to_contain_text('the warmest about 5 °C. On Earth they are 2 °C and 17.2 °C.')
    expect(card.locator('[data-season-strength]')).to_have_value('20')
    with page.expect_response(lambda res: res.url.endswith('/api/real-earth/build')) as reply:
        card.locator('[data-earth-tier="quick"]').click()
    assert reply.value.ok, reply.value.text()
    asked = json.loads(reply.value.request.post_data)
    assert asked['region'] == 'southern-scandinavia' and asked['seasons']['preset'] == 'no_summer'
    assert started and _wait_for(lambda: regions, page)
