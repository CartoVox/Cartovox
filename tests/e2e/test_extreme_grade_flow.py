"""Extreme grades selected, recovered, searched, previewed and saved in real UI."""
import json
import os
from pathlib import Path

import pytest

from conftest import opened_world_id

from e2e.test_v082_flow import story_box

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("profile,control,grade,expected,explanation", [
    ("young_violent", "brief-mountains", "towering", {"relief_scale": 1.9}, "already supplied by Young and violent"),
    # The Ice age's poles are colder than Cold's and stay; its tropics are
    # completed to Cold's (3783e915 made it a glacial maximum).
    ("glaciated", "brief-temperature", "cold", {"equator_sst_c": 23.0, "polar_sst_c": -22.0}, "completes the grade from Ice age"),
])
def test_selected_grade_recovery_card_preview_and_saved_config_agree(
        atlas_page, profile, control, grade, expected, explanation):
    from playwright.sync_api import expect
    from e2e.test_v082_flow import open_create
    from e2e.candidate_helpers import whole_search
    from world.composition import compose
    from world.generation_inputs import inputs_hash, structural_inputs

    page = open_create(atlas_page)
    story_box(page).fill('')
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-show-all').click()
    page.locator(f'#planet-options [data-planet="{profile}"]').click()
    if control == 'brief-mountains':
        page.locator('#brief-tab-land').click()
    page.locator('#' + control).select_option(grade)
    expect(page.locator('#brief-thesis-reading')).to_contain_text(explanation)
    capture = Path(os.environ.get('CARTOVOX_EXTREME_GRADE_SHOTS', '/tmp/extreme-grade-shots'))
    capture.mkdir(parents=True, exist_ok=True)
    prefix = f"{atlas_page.viewport['name']}-{profile}"
    page.screenshot(path=str(capture / (prefix + '-selected.png')))
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-planet').click()
    if control == 'brief-mountains':
        page.locator('#brief-tab-land').click()
    expect(page.locator('#' + control)).to_have_value(grade)
    expect(page.locator('#brief-thesis-reading')).to_contain_text(explanation)
    page.locator('#brief-tab-advanced').click()
    page.wait_for_function("expected => Object.entries(expected).every(([k,v]) => state.settingsBaseline[k] === v)", arg=expected)
    settings = page.evaluate('state.settingsBaseline')
    page.screenshot(path=str(capture / (prefix + '-recovered.png')))
    sent = []
    page.on('request', lambda request: sent.append({'url': request.url, 'payload': request.post_data_json})
            if request.method == 'POST' and any(request.url.endswith(suffix) for suffix in
                                               ['/api/search', '/api/preview', '/api/generate']) else None)
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed', timeout=240_000) as pending:
        page.locator('#btn-roll-batch').click()
    answer = whole_search(atlas_page, pending.value.json())
    search = next(row['payload'] for row in sent if row['url'].endswith('/api/search') and row['payload'].get('brief'))
    inputs = structural_inputs(search)
    cfg = compose(inputs['brief'], inputs['planet_profile'], inputs['overrides'])['config']
    assert {name: getattr(cfg, name) for name in expected} == expected
    assert all(row['inputs_hash'] == inputs_hash(inputs) for row in answer['results'])
    page.locator('#seed-grid .candidate-pick').first.click()
    chosen = page.evaluate('state.candidateSelected')
    page.locator('#btn-create-to-choose').click()
    page.wait_for_function("document.querySelector('#create-choose').dataset.checks === 'detail'", timeout=240_000)
    previews = [row['payload'] for row in sent if row['url'].endswith('/api/preview') and row['payload'].get('brief')]
    assert previews and all(structural_inputs(body) == inputs for body in previews)
    page.screenshot(path=str(capture / (prefix + '-chosen-preview.png')))
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    with page.expect_response('**/api/generate', timeout=60_000) as started:
        page.get_by_role('button', name='Create Sketch world', exact=True).click()
    build = started.value.request.post_data_json
    assert structural_inputs(build) == inputs
    page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=600_000)
    world_id = opened_world_id(page, started.value.json()['world_id'])
    folder = atlas_page.server.data_root / 'worlds' / world_id
    saved = json.loads((folder / 'world_config.json').read_text())
    assert {name: saved[name] for name in expected} == expected
    assert (folder / 'world_data.npz').is_file()
    page.screenshot(path=str(capture / (prefix + '-saved.png')))
    receipt = {'viewport': atlas_page.viewport, 'profile': profile, 'grade': grade,
               'settings': {name: settings[name] for name in expected},
               'search': search, 'chosen': chosen, 'card': next(row for row in answer['results'] if row['seed'] == chosen),
               'previews': previews, 'build': build, 'world_id': world_id,
               'saved_config': saved, 'expected': expected}
    (capture / (prefix + '-receipt.json')).write_text(json.dumps(receipt, indent=2) + '\n')


@pytest.mark.parametrize("profile,control,grade,field,custom,explanation", [
    ("young_violent", "brief-mountains", "towering", "relief_scale", 2.755, "already supplied by Young and violent"),
    ("glaciated", "brief-temperature", "cold", "equator_sst_c", 15.5, "completes the grade from Ice age"),
])
def test_visible_grade_notes_and_custom_numbers_recover(
        atlas_page, profile, control, grade, field, custom, explanation):
    from playwright.sync_api import expect
    from e2e.test_v082_flow import open_create

    page = open_create(atlas_page)
    story_box(page).fill('')
    page.locator('#brief-tab-planet').click()
    page.locator('#planet-show-all').click()
    page.locator(f'#planet-options [data-planet="{profile}"]').click()
    if control == 'brief-mountains':
        page.locator('#brief-tab-land').click()
    page.locator('#' + control).select_option(grade)
    expect(page.locator('#brief-thesis-reading')).to_contain_text(explanation)
    page.locator('.thesis-composition summary').click()
    note = page.locator('[data-composition-field]').filter(has_text=explanation)
    expect(note).to_be_visible()
    note.scroll_into_view_if_needed()
    capture = Path(os.environ.get('CARTOVOX_EXTREME_GRADE_SHOTS', '/tmp/extreme-grade-shots'))
    capture.mkdir(parents=True, exist_ok=True)
    prefix = f"{atlas_page.viewport['name']}-{profile}"
    page.screenshot(path=str(capture / (prefix + '-visible-grade.png')))
    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-search').fill(field)
    numeric = page.locator(f'#settings-body input[data-setting="{field}"]')
    expect(numeric).to_be_visible()
    numeric.fill(str(custom))
    numeric.dispatch_event('change')
    page.wait_for_function('([field,value]) => Number(state.settingsValues[field]) === value', arg=[field, custom])
    page.screenshot(path=str(capture / (prefix + '-numeric-intent.png')))
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-search').fill(field)
    expect(page.locator(f'#settings-body input[data-setting="{field}"]')).to_have_value(str(custom))
    page.wait_for_function('([field,value]) => Number(state.settingsValues[field]) === value', arg=[field, custom])
    page.screenshot(path=str(capture / (prefix + '-numeric-recovered.png')))
