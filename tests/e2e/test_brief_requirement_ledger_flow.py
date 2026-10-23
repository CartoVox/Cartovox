"""Browser journey: counts in context, a dismissed suggestion, the ledger.

An author-experience audit (22 October 2026) wrote "five main continents"
and later "Two continents are large ...". The reading proposed exactly two;
after the author set five by hand the wrong count stayed in Apply all and in
the question Search asks. The reading now keeps the total, says when a
suggestion would replace a value set by hand and leaves it out of Apply all,
remembers a dismissal with the brief, and lists every clause with its state.
"""
import pytest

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


def must_have(page, value):
    page.evaluate("""value => { const node = document.getElementById('brief-must-have');
      node.value = value; node.dispatchEvent(new Event('input', {bubbles: true}));
      node.dispatchEvent(new Event('change', {bubbles: true})); }""", value)


def test_the_total_holds_a_hand_set_value_is_named_and_a_dismissal_lasts(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-thesis').fill(BRIEF)
    page.locator('[data-thesis-apply="must_have.continent_count"]').wait_for()
    reading = page.locator('#brief-thesis-reading')
    text = reading.inner_text()
    assert 'exactly 5 major continents' in text
    assert 'exactly 2 major continents' not in text
    assert 'twin continents' not in text
    assert 'large and small continents' in text

    # The ledger: one line of counts, every clause beneath it.
    ledger = reading.locator('.thesis-ledger')
    assert 'not supported yet' in ledger.locator('summary').inner_text()
    ledger.locator('summary').click()
    assert ledger.locator('.ledger-row').filter(
        has_text='gas giant').locator('.ledger-state').inner_text() == 'Not supported yet'

    # A different count set by hand: the suggestion says so, and Apply all
    # leaves it alone.
    must_have(page, 'exactly 4 major continents')
    override = reading.locator('.thesis-cue.overrides').filter(has_text='five main continents')
    override.wait_for()
    assert 'You set exactly 4 major continents in Limits; this would replace it.' in override.inner_text()
    reading.locator('[data-thesis-apply-all]').click()
    page.wait_for_function(
        "() => document.getElementById('brief-prefer').value.includes('graded continent sizes')")
    assert page.locator('#brief-must-have').input_value() == 'exactly 4 major continents'

    # Not what I meant: remembered with the brief, through a reload.
    count = reading.locator('.thesis-cue').filter(has_text='five main continents')
    count.locator('[data-thesis-dismiss]').click()
    page.wait_for_function(
        "() => (state.activeBrief.dismissed || []).some(row => row.field === 'must_have.continent_count')")
    atlas_page.reload()
    page = open_brief(atlas_page)
    page.locator('#brief-thesis-reading .thesis-cue.dismissed').filter(
        has_text='five main continents').wait_for(state='attached')
    assert page.evaluate("() => state.briefReading.dismissed_count") == 1

    # Changing the clause offers it again.
    page.locator('#brief-thesis').fill(BRIEF.replace('five main continents', 'six main continents'))
    page.locator('#brief-thesis-reading .thesis-cue.overrides').filter(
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
    cue = page.locator('#brief-thesis-reading .thesis-cue.overrides').filter(
        has_text='modest northern majority')
    cue.wait_for()
    assert 'You set southern land majority in Limits' in cue.inner_text()
    # Back to Any removes the rule again.
    page.locator('#brief-tab-land').click()
    page.locator('#brief-check-hemisphere').select_option('')
    assert page.locator('#brief-prefer').input_value() == 'many islands'
