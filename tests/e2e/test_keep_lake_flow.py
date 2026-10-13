"""Select a saved lake and stage its basin through the real Sculptor UI."""
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def test_selected_lake_stages_basin_protection(atlas_page):
    page = atlas_page.page
    world = Path(atlas_page.server.world_dir)
    path = world / "world_data.npz"
    # The disposable browser baseline has no lake: provide one saved identity.
    with np.load(path, allow_pickle=False) as saved:
        fields = {name: saved[name].copy() for name in saved.files}
    row, col = map(int, np.argwhere(fields["land"])[0])
    shape = fields["land"].shape
    fields["lake_id"] = np.full(shape, -1, dtype=np.int32)
    fields["lake_id"][row, col] = 4
    fields["lake"][row, col] = True
    np.savez_compressed(path, **fields)
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('select')
    page.evaluate("([lat,lon]) => window.mapEditor.selectFeatureAt(lat,lon)",
                  [90 - (row + .5) * 180 / shape[0],
                   -180 + (col + .5) * 360 / shape[1]])
    page.wait_for_function("""() => window.mapEditor.featureCandidates
        .some(feature => feature.id === 'hydrology:lake:4')""")
    page.evaluate("() => window.mapEditor.chooseFeature('hydrology:lake:4')")
    keep = page.locator('#feature-selection-keep')
    keep.wait_for(state='visible')
    assert keep.inner_text() == 'Keep its basin'
    assert 'water supply still rebuilds' in page.locator('#feature-selection-keep-actions').inner_text().lower()
    keep.click()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
        .some(op => op.source_feature_id === 'hydrology:lake:4')""")
    op = page.evaluate("() => window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert op['mode'] == 'protect' and op['protection_scope'] == 'terrain'
    assert op['feature_type'] == 'lake' and op['footprint']['spans']
    page.wait_for_function("() => document.getElementById('feature-selection-keep').textContent === 'Change staged'")
    assert keep.is_disabled()
    assert page.evaluate("() => window.mapEditor.featurePreviewOverlays.size") == 1
