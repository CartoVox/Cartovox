"""Create launches a costed Earth build from the Real Earth card beside Surprise me (owner 9 Dec: not in Discover)."""
import json

import pytest
from playwright.sync_api import expect

from studio_routes import jobs
from studio_routes.parsers import JsonResponse

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'laptop', 'compact', 'wide')
@pytest.mark.parametrize(('tier', 'real_names', 'mode'), [('quick', True, 'simulated'), ('full', False, 'simulated'),
                                                ('quick', True, 'observed'), ('full', True, 'observed')])
def test_one_click_earth(atlas_page, monkeypatch, tier, real_names, mode):
    page = atlas_page.page
    page.evaluate("""([surface,theme]) => atlasAppSettings.set({
        workspace:{surface}, appearance:{theme,motion:'reduced'}})""",
        ['essentials' if tier == 'quick' else 'everything',
         'parchment-light' if mode == 'observed' else 'cartovox-dark'])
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
    page.locator('#discover-open').click()
    # Discover no longer offers Real Earth; Create does, beside Surprise me.
    expect(page.locator('#tab-discover [data-earth-card], [data-earth-card="discover"]')).to_have_count(0)
    atlas_page.open_workspace('create', 'explorer')
    opener = page.locator('#btn-create-earth')
    card = page.locator('#create-earth-card')
    expect(card).to_be_hidden()
    surprise = page.locator('#btn-create-surprise').bounding_box()
    beside = opener.bounding_box()
    # Beside it on a wide screen; on a phone's width, on the line just above at the same right edge.
    same_row = abs(beside['y'] - surprise['y']) < 4
    stacked = (0 <= surprise['y'] - (beside['y'] + beside['height']) <= 24
               and abs((beside['x'] + beside['width']) - (surprise['x'] + surprise['width'])) < 4)
    assert same_row or stacked, (beside, surprise)
    # ui-hints.js moves the title into the app's own tip.
    assert opener.get_attribute('data-tip') or opener.get_attribute('title')
    opener.click()
    expect(opener).to_have_attribute('aria-expanded', 'true')
    expect(card).to_be_visible()
    page.keyboard.press('Escape')
    expect(card).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    names = card.locator('[data-earth-names]')
    expect(names).to_be_checked()
    choice = card.get_by_role('radio', name=('Observed Earth' if mode == 'observed' else 'Simulated Earth'), exact=False)
    assert choice.locator('..').get_attribute('data-tip') or choice.locator('..').get_attribute('title')
    choice.check()
    if mode == 'observed':
        expect(names).to_be_hidden()
    else:
        expect(card.locator('[data-i18n="Real names for natural features"]')).to_be_visible()
        expect(card.locator('[data-i18n^="Oceans, seas, continents"]')).to_be_visible()
    if not real_names:
        names.uncheck()
    for language in ('de', 'es', 'fr', 'pl', 'pt', 'en'):
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", language)
        expect(page.locator('html')).to_have_attribute('lang', language)
        full = card.locator('[data-earth-tier="full"]')
        expect(full.locator('strong')).to_have_text(page.evaluate("AtlasInterfaceLanguage.t('Full Earth')"))
        # The estimate line is live text, not a data-i18n node: each language
        # must say it in its own words, and a late reply must not overwrite it.
        card.locator(f'[data-earth-tier="{tier}"]').dispatch_event('pointerenter')
        piece = page.evaluate("""() => {
          const said = AtlasInterfaceLanguage.t('On this machine, about {time} and {memory} of memory. {free} free now.',
            {time: 'X', memory: 'Y', free: 'Z'});
          return said.split(/[XYZ]/).map(part => part.trim()).sort((a, b) => b.length - a.length)[0];
        }""")
        expect(card.locator('[data-earth-status]')).to_contain_text(piece)
        # Long translated tier labels wrap without being clipped.
        assert card.evaluate("""el => [el, ...el.querySelectorAll('button, strong, label, p')].every(
          node => (!node.clientWidth || node.scrollWidth <= node.clientWidth + 1)
            && (!node.clientHeight || node.scrollHeight <= node.clientHeight + 1))""")
        positions = card.locator(
            '[data-earth-tier="quick"], [data-earth-tier="full"]').evaluate_all(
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
    assert payload['earth_mode'] == mode
    assert payload['tier'] == tier and payload['physical_names'] == real_names
    expect(page.locator('#generation-modal')).to_be_visible()
    assert not any('/api/import-workshop/' in url for url in requests)


@pytest.mark.viewports('desktop', 'compact')
def test_observed_world_sources_reach_the_build_record_and_dossier(atlas_page):
    from compendium_helpers import open_compendium_section
    from world.real_earth import OBSERVED_DOSSIER, observed_sources, foundation, planet_settings
    from world.config import CONFIG
    from world.earth_reference import PLANET_FIELDS
    from world.health import build_saved_simulation_health
    folder = atlas_page.server.world_dir
    config = folder/'world_config.json'
    # The legacy fixture deliberately uses a different annual rainfall target.
    # Give it the complete planet settings used by the Observed Earth job.
    planet = {key: getattr(CONFIG, key) for key in PLANET_FIELDS}
    config.write_text(json.dumps({**json.loads(config.read_text()), **planet,
                                  **planet_settings('observed'), 'real_earth':'observed'}))
    (folder/'WORLDBOOK.md').write_text(f'# Earth\n\n> **Observed Earth.** {OBSERVED_DOSSIER}\n\n## Sources\n\n' +
                                        '\n'.join('- '+credit for credit in observed_sources()))
    page = atlas_page.page
    recipe = foundation(True, 'observed')['preparation']['report']
    (folder/'terrain_import_recipe.json').write_text(json.dumps(recipe))
    health = build_saved_simulation_health(str(folder))
    assert any(row['id'] == 'earth.land_fraction' for row in health['checks'])
    (folder/'simulation_health.json').write_text(json.dumps(health))
    atlas_page.reload()
    card = page.locator('#archive-grid article.world-card').filter(
        has=page.locator(f'button.card-media-open[data-world-id="{folder.name}"]'))
    expect(card).to_contain_text('Observed Earth')
    atlas_page.open_fixture_world()
    atlas_page.open_world_panel().locator('.build-record-panel > summary').click()
    record = page.locator('#world-build-record')
    expect(record.get_by_role('heading',name='Observed Earth')).to_be_visible()
    expect(record.get_by_role('heading',name='Sources')).to_be_visible()
    comparison = page.locator('[data-health-section="earth"]')
    expect(comparison.locator('summary')).to_contain_text('Compared with Earth')
    comparison.locator('summary').click()
    expect(comparison).to_contain_text("Earth's land covers")
    atlas_page.open_workspace('write','dossier')
    open_compendium_section(page,'world')
    dossier = page.locator('#world-reference-dossier')
    for source in ('ETOPO','TerraClimate','NOAA PSL','Beck','MODIS','Natural Earth','HydroLAKES','SWOT'):
        expect(dossier).to_contain_text(source)
    for language, sources, title in (
        ('de', 'Quellen', 'Beobachtete Erde'), ('fr', 'Sources', 'Terre observée'),
        ('es', 'Fuentes', 'Tierra observada'), ('pl', 'Źródła', 'Ziemia obserwowana'),
        ('pt', 'Fontes', 'Terra observada'), ('en', 'Sources', 'Observed Earth'),
    ):
        page.evaluate("lang => atlasAppSettings.set({appearance:{language:lang}})", language)
        expect(page.locator('html')).to_have_attribute('lang', language)
        expect(dossier.get_by_role('heading', name=sources, exact=True)).to_be_visible()
        expect(dossier.locator('blockquote strong')).to_have_text(title)
        expect(dossier).to_contain_text('10.5281/zenodo.15299138')


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_real_earth_fit_previews_its_grid_and_says_when_it_resamples(atlas_page, monkeypatch):
    gib = 1024 ** 3
    monkeypatch.setattr('world.job_costs.machine_room', lambda: (64 * gib, 64 * gib))
    from world import read_caches
    monkeypatch.setattr(read_caches, 'room_for_work', lambda: (64 * gib, 64 * gib))
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#btn-create-earth').click()
    card = page.locator('#create-earth-card')
    expect(card).to_be_visible()
    fit = card.locator('[data-earth-tier="fit"]')
    expect(fit).to_be_visible()
    expect(card.locator('.real-earth-fit-budget')).to_be_visible()
    # GR1 measured the peak of a complete 2880 build. 17.2 GB now fits
    # the native foundation, and a larger budget reaches the finer grid.
    field = card.locator('[data-earth-fit-memory]')
    status = card.locator('[data-earth-status]')
    for budget_gb, grid, resampled in (('17.2', '1440 × 720', False),
                                      ('24.5', '2880 × 1440', True)):
        field.fill(budget_gb)
        fit.focus()
        expect(status).to_contain_text('Fit to my memory', timeout=30_000)
        expect(status).to_contain_text(grid)
        if resampled:
            expect(status).to_contain_text('resamples')
        else:
            expect(status).not_to_contain_text('resamples')
        expect(card.locator('[data-earth-fit-grid]')).to_have_text(grid)
        expect(field).to_have_value(budget_gb)
