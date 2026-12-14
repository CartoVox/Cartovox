"""Variation controls: a view over the grid, built from the studio's list,
remembered between visits, and held back in Essentials with the other
specialist search controls."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from e2e.test_create_expansion_flow import _describe
from e2e.test_v082_flow import story_box
from tests.test_neighbour_variations import fake_preview
from world.search import controlled_variations, search_candidates, wire_result
from world.variation_controls import AXES, catalog

pytestmark = pytest.mark.e2e
LOCALES = Path(__file__).parents[2] / 'web' / 'locales'


def _answer(route, answer):
    for row in answer['results']:
        row['thumbnail'] = None
    answer = wire_result(answer)
    answer.update(status='completed', completed=answer['budget'])
    route.fulfill(status=200, content_type='application/json', body=json.dumps(answer))


def _shortlist(page, requests):
    def search(route):
        body = route.request.post_data_json
        requests.append(('search', body))
        with patch('world.search._cached_preview', side_effect=fake_preview):
            _answer(route, search_candidates(body['brief'], count=body['count'], budget=24))

    def vary(route):
        body = route.request.post_data_json
        requests.append(('variations', body))
        with patch('world.search._cached_preview', side_effect=fake_preview):
            _answer(route, controlled_variations(body['parent_seed'], body['brief'], count=body['count'],
                                                 expert_overrides=body.get('overrides'),
                                                 variation_options=body['variation_options']))
    page.route('**/api/search', search)
    page.route('**/api/variations', vary)
    page.locator('#create-step-candidates').click()
    page.locator('#btn-roll-batch').click()
    page.wait_for_function('state.candidateWorlds.length===12 && !state.isScanning')
    page.locator('#seed-grid .candidate-pick').first.click()


def _open_panel(page):
    page.locator('#btn-variation-controls').click()
    page.wait_for_function(f"document.querySelectorAll('[data-variation-axis]').length==={len(AXES)}")


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_variation_controls_come_from_the_served_list_and_are_remembered(atlas_page, theme, tmp_path):
    page = _describe(atlas_page)
    atlas_page.set_theme(theme)
    requests = []
    _shortlist(page, requests)
    parent = page.evaluate('state.candidateSelected')
    _open_panel(page)
    assert page.locator('#seed-grid').is_hidden() and page.locator('#candidate-variation-panel').is_visible()
    assert page.locator('#create-candidates-title').inner_text() == 'Variation controls'
    served = catalog()
    labels = [page.locator(f'[data-dimension="{key}"] .candidate-dimension-pick').inner_text().strip()
              for key in AXES]
    assert labels == [label for label, _spans in AXES.values()]
    offered = page.locator('#candidate-variation-strength option').evaluate_all(
        'options => options.map(option => Number(option.value))')
    assert offered == served['strengths']
    assert page.locator('#candidate-variation-count option').all_text_contents() == [
        str(count) for count in served['counts']]
    checked = page.locator('[data-variation-axis]:checked').evaluate_all(
        'inputs => inputs.map(input => input.dataset.variationAxis)')
    assert checked == ['coasts', 'outline', 'relief']
    assert page.locator('#candidate-dimension-mountains-strength').is_hidden()

    for key in checked:
        page.locator(f'#candidate-variation-{key}').uncheck()
    for key in ('mountains', 'rift_relief'):
        page.locator(f'#candidate-variation-{key}').check()
    page.locator('#candidate-dimension-mountains-strength').select_option('0.5')
    page.locator('#candidate-dimension-mountains-direction').select_option('increase')
    page.locator('#candidate-variation-count').select_option('6')
    page.locator('#candidate-variation-ranking').select_option('fit')
    page.locator('#candidate-variation-amount-mode').select_option('relative')
    percent = page.locator('#candidate-variation-relative-percent')
    percent.fill('101')
    percent.blur()
    assert '1 to 100' in page.locator('#candidate-variation-status').inner_text()
    page.locator('#btn-roll-similar').click()
    assert [kind for kind, _body in requests] == ['search'], 'an invalid amount sends nothing'
    assert page.locator('#candidate-variation-panel').is_visible()
    percent.fill('10')
    percent.blur()
    page.locator('#candidate-variation-sampling > summary').click()
    page.locator('#candidate-variation-trials').select_option('48')
    page.locator('#candidate-variation-sequence-source').select_option('custom')
    page.locator('#candidate-variation-sequence-seed').fill('0')
    page.locator('#candidate-variation-sequence-seed').blur()
    assert page.locator('#candidate-variations-label').inner_text() == 'Find 6 variations'
    page.screenshot(path=str(tmp_path / 'variation-controls.png'))

    page.locator('#btn-roll-similar').click()
    page.wait_for_function("state.candidateView==='variations' && state.candidateVariations.length===6 && !state.isScanning")
    kind, body = requests[-1]
    expected = {'axes': ['mountains', 'rift_relief'], 'strength': 1, 'ranking': 'fit', 'keep_disabled': True,
                'dimensions': {'mountains': {'strength': .5, 'direction': 'increase'}},
                'amount_mode': 'relative', 'relative_percent': 10, 'trial_budget': 48, 'sequence_seed': 0}
    assert kind == 'variations' and body['parent_seed'] == parent and body['count'] == 6
    assert body['variation_options'] == expected
    assert page.locator('#candidate-variation-panel').is_hidden() and page.locator('#seed-grid').is_visible()

    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#create-step-candidates').click()
    assert page.evaluate('state.candidateVariationOptions') == {**expected, 'count': 6}
    _open_panel(page)
    assert page.locator('#candidate-variation-mountains').is_checked()
    assert not page.locator('#candidate-variation-coasts').is_checked()
    assert page.locator('#candidate-dimension-mountains-direction').input_value() == 'increase'
    assert page.locator('#candidate-variation-relative-percent').input_value() == '10'
    assert page.locator('#candidate-variation-sequence-seed').input_value() == '0'
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')


@pytest.mark.viewports('laptop', reason='The preview-above-the-fold promise is about the laptop screen.')
def test_the_chosen_world_stays_in_view_beside_the_panel_at_laptop_size(atlas_page):
    page = _describe(atlas_page)
    _shortlist(page, [])
    preview = page.locator('.candidate-detail-map')
    before = preview.bounding_box()
    _open_panel(page)
    page.locator('#candidate-variation-sampling > summary').click()
    after = preview.bounding_box()
    height = page.viewport_size['height']
    assert before == after, 'opening the panel does not move the chosen world'
    assert after['y'] >= 0 and after['y'] + after['height'] <= height
    assert page.locator('#candidate-detail-name').is_visible()
    name = page.locator('#candidate-detail-name').bounding_box()
    assert name['y'] + name['height'] <= height


@pytest.mark.viewports('desktop', reason='Tools shown is one preference at every size.')
def test_essentials_holds_back_the_specialist_search_controls(atlas_page):
    page = _describe(atlas_page)
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    _shortlist(page, [])
    for selector in ('#candidate-search-options', '#btn-variation-controls', '#candidate-variation-panel'):
        assert page.locator(selector).is_hidden(), selector
    assert page.locator('#btn-roll-similar').is_visible()
    assert page.evaluate('state.candidateWorlds.length') == 12, 'twelve is the shortlist without the controls'
    page.evaluate("atlasAppSettings.set({workspace:{surface:'everything'}})")
    assert page.locator('#btn-variation-controls').is_visible()
    page.locator('#create-step-describe').click()
    story_box(page)
    page.locator('#brief-placed-features .thesis-places > summary').click()
    page.get_by_role('button', name='Add circular area', exact=True).click()
    row = page.locator('.thesis-place-row').first
    for fold in ('.thesis-place-tuning', '.thesis-place-position', '.thesis-place-sizing'):
        assert row.locator(fold).is_visible(), fold
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    for fold in ('.thesis-place-tuning', '.thesis-place-position', '.thesis-place-sizing'):
        assert row.locator(fold).is_hidden(), fold
    assert row.locator('[data-place-pick]').is_visible()


@pytest.mark.viewports('desktop', reason='The dimension names use the common language runtime at every size.')
def test_dimension_names_from_the_server_are_translated(atlas_page):
    page = _describe(atlas_page)
    _shortlist(page, [])
    _open_panel(page)
    page.locator('#candidate-variation-rift_relief').check()
    page.locator('#candidate-dimension-rift_relief-direction').select_option('decrease')
    messages = json.loads((LOCALES / 'de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"')
    page.locator('[data-app-settings-close]').click()
    for key, (label, _spans) in AXES.items():
        assert page.locator(f'[data-dimension="{key}"] .candidate-dimension-pick').inner_text().strip() == messages[label]
    assert page.locator('#candidate-dimension-rift_relief-direction').input_value() == 'decrease'
    assert page.locator('#candidate-variation-sampling > summary').inner_text() == messages['Variation sampling']


def test_same_seed_choice_keeps_its_recipe_through_detail_reload_and_build(atlas_page):
    page = _describe(atlas_page)
    _shortlist(page, [])
    _open_panel(page)
    page.locator("#candidate-variation-count").select_option("6")
    page.locator('#btn-roll-similar').click()
    page.wait_for_function('state.candidateVariations.length >= 2 && !state.isScanning')
    first, second = page.evaluate('state.candidateVariations.slice(0, 2)')
    assert first['seed'] == second['seed'] and first['inputs_hash'] != second['inputs_hash']
    for card in (first, second):
        page.locator(f'#seed-grid .candidate-pick[data-seed="{card["choice_id"]}"]').click()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    assert page.evaluate('state.candidateSelected') == second['choice_id']
    with page.expect_request('**/api/preview') as detail:
        atlas_page.open_create_step('build')
    # Exercise the real request builder without launching a second simulation.
    page.route('**/api/generate', lambda route: route.fulfill(json={'world_id': 'variation'}))
    page.route('**/api/generate/status?*', lambda route: route.fulfill(json={
        'kind': 'generation', 'world_id': 'variation', 'status': 'queued',
        'progress': 0, 'logs': [], 'log_from': 0, 'log_total': 0}))
    with page.expect_request('**/api/generate') as started:
        page.locator('#btn-generate-full').click()
    build = started.value.post_data_json
    for request in (detail.value.post_data_json, build):
        assert request['seed'] == second['seed']
        assert second['variation_overrides'].items() <= request['overrides'].items()
    for key in ('choice_id', 'seed', 'parent_seed', 'preset', 'inputs_hash', 'variation_overrides'):
        assert build['candidate'][key] == second[key]
