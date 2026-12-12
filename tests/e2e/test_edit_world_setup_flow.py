"""Saved Create choices are reviewed before the original Library world is rebuilt."""
import json

import pytest
from playwright.sync_api import expect

from browser_helpers import ring_step, show_flat_world_card, wait_until
from conftest import FIXTURE_ID
from clipped_text import CANDIDATES, SCAN, format_rows

pytestmark = pytest.mark.e2e


def _open(page, world_id):
    card = page.locator('#archive-grid article.world-card').filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first
    card.locator('[data-card-more]').click()
    with page.expect_response('**/world-setup') as read:
        card.get_by_role('menuitem', name='Edit world setup').click()
    assert read.value.ok, read.value.text()
    return page.locator('dialog[open]').last


def _review(page, form):
    with page.expect_response('**/world-setup') as response:
        form.get_by_role('button', name='Review changes').click()
    assert response.value.ok, response.value.text()
    dialog = page.locator('dialog.world-setup-dialog[open]').last
    expect(dialog).to_contain_text('This rebuilds the same world')
    _fits(page, dialog)
    return dialog


def _fits(page, dialog):
    scope = '[data-setup-scan]'
    dialog.evaluate("el => el.setAttribute('data-setup-scan', '')")
    try:
        selectors = ', '.join(f'{scope} {c}' for c in (CANDIDATES + ', p').split(', '))
        rows = page.evaluate(SCAN, {'candidates': selectors, 'userText': []})
        assert not rows, format_rows(rows)
    finally:
        dialog.evaluate("el => el.removeAttribute('data-setup-scan')")


def _apply(page, dialog, world_id):
    with page.expect_response('**/world-setup') as started:
        dialog.get_by_role('button', name='Apply', exact=True).click()
    assert started.value.ok, started.value.text()
    assert started.value.json()['world_id'] == world_id
    def finished():
        result = page.evaluate("""async id =>
          (await fetch('/api/generate/status?world_id=' + id)).json()""", world_id)
        return result if result["status"] in {"completed", "failed"} else None
    result = wait_until(finished, 'saved-world rebuild', timeout=180, interval=.5)
    assert result['status'] == 'completed', result


@pytest.mark.viewports('desktop', reason='build and rebuild a saved sheet on its original grid')
@pytest.mark.parametrize('kind', ['ringworld', 'torus', 'flat'])
def test_saved_workshop_rebuilds_the_original(atlas_page, atlas_server, kind):
    from studio_routes.flat_worlds import generate_body
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, load_manifest, record_revision
    from world.naming import choose_name
    from world.override import add_story_pin, get_world_overrides

    folder = atlas_server.world_dir.parent / f'setup-{kind}'
    args = {'ring_air_holder': 'field'} if kind == 'ringworld' else {}
    settings = generate_body({'kind': kind, 'settings': args})['overrides']
    cfg = PlanetConfig(seed=5, width=180, height=90, out_dir=str(folder), **settings)
    before = build(cfg)
    ensure_manifest(str(folder), seed=5, preset='balanced', name=before['names']['world'])
    record_revision(str(folder), kind="generation", label="Workshop build", resolved_config=cfg)
    if kind == 'ringworld':
        choose_name(str(folder), 'cities:C2', 'Harbour of Lanterns', True)
        choose_name(str(folder), 'cities:C1', 'Old Watch', True)
        add_story_pin(str(folder), {'id': 'edit_wall_survey', 'name': 'Wall Survey', 'lat': 0, 'lon': 12,
                                    'kind': 'ruin', 'description': 'First survey mark'})
        pins = get_world_overrides(str(folder))['custom_pois']
    rebuild_index()
    atlas_page.reload()
    page = atlas_page.page
    if kind == 'ringworld':
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{folder.name}"]').click()
        show_flat_world_card(page)
        page.locator('#flat-world-card').get_by_role('button', name='Edit world setup').click()
        form = page.locator('#ringworld-edit-dialog[open]')
    else:
        form = _open(page, folder.name)
    _fits(page, form)
    if kind == 'ringworld':
        holder = form.locator('[name=ring_air_holder]')
        expect(holder).to_have_value('field')
        holder.select_option('walls')
    elif kind == 'torus':
        form.locator('[name=torus_preset]').select_option('thin')
    else:
        ring_step(form, 'light')
        form.locator('[name=flat_sun]').select_option('twin')
    ring_step(form, 'build')
    dialog = _review(page, form)
    expect(dialog).to_contain_text({'ringworld': 'rebuild the rim', 'torus': 'regenerate the terrain',
                                    'flat': 'keep the land'}[kind])
    dialog.get_by_role('button', name='Back', exact=True).click()
    assert load_manifest(str(folder))['active_revision'] == 'r0001'
    _apply(page, _review(page, form), folder.name)
    saved = json.loads((folder / 'world_config.json').read_text())
    assert saved['width'] == 180 and saved['seed'] == 5
    assert load_manifest(str(folder))['id'] == folder.name
    if kind == 'ringworld':
        assert saved['ring_air_holder'] == 'walls'
        names = json.loads((folder / 'world_summary.json').read_text())['names']
        assert names['world'] == before['names']['world']
        assert 'Harbour of Lanterns' in names['cities'].values()
        # An author's name is never lost: it still names the city whose place
        # survived, or waits in the released-names review. Which happens
        # depends on the land: since the ring's continents were reshaped
        # (19bf84579) this fixture's C1 survives the walls rebuild.
        review = folder / 'world_name_reconciliation.json'
        released = json.loads(review.read_text())['released_names'] if review.exists() else []
        assert ('Old Watch' in names['cities'].values()
                or any(entry['name'] == 'Old Watch' for entry in released)), (names['cities'], released)
        assert get_world_overrides(str(folder))['custom_pois'] == pins
    elif kind == 'flat':
        assert saved['flat_sun'] == 'twin'
    else:
        assert saved['torus_major_km'] / saved['torus_minor_km'] == pytest.approx(8)


