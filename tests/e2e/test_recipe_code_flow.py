"""A real local codec round trip restores Create without generating a world."""
import pytest
from playwright.sync_api import expect

from e2e.test_create_flow import _open_advanced

from e2e.test_v082_flow import story_box

pytestmark = pytest.mark.e2e


def _recipes(page):
    page.locator('#brief-tab-advanced').click()
    desktop = page.locator('#settings-group-nav [data-settings-group-link="recipes"]')
    if desktop.is_visible():
        desktop.click()
    else:
        page.locator('#settings-group-select').select_option('recipes')
    expect(page.locator('#btn-settings-copy-code')).to_be_visible()


def test_local_sharing_code_restores_sheet_after_confirmation(atlas_page, tmp_path):
    page = _open_advanced(atlas_page)
    launches = []
    page.on('request', lambda request: launches.append(request.url)
            if request.method == 'POST' and request.url.endswith('/api/generate') else None)
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('4471')
    page.locator('#header-memory-profile').select_option('low_memory')
    page.locator('#create-step-describe').click()
    page.locator('#brief-tab-story').click()
    thesis = 'A warm inner sea binds rival shores.'
    story_box(page).fill(thesis)
    page.evaluate("openAdvancedSettings({setting:'relief_scale'})")
    relief = page.locator('#settings-body [data-setting="relief_scale"][type="number"]')
    relief.fill('1.7')
    relief.dispatch_event('change')
    _recipes(page)
    page.locator('#btn-settings-copy-code').click()
    page.wait_for_function("document.getElementById('settings-recipe-code').value.startsWith('CVX1.')")
    code = page.locator('#settings-recipe-code').input_value()
    assert len(code) < 16384
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'sharing-code.png'))

    page.locator('#brief-tab-story').click()
    story_box(page).fill('A different world.')
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('999')
    page.locator('#header-memory-profile').select_option('standard')
    page.locator('#create-step-describe').click()
    page.evaluate("openAdvancedSettings({setting:'relief_scale'})")
    relief.fill('1.1')
    relief.dispatch_event('change')
    _recipes(page)
    page.locator('#settings-recipe-code').fill(code)
    page.locator('#btn-settings-load-code').click()
    expect(page.locator('#text-input-modal')).to_be_visible()
    # Decoding is a preview: the live sheet changes only after confirmation.
    assert page.locator('#header-seed-input').input_value() == '999'
    page.locator('#text-input-submit').click()
    expect(page.locator('#text-input-modal')).to_be_hidden()
    expect(page.locator('#header-seed-input')).to_have_value('4471')
    expect(page.locator('#brief-thesis')).to_have_value(thesis)
    expect(page.locator('#header-memory-profile')).to_have_value('low_memory')
    page.wait_for_function("state.settingsValues.relief_scale === 1.7")
    expect(page.locator('#settings-recipe-status')).to_contain_text('Loaded this sharing code')
    _recipes(page)
    damaged = code[:-1] + ('0' if code[-1] != '0' else '1')
    page.locator('#settings-recipe-code').fill(damaged)
    with page.expect_response(lambda response: response.url.endswith('/api/recipe/code/decode')) as rejected:
        page.locator('#btn-settings-load-code').click()
    assert rejected.value.status == 422
    expect(page.locator('#settings-recipe-status')).to_contain_text('damaged or incomplete')
    expect(page.locator('#text-input-modal')).to_be_hidden()
    expect(page.locator('#header-seed-input')).to_have_value('4471')
    assert page.evaluate('state.settingsValues.relief_scale') == 1.7
    # This deliberate malformed request must return 422; excuse only its
    # browser resource diagnostic, leaving every unexpected error collected.
    expected = [message for message in atlas_page.failures.console_errors if message in (
        'Failed to load resource: the server responded with a status of 422 (Unprocessable Entity)',
        'Failed to load resource: the server responded with a status of 422 (Unprocessable Content)')]
    assert len(expected) == 1
    atlas_page.failures.console_errors.remove(expected[0])
    assert launches == []


