"""Painted plate starting-speed controls survive undo/reload and reach real eras."""
import os
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.e2e


def open_editor(page):
    page.evaluate("switchTab('history')")
    page.locator('#tab-history.active').wait_for(state='visible')
    door = page.locator('#btn-open-history-editor-stage')
    (door if door.is_visible() else page.locator('#btn-open-history-editor')).click()
    page.locator('#history-mask-canvas').wait_for(state='visible')
    page.locator('#history-paint-plates').click()
    return page.locator('#history-mask-canvas')


def test_painted_starting_speeds_survive_authoring_and_real_run(atlas_page, tmp_path):
    page = atlas_page.page
    canvas = open_editor(page)
    page.locator('#history-resolution').select_option('120')
    page.locator('#history-duration').select_option('300')
    page.locator('#history-generated').click()
    page.wait_for_function("document.getElementById('history-mask-state').textContent === 'Generated outline'")
    page.locator('#history-brush-size').evaluate("el=>{el.value='120';el.dispatchEvent(new Event('input'));}")
    canvas.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")

    def stroke(y, lo, hi):
        box = canvas.bounding_box()
        page.mouse.move(box['x'] + box['width'] * lo, box['y'] + box['height'] * y)
        page.mouse.down()
        page.mouse.move(box['x'] + box['width'] * hi, box['y'] + box['height'] * y, steps=6)
        page.mouse.up()

    stroke(.3, .08, .42)
    speed = page.locator('#history-plate-speed')
    assert not speed.is_disabled()
    speed.fill('0.2')
    speed.press('Tab')
    page.locator('#history-plate-swatches [data-plate="2"]').click()
    stroke(.7, .58, .92)
    speed.fill('1.2')
    speed.press('Tab')
    # Invalid draft is visible and blocks Run. Selecting another plate
    # restores its committed value and clears the old custom validity.
    speed.fill('3')
    assert page.locator('#btn-run-history').is_disabled()
    page.locator('#history-plate-swatches [data-plate="1"]').click()
    assert speed.input_value() == '0.2'
    assert speed.evaluate('el=>el.validationMessage') == ''
    assert not page.locator('#btn-run-history').is_disabled()
    page.locator('#history-plate-swatches [data-plate="2"]').click()
    assert speed.input_value() == '1.2'
    # Removing a preference uses blank/default; undo restores the value.
    speed.fill('')
    speed.press('Tab')
    page.locator('#history-undo').click()
    assert speed.input_value() == '1.2'
    page.locator('#history-plate-clear').click()
    page.locator('#text-input-modal').wait_for(state='visible')
    page.locator('#text-input-submit').click()
    page.wait_for_function("document.getElementById('history-plates-painted').textContent === 'none'")
    assert speed.is_disabled()
    page.locator('#history-undo').click()
    page.wait_for_function("document.getElementById('history-plates-painted').textContent === '2'")
    assert speed.input_value() == '1.2'
    page.evaluate('async()=>{await AtlasPersistentUndo.store().flush();}')
    atlas_page.reload()
    canvas = open_editor(page)
    page.wait_for_function("document.getElementById('history-plates-painted').textContent === '2'")
    speed = page.locator('#history-plate-speed')
    assert speed.input_value() == '0.2'  # current swatch defaults1 after reload
    page.locator('#history-plate-swatches [data-plate="2"]').click()
    assert speed.input_value() == '1.2'
    page.locator('#history-resolution').select_option('120')
    page.locator('#history-duration').select_option('300')
    page.wait_for_function("!document.getElementById('btn-run-history').disabled")
    evidence = os.environ.get('ATLAS_PLATE_SPEED_EVIDENCE')
    screenshot = (Path(evidence) / (atlas_page.viewport['name'] + '-controls.png')
                  if evidence else tmp_path / 'plate-speeds-controls.png')
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    page.locator('#history-plate-tools').screenshot(path=str(screenshot))
    with page.expect_response(lambda response: response.url.endswith('/api/geologic-history/run') and response.request.method == 'POST') as submitted:
        page.locator('#btn-run-history').click()
    response = submitted.value
    assert response.status == 202
    payload = response.request.post_data_json
    assert payload['plate_initial_speeds'] == [{'plate': 1, 'speed_deg_myr': .2}, {'plate': 2, 'speed_deg_myr': 1.2}]
    history_id = response.json()['history_id']
    page.wait_for_function('id=>state.activeGeologicHistory?.id===id', arg=history_id, timeout=120_000)
    config = page.evaluate('state.activeGeologicHistory.config')
    assert config['plate_initial_speeds'] == [[1, .2], [2, 1.2]]
    manifest = page.evaluate('state.activeGeologicHistory')
    assert 'later steering' in manifest['painted_plate_motion']['scope']
    archive = atlas_page.server.data_root / 'worlds' / '.geologic-history' / history_id / 'history_data.npz'
    with np.load(archive) as arrays:
        speeds = arrays['s000_plate_speed_deg_myr']
        model_to_painted = manifest['painted_plate_motion']['model_to_painted_plate']
        assert speeds[model_to_painted.index(1)] == .2
        assert speeds[model_to_painted.index(2)] == 1.2


@pytest.mark.viewports('desktop')
def test_clear_all_resets_and_restores_the_entire_drawing(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    canvas = open_editor(page)
    canvas.scroll_into_view_if_needed()
    size = canvas.bounding_box()
    centre = {'x': size['width'] * .5, 'y': size['height'] * .5}
    page.locator('#history-generated').click()
    expect(page.locator('#history-mask-state')).to_have_text('Generated outline')
    canvas.click(position=centre)
    speed = page.locator('#history-plate-speed')
    speed.fill('0.7')
    speed.press('Tab')
    page.locator('#history-place-plates').click()
    canvas.scroll_into_view_if_needed()
    box = canvas.bounding_box()
    page.mouse.move(box['x'] + centre['x'], box['y'] + centre['y'])
    page.mouse.down()
    page.mouse.move(box['x'] + centre['x'] + 30, box['y'] + centre['y'], steps=3)
    page.mouse.up()
    expect(page.locator('#history-plate-layer .plate-arrow')).to_have_count(1)

    def drawing():
        return page.evaluate("""() => ({
          crust: document.querySelector('#history-mask-canvas').toDataURL(),
          plates: document.querySelector('#history-plate-canvas').toDataURL(),
          markers: document.querySelector('#history-plate-layer').innerHTML,
        })""")

    before = drawing()
    clear = page.locator('#history-clear-all')
    clear.click()
    page.locator('#text-input-modal .modal-foot').get_by_role('button', name='Cancel', exact=True).click()
    assert drawing() == before
    clear.click()
    page.locator('#text-input-submit').click()
    expect(page.locator('#history-land-share')).to_have_text('0%')
    expect(page.locator('#history-plates-painted')).to_have_text('none')
    expect(page.locator('#history-plate-count')).to_have_text('none')
    blank = drawing()
    page.evaluate('async () => { await AtlasPersistentUndo.store().flush(); }')
    atlas_page.reload()
    open_editor(page)
    page.locator('#history-undo').click()
    assert drawing() == before
    expect(speed).to_have_value('0.7')
    page.locator('#history-redo').click()
    assert drawing() == blank
