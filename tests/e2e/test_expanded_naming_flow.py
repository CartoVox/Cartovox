"""New optional families and all five tongue previews are real Create choices."""
import re
import pytest
from playwright.sync_api import expect
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
STYLES = ("malay", "tagalog", "thai", "playful", "eldritch")


def test_new_optional_styles_reach_previews_world_family_rules_and_realm_choices(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('#brief-tab-tongues').click()
    rules = page.locator('#brief-family-rules')
    expect(rules.locator('.family-rules-summary')).to_contain_text('Classic families')
    for key in STYLES:
        row = rules.locator(f'[data-family-row="{key}"]')
        expect(row).to_contain_text('choose Allowed to use')
        row.locator('[data-rule="allowed"]').click()
    assert page.locator('#brief-family-allowed').evaluate('(el)=>Array.from(el.selectedOptions,o=>o.value)') == list(STYLES)
    page.locator('#btn-add-tongue').click()
    card = page.locator('#brief-tongues .tongue-card').first
    card.locator('[data-tongue-field="name"]').fill('Expanded palette')
    for key in STYLES:
        # One explicit flavour at a time, so each response proves that style.
        if key != STYLES[0]:
            previous = STYLES[STYLES.index(key)-1]
            chip = card.locator(f'[data-tongue-flavour="{previous}"]')
            for _ in range(3): chip.click()
        with page.expect_response('**/api/tongues/preview') as response:
            card.locator(f'[data-tongue-flavour="{key}"]').click()
        payload = response.value.json()
        assert len(payload['names']) >= 8
        assert all(row['meaning_scope'] == 'invented' and row['say'] and row['gloss'] for row in payload['names'])
        expect(card.locator('.tongue-warnings')).to_contain_text('not genuine translations')
        # App tooltips deliberately move title text into data-tip.
        expect(card.locator('.tongue-names li').first).to_have_attribute('data-tip', re.compile('^Invented meaning:'))
        expect(card.locator('.tongue-names li strong').first).to_have_text(payload['names'][0]['name'])
        assert response.value.request.post_data_json['tongue']['flavours'] == {key: 1}
    card.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'expanded-tongue-preview.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.locator('#brief-tab-peoples').click()
    page.locator('#btn-add-realm').click()
    family = page.locator('[data-realm-field="language_family"]').first
    for key in STYLES:
        family.select_option(key)
        assert family.input_value() == key
    assert family.locator('option[value="tongue:expanded-palette"]').count() == 1
