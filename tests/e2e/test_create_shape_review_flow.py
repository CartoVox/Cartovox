"""Real card → sharper preview → retained author prose for measured shape reports."""
import json
import os
import re
from pathlib import Path

import pytest

from e2e.test_v082_flow import story_box

pytestmark = pytest.mark.e2e


def test_measured_rifts_and_glaciated_scenario_survive_real_search_and_sharper_preview(atlas_page):
    from playwright.sync_api import expect
    from e2e.test_v082_flow import open_create

    page = open_create(atlas_page)
    prose = 'The Old Empire calls its drowned heart the Rift.'
    story_box(page).fill(prose)
    page.locator('#brief-tab-land').click()
    page.locator('#preset-pills [data-preset="rifted"]').click()
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-pills [data-profile="glaciated"]').click()
    expect(page.locator('#brief-thesis')).to_have_value(prose)
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    page.locator('#btn-roll-batch').click()
    page.locator('#seed-grid .candidate-pick').first.wait_for(timeout=120_000)
    page.wait_for_function("document.getElementById('seed-grid').getAttribute('aria-busy') === 'false'",
                           timeout=240_000)
    rows = page.evaluate('state.candidateWorlds')
    # Every card measures its rifts from its own plates: nothing is left to judge.
    assert rows and all(row['contract']['review_required_count'] == 0 for row in rows)
    assert all(any(check['metric'] == 'rift_valley_depth_m' and check['value'] is not None
                   for check in row['contract']['checks']) for row in rows)
    assert all(any('ice-age scenario' in note for note in row['story_affordances']) for row in rows)
    seed = next(row['seed'] for row in rows if row['contract']['status'] == 'match')
    card = page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]')
    expect(card.locator('.contract-badge')).to_have_count(0)
    card.click()
    page.locator('#btn-create-to-choose').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    page.wait_for_function("document.querySelector('#create-choose').dataset.checks === 'detail'",
                           timeout=120_000)
    review = page.locator('#create-choose-checks li[data-check]').filter(has_text='Rift valleys sunk below their flanks')
    expect(review).to_be_visible()
    expect(review).to_contain_text(re.compile(r'Rift valleys sunk below their flanks: [\d,]+ m\b'))
    expect(review).to_contain_text('you asked for ≥ 150 m')
    expect(review).to_have_class(re.compile(r'\b(pass|miss)\b'))
    expect(page.locator('#create-choose-checks .unscored')).to_have_count(0)
    assert 'continental rifts' in review.get_attribute('data-tip')
    expect(page.locator('#create-choose-stories')).to_contain_text('ice-age scenario')
    assert 'Ice sheets divide' not in page.locator('#create-choose-stories').inner_text()
    stored = page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief'))")
    assert stored['thesis'] == prose
    capture = os.environ.get('CARTOVOX_CREATE_SHAPE_SHOTS')
    if capture:
        out = Path(capture);out.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out / (atlas_page.viewport['name'] + '-shape-review.png')))
        review.scroll_into_view_if_needed()
        expect(review).to_be_in_viewport()
        assert review.evaluate('el => el.getBoundingClientRect().right <= innerWidth')
        page.screenshot(path=str(out / (atlas_page.viewport['name'] + '-shape-review-checks.png')))
        stories = page.locator('#create-choose-stories')
        stories.scroll_into_view_if_needed()
        expect(stories.locator('li').first).to_be_in_viewport()
        page.screenshot(path=str(out / (atlas_page.viewport['name'] + '-shape-stories.png')))
        (out / (atlas_page.viewport['name'] + '-client.json')).write_text(json.dumps({
            'seed': seed, 'card': next(row for row in rows if row['seed'] == seed),
            'checks_html': page.locator('#create-choose-checks').inner_html(),
            'stories': page.locator('#create-choose-stories').inner_text(),
            'brief': stored}, indent=2) + '\n')
    atlas_page.open_create_step('describe')
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-pills [data-profile="slow_rotator"]').click()
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill(str(seed))
    def is_explicit_seed_preview(response):
        request = response.request
        if request.method != 'POST' or not response.url.endswith('/api/preview'):
            return False
        payload = request.post_data_json
        # The live Brief and tier cards also call /api/preview. Match the
        # known-seed World preview without filtering out a wrong scenario.
        return (payload.get('seed') == seed and payload.get('width') == 720
                and payload.get('height') == 360 and 'picture_width' not in payload)

    with page.expect_response(is_explicit_seed_preview, timeout=120_000) as response:
        page.get_by_role('button', name='Preview this seed', exact=True).click()
    assert response.value.ok
    assert response.value.request.post_data_json['planet_profile'] == 'slow_rotator'
    data = response.value.json()
    assert not any('glacial' in note.lower() or 'ice-age' in note for note in data['story_affordances'])
    assert data['contract']['review_required_count'] == 0
    assert any(check['metric'] == 'rift_valley_depth_m' and check['value'] is not None
               for check in data['contract']['checks'])
    assert page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief')).thesis") == prose


def test_saved_card_rechecks_its_rifts_without_rewriting_author_files(atlas_page):
    import hashlib
    from playwright.sync_api import expect
    from world.brief import starter_brief
    from world.candidate_promise import PROMISE_FILE, promise_record, saved_metrics
    from world.metrics import evaluate_brief_contract

    folder = atlas_page.server.world_dir
    brief = starter_brief('rifted')
    brief['thesis'] = 'The Old Empire calls its drowned heart the Rift.'
    # The fixture's plates meet along an island arc: no continental rift.
    measured = saved_metrics(str(folder), True)
    assert measured is not None and measured['rift_valley_depth_m'] == 0
    contract = evaluate_brief_contract(brief, measured)
    record = promise_record({'seed': 60613, 'contract': contract}, seed=60613,
                            build_inputs_hash='test-browser-fixture')
    paths = [folder / 'world_brief.json', folder / PROMISE_FILE]
    previous = {path: path.read_bytes() if path.exists() else None for path in paths}
    try:
        paths[0].write_text(json.dumps(brief))
        paths[1].write_text(json.dumps(record))
        digests = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
        atlas_page.open_fixture_world()
        panel = atlas_page.open_world_panel()
        chosen = panel.locator('.saved-story-checks li').filter(has_text='The preview you picked:')
        # The card promised its great continent and missed its rifts; the
        # saved world keeps the one promise and finds no rift either.
        expect(chosen).to_contain_text('kept the one thing its preview showed')
        expect(chosen).not_to_contain_text('left for you to judge')
        expect(chosen).to_have_class('pass')
        expect(panel).to_contain_text(brief['thesis'])
        expect(panel).to_contain_text('Land in a dominant continent')
        expect(panel).to_contain_text('Rift valleys sunk below their flanks')
        assert 'The continent the rift tears through' not in panel.inner_text()
        assert {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths} == digests
        capture = os.environ.get('CARTOVOX_CREATE_SHAPE_SHOTS')
        if capture:
            out = Path(capture);out.mkdir(parents=True, exist_ok=True)
            page = atlas_page.page
            page.screenshot(path=str(out / (atlas_page.viewport['name'] + '-saved-review.png')))
            (out / (atlas_page.viewport['name'] + '-saved-client.json')).write_text(json.dumps({
                'contract': contract, 'record': record, 'panel_text': panel.inner_text(),
                'author_sha256_before': digests,
                'author_sha256_after': {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}},
                indent=2) + '\n')
    finally:
        for path, content in previous.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
