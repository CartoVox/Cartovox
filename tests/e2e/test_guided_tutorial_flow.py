"""Your first world in ten minutes, walked on the fixture world.

The fixture is already built, so the Create steps are skipped the way a
reader with a world would skip them; the World steps are done for real, and
the card has to notice each one. Closing keeps the place, and Help's Resume
the tutorial brings it back there.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='the card and its steps are the same at every width')
def test_the_first_world_tutorial_waits_for_each_step_and_resumes(atlas_page):
    page = atlas_page.page
    page.evaluate("localStorage.removeItem('cartovox.tutorialProgress.v1')")
    atlas_page.open_fixture_world()

    page.locator('.header-actions [data-open-manual]').click()
    page.locator('#manual-modal [data-start-tutorial="first-world"]').click()
    card = page.locator('#guided-tutorial')
    expect(card).to_be_visible()
    expect(card).to_have_attribute('data-step', 'describe')
    expect(page.locator('#manual-modal')).to_be_hidden()

    # A reader with a world already skips the Create steps.
    for step in ('candidate', 'sketch', 'view'):
        card.locator('#guided-tutorial-skip').click()
        expect(card).to_have_attribute('data-step', step)

    # Show me goes to the map; the views above it are what is outlined.
    card.locator('#guided-tutorial-show').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    expect(page.locator('#layer-bar.tutorial-target')).to_be_visible()
    other = page.locator('#layer-bar .layer-btn:not(.active)').first
    other.click()
    expect(card).to_have_attribute('data-step', 'place')
    expect(card.locator('#guided-tutorial-status')).not_to_be_empty()

    stage = page.locator('#map-container')
    box = stage.bounding_box()
    page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    expect(card).to_have_attribute('data-step', 'sculpt')

    # Closing keeps the place; Help offers to resume it.
    card.locator('[data-panel-close]').click()
    expect(card).to_be_hidden()
    expect(page.locator('.tutorial-target')).to_have_count(0)
    page.locator('.header-actions [data-open-manual]').click()
    resume = page.locator('#manual-modal [data-resume-tutorial]')
    expect(resume).to_be_visible()
    resume.click()
    expect(card).to_be_visible()
    expect(card).to_have_attribute('data-step', 'sculpt')
    expect(card.locator('#guided-tutorial-progress')).to_have_text('Step 6 of 9')
