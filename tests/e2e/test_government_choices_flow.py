"""Authored government survives real Create restore, recipe import and Sketch.

All catalog, government preview, recipe validation, generation and world reads
use the actual isolated local server. No generated outputs are substituted.
"""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.test_brief_describe_choices_flow import _describe
from e2e.test_neighbour_variations_flow import _build_sketch

pytestmark = pytest.mark.e2e


def test_authored_government_restores_and_reaches_generated_lore(atlas_page, tmp_path):
    page = _describe(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#btn-add-realm').click()
    row = page.locator('.nation-realm').first
    row.locator('[data-realm-field="name"]').fill('The Refuge')
    # Untouched optional controls do not introduce government to legacy payload.
    assert 'government' not in page.evaluate('nationBriefPayload().realms[0]')
    row.locator('.nation-government > summary').click()
    origin = row.locator('[data-government-field="origin"]')
    expect(origin).to_be_visible()
    origin.select_option('custom')
    story = 'Exiles joined their clan houses to found a refuge of free traders.'
    row.locator('[data-government-field="origin_story"]').fill(story)
    row.locator('[data-government-field="values"][value="trade"]').check()
    row.locator('[data-government-field="values"][value="openness"]').check()
    row.locator('[data-government-field="pillars"][value="clan_houses"]').check()
    row.locator('[data-government-field="pillars"][value="merchant_guilds"]').check()
    row.locator('[data-government-field="authority"]').select_option('council')
    preview = row.locator('[data-government-preview]')
    expect(preview).to_contain_text('Clan and Merchant Guild Council')
    expect(preview).to_contain_text(story)
    expect(preview).to_contain_text('chosen by you')
    government = page.evaluate('nationBriefPayload().realms[0].government')
    # Another Describe tab, then reload: both paths retain the actual inputs.
    page.locator('#brief-tab-land').click()
    page.locator('#brief-tab-peoples').click()
    assert row.locator('[data-government-field="origin_story"]').input_value() == story
    artifacts = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', str(tmp_path))) / 'successful-government'
    artifacts.mkdir(parents=True, exist_ok=True)
    row.scroll_into_view_if_needed()
    preview.scroll_into_view_if_needed()
    expect(preview).to_be_visible()
    page.evaluate("async () => { await Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations !== Infinity).map(a=>a.finished.catch(()=>{}))); }")
    page.screenshot(path=str(artifacts / f'government-{atlas_page.viewport["name"]}.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    atlas_page.reload()
    page = _describe(atlas_page)
    page.locator('#brief-tab-peoples').click()
    row = page.locator('.nation-realm').first
    row.locator('.nation-government > summary').click()
    expect(row.locator('[data-government-preview]')).to_contain_text('Clan and Merchant Guild Council')
    assert page.evaluate('nationBriefPayload().realms[0].government') == government

    # Import the actual collected world recipe through the production file UI.
    recipe = page.evaluate('collectWorldRecipe()')
    recipe.update(seed=60613, tier='sketch', atlas=False)
    recipe_path = tmp_path / 'refuge.atlas-recipe.json'
    recipe_path.write_text(json.dumps(recipe))
    row.locator('[data-government-clear]').click()
    assert 'government' not in page.evaluate('nationBriefPayload().realms[0]')
    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-recipe-file').set_input_files(str(recipe_path))
    page.get_by_role('button', name='Import and load', exact=True).click()
    page.locator('#create-step-describe').click()
    page.locator('#brief-tab-peoples').click()
    assert page.evaluate('nationBriefPayload().realms[0].government') == government
    row = page.locator('.nation-realm').first
    if not row.locator('.nation-government').evaluate('node=>node.open'):
        row.locator('.nation-government > summary').click()
    expect(row.locator('[data-government-preview]')).to_contain_text('Clan and Merchant Guild Council')
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('60613')
    page.locator('#create-step-build').click()
    submitted, world_dir = _build_sketch(atlas_page)
    assert submitted['nation_brief']['realms'][0]['government'] == government
    saved = json.loads((world_dir / 'nation_brief.json').read_text())
    assert saved['realms'][0]['government'] == government
    lore = json.loads((world_dir / 'world_lore.json').read_text())
    realm = next(realm for realm in lore['realms'] if realm['name'] == 'The Refuge')
    assert realm['government_type'] == 'Clan and Merchant Guild Council'
    assert story in realm['government_desc']
    assert realm['government_design']['provenance']['measured'] is False
    # Existing reader receives the generated authored lore, not merely a draft.
    overlay = page.request.get(f'{atlas_page.server.url}/api/worlds/{world_dir.name}/lore-map').json()
    assert any(story in feature.get('summary', '') for feature in overlay['features'])
    (artifacts / f'receipt-{atlas_page.viewport["name"]}.json').write_text(json.dumps({
        'generation_request': submitted, 'government': government, 'generated_realm': realm}, indent=2))
    assert not atlas_page.failures.messages()
