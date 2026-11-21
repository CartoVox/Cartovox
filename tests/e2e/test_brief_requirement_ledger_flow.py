"""Browser journey: counts in context, a dismissed suggestion, the ledger.

A conflicting count waits for the author. Other words can apply while that
choice is pending, and a dismissed word survives reloading the brief.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

BRIEF = ("Elaris is a habitable rocky moon of the gas giant Vaelor, with five "
         "main continents. Two continents are large, one medium and two "
         "smaller. Land has a modest northern majority; the south pole is land. "
         "Mixed coasts and archipelagos provide island routes.")


def open_brief(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    # A reloaded page resumes the route it was on; a fresh one asks.
    for name in ('Generate a new world', 'Writing and world building'):
        button = page.get_by_role('button', name=name)
        if button.count() and button.first.is_visible():
            button.first.click()
    page.locator('#brief-thesis').wait_for(state='visible')
    return page


@pytest.mark.viewports('desktop', reason='the local choice is a reader and settings check')
def test_unsupported_local_geology_stays_local_until_a_proxy_is_applied(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill(
        'A ragged coastline on the western continent. A northern chain of six volcanic islands.')
    reading = page.locator('#brief-thesis-reading')
    choices = reading.locator('[data-thesis-proxy]')
    expect(choices).to_have_count(2)
    ledger = reading.locator('.thesis-ledger')
    summary = ledger.locator('summary')
    if not ledger.locator('.ledger-state').first.is_visible():
        summary.click()
    expect(ledger.get_by_text('Not built — local detail', exact=True)).to_have_count(2)

    for choice in choices.all():
        expect(choice.get_by_role('checkbox')).not_to_be_checked()
        expect(choice.get_by_role('button', name='Apply')).to_be_disabled()
    expect(page.locator('#brief-coasts')).to_have_value('auto')
    coast = choices.filter(has_text='Also make coasts ragged worldwide?')
    coast.get_by_role('checkbox').check()
    coast.get_by_role('button', name='Apply').click()
    expect(page.locator('#brief-coasts')).to_have_value('broken')


def test_the_total_holds_a_hand_set_value_is_named_and_a_dismissal_lasts(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-must-have').fill('exactly 4 major continents')
    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill(BRIEF)
    page.locator('.thesis-chip.is-waiting').filter(has_text='five main continents').wait_for()
    reading = page.locator('#brief-thesis-reading')
    text = reading.inner_text()
    assert 'exactly 5 major continents' in text
    assert 'exactly 2 major continents' not in text
    assert 'twin continents' not in text
    assert 'large and small continents' in text

    # The ledger: one line of counts, every clause beneath it.
    ledger = reading.locator('.thesis-ledger')
    assert '1 CartoVox does not make yet' in ledger.locator('summary').inner_text()
    ledger.locator('summary').click()
    assert ledger.locator('.ledger-row').filter(
        has_text='gas giant').locator('.ledger-state').inner_text() == 'Not supported yet'

    override = reading.locator('.thesis-chip.is-waiting').filter(has_text='five main continents')
    override.wait_for()
    assert override.get_by_role('button', name='Use this').is_visible()
    page.wait_for_function(
        "() => document.getElementById('brief-prefer').value.includes('graded continent sizes')")
    assert page.locator('#brief-must-have').input_value() == 'exactly 4 major continents'

    # Not what I meant: remembered with the brief, through a reload.
    count = reading.locator('.thesis-chip.is-waiting').filter(has_text='five main continents')
    count.locator('[data-thesis-dismiss]').click()
    page.wait_for_function(
        "() => (state.activeBrief.dismissed || []).some(row => row.field === 'must_have.continent_count')")
    atlas_page.reload()
    page = open_brief(atlas_page)
    page.locator('#brief-thesis-reading .thesis-chip.is-dismissed').filter(
        has_text='five main continents').wait_for(state='attached')
    assert page.evaluate("() => state.briefReading.dismissed_count") == 1

    # Changing the clause offers it again.
    page.locator('#brief-thesis').fill(BRIEF.replace('five main continents', 'six main continents'))
    page.locator('#brief-thesis-reading .thesis-chip.is-waiting').filter(
        has_text='six main continents').wait_for()
    assert not page.evaluate("() => state.activeBrief.dismissed.length")


def test_the_land_steps_shape_checks_write_the_rules_the_reading_suggests(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-tab-land').click()
    group = page.locator('#brief-group-shape-checks')
    group.locator('summary').click()
    page.locator('#brief-check-hemisphere').select_option('southern land majority')
    page.locator('#brief-check-islands').select_option('many islands')
    assert page.locator('#brief-prefer').input_value() == 'southern land majority, many islands'
    # Said on the folded line (an open group hides it).
    assert page.locator('[data-brief-summary="shape-checks"]').text_content() == '2 checks in Prefer'
    # The description's northern majority would replace the author's choice.
    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill('Land has a modest northern majority.')
    cue = page.locator('#brief-thesis-reading .thesis-chip.is-waiting').filter(
        has_text='modest northern majority')
    cue.wait_for()
    assert 'You set southern land majority in Limits' in cue.get_attribute('data-tip')
    cue.get_by_role('button', name='Use this').click()
    page.wait_for_function("document.getElementById('brief-prefer').value.includes('northern land majority')")
    # Back to Any removes the rule again.
    page.locator('#brief-tab-land').click()
    page.locator('#brief-check-hemisphere').select_option('')
    assert page.locator('#brief-prefer').input_value() == 'many islands'
