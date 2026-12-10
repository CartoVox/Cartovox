"""Lore section navigation keeps the original cards, drafts and recovery."""
import pytest
from playwright.sync_api import expect

from test_provinces_flow import derive_saved_lore, open_and_divide, province_page  # noqa: F401

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_section_jumps_preserve_card_drafts_and_pinned_history(province_page, theme):
    page = province_page.page
    derive_saved_lore(province_page)
    open_and_divide(province_page)
    province_page.set_theme(theme)
    desk = page.locator('#lore-editor-body')
    head = desk.locator('.lore-desk-head')
    jump = head.get_by_role('combobox', name='Jump to a Lore editor section')
    # 26 until UF23: magic, pantheon and faction charts left the Studios group.
    expect(jump.locator('option')).to_have_count(23)
    for section in ['le-arms', 'le-flags', 'le-lineages']:
        assert not jump.locator(f'option[value="{section}"]').evaluate('option => option.hidden')
    assert desk.locator('#le-undo').count() == 1
    assert desk.locator('#le-redo').count() == 1
    guard = desk.locator('[data-regiment="regiment_realm_0_C1"]')
    notes = guard.locator('[data-regiment-notes]')
    original = notes.element_handle()

    jump.select_option(label='Armies & fleets')
    section = desk.locator('#le-regiments').bounding_box()
    pinned = head.bounding_box()
    assert pinned['y'] + pinned['height'] - 1 <= section['y'] <= pinned['y'] + pinned['height'] + 24
    notes.fill('A draft kept while visiting another section.')
    jump.select_option(label='Markets')
    market = desk.locator('[data-market="market_C1"]')
    expect(market.get_by_role('heading', name='Westhaven', exact=True)).to_be_visible()
    market.locator('[data-market-famous]').fill('The harbour fair, still a draft.')
    jump.select_option(label='Armies & fleets')
    expect(notes).to_have_value('A draft kept while visiting another section.')
    assert notes.evaluate('(el, original) => el === original', original)
    assert head.bounding_box()['y'] >= desk.bounding_box()['y'] - 1
    assert head.bounding_box()['y'] + head.bounding_box()['height'] < page.viewport_size['height']
    assert desk.evaluate('el => el.scrollWidth <= el.clientWidth')

    jump.select_option(label='Author notes')
    page.locator('#le-note-text').fill('Another unsaved note.')
    page.locator('#le-note-text').press('Escape')
    expect(page.locator('#lore-editor')).not_to_have_attribute('open', '')
    assert page.locator('#lore-editor > summary').evaluate('el => el === document.activeElement')
    page.locator('#lore-editor > summary').press('Enter')
    expect(page.locator('#le-note-text')).to_have_value('Another unsaved note.')
    jump.select_option(label='Markets')
    expect(market.locator('[data-market-famous]')).to_have_value('The harbour fair, still a draft.')
    head.get_by_role('button', name='Close lore editor').click()
    assert page.locator('#lore-editor').get_attribute('open') is None
    assert page.locator('#lore-editor > summary').evaluate('el => el === document.activeElement')
