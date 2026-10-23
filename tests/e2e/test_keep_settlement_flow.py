"""A settlement is kept in place through every rebuild, from the Sculptor."""

import json
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e


def test_a_selected_settlement_is_staged_to_stay_in_place(atlas_page):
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
    keep = page.locator('#feature-selection-keep')
    keep.wait_for(state='visible')
    assert keep.inner_text() == 'Keep in place'
    assert page.locator('#feature-selection-keep-actions').inner_text().lower().startswith(
        'through every rebuild')

    keep.click()
    page.wait_for_function("""() => (window.mapEditor.pendingEdits.feature_removals || [])
        .some(operation => operation.action === 'keep' && operation.feature_role === 'C1')""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
        .find(operation => operation.action === 'keep')""")
    assert staged['feature_action_label'].startswith('Keep ')
    assert staged['feature_action_label'].endswith(' in place')
    page.wait_for_function(
        "() => document.getElementById('feature-selection-keep').textContent === 'Change staged'")
    assert keep.is_disabled()
    # Priced where it enters: after settlement suitability, not the whole planet
    # being described as changed by it. The plan lives on Sculpt's Edits tab
    # (e7030a45).
    page.locator('#sculpt-open-edits').click()
    plan = page.locator('#editor-edit-plan')
    plan.get_by_text('Generated-feature change', exact=False).wait_for()
    assert 'Settlement suitability' in plan.inner_text()
