"""New landform tools use live preview, one pending record and Undo."""
import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor
from test_sculpt_straight_polygon_flow import _frame, _on_screen

pytestmark = pytest.mark.e2e


def test_canyon_and_mesa_can_be_painted_and_undone(atlas_page):
    page = atlas_page.page
    before = (atlas_page.server.world_dir / "world_data.npz").read_bytes()
    with np.load(atlas_page.server.world_dir / "world_data.npz") as data:
        elevation = np.asarray(data["elevation"])
    rr, cc = np.indices(elevation.shape)
    eligible = (elevation > 100) & (np.abs(elevation - 1200) > 100)
    distance = (rr - elevation.shape[0] / 2) ** 2 + (cc - elevation.shape[1] / 2) ** 2
    r, c = np.unravel_index(np.argmin(np.where(eligible, distance, np.inf)), elevation.shape)
    point = dict(lat=90 - (r + .5) * 180 / elevation.shape[0],
                 lon=-180 + (c + .5) * 360 / elevation.shape[1])
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function("window.mapEditor.live?.ready")
    for tool in ("canyon", "mesa"):
        if page.locator('#editor-toolbar.is-minimized').count():
            page.locator('#btn-minimize-sculptor').click()
        page.get_by_label('Sculpt tool', exact=True).select_option(tool)
        assert tool.title() in page.locator('#sculpt-tool-name').inner_text()
        page.locator('#editor-radius-slider').fill('1000')
        if tool == "mesa":
            assert page.locator('#editor-target-input').input_value() == '1200'
        page.locator('#btn-minimize-sculptor').click()
        screen = _on_screen(page, _frame(page), [point])[0]
        page.mouse.click(screen['x'], screen['y'])
        page.wait_for_function("tool => window.mapEditor.pendingEdits.elevation_nudges.at(-1)?.tool === tool", arg=tool)
        page.wait_for_function("window.mapEditor.live.summary()?.affected_cells > 0")
        summary = page.evaluate("window.mapEditor.live.summary()")
        assert summary['sea_to_land_cells'] == summary['land_to_sea_cells'] == 0
        assert tool in page.locator('#sculpt-pending-list').inner_text().lower()
        page.locator('#btn-minimize-sculptor').click()
        page.locator('#btn-undo-edit').click()
        page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 0")
        page.wait_for_function("(window.mapEditor.live.summary()?.affected_cells || 0) === 0")
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before
