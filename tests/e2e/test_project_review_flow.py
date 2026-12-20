"""The global desk leads directly to each owner and reflects saved decisions."""
import json

import pytest
from playwright.sync_api import expect

from world.manuscript import create_book, create_chapter, save_chapter

pytestmark = pytest.mark.e2e


def seed_review(root):
    (root / 'plates/01-unverified.png').write_bytes((root / 'plates/00-world.png').read_bytes())
    registry = json.loads((root / 'name_registry.json').read_text())
    registry['records'] = [dict(id=f'cities:review{i}', canonical=f'Town {i}', type='cities',
                                feature_id=f'review{i}', scope='local',
                                conflicts=[{'with':'cities:C1', 'name':'Westhaven', 'severity':'high'}])
                           for i in range(60)]
    registry['records'].append(dict(id='cities:C1', canonical='Westhaven', type='cities',
                                    feature_id='C1', scope='local', review_warnings=[dict(message='A name to review')]))
    (root / 'name_registry.json').write_text(json.dumps(registry))
    create_book(str(root), 'Review journey')
    create_chapter(str(root), 'Review journey', 'Opening')
    save_chapter(str(root), 'Review journey', 'Opening', '# Opening\n\nThey carried [[The lost treaty]].\n')


def open_review(page):
    page.locator('#review-open').click()
    expect(page.locator('#review-reload')).to_be_enabled(timeout=45000)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_review_to_sheet_name_answer_and_exact_manuscript_reference(atlas_page, theme):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    root = atlas_page.server.world_dir
    seed_review(root)
    atlas_page.set_theme(theme)
    if theme == 'light':
        page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25,density:'compact'}})")
    atlas_page.open_fixture_world()
    opener = page.locator('#review-open')
    assert opener.is_visible()
    expect(opener.locator('span')).to_be_visible()
    bounds = opener.bounding_box()
    assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= atlas_page.viewport['width'] + 1
    assert bounds['y'] >= 0 and bounds['y'] + bounds['height'] <= atlas_page.viewport['height'] + 1
    open_review(page)
    labels = page.locator('#review-results .eyebrow').all_text_contents()
    assert [label.split(' · ')[0] for label in labels[:2]] == ['Blocker', 'Blocker']
    assert 'Blocker' not in labels[2]
    expect(page.locator('#review-checked')).to_contain_text('Last checked')
    expect(page.locator('[data-review-source="plausibility"]')).to_be_visible()
    expect(page.locator('[data-review-source="questions"]')).to_contain_text('1 item')
    expect(page.locator('#review-results .review-item').first.locator('[data-review-recheck]')).to_be_visible()
    assert page.locator('#project-review').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert page.locator('#project-review').bounding_box()['height'] <= atlas_page.viewport['height']
    page.keyboard.press('Escape'); expect(opener).to_be_focused()
    open_review(page)
    page.locator('[data-review-source="atlas"]').click()
    page.locator('#review-search').fill('unverified')
    page.locator('[data-review-item]').first.click()
    expect(page.locator('#project-review')).not_to_be_visible()
    expect(page.locator('#review-return')).to_be_visible()
    strip = page.locator('#review-return').bounding_box()
    assert strip['width'] > 200 and strip['x'] >= 60
    expect(page.locator('#atlas-sheet-status')).to_contain_text('Needs redraw')
    expect(page.locator('#atlas-sheet-status')).to_be_focused()
    page.locator('#review-return-back').click()
    expect(page.locator('#project-review')).to_be_visible()
    expect(page.locator('#review-search')).to_have_value('unverified')
    page.keyboard.press('Escape')
    open_review(page)
    page.locator('[data-review-source="naming"]').click()
    page.locator('#review-search').fill('A name to review')
    page.locator('[data-review-item]').click()
    selection = page.locator('.name-review-selection')
    expect(selection).to_contain_text('Westhaven')
    expect(selection).to_be_focused()
    expect(selection.get_by_role('button', name='Keep this name & mark reviewed')).to_be_visible()
    open_review(page)
    page.locator('[data-review-source="questions"]').click(); page.locator('#review-search').fill('')
    page.locator('[data-review-item]').click()
    answer = page.locator('.author-answer')
    expect(answer.locator('textarea')).to_be_focused()
    answer.locator('textarea').fill('The three harbor guilds keep the road open.')
    answer.locator('a[href^="#atlas-answer-save-"]').click()
    expect(answer.locator('[data-author-answer-status]')).to_contain_text('Saved with the world')
    answer.locator('a[href^="#atlas-answer-cancel-"]').click()
    open_review(page)
    expect(page.locator('[data-review-source="questions"]')).to_contain_text('0 items')
    page.locator('[data-review-source="continuity"]').click()
    page.locator('#review-search').fill('The lost treaty')
    page.locator('[data-review-item]').click()
    expect(page.locator('#tab-manuscript')).to_have_class('tab-view active')
    reference = page.locator('[data-review-reference="The lost treaty"]')
    expect(reference).to_be_visible(); expect(reference).to_be_focused()
    assert (root / 'codex/novels/Review journey/Opening.md').read_text().endswith('They carried [[The lost treaty]].\n')


def test_failed_reports_do_not_hide_other_sources_or_replace_an_inline_draft(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    seed_review(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.route('**/api/worlds/*/names', lambda route: route.fulfill(status=503, json={'error':'Name registry unavailable'}))
    # An unavailable report is an explicit source state, not a zero count.
    open_review(page)
    expect(page.locator('[data-review-source="naming"]')).to_contain_text('Unavailable')
    page.locator('[data-review-source="questions"]').click()
    page.locator('[data-review-item]').click()
    answer = page.locator('.author-answer textarea')
    answer.fill('An unfinished answer that must survive.')
    open_review(page)
    page.locator('[data-review-source="questions"]').click()
    page.locator('[data-review-item]').click()
    expect(answer).to_have_value('An unfinished answer that must survive.')
    expect(answer).to_be_focused()
    page.unroute('**/api/worlds/*/names')
    expected = 'Failed to load resource: the server responded with a status of 503 (Service Unavailable)'
    assert atlas_page.failures.console_errors.count(expected) == 2
    for _ in range(2):
        atlas_page.failures.console_errors.remove(expected)
    open_review(page)
    expect(page.locator('[data-review-source="naming"]')).not_to_contain_text('Unavailable')
    page.locator('[data-review-source="naming"]').click()
    page.locator('[data-review-item]').first.click()
    expect(page.locator('#review-notice')).to_contain_text('Finish or cancel')
    expect(page.locator('#review-reload')).to_be_enabled()
    page.locator('#review-close').click()
    expect(answer).to_have_value('An unfinished answer that must survive.')


def test_source_focus_survives_other_reports_finishing(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    pending = []
    page.route('**/api/worlds/*/names', lambda route: pending.append(route))
    page.locator('#review-open').click()
    expect(page.locator('[data-review-source="questions"]')).to_contain_text('1 item')
    questions = page.locator('[data-review-source="questions"]')
    questions.click()
    expect(questions).to_be_focused()
    expect(page.locator('[data-review-item]')).to_be_enabled()
    assert pending
    pending[0].fulfill(json={'registry': {'records': []}})
    expect(page.locator('#review-reload')).to_be_enabled(timeout=45000)
    expect(questions).to_be_focused()
    expect(questions).to_have_attribute('aria-pressed', 'true')
