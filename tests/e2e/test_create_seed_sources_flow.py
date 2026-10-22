"""Author seed sources and exact settings stay usable with the existing Create UI."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from e2e.test_create_expansion_flow import _describe
from tests.test_neighbour_variations import fake_preview
from world.search import search_candidates, wire_result

pytestmark=pytest.mark.e2e


def _controls(page):
    page.locator('#create-step-candidates').click()
    for selector in ['#candidate-search-options','#candidate-seed-options']:
        panel=page.locator(selector)
        if panel.get_attribute('open') is None: panel.locator('> summary').click()


@pytest.mark.parametrize('theme',['dark','light'])
def test_seed_modes_replay_rank_copy_and_restore_without_changing_the_world(atlas_page,theme,tmp_path):
    page=_describe(atlas_page);atlas_page.set_theme(theme);_controls(page)
    before=page.evaluate('JSON.stringify(state.settingsValues)')
    requests=[]
    def search(route):
        body=route.request.post_data_json;requests.append(body)
        with patch('world.search._cached_preview',side_effect=fake_preview):
            answer=wire_result(search_candidates(body['brief'],count=body['count'],budget=body['budget'],
                search_seed=body.get('search_seed',60613),seed_plan=body.get('seed_plan'),
                expert_overrides=body.get('overrides'),diversity_weight=body['diversity_weight']))
        for row in answer['results']: row['thumbnail']=None
        answer.update(status='completed',completed=answer['budget'])
        route.fulfill(status=200,content_type='application/json',body=json.dumps(answer))
    page.route('**/api/search',search)
    source=page.locator('#candidate-seed-source')
    page.locator('#candidate-result-count').select_option('6')
    page.locator('#candidate-search-depth').select_option('24')
    source.select_option('stream');page.locator('#candidate-stream-seed').fill('0')
    def run():
        page.locator('#btn-roll-batch').click()
        page.wait_for_function("state.searchResult?.status==='completed' && !state.isScanning")
        assert source.is_enabled()
        return page.evaluate('state.candidateWorlds.map(row=>row.seed)')
    first=run();assert run()==first
    assert all(body['seed_plan']=={'mode':'stream','seed':0} for body in requests)
    source.select_option('sequential');page.locator('#candidate-seed-start').fill('2147483647')
    page.locator('#btn-roll-batch').click()
    assert page.locator('#candidate-seed-status').inner_text()
    assert len(requests)==2 and page.evaluate('state.candidateWorlds.map(row=>row.seed)')==first
    page.locator('#candidate-seed-start').fill('0');page.locator('#candidate-seed-step').fill('7')
    assert set(run())<=set(range(0,24*7,7))
    assert 'start 0' in page.locator('#candidate-search-seed').inner_text()
    source.select_option('list');page.locator('#candidate-seed-list').fill('0,42;0\n2147483647,')
    page.locator('#candidate-seed-list').blur()
    assert page.locator('#candidate-seed-cost').inner_text()=='3 listed seeds · time not measured'
    assert page.locator('#candidate-search-depth-field').is_hidden()
    assert page.locator('#candidate-search-label').inner_text()=='Rank listed seeds'
    assert page.locator('#candidate-search-depth').is_disabled()
    assert set(run())=={0,42,2147483647}
    assert requests[-1]['budget']==3 and requests[-1]['count']==3
    page.locator('#seed-grid .candidate-pick').first.click()
    assert '3 unique world seeds' in page.locator('#candidate-search-seed').inner_text()
    source.select_option('auto');page.locator('#candidate-seed-use-last').click()
    assert source.input_value()=='list' and page.locator('#candidate-seed-list').input_value()=='0, 42, 2147483647'
    assert len(requests)==4
    assert page.evaluate('JSON.stringify(state.settingsValues)')==before
    page.locator('#btn-variation-controls').click()
    page.locator('#candidate-variation-count option[value="6"]').wait_for(state='attached')
    page.locator('#candidate-variation-count').select_option('6')
    assert page.locator('#candidate-variation-count').input_value()=='6'
    page.locator('#btn-candidates-back').click()
    page.screenshot(path=str(tmp_path/'seed-sources.png'),full_page=True)
    atlas_page.reload();atlas_page.open_workspace('create','explorer');_controls(page)
    assert source.input_value()=='list' and page.locator('#candidate-search-depth').is_disabled()
    assert page.locator('#candidate-seed-list').input_value()=='0, 42, 2147483647'
    assert set(page.evaluate('state.candidateWorlds.map(row=>row.seed)'))=={0,42,2147483647}
    assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')


def test_new_numeric_vocabulary_selectively_applies_and_survives_reload(atlas_page):
    page=_describe(atlas_page)
    page.locator('#brief-thesis').fill('unclaimed land share 35%, town spacing 100 miles, minor realm count 12')
    keys=['wilderness_share','town_min_separation_km','n_minor_realms']
    for field in keys: page.locator(f'[data-thesis-apply="settings.{field}"]').wait_for(state='visible')
    before=page.evaluate('Number(state.settingsValues.n_minor_realms)')
    page.locator('[data-thesis-apply="settings.wilderness_share"]').click()
    page.locator('[data-thesis-apply="settings.town_min_separation_km"]').click()
    page.wait_for_function('Math.abs(Number(state.settingsValues.wilderness_share)-.35)<1e-8 && Math.abs(Number(state.settingsValues.town_min_separation_km)-160.9344)<1e-8')
    assert page.evaluate('Number(state.settingsValues.n_minor_realms)')==before
    page.locator('#btn-brief-vocabulary').click()
    page.locator('#brief-vocabulary-kind').select_option('numbers')
    page.locator('#brief-vocabulary-search').fill('unclaimed land share')
    assert page.locator('[data-vocabulary-row]:visible').count()==1
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('Math.abs(Number(state.settingsValues.wilderness_share)-.35)<1e-8')
    assert page.evaluate('Number(state.settingsValues.town_min_separation_km)')==pytest.approx(160.9344)
    assert page.evaluate('Number(state.settingsValues.n_minor_realms)')==before


@pytest.mark.viewports('desktop',reason='The same language runtime translates these controls at all sizes.')
def test_seed_controls_translate_without_changing_authored_values(atlas_page):
    page=_describe(atlas_page);_controls(page)
    page.locator('#candidate-seed-source').select_option('list')
    page.locator('#candidate-seed-list').fill('0, 42')
    messages=json.loads((Path(__file__).parents[2]/'web/locales/de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"')
    page.locator('[data-app-settings-close]').click()
    assert page.locator('#candidate-seed-options > summary').inner_text()==messages['Which seeds to try']
    assert page.locator('#candidate-seed-source option:checked').inner_text()==messages['World seed list']
    assert page.locator('#candidate-seed-list').input_value()=='0, 42'
    assert page.locator('#candidate-seed-cost').inner_text()==messages['{count} listed seeds · time not measured'].replace('{count}','2')
