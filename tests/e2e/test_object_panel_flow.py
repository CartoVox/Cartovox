"""One object panel: the Sculptor's selected feature and the scene inspector.

Both are web/object-panel.js now (FUTURE-WORKS C-15): the same head (kind,
name, detail, the close last), groups, an action row with Delete last, and
the same keys -- Escape inside the panel lets go and focus goes somewhere
real, and a redraw keeps focus on the control the author was on.
"""

import json
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e

HEAD = """panel => {
  const head = panel.querySelector('.object-panel-head');
  const close = head.querySelector('[data-panel-close]');
  const controls = [...head.querySelectorAll('button, input, select, a')];
  return {type: head.querySelector('.object-panel-type').textContent,
          name: head.querySelector('.object-panel-name').textContent,
          close: close.getAttribute('aria-label'), closeLast: controls.at(-1) === close};
}"""

ACTIONS = """row => [...row.children].filter(node => !node.hidden)
  .map(node => node.dataset.objectAction || '')"""


def test_the_selected_feature_is_an_object_panel_with_its_keys(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world = Path(atlas_page.server.world_dir)
    capital = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))["cradles"][0]
    with np.load(world / "world_data.npz") as data:
        height, width = data["land"].shape
    latitude = 90 - (capital["row"] + 0.5) * 180 / height
    longitude = -180 + (capital["col"] + 0.5) * 360 / width

    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('select')
    page.evaluate("([lat, lon]) => window.mapEditor.selectFeatureAt(lat, lon)",
                  [latitude, longitude])
    page.wait_for_function("""() => (window.mapEditor.featureCandidates || [])
        .some(feature => feature.id === 'civilization:settlement:C1')""")
    page.evaluate("() => window.mapEditor.chooseFeature('civilization:settlement:C1')")
    panel = page.locator('#feature-selection-panel')
    panel.wait_for(state='visible')
    head = panel.evaluate(HEAD)
    assert head['type'] == 'Selected feature'
    assert head['close'] == 'Close selected feature' and head['closeLast']
    assert head['name'] == page.evaluate("window.mapEditor.selectedFeature.name")
    actions = panel.locator('.object-panel-actions')
    assert actions.evaluate(ACTIONS)[-1] == 'delete'
    assert panel.locator('.object-panel-group:not([hidden]) .object-panel-group-title').count() >= 1
    panel.screenshot(path=str(tmp_path / 'feature-object-panel.png'))

    # Choosing among the features at the spot by keyboard redraws the
    # choices; focus stays on the one chosen instead of falling to the page.
    choice = panel.locator('[data-feature-target="civilization:settlement:C1"]')
    choice.focus()
    page.keyboard.press('Enter')
    assert page.evaluate("document.activeElement.dataset.featureTarget") == 'civilization:settlement:C1'

    # Escape inside the panel lets go of the feature, and only that: the
    # Select tool stays, and focus goes back to where it came from (here
    # the Sculpt tool picker the author last used).
    tool = page.get_by_label('Sculpt tool', exact=True)
    tool.focus()
    page.locator('#feature-selection-keep').focus()
    page.keyboard.press('Escape')
    page.wait_for_function("() => document.getElementById('feature-selection-panel').hidden")
    assert page.evaluate("window.mapEditor.selectedFeature") is None
    assert page.evaluate("window.mapEditor.activeTool") == 'select'
    assert tool.evaluate("el => el === document.activeElement")


def test_the_scene_inspector_is_the_same_object_panel(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.locator('#scene-name').fill('One panel check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role('button', name='Draw & arrange', exact=True).click()
    page.get_by_role('button', name='Stamp: Place the chosen stamp, shape or imported artwork', exact=True).click()
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    inspector = page.locator('#scene-contextual-inspector')
    assert '1 selected' in page.locator('#scene-inspector-summary').inner_text()
    head = inspector.evaluate(HEAD)
    assert head['type'] == 'Inspector'
    assert head['close'] == 'Close inspector' and head['closeLast']

    page.get_by_role('tab', name='Look', exact=True).click()
    properties = page.locator('#scene-object-properties')
    if not properties.evaluate('el => el.open'):
        properties.locator(':scope > summary').click()
    titles = properties.locator('.object-panel-group > .object-panel-group-title')
    assert titles.evaluate_all('nodes => nodes.map(n => n.textContent)')[:2] == [
        'Name and placement', 'Ink and fill']
    # Every field kept its group and its id: nothing was left behind.
    assert properties.locator('#render-object-fields > .render-row').count() == 0
    for field in ('render-object-name', 'render-object-x', 'render-object-angle',
                  'render-object-stroke', 'render-object-fill'):
        assert properties.locator('#' + field).is_visible()
    actions = page.locator('#btn-object-copy').locator('xpath=..')
    assert actions.evaluate(ACTIONS) == ['duplicate', '', '', 'delete']
    assert actions.get_attribute('aria-label') == 'Selected object actions'
    inspector.screenshot(path=str(tmp_path / 'scene-object-panel.png'))

    # Escape in a field puts the inspector away, as its close does, and
    # only the inspector: the sidebar and the scene's tasks in it stay.
    # Focus goes somewhere visible, and the Inspector button brings it back.
    page.locator('#render-object-x').focus()
    page.keyboard.press('Escape')
    sidebar = page.locator('#scene-task-sidebar')
    toggle = page.locator('#scene-inspector-toggle')
    expect(inspector).to_be_hidden()
    expect(sidebar).to_be_visible()
    expect(page.locator('#render-composition-controls')).to_be_visible()
    expect(toggle).to_have_attribute('aria-expanded', 'false')
    assert page.evaluate("""() => document.activeElement !== document.body
        && document.activeElement.getClientRects().length > 0""")
    page.screenshot(path=str(tmp_path / 'scene-inspector-put-away.png'))
    toggle.click()
    expect(inspector).to_be_visible()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    inspector.locator('[data-panel-close]').click()
    expect(inspector).to_be_hidden()
    expect(sidebar).to_be_visible()
    assert toggle.evaluate("el => el === document.activeElement")
    # With the inspector shown, the Inspector button still folds the sidebar.
    toggle.click()
    expect(inspector).to_be_visible()
    toggle.click()
    expect(sidebar).to_be_hidden()
