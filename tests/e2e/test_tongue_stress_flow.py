"""A tongue's stress is a real choice on its card: choosing Third to last
says what it does, shows a word from the tongue's own preview with the
stressed syllable marked, and the accent mark carries onto the names."""
import re

import pytest
from e2e.clipped_text import format_rows, scan
from playwright.sync_api import expect
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
ACUTE = re.compile('[áéíóúý]', re.I)


def test_choosing_third_to_last_marks_the_stressed_syllable(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('#brief-tab-tongues').click()
    page.locator('#btn-add-tongue').click()
    card = page.locator('#brief-tongues .tongue-card').first
    card.locator('[data-tongue-field="name"]').fill('Valoric')
    with page.expect_response('**/api/tongues/preview'):
        card.locator('[data-tongue-flavour="latin"]').click()
    card.locator('.tongue-sounds summary').click()
    line = card.locator('[data-tongue-stress-line]')
    expect(line).to_be_visible()
    expect(line).to_contain_text('syllable')

    with page.expect_response('**/api/tongues/preview') as response:
        card.locator('[data-tongue-sound="stress"]').select_option('antepenultimate')
    payload = response.value.json()
    assert response.value.request.post_data_json['tongue']['sounds']['stress'] == 'antepenultimate'
    assert payload['family']['stress'] == 'antepenultimate'
    example = payload['family']['stress_example']
    expect(line).to_contain_text('third-to-last')
    expect(line.locator('.tongue-stress-example')).to_contain_text(example['say'])
    parts = example['say'].split('-')
    # The example is a word of three syllables or more when the preview has one.
    if len(parts) >= 3:
        assert parts[-3].isupper() and not any(p.isupper() for p in parts[-2:]), example

    with page.expect_response('**/api/tongues/preview') as response:
        card.locator('[data-tongue-sound="accent"]').check()
    marked = response.value.json()
    assert response.value.request.post_data_json['tongue']['sounds']['accent'] is True
    expect(card.locator('.tongue-names li strong').first).to_have_text(marked['names'][0]['name'])
    shown = card.locator('.tongue-names li strong').all_inner_texts()
    assert any(ACUTE.search(name) for name in shown), shown
    card.scroll_into_view_if_needed()
    card.screenshot(path=str(tmp_path / 'tongue-stress.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')

    # The longest choices fit their select, and the card's words fit it.
    stress = card.locator('[data-tongue-sound="stress"]')
    for rule in ('weight', 'free', 'antepenultimate'):
        stress.select_option(rule)
        stress.scroll_into_view_if_needed()
        rows = scan(page)
        assert rows == [], format_rows(rows)
