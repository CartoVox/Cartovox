"""Erode shows the change the server measured; River carve keeps a valley and its river."""
import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor
from test_sculpt_straight_polygon_flow import _frame, _on_screen

pytestmark = pytest.mark.e2e


def _highland(world_dir):
    """Two points across the highest inland ground, as places."""
    with np.load(world_dir / "world_data.npz") as data:
        elevation = np.asarray(data["elevation"])
    h, w = elevation.shape
    rows, cols = np.indices(elevation.shape)
    middle = (np.abs(rows - h / 2) < h / 4) & (np.abs(cols - w / 2) < w / 4)
    r, c = np.unravel_index(np.argmax(np.where(middle, elevation, -np.inf)), elevation.shape)
    lat, lon = 90 - (r + .5) * 180 / h, -180 + (c + .5) * 360 / w
    return [dict(lat=lat, lon=lon - 4), dict(lat=lat, lon=lon + 4)]


def _paint(page, tool, points):
    if page.locator('#editor-toolbar.is-minimized').count():
        page.locator('#btn-minimize-sculptor').click()
    page.get_by_label('Sculpt tool', exact=True).select_option(tool)
    page.locator('#btn-minimize-sculptor').click()
    a, b = _on_screen(page, _frame(page), points)
    page.mouse.move(a['x'], a['y'])
    page.mouse.down()
    for step in range(1, 9):
        page.mouse.move(a['x'] + (b['x'] - a['x']) * step / 8, a['y'] + (b['y'] - a['y']) * step / 8)
    page.mouse.up()


def test_erode_previews_the_measured_change_and_river_carve_adds_its_river(atlas_page):
    page = atlas_page.page
    before = (atlas_page.server.world_dir / "world_data.npz").read_bytes()
    points = _highland(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function("window.mapEditor.live?.ready")

    _paint(page, 'erode', points)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.at(-1)?.tool === 'erode'")
    # The live layer shows nothing until the server has run the water.
    page.wait_for_function("""() => {
      const op = window.mapEditor.pendingEdits.elevation_nudges.at(-1);
      return window.mapEditor.strokeMeasures.get(op.id)?.measured?.cells?.length > 0;
    }""")
    page.wait_for_function("window.mapEditor.live.summary()?.affected_cells > 0")
    assert page.evaluate("window.mapEditor.live.summary().minimum_change_m") < 0

    _paint(page, 'river-carve', points)
    page.wait_for_function("(window.mapEditor.pendingEdits.feature_removals || []).some("
                           "row => row.domain === 'hydrology' && row.feature_type === 'river')")
    carved = page.evaluate("""() => {
      const stroke = window.mapEditor.pendingEdits.elevation_nudges.at(-1);
      const line = window.mapEditor.pendingEdits.feature_removals.at(-1);
      return {tool: stroke.tool, keep: stroke.keep_coast, affect: stroke.affect,
              linked: stroke.source_line_id === String(line.id), points: line.points.length};
    }""")
    assert carved == {**carved, 'tool': 'lower', 'keep': True, 'affect': 'land', 'linked': True}
    assert carved['points'] >= 2
    # One Undo takes the valley and its river back together.
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1"
                           " && !(window.mapEditor.pendingEdits.feature_removals || []).length")
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before
