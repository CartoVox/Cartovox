"""Create and Discover both launch a costed Earth build from their tier cards."""
import json

import pytest
from playwright.sync_api import expect

from studio_routes import jobs
from studio_routes.parsers import JsonResponse

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'laptop', 'compact', 'wide')
@pytest.mark.parametrize(('surface', 'tier'), [('create', 'quick'), ('discover', 'full')])
def test_one_click_earth(atlas_page, monkeypatch, surface, tier):
    page = atlas_page.page
    started = []

    def launch(_context, job):
        started.append(job)
        return JsonResponse({'world_id': 'earth-journey', 'status': 'started'})

    # Exercise the real HTTP, cost, recipe and job-spec paths. The two native
    # grid solves are timed separately; the browser follows its running job.
    monkeypatch.setattr(jobs, '_launch', launch)
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (32 << 30, 32 << 30))
    page.route('**/api/generate/status?world_id=earth-journey*', lambda route: route.fulfill(
        json={'world_id': 'earth-journey', 'status': 'running', 'kind': 'generation', 'progress': 3}))
    if surface == 'create':
        atlas_page.open_workspace('create', 'explorer')
    else:
        page.locator('#discover-open').click()
    card = page.locator(f'[data-earth-card="{surface}"]')
    expect(card).to_be_visible()
    names = card.locator('[data-earth-names]')
    expect(names).to_be_checked()
    if surface == 'discover':
        names.uncheck()
    for language in ('de', 'es', 'fr', 'pl', 'pt', 'en'):
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", language)
        expect(page.locator('html')).to_have_attribute('lang', language)
        full = card.locator('[data-earth-tier="full"]')
        expect(full.locator('strong')).to_have_text(page.evaluate("AtlasInterfaceLanguage.t('Full Earth')"))
        # Long translated tier labels wrap without being clipped.
        assert card.evaluate("""el => [el, ...el.querySelectorAll('button, strong, label')].every(
          node => (!node.clientWidth || node.scrollWidth <= node.clientWidth + 1)
            && (!node.clientHeight || node.scrollHeight <= node.clientHeight + 1))""")
        positions = card.locator('[data-earth-tier]').evaluate_all(
            'nodes => nodes.map(el => Math.round(el.getBoundingClientRect().top))')
        assert len(positions) == 2 and positions[0] == positions[1]
    card.locator(f'[data-earth-tier="{tier}"]').focus()
    expect(card.locator('[data-earth-status]')).to_contain_text('of memory')
    assert not started
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    with page.expect_response(lambda res: res.url.endswith('/api/real-earth/build')) as reply:
        card.locator(f'[data-earth-tier="{tier}"]').click()
    assert reply.value.ok and len(started) == 1
    payload = json.loads(reply.value.request.post_data)
    assert payload['tier'] == tier and payload['physical_names'] == (surface == 'create')
    expect(page.locator('#generation-modal')).to_be_visible()
    assert not any('/api/import-workshop/' in url for url in requests)
