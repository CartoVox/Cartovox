"""New polygon softness from real author controls, live field and server replay."""
import json

import numpy as np
import pytest
from playwright.sync_api import expect

from world.override import apply_elevation_nudges
from world.sphere import Grid
from test_sculpt_protection_flow import raise_sculptor
from test_sculpt_straight_polygon_flow import _frame, _at, _click, _last

pytestmark=pytest.mark.e2e


def _settled(page):
    page.wait_for_function("window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")


def test_polygon_hardness_live_replay_undo_and_reload(atlas_page,tmp_path):
    page=atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function('window.mapEditor.live?.ready === true')
    page.get_by_label('Sculpt tool',exact=True).select_option('raise')
    page.locator('#editor-stroke-shape').select_option('polygon')
    expect(page.locator('#editor-stroke-shape-hint')).to_contain_text('feather inward')
    page.locator('#editor-radius-slider').fill('1000')
    page.locator('#editor-radius-slider').dispatch_event('input')
    page.locator('#editor-hardness-slider').fill('0')
    page.locator('#editor-hardness-slider').dispatch_event('input')
    page.locator('#btn-minimize-sculptor').click()
    frame=_frame(page)
    corners=[_at(frame,.40,.45),_at(frame,.56,.45),_at(frame,.56,.60),
             _at(frame,.50,.68),_at(frame,.28,.64)]
    for point in corners:_click(page,point)
    page.keyboard.press('Enter')
    page.wait_for_function('window.mapEditor.pendingEdits.elevation_nudges.length === 1')
    operation=_last(page)
    assert operation['polygon_falloff']=='inward-v1' and operation['hardness']==0
    _settled(page)
    witness=page.evaluate('''() => {
      const live=window.mapEditor.live;
      const operation=window.mapEditor.pendingEdits.elevation_nudges[0];
      const engine=window.AtlasSculptEngine, grid=live.grid;
      const soft=new Float64Array(grid.size), hard=new Float64Array(grid.size);
      engine.strokeWeights(grid,engine.strokeParams(operation),soft);
      engine.strokeWeights(grid,engine.strokeParams({...operation,hardness:1}),hard);
      return {w:grid.w,h:grid.h,radius:grid.radiusKm,
        before:Array.from(live.saved),after:Array.from(live.current()),
        partial:soft.filter(w=>w>0&&w<1).length,
        full:soft.filter(w=>w===1).length,
        harder:hard.some((w,i)=>w>soft[i]),
        exteriorChanged:Array.from(live.current()).some((h,i)=>!soft[i]&&h!==live.saved[i])};
    }''')
    assert witness['partial']>0 and witness['harder'] and not witness['exteriorChanged']
    grid=Grid(witness['w'],witness['h'],witness['radius'])
    before=np.array(witness['before'],dtype=np.float64).reshape(grid.h,grid.w)
    expected=apply_elevation_nudges(grid,before.copy(),[operation])
    actual=np.array(witness['after']).reshape(grid.h,grid.w)
    assert float(abs(expected-actual).max())<1e-6
    page.screenshot(path=str(tmp_path/'polygon-soft-running.png'))
    (tmp_path/'polygon-live-server-witness.json').write_text(json.dumps({
        'operation':operation,'grid':[grid.w,grid.h],
        'partial_cells':witness['partial'],'full_cells':witness['full'],
        'maximum_browser_server_difference_m':float(abs(expected-actual).max())},indent=2)+'\n')

    page.locator('#btn-minimize-sculptor').click()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function('window.mapEditor.pendingEdits.elevation_nudges.length === 0')
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    page.locator('#editor-hardness-slider').fill('1')
    page.locator('#editor-hardness-slider').dispatch_event('input')
    page.locator('#btn-minimize-sculptor').click()
    for point in corners:_click(page,point)
    page.keyboard.press('Enter')
    page.wait_for_function('window.mapEditor.pendingEdits.elevation_nudges.length === 1')
    assert _last(page)['hardness']==1
    _settled(page)
    page.screenshot(path=str(tmp_path/'polygon-hard-running.png'))
    page.locator('#btn-minimize-sculptor').click()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    page.locator('#btn-redo-edit').click()
    _settled(page)
    assert _last(page)['polygon_falloff']=='inward-v1'
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function('window.mapEditor.pendingEdits.elevation_nudges.length === 1')
    page.wait_for_function('window.mapEditor.live?.ready === true')
    _settled(page)
    assert _last(page)['polygon_falloff']=='inward-v1' and _last(page)['hardness']==1
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
    page.screenshot(path=str(tmp_path/'polygon-soft-restored.png'))
