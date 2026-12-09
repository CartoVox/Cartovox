"""Every Back input follows the same trail and leaves a cancelled edit intact."""
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step


@pytest.mark.e2e
@pytest.mark.viewports('desktop', reason='mix native history, keys and the rail control on one trail')
def test_back_keeps_the_workshop_draft_and_returns_to_the_previous_screen(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    workshop = page.locator('#ringworld-dialog')
    back = page.locator('#app-back')
    workshop.locator('[name=controls]').select_option('advanced')
    ring_step(workshop, 'light')
    expect(workshop.locator('form')).to_have_attribute('data-step', 'light')
    field = workshop.locator('[name=atmospheric_greenhouse_c]')
    field.fill('8.5')
    ring_step(workshop, 'terrain')
    page.keyboard.press('Alt+ArrowLeft')
    expect(workshop.locator('form')).to_have_attribute('data-step', 'light')
    expect(field).to_have_value('8.5')
    # The browser's own Back gesture moves one more step in the same trail.
    page.evaluate('history.back()')
    expect(workshop.locator('form')).to_have_attribute('data-step', 'size')
    back.click()
    question = page.locator('#back-confirm')
    expect(question).to_be_visible()
    question.get_by_role('button', name='Cancel').click()
    expect(workshop).to_be_visible()
    expect(field).to_have_value('8.5')
    back.click()
    question.get_by_role('button', name='Back', exact=True).click()
    expect(workshop).to_be_hidden()
    expect(page.locator('#tab-archive.active')).to_be_visible()
    atlas_page.open_fixture_world()
    page.locator('.workspace-btn[data-workspace=write]').click()
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    cdp = page.context.new_cdp_session(page)
    for kind, buttons in [('mousePressed', 8), ('mouseReleased', 0)]:
        cdp.send('Input.dispatchMouseEvent', {'type': kind, 'x': 350, 'y': 300, 'button': 'back',
                                             'buttons': buttons, 'clickCount': 1})
    expect(page.locator('#tab-studio.active')).to_be_visible()