@pytest.mark.viewports('desktop')
@pytest.mark.parametrize('shape', ['planet', 'disc'])
def test_edit_saved_planet_and_disc(atlas_page, atlas_server, shape):
    from world import disc_worlds, region_maps, region_worlds
    from world.manifest import save_world_brief, update_manifest
    folder = atlas_server.world_dir
    config = folder / 'world_config.json'
    config.write_text(json.dumps(dict(json.loads(config.read_text()), width=180, height=90)))
    if shape == 'disc':
        disc = disc_worlds.clean_disc({'size': '2000km', 'sun': 'hub', 'edge': 'falls'})
        record = region_worlds.host_record(disc_worlds.region_size(disc), 'standard', 'A small disc',
                                          None, disc=disc)
        record['region'] = region_maps.region_id(region_maps.clean_extent(disc_worlds.extent(disc)))
        record['stage'] = 'built'
        update_manifest(str(folder), {region_worlds.MANIFEST_KEY: record})
        config.write_text(json.dumps({**json.loads(config.read_text()), **disc_worlds.host_overrides(disc)}))
    else:
        save_world_brief(str(folder), {'thesis': 'The old northern road', 'climate': {'wetness': 'arid'}})
    page = atlas_page.page
    if shape == 'planet':
        atlas_page.open_fixture_world()
        atlas_page.open_world_panel().locator('.build-record-panel > summary').click()
        page.locator('#world-build-record').get_by_role('button', name='Edit world setup').click()
        form = page.locator('dialog.world-setup-dialog[open]').first
    else:
        form = _open(page, FIXTURE_ID)
    _fits(page, form)
    if shape == 'planet':
        expect(form.locator('#setup-brief-wetness')).to_have_value('arid')
        form.get_by_text('Your story', exact=True).click()
        form.locator('#setup-brief-thesis').fill('The old northern road, volume two')
    else:
        expect(form.locator('#setup-disc-sun-hub')).to_be_checked()
        form.locator('#setup-disc-edge').select_option('ice')
    dialog = _review(page, form)
    _apply(page, dialog, FIXTURE_ID)
    if shape == 'planet':
        from world.manifest import load_world_brief
        brief = load_world_brief(str(folder))
        assert brief['thesis'] == 'The old northern road, volume two'
        assert brief['climate']['wetness'] == 'arid'
    else:
        assert disc_worlds.disc_of(str(folder))['edge'] == 'ice'


@pytest.mark.viewports('desktop', 'compact')
@pytest.mark.parametrize('locale', ('en', 'de', 'es', 'fr', 'pl', 'pt'))
def test_setup_review_fits_each_interface_language(atlas_page, locale):
    page = atlas_page.page
    card = page.locator('#archive-grid article.world-card').filter(
        has=page.locator(f'[data-world-id="{FIXTURE_ID}"]')).first
    atlas_page.wait_until_settled()
    page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", locale)
    atlas_page.reload()
    page.wait_for_function("lang => document.documentElement.lang === lang", arg=locale)
    def words(key):
        return page.evaluate('key => window.AtlasInterfaceLanguage.t(key)', key)
    card.locator('[data-card-more]').click()
    card.get_by_role('menuitem', name=words('Edit world setup')).click()
    form = page.locator('dialog.world-setup-dialog[open]').first
    expect(form).to_be_visible()
    _fits(page, form)
    form.get_by_text(words('Advanced settings'), exact=True).click()
    form.get_by_text(words('THE PLANET'), exact=True).click()
    radius = form.locator('[data-setup-setting="radius_km"]')
    radius.fill('6240')
    form.get_by_role('button', name=words('Review changes')).click()
    review = page.locator('dialog.world-setup-dialog[open]').last
    expect(review.get_by_role('button', name=words('Apply'), exact=True)).to_be_visible()
    _fits(page, review)
    review.get_by_role('button', name=words('Back'), exact=True).click()
    form.get_by_role('button', name=words('Cancel'), exact=True).click()
