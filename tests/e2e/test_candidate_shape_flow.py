"""Optional native Shape stage in Create, including the minimum desktop window."""
import pytest
from playwright.sync_api import expect
from e2e.candidate_helpers import candidate_grid, choose_fourth  # noqa: F401

pytestmark = pytest.mark.e2e


def test_shape_can_close_during_preparation_and_continue(atlas_page, candidate_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    opener = page.locator('#btn-candidate-shape')
    expect(opener).to_be_visible(timeout=1500)
    dialog = page.locator('#candidate-shape')
    opener.click()
    expect(dialog).to_be_visible()
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    expect(dialog).to_be_hidden()
    opener.click()
    expect(dialog.locator('#shape-accept')).to_be_enabled(timeout=90000)
    assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight")
    dialog.locator('#shape-accept').click()
    expect(page.locator('#btn-generate-full')).to_be_visible()
    page.locator('#btn-build-shape').click()
    dialog.locator('#shape-back').click()
    expect(opener).to_be_visible()


def _ready(page):
    expect(page.locator('#shape-accept')).to_be_enabled(timeout=90000)


def _draft(page):
    return page.evaluate("state.candidateShapes.at(-1)?.draft?.operations || []")


def test_transform_draft_and_chosen_version_survive_reload(atlas_page, candidate_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    opener = page.locator('#btn-candidate-shape')
    opener.click()
    _ready(page)
    pieces = page.locator('#shape-list')
    pieces.select_option(index=0)
    page.locator('#shape-join').check()
    canvas = page.locator('#shape-map')
    canvas.focus()
    for key in ['ArrowRight', ']', '-', 'Enter']:
        page.keyboard.press(key)
    _ready(page)
    move, = _draft(page)
    assert move['kind'] == 'move' and move['turn_udeg'] == 15000000
    assert move['scale_ppm'] == 950000 and move['destination'] != move['pivot']
    page.locator('#shape-close').click()
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    opener.click()
    _ready(page)
    page.locator('#shape-undo').click()
    _ready(page)
    assert not _draft(page)
    page.locator('#shape-redo').click()
    _ready(page)
    assert _draft(page) == [move]
    page.locator('#shape-accept').click()
    expect(page.locator('#shape-build-image')).to_be_visible()
    expect(page.locator('#create-choose-image')).to_be_hidden()
    page.locator('#btn-build-shape').click()
    _ready(page)
    page.locator('#shape-original').click()
    expect(pieces).to_be_disabled()
    page.locator('#shape-accept').click()
    expect(page.locator('#create-choose-image')).to_be_visible()
    expect(page.locator('#shape-build-image')).to_be_hidden()


@pytest.fixture
def small_grid(monkeypatch):
    """Limit only the solver grid, identically during native preview and Build."""
    from dataclasses import replace
    from world import job_runners, candidate_ground
    effective = job_runners.effective_grid

    def small(*args, **kwargs):
        cfg, adjustments = effective(*args, **kwargs)
        return replace(cfg, width=180, height=90), adjustments

    for module in (candidate_ground, job_runners):
        monkeypatch.setattr(module, 'effective_grid', small)


@pytest.mark.viewports('desktop', reason='One complete build and reopen on the diagnostic grid')
def test_moving_a_single_cell_survives_build_and_reopen(atlas_page, atlas_server, candidate_grid, small_grid):
    import json
    page, _ = candidate_grid
    choose_fourth(page)
    page.locator('#btn-create-to-choose').click()
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    page.locator('#btn-build-shape').click()
    _ready(page)
    option = page.locator('#shape-list option').filter(has_text=' · 1 · ')
    while not option.count():
        with page.expect_response('**/api/preview/shape'):
            page.locator('#shape-next').click()
    page.locator('#shape-list').select_option(value=option.first.get_attribute('value'))
    page.locator('#shape-centre').click()
    page.locator('#shape-join').check()
    page.locator('#shape-snap').check()
    canvas = page.locator('#shape-map')
    box = canvas.bounding_box()
    x, y = box['x']+box['width']/2, box['y']+box['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x+45, y, steps=4)
    page.mouse.up()
    page.wait_for_function("state.candidateShapes?.[0]?.draft.operations.length === 1")
    edit, = _draft(page)
    assert edit['kind'] == 'move' and edit['destination'][0] % 5000000 == 0
    page.locator('#shape-accept').click()
    with page.expect_response('**/api/generate', timeout=60000) as result:
        page.locator('#btn-generate-full').click()
    body = result.value.request.post_data_json
    shape = body['candidate_shape']
    assert shape['operations'][0]['id'] == edit['id']
    world = result.value.json()['world_id']
    page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=300000)
    atlas_page.wait_for_map_ready(timeout=60000)
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world}"]').click()
    page.wait_for_function("id => state.activeWorldId === id", arg=world)
    atlas_page.wait_for_map_ready(timeout=60000)
    folder = atlas_server.data_root / 'worlds' / world
    saved = json.loads((folder / 'candidate_shape.json').read_text())
    assert saved['shape'] == shape
    assert saved['result']['protected_cells'] and not saved['result']['lost_cells']
