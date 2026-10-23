"""Guided Limits persist and become actual candidate-search checks."""
import pytest

from tests.e2e.test_story_contract_flow import whole_search
from tests.e2e.test_v082_flow import open_create
from world.brief_limits import catalog

pytestmark = pytest.mark.e2e

# Every measured range the studio serves is offered (17 until 4c790b84 added
# the hemisphere, pole-cap and continent-size ranges on 22 October).
ALL_METRICS = ("document.querySelector('#brief-limit-metric').options.length === "
               f"{len(catalog()['metrics'])}")


def open_limits(atlas_page):
    page = open_create(atlas_page)
    page.locator('#brief-tab-limits').click()
    page.wait_for_function(ALL_METRICS)
    return page


def add_range(page, metric, low, high, mode='must_have'):
    page.locator('#brief-limit-metric').select_option(metric)
    page.locator('#brief-limit-min').fill(str(low))
    page.locator('#brief-limit-max').fill(str(high))
    page.locator('#brief-limit-range-mode').select_option(mode)
    page.locator('#brief-limit-add-range').click()


def test_limits_keep_text_and_measured_rules_across_reload_and_removal(atlas_page, tmp_path):
    page = open_limits(atlas_page)
    page.locator('#brief-must-have').fill('a sacred volcano')
    page.locator('#brief-limit-feature').select_option('islands')
    page.locator('#brief-limit-feature-mode').select_option('prefer')
    page.locator('#brief-limit-add-feature').click()
    add_range(page, 'polar_land_share', 0, 25)
    add_range(page, 'highest_peak_m', 8000, 2000, 'prefer')
    assert 'minimum cannot exceed' in page.locator('#brief-limits-status').inner_text()
    assert not any(rule.get('metric') == 'highest_peak_m' for rule in page.evaluate('collectBrief().prefer'))
    add_range(page, 'highest_peak_m', 5000, 8000, 'prefer')
    page.locator('#brief-limit-presets [data-limit-preset="island-hopping"]').click()
    before = page.evaluate('collectBrief()')
    assert sum(rule.get('rule') == 'many islands' for rule in before['prefer']) == 1
    measured = next(rule for rule in before['must_have'] if rule.get('metric') == 'polar_land_share')
    assert (measured['min'], measured['max']) == (0, .25)
    page.locator('#brief-limit-list').filter(has_text='Author review').wait_for()
    # A coastline ceiling cannot be promised at finer build resolution.
    page.locator('#brief-limit-feature-mode').select_option('avoid')
    page.locator('#brief-limit-feature').select_option('broken-coast')
    assert page.locator('#brief-limit-feature-mode option[value="avoid"]').evaluate('el => el.disabled'), page.locator('#brief-limit-feature-note').inner_text()
    assert page.locator('#brief-limit-feature-mode').input_value() == 'prefer'
    assert 'Avoid is unavailable' in page.locator('#brief-limit-feature-note').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    rows = page.locator('#brief-limit-list .brief-limit-row')
    assert rows.evaluate_all('rows => rows.every(row => row.scrollWidth <= row.clientWidth + 1)')
    page.locator('#brief-limit-list').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'limits-workshop.png'))
    atlas_page.reload(); page = open_limits(atlas_page)
    after = page.evaluate('collectBrief()')
    for key in ('must_have', 'prefer', 'avoid'):
        assert after[key] == before[key]
    page.locator('#brief-limit-list .brief-limit-row').filter(has_text='Land near the poles').get_by_role('button', name='Remove', exact=False).click()
    after = page.evaluate('collectBrief()')
    assert after['must_have'] == [{'rule': 'a sacred volcano'}]
    assert after['prefer'] == before['prefer']


def test_guided_ranges_are_evaluated_in_the_real_shortlist_and_conflicts_stop_search(atlas_page):
    page = open_limits(atlas_page)
    add_range(page, 'major_continent_count', 2, 2)
    add_range(page, 'polar_land_share', 0, 100, 'prefer')
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed', timeout=90_000) as pending:
        page.locator('#btn-roll-batch').click()
        atlas_page.answer_suggestions('without')
    data = whole_search(atlas_page, pending.value.json())
    assert data['budget'] == 24 and data['compiled_overrides']['continent_target'] == 2
    assert data['brief']['prefer'][0]['max'] == 1
    for candidate in data['results']:
        count = next(row for row in candidate['contract']['checks'] if row['kind'] == 'count')
        assert count['low'] == count['high'] == 2
        assert count['value'] == candidate['metrics']['major_continent_count']
        share = next(row for row in candidate['contract']['checks'] if row['label'].startswith('Land near the poles'))
        assert share['unit'] == '%' and share['passed']
        assert share['value'] == round(candidate['metrics']['polar_land_share'] * 100, 3)
    page.locator('#create-step-describe').click()
    page.locator('#brief-tab-limits').click()
    add_range(page, 'major_continent_count', 4, 4)
    page.locator('#brief-limit-conflicts').filter(has_text='Different exact continent counts').wait_for()
    page.locator('#create-step-candidates').click()
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed') as conflict:
        page.locator('#btn-roll-batch').click()
        atlas_page.answer_suggestions('without')
    assert conflict.value.json()['budget'] == 0


def test_limits_catalog_and_check_readings_can_retry_without_losing_rules(atlas_page):
    page = atlas_page.page
    page.route('**/api/brief/vocabulary', lambda route: route.fulfill(
        content_type='application/json', body='unavailable'))
    atlas_page.reload()
    page = open_create(atlas_page); page.locator('#brief-tab-limits').click()
    page.locator('#brief-limit-retry').wait_for()
    page.unroute('**/api/brief/vocabulary')
    page.locator('#brief-limit-retry').click()
    page.wait_for_function(ALL_METRICS)
    add_range(page, 'highest_peak_m', 1000, 9000, 'prefer')
    before = page.evaluate('collectBrief().prefer')
    page.route('**/api/brief/reading', lambda route: route.fulfill(
        content_type='application/json', body='unavailable'))
    page.locator('#brief-prefer').fill(page.locator('#brief-prefer').input_value() + ', many islands')
    page.locator('#brief-limit-refresh').wait_for()
    page.unroute('**/api/brief/reading')
    page.locator('#brief-limit-refresh').click()
    page.locator('#brief-limit-refresh').wait_for(state='hidden')
    assert page.evaluate('collectBrief().prefer')[0] == before[0]