def test_a_recipe_without_a_brief_loads_an_empty_brief(atlas_page, tmp_path):
    """The confirmation says the World Brief is replaced; a recipe that has no
    brief replaces it with an empty one instead of keeping the sheet's."""
    page = _open_advanced(atlas_page)
    launches = []
    page.on('request', lambda request: launches.append(request.url)
            if request.method == 'POST' and request.url.endswith('/api/generate') else None)
    page.locator('#brief-tab-story').click()
    story_box(page).fill('A brief from an earlier session.')
    page.locator('#brief-tab-planet').click()
    page.locator('#brief-temperature').select_option('cold')
    page.wait_for_function("state.activeBrief?.climate?.temperature === 'cold'")
    code = page.evaluate("""async () => {
      const response = await fetch('/api/recipe/code/encode', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({recipe: {kind: 'cartovox-world-recipe', schema_version: 1,
          seed: 77, preset: 'balanced', overrides: {}, brief: null, tier: 'full'}})});
      return (await response.json()).code;
    }""")
    assert code.startswith('CVX1.')
    _recipes(page)
    page.locator('#settings-recipe-code').fill(code)
    page.locator('#btn-settings-load-code').click()
    modal = page.locator('#text-input-modal')
    expect(modal).to_be_visible()
    expect(modal).to_contain_text('an empty World Brief, as the recipe has none')
    expect(modal).to_contain_text('This replaces the World Brief')
    page.screenshot(path=str(tmp_path / 'recipe-without-brief.png'))
    page.locator('#text-input-submit').click()
    expect(modal).to_be_hidden()
    expect(page.locator('#header-seed-input')).to_have_value('77')
    expect(page.locator('#brief-thesis')).to_have_value('')
    expect(page.locator('#brief-temperature')).to_have_value('auto')
    brief = page.evaluate('state.activeBrief')
    assert brief['thesis'] == '' and brief['climate']['temperature'] == 'auto'
    expect(page.locator('#settings-recipe-status')).to_contain_text('empty World Brief')
    assert launches == []


def test_accepted_candidate_recipe_survives_the_browser_round_trip(atlas_page, tmp_path):
    from pathlib import Path
    from world.generation_inputs import inputs_hash, structural_inputs
    from world.recipe_code import encode
    from tests.test_studio_job_routes import _dispatch

    page = _open_advanced(atlas_page)
    # The editor stays private until the next phase. Use its real transport
    # and a native cut, then import the resulting recipe as a sharing code.
    page.evaluate("() => { " + (Path(__file__).parents[2] / "web/candidate-shape.js").read_text() + " }")
    card = dict(seed=636, choice_id=999, tier="sketch", preset="balanced", atlas=False,
                inputs_hash=inputs_hash(structural_inputs({})))
    shape = page.evaluate("""async card => {
        const editor = AtlasCandidateShape.create(window.fetch.bind(window));
        try {
            const {source, frame} = await editor.open(card);
            const edit = {id:'cut', kind:'erase', points:[[0,78000000],[0,-78000000]],
                          radius_m:5000, height_m:-100};
            const answer = await editor.open(card, {source, frame, version:1, operations:[edit]});
            return answer.candidate_shape;
        } finally { await editor.close(); }
    }""", card)
    code = encode(dict(kind="cartovox-world-recipe", schema_version=1, seed=636, preset="balanced",
                       tier="sketch", atlas=False, candidate_shape=shape, candidate=card))["code"]
    _recipes(page)
    page.locator('#settings-recipe-code').fill(code)
    page.locator('#btn-settings-load-code').click()
    page.locator('#text-input-submit').click()
    expect(page.locator('#settings-recipe-status')).to_contain_text('Loaded this sharing code')
    page.locator('#create-step-build').click()
    page.route('**/api/generate', lambda route: route.fulfill(json={'world_id': 'shape'}))
    page.route('**/api/generate/status?*', lambda route: route.fulfill(json={
        'kind': 'generation', 'world_id': 'shape', 'status': 'queued',
        'progress': 0, 'logs': [], 'log_from': 0, 'log_total': 0}))
    with page.expect_request('**/api/generate') as request:
        page.locator('#btn-generate-full').click()
    payload = request.value.post_data_json
    assert payload["candidate_shape"] == shape
    assert payload["tier"] == "sketch" and payload["candidate"]["choice_id"] == 999
    response, queue = _dispatch(tmp_path, "/api/generate", payload)
    assert response.status == 200 and len(queue.launches) == 1
