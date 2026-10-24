"""The dialogs a hands-on tester could see but not reach (hands-on F01).

Find places, Write a scene here, the story pin's name, kind and lore
questions, the rebuild review and the Go anywhere search were visible and
worked with a pointer, while the macOS accessibility tree offered only the
window around them. Each is now held to the same promise: it is a named
dialog; every field, choice and action in it has a name; focus is inside it;
it is the one dialog a screen reader can take as open; and the app behind it
is out of reach rather than offered alongside it.

Chromium's own accessibility tree (the DevTools protocol) is read beside
Playwright's snapshot, because the snapshot reads the page's markup while
the protocol reads what the browser actually exposes.
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

#: Roles a person acts on; each must carry a name.
ACTIONABLE = re.compile(r'^\s*- (button|textbox|combobox|checkbox|spinbutton|radio|slider|switch|option|link)\b(?! ")')

#: Which dialog a screen reader would take as the open one. WebKit (the
#: macOS app's web view) picks the visible modal holding focus, else the last
#: visible one; one visible modal, holding focus, leaves it no wrong choice.
MODAL_STATE = """dialog => {
  const visible = element => {
    if (!element.isConnected) return false;
    for (let node = element; node && node.nodeType === 1; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.opacity === '0') return false;
      if (node.getAttribute('aria-hidden') === 'true') return false;
    }
    return getComputedStyle(element).visibility === 'visible';
  };
  const modals = [...document.querySelectorAll('[role="dialog"][aria-modal="true"], [role="alertdialog"][aria-modal="true"], dialog[open]')]
    .filter(element => element.matches('[aria-modal="true"]') || element.matches(':modal'))
    .filter(visible);
  const blocked = [];
  for (let node = dialog; node && node.nodeType === 1; node = node.parentElement) {
    if (node.inert) blocked.push('inert ' + (node.id || node.tagName));
    if (node.getAttribute('aria-hidden') === 'true') blocked.push('aria-hidden ' + (node.id || node.tagName));
  }
  return {modals: modals.map(element => element.id || element.className),
          holdsFocus: dialog.contains(document.activeElement), blocked};
}"""


def _cdp_tree(atlas_page):
    session = atlas_page.context.new_cdp_session(atlas_page.page)
    try:
        session.send('Accessibility.enable')
        return session.send('Accessibility.getFullAXTree')['nodes']
    finally:
        session.detach()


def _exposed(nodes, name):
    """Whether a node with this accessible name is exposed (not ignored)."""
    return any((node.get('name') or {}).get('value') == name and not node.get('ignored')
               for node in nodes)


def assert_dialog_is_exposed(atlas_page, dialog, name, controls, behind='Open search'):
    """`dialog` is a named, focused, sole modal with named controls, and the
    control called `behind`, outside it, is out of the accessibility tree."""
    expect(dialog).to_be_visible()
    state = dialog.evaluate(MODAL_STATE)
    assert state['blocked'] == [], state
    assert state['holdsFocus'], f'focus is outside {name!r}'
    assert len(state['modals']) == 1, state
    snapshot = dialog.aria_snapshot()
    assert snapshot.splitlines()[0].startswith(f'- dialog "{name}'), snapshot[:200]
    unnamed = [line.strip() for line in snapshot.splitlines() if ACTIONABLE.match(line)]
    assert not unnamed, f'controls without a name in {name!r}: {unnamed}'
    nodes = _cdp_tree(atlas_page)
    assert any((node.get('role') or {}).get('value') == 'dialog' and not node.get('ignored')
               and (node.get('name') or {}).get('value', '').startswith(name) for node in nodes), name
    for control in controls:
        assert _exposed(nodes, control), f'{control!r} is not exposed in {name!r}'
    assert not _exposed(nodes, behind), f'{behind!r} behind {name!r} is still exposed'


def test_go_anywhere_is_a_reachable_dialog(atlas_page):
    page = atlas_page.page
    page.locator('#rail-search').click()
    dialog = page.locator('.cmdk:not([hidden])')
    page.get_by_role('combobox', name='Search commands').fill('tabletop')
    assert_dialog_is_exposed(atlas_page, dialog, 'Go anywhere', ['Search commands', 'Results'])
    # The answer under the cursor is named by the field that holds focus.
    box = page.get_by_role('combobox', name='Search commands')
    active = box.get_attribute('aria-activedescendant')
    assert active and page.locator(f'#{active}').get_attribute('aria-selected') == 'true'
    box.press('Escape')
    expect(dialog).to_be_hidden()
    assert not page.locator('#app').evaluate('element => element.inert')


def test_find_places_is_a_reachable_dialog(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    button = page.locator('#btn-place-finder')
    if not button.is_visible():
        page.locator('#map-tools-menu > summary').click()
    button.click()
    dialog = page.locator('#place-finder[open]')
    assert_dialog_is_exposed(atlas_page, dialog, 'Find a place to begin', ['Close place finder'])
    page.keyboard.press('Escape')
    expect(page.locator('#place-finder')).not_to_have_attribute('open', '')


def test_write_a_scene_here_is_a_reachable_dialog(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-lore-overlay')
    page.locator('.lore-marker[aria-label="Westhaven"]').dispatch_event('click')
    card = page.locator('#lore-feature-card')
    expect(card.locator('#lore-feature-name')).to_have_text('Westhaven')
    card.get_by_role('button', name='Write a scene here', exact=True).click()
    dialog = page.locator('#scene-start-modal:not(.hidden)')
    page.wait_for_function("document.getElementById('scene-start-modal').contains(document.activeElement)")
    assert_dialog_is_exposed(atlas_page, dialog, 'Write a scene here',
                             ['Close scene destination', 'Cancel', 'Start scene'])
    page.locator('#scene-start-cancel').click()
    expect(page.locator('#scene-start-modal')).to_be_hidden()


def test_story_pin_questions_and_the_rebuild_review_are_reachable_dialogs(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # The Story pin tool asks these three questions where the map is clicked.
    page.evaluate('void window.mapEditor.promptStoryPin(12.5, -40)')
    dialog = page.locator('#text-input-modal:not(.hidden)')
    # The landmark-or-magic question (c21de08b) asks with two buttons and no
    # field; the others take a typed answer.
    for title, answer, action, buttons in [
            ('Name this story pin', 'The Lantern', 'Continue', ['Cancel', 'Continue']),
            ('Choose a landmark kind', 'Observatory', 'Continue', ['Cancel', 'Continue']),
            ('Is The Lantern a place of magic?', None, 'A landmark',
             ['Cancel', 'A place of magic', 'A landmark']),
            ('Add story-pin lore', 'A dome above the harbour.', 'Add story pin',
             ['Cancel', 'Add story pin'])]:
        expect(page.locator('#text-input-title')).to_have_text(title)
        assert_dialog_is_exposed(atlas_page, dialog, title, buttons)
        if answer is not None:
            field = dialog.locator('#text-input-value:visible, #text-input-textarea:visible')
            field.fill(answer)
        dialog.get_by_role('button', name=action, exact=True).click()
    expect(dialog).to_be_hidden()
    page.wait_for_function('window.mapEditor.pendingEdits.custom_pois.length === 1')
    # The rebuild review asks in the same dialog before anything is rebuilt.
    review = page.locator('#btn-apply-resimulate')
    if not review.is_visible():
        page.locator('#btn-open-sculptor').click()
    review.click()
    expect(page.locator('#text-input-eyebrow')).to_have_text('Rebuild review', timeout=60_000)
    title = page.locator('#text-input-title').inner_text()
    assert_dialog_is_exposed(atlas_page, dialog, title, ['Cancel'])
    dialog.get_by_role('button', name='Cancel', exact=True).last.click()
    expect(dialog).to_be_hidden()
    assert page.locator('main.main-content').evaluate('element => !element.inert')
