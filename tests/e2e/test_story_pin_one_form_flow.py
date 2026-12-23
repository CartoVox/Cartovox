"""A story pin is added in one form and saved at once (hands-on R01, 24 October).

Adding one asked for its name, its kind, whether it was magic and its lore in
four dialogs, and kept nothing until Review & re-simulate rebuilt the world.
It is now one form, saved with the author's words as soon as it is added;
what the story rebuild would make again is said beside it, and the author
starts that rebuild when ready.
"""
import json

import pytest
from playwright.sync_api import expect

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

PROSE = 'Keepers chart the moon from the dome; the harbour pilots pay them in salt.'


def test_a_story_pin_is_one_form_saved_at_once_and_waits_for_its_rebuild(atlas_page, tmp_path):
    page, world = atlas_page.page, atlas_page.server.world_dir
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    before = json.loads((world / 'overrides.json').read_text()).get('custom_pois', []) \
        if (world / 'overrides.json').exists() else []
    page.evaluate('() => { window.mapEditor.promptStoryPin(12.5, -40); }')
    dialog = page.locator('#text-input-modal')
    expect(dialog).to_be_visible()
    expect(page.locator('#text-input-title')).to_have_text('Add a story pin')
    form = dialog.locator('#story-pin-form')
    name = form.get_by_label('Name', exact=True)
    expect(name).to_be_focused()
    expect(form.get_by_label('A landmark')).to_be_checked()
    expect(form).to_contain_text('Saved as soon as you add it, with your words.')
    expect(form).to_contain_text('the ground, climate and peoples are kept')
    page.screenshot(path=str(tmp_path / 'story-pin-form.png'))
    name.fill('Lantern Observatory')
    form.get_by_label('What it is').fill('Observatory')
    form.get_by_label('A place of magic').check()
    form.get_by_label('Lore in your words').fill(PROSE)
    with page.expect_response('**/story-pins') as saved:
        dialog.get_by_role('button', name='Save story pin', exact=True).click()
    assert saved.value.status == 200
    expect(dialog).to_be_hidden()

    # Saved in the world with the author's words before anything rebuilds.
    pins = json.loads((world / 'overrides.json').read_text())['custom_pois']
    assert len(pins) == len(before) + 1
    pin = pins[-1]
    assert (pin['name'], pin['kind'], pin['magical'], pin['description'], pin['lat'], pin['lon']) == (
        'Lantern Observatory', 'Observatory', True, PROSE, 12.5, -40)
    assert page.evaluate('window.mapEditor.pendingEdits.custom_pois.length') == 0
    # Its mark joins the landmarks at once, with no reload.
    page.wait_for_function("(state.loreMapData?.features || []).some(row => row.name === 'Lantern Observatory')")
    # Not in the maps yet, and the Sculptor says what the rebuild that adds it does.
    status = page.locator('#sculpt-status')
    expect(status).to_contain_text('1 story pin is saved and not in the maps yet.')
    expect(status).to_contain_text('starts at the names')
    page.locator('#sculpt-open-edits').click()
    entry = page.locator('#applied-edits-list li.is-unbuilt')
    expect(entry).to_have_count(1)
    expect(entry).to_contain_text('Lantern Observatory')
    expect(entry).to_contain_text('saved, not in the maps yet')
    # The list, the count on the button and the header tell one story.
    expect(page.locator('#sculpt-pending-empty')).to_be_hidden()
    expect(page.locator('#btn-apply-resimulate')).to_have_attribute('data-pending', '1')
    # A press on the open header's words is not a way to close the Sculptor.
    page.locator('#editor-toolbar > summary .world-tool-scope').click()
    page.wait_for_timeout(500)
    expect(page.locator('#sculpt-pending-empty')).to_be_hidden()
    assert page.locator('#editor-toolbar').evaluate('panel => panel.open')
    page.screenshot(path=str(tmp_path / 'story-pin-saved.png'))

    # A reload keeps it: it is the world's, not the browser's.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function('window.mapEditor.unbuiltStoryPins.size === 1')
    # The author starts the rebuild when ready; its review counts the pin.
    apply = page.locator('#btn-apply-resimulate')
    expect(apply).to_be_enabled()
    apply.click()
    expect(page.locator('#text-input-eyebrow')).to_have_text('Rebuild review', timeout=60_000)
    dialog.locator('button.btn[data-cancel-text-input]').click()
    expect(dialog).to_be_hidden()
    assert json.loads((world / 'overrides.json').read_text())['custom_pois'][-1]['id'] == pin['id']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
