"""Browser journey: thirty continents in five zones, written as a tester wrote it.

"Both 6 strong matches and preview seed gave 4-6 continents only." The
reading has to hear the count and the zones, Apply all has to carry both to
the controls that build the world, and the preview's Measured card has to
count about thirty.
"""
import re

import pytest

pytestmark = pytest.mark.e2e

TESTER = ("The world consists of 30 continents. 30 continents are divided into "
          "5 zones of 6 continents each, each zones having their own landscape "
          "and temperature and features. While there is a way to travel four "
          "zones from one another, the other two zones, frosty lie separate "
          "and cannot be reached.")


def open_brief(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    return page


def test_thirty_continents_in_five_zones_reach_the_measured_card(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-thesis').fill(TESTER)
    page.locator('[data-thesis-apply="must_have.continent_count"]').wait_for()
    reading = page.locator('#brief-thesis-reading')
    reading.filter(has_text='5 zones of continents').wait_for()
    text = reading.inner_text()
    assert 'about 30 major continents' in text
    assert '2 cold, toward the poles' in text and 'no sea lane' in text
    # What it could not do is said, not dropped.
    assert 'add up to 6, not 5' in text

    page.locator('[data-thesis-apply-all]').click()
    page.wait_for_function(
        "() => document.getElementById('brief-must-have').value"
        ".includes('about 30 major continents')")
    page.wait_for_function(
        "() => Number(state.settingsValues.continent_zones) === 5"
        " && Number(state.settingsValues.continent_cold_zones) === 2"
        " && Number(state.settingsValues.continent_isolated_zones) === 2")

    # The seed and its preview are on Choose, which "I have a seed" opens.
    page.locator('#btn-create-seed-shortcut').click()
    page.locator('#create-stage-choose').wait_for(state='visible')
    page.locator('#header-seed-input').fill('991')
    # Choose draws its own sharp map of the seed too (a smaller first pass);
    # the World map's preview is the full-size one.
    with page.expect_response(
            lambda response: response.url.endswith('/api/preview')
            and (response.request.post_data_json or {}).get('width') == 720,
            timeout=120_000) as pending:
        page.get_by_role('button', name='Preview this seed', exact=True).click()
    sent = pending.value.request.post_data_json
    assert 'about 30 major continents' in [
        rule if isinstance(rule, str) else rule.get('rule')
        for rule in sent['brief']['must_have']]
    assert sent['overrides']['continent_zones'] == 5
    measured = pending.value.json()['metrics']['major_continent_count']

    page.locator('#candidate-preview-status').filter(
        has_text='Approximate preview ready.').wait_for(
            state='visible', timeout=120_000)
    chip = page.locator('#world-stats-strip .stat-cell').filter(
        has_text='Continents')
    shown = int(re.sub(r'\D', '', chip.locator('.figure-value').inner_text()))
    assert shown == measured
    # Four to six was the complaint; the geography aims at thirty now.
    assert 24 <= shown <= 34, shown
