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


def test_transform_draft_and_chosen_version_survive_reload(atlas_page, candidate_grid, small_grid):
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
def small_grid(monkeypatch, request):
    """Limit only the solver grid, identically during native preview and Build."""
    from dataclasses import replace
    from world import job_runners, candidate_ground
    width = getattr(request, "param", 180)
    effective = job_runners.effective_grid

    def small(*args, **kwargs):
        cfg, adjustments = effective(*args, **kwargs)
        return replace(cfg, width=width, height=width // 2), adjustments

    for module in (candidate_ground, job_runners):
        monkeypatch.setattr(module, 'effective_grid', small)


@pytest.mark.viewports('desktop', reason='One complete build and reopen on the diagnostic grid')
def test_moving_a_single_cell_survives_build_and_reopen(atlas_page, atlas_server, candidate_grid):
    import json
    import numpy as np
    from world.candidate_strait import _registered_view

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
    # Paint a broad land bridge across the centre, then cut through it.
    # The entire comparison box lies inside the painted area, so no
    # unprotected coast has to survive natural erosion pixel for pixel.
    for tool, radius, path in [('add', 2200, [(-20, 0), (20, 0)]),
                               ('erase', 350, [(0, -35), (0, 35)])]:
        page.locator('#shape-tool').select_option(tool)
        page.locator('#shape-radius').fill(str(radius))
        page.locator('#shape-hard').fill('100')
        for lon, lat in path:
            page.locator('#shape-x').fill(str(lon))
            page.locator('#shape-y').fill(str(lat))
            page.locator('#shape-point').click()
        page.locator('#shape-finish').click()
        _ready(page)
    page.locator('#shape-accept').click()
    # A build runs in its own process, so this one uses Sketch's own grid.
    inspection = _inspect_crossing(page, (360, 180))
    assert not inspection['build']['water']['west_east']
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
    with np.load(folder / 'world_data.npz', allow_pickle=False) as data:
        reopened = _registered_view(data['land'].astype(bool), inspection['box'], 0)
    assert reopened['water'] == inspection['build']['water']
    assert reopened['picture'] == inspection['build']['picture']
    assert saved['result']['protected_cells'] and not saved['result']['lost_cells']


def test_single_stroke_wraps_and_the_passage_uses_edited_water(atlas_page, candidate_grid, small_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    page.locator('#btn-candidate-shape').click()
    _ready(page)
    canvas = page.locator('#shape-map')
    page.locator('#shape-tool').select_option('add')
    box = canvas.bounding_box()
    x, y = box['x']+box['width']/2, box['y']+box['height']/2
    page.mouse.move(x-55, y)
    page.mouse.down()
    page.mouse.move(x+55, y, steps=15)
    page.mouse.up()
    _ready(page)
    stroke, = _draft(page)
    assert stroke['kind'] == 'add' and len(stroke['points']) >= 3
    page.locator('#shape-tool').select_option('erase')
    for lon in [174, -174]:
        page.locator('#shape-x').fill(str(lon))
        page.locator('#shape-y').fill('0')
        page.locator('#shape-point').click()
    canvas.focus()
    canvas.press('Enter')
    _ready(page)
    assert _draft(page)[1]['points'] == [[174000000, 0], [-174000000, 0]]
    canvas.press('ControlOrMeta+z')
    _ready(page)
    assert _draft(page) == [stroke]
    canvas.press('ControlOrMeta+Shift+z')
    _ready(page)
    for lat in [-24, 24]:
        page.locator('#shape-x').fill('0')
        page.locator('#shape-y').fill(str(lat))
        page.locator('#shape-point').click()
    page.locator('#shape-finish').click()
    _ready(page)
    assert len(_draft(page)) == 3
    page.locator('#shape-accept').click()
    expect(page.locator('#shape-build-image')).to_be_visible()
    _inspect_crossing(page)


def _inspect_crossing(page, resolution=(180, 90)):
    page.locator('#btn-inspect-candidate-strait').click(timeout=60000)
    bounds = page.locator('#candidate-strait-map').bounding_box()
    page.mouse.move(bounds['x']+.47*bounds['width'], bounds['y']+.43*bounds['height'])
    page.mouse.down()
    page.mouse.move(bounds['x']+.53*bounds['width'], bounds['y']+.57*bounds['height'])
    page.mouse.up()
    with page.expect_response('**/api/preview/strait', timeout=60000) as answer:
        page.locator('#candidate-strait-compare').click()
    assert answer.value.ok
    assert len(answer.value.request.post_data_json['candidate_shape']['operations']) == 3
    reply = answer.value.json()
    native = reply['build']
    assert native['resolution'] == list(resolution)
    assert native['water']['north_south']
    page.locator('#candidate-strait-close').click()
    return reply


@pytest.mark.viewports('minimum', reason='Fit both tool sets in translated desktop controls')
def test_shape_controls_fit_languages_and_do_not_trap_the_guide(atlas_page, candidate_grid, small_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    page.locator('.header-actions [data-open-manual]').click()
    page.locator('#manual-modal [data-start-tutorial="first-world"]').click()
    page.locator('#btn-candidate-shape').click()
    _ready(page)
    page.locator('#shape-independent').click()
    expect(page.locator('#guided-tutorial')).to_be_hidden()
    expect(page.locator('#candidate-shape')).to_be_visible()
    page.locator('#shape-close').click()
    for language in ('de', 'pl', 'es', 'pt', 'fr', 'en'):
        atlas_page.set_theme('light' if language in ('pl', 'es', 'en') else 'dark')
        page.locator('[data-app-settings-launcher]:visible').click()
        page.locator('#interface-language').select_option(language)
        page.wait_for_function('lang => document.documentElement.lang === lang', arg=language)
        page.locator('[data-app-settings-close]').click()
        page.locator('#btn-candidate-shape').click()
        _ready(page)
        for mode in ('move', 'erase', 'archipelago'):
            page.locator('#shape-tool').select_option(mode)
            assert page.locator('#candidate-shape').evaluate("""el => {
                const panel = el.querySelector('aside'), map = el.querySelector('canvas');
                return el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight
                  && panel.scrollWidth <= panel.clientWidth+1 && map.clientHeight > 150
                  && [...el.querySelectorAll('button')].every(b => !b.offsetWidth ||
                     b.scrollWidth <= b.clientWidth+1);
            }"""), (language, mode)
        page.locator('#shape-close').click()


def test_numeric_copy_and_delete_are_separate_reversible_changes(candidate_grid, small_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    page.locator('#btn-candidate-shape').click()
    _ready(page)
    page.locator('#shape-list').select_option(index=0)
    page.locator('#shape-join').check()
    canvas = page.locator('#shape-map')
    canvas.press('ControlOrMeta+d')
    expect(page.locator('#shape-copy')).to_have_attribute('aria-pressed', 'true')
    canvas.press('Escape')
    expect(page.locator('#candidate-shape')).to_be_visible()
    assert not _draft(page)
    page.locator('#shape-scale').fill('72')
    page.locator('#shape-lon').fill('77')
    page.locator('#shape-turn').fill('10')
    page.locator('#shape-copy').click()
    _ready(page)
    copy, = _draft(page)
    assert copy['kind'] == 'duplicate' and copy['scale_ppm'] == 720000
    assert copy['destination'][0] == 77000000
    page.locator('#shape-list').select_option(index=0)
    page.locator('#shape-map').press('Delete')
    _ready(page)
    assert _draft(page)[1]['kind'] == 'delete'
    page.locator('#shape-undo').click()
    _ready(page)
    assert _draft(page) == [copy]
    pieces = page.locator('#shape-list')
    pieces.select_option(index=0)
    page.locator('#shape-multi').check()
    pieces.select_option(index=1)
    pieces.press('Enter')
    expect(canvas).to_be_focused()
    expect(page.locator('#shape-selection')).to_contain_text('2 ·')
    page.locator('#shape-globe').click()
    expect(page.locator('#shape-globe')).to_have_attribute('aria-pressed', 'true')
    page.locator('#shape-inspect').click()
    expect(page.locator('#shape-panel')).to_be_hidden()
    page.locator('#shape-close').click()


@pytest.mark.viewports('minimum', reason='Review a coast at a different build size in the smallest window')
def test_keyboard_island_grows_and_is_reviewed_on_a_new_grid(candidate_grid, small_grid, monkeypatch):
    from dataclasses import replace
    from world import candidate_ground

    effective = candidate_ground.effective_grid

    def resize(spec, *args, **kwargs):
        cfg, adjustments = effective(spec, *args, **kwargs)
        if spec.tier == 'quick':
            cfg = replace(cfg, width=200, height=100)
        return cfg, adjustments

    monkeypatch.setattr(candidate_ground, 'effective_grid', resize)
    page, _ = candidate_grid
    choose_fourth(page)
    page.locator('#btn-create-to-choose').click()
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    page.locator('#btn-build-shape').click()
    _ready(page)
    canvas = page.locator('#shape-map')

    def paint(tool, radius, steps):
        page.locator('#shape-tool').select_option(tool)
        page.locator('#shape-radius').fill(str(radius))
        page.locator('#shape-hard').fill('100')
        page.locator('#shape-x').fill('0')
        page.locator('#shape-y').fill('0')
        canvas.press('Space')
        for _ in range(steps):
            canvas.press('ArrowRight')
        if steps:
            canvas.press('Space')
        with page.expect_response(lambda response: response.url.endswith('/api/preview/shape')
                                  and response.request.post_data_json['action'] == 'open') as reply:
            canvas.press('Enter')
        _ready(page)
        return reply.value.json()['total']

    sea = paint('erase', 2500, 0)
    assert paint('add', 400, 0) == sea + 1
    assert paint('add', 240, 5) == sea + 1
    assert paint('erase', 500, 5) == sea
    assert len(_draft(page)) == 4
    page.locator('#shape-accept').click()
    page.locator('.create-make-option:has(#create-make-quick)').click()
    expect(page.locator('#btn-build-shape')).to_have_text('Review changes')
    page.locator('#btn-build-shape').click()
    _ready(page)
    expect(page.locator('#shape-size')).to_have_text('200 × 100')
    expect(page.locator('#shape-status')).to_contain_text('Review the matched pieces')
    page.locator('#shape-accept').click()
    assert page.evaluate('state.candidateShapes.at(-1).accepted.frame.width') == 200


def test_poleward_drag_changes_bands_and_climate_before_release(candidate_grid, small_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    with page.expect_response('**/api/preview/shape') as opened:
        page.locator('#btn-candidate-shape').click()
    _ready(page)
    view = opened.value.json()
    note = page.locator('#shape-heat-note')
    expect(note).to_have_attribute('data-refined', 'true', timeout=30000)
    canvas = page.locator('#shape-map')
    bounds = canvas.bounding_box()
    scale = min(bounds['width']/2, bounds['height'])
    cx, cy = bounds['x']+bounds['width']/2, bounds['y']+bounds['height']/2
    piece = next(p for p in view['parts'] if abs(p['anchor'][1]-45)<10 and p['cells']>2)
    x, y = piece['anchor']
    start = (cx+scale*((x+.5)/90-1), cy+scale*((y+.5)/90-.5))
    page.mouse.move(*start)
    page.mouse.down()
    picked = page.locator('#shape-picked-area')
    expect(picked).to_be_visible()
    polar = page.locator('#shape-band-2')
    before = polar.inner_text()
    def colour_at(x, y):
        return canvas.evaluate("""(c,p) => {
          const b=c.getBoundingClientRect();
          return Array.from(c.getContext('2d').getImageData(p[0]-b.left,p[1]-b.top,1,1).data);
        }""", [x,y])
    warm = colour_at(*start)
    target = (start[0], cy-scale*.42)
    page.mouse.move(*target, steps=8)
    expect(note).to_contain_text('Approximate area')
    expect(polar).not_to_have_text(before)
    assert colour_at(*target) != warm
    assert not _draft(page)
    page.keyboard.press('Escape')
    page.mouse.up()
    expect(polar).to_have_text(before)
    assert not _draft(page)


def _open_copy(page, button):
    expect(page.locator(button)).to_be_visible(timeout=3000)
    with page.expect_response(lambda r: r.url.endswith('/api/preview/shape')
                              and r.request.post_data_json.get('terrain_import'), timeout=90000) as opened:
        page.locator(button).click()
    response = opened.value
    assert response.ok, response.text()[:300]
    _ready(page)
    expect(page.locator('#shape-copy-note')).to_be_visible()
    return response.json()['sheet']


# Its build runs in its own process, so the grid is Sketch's own: the
# smallest shipping tier, no smaller than the card's 240 × 120.
def test_imported_card_moves_on_a_copy_and_keeps_the_original(atlas_page, atlas_server):
    import hashlib
    import json
    from e2e.test_import_candidates_flow import _coastline, _import, _open_candidates, _find, open_create

    page = open_create(atlas_page)
    source = _coastline()
    _import(page, 'islands.png', source)
    page.locator('[data-confirm-import]').click()
    atlas_page.open_create_step('own-build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    _open_candidates(atlas_page)
    _find(page)
    card = page.locator('#import-choices-grid .candidate-card').nth(2)
    seed = int(card.get_attribute('data-seed'))
    card.locator('.candidate-pick').click()
    _open_copy(page, '#btn-import-shape')
    page.locator('#shape-list').select_option(index=0)
    page.locator('#shape-join').check()
    page.locator('#shape-map').focus()
    for key in ['Shift+ArrowRight', 'Enter']:
        page.keyboard.press(key)
    _ready(page)
    move, = _draft(page)
    assert move['destination'] != move['pivot']
    page.locator('#shape-close').click()
    expect(card.locator('.candidate-pick')).to_have_attribute('aria-checked', 'true')
    _open_copy(page, '#btn-import-shape')
    expect(page.locator('#shape-label')).to_have_text('Edited')
    page.locator('#shape-accept').click()
    expect(page.locator('#shape-build-image')).to_be_visible()
    _open_copy(page, '#btn-build-shape')
    page.locator('#shape-back').click()
    expect(page.locator('#btn-import-shape')).to_be_visible()
    expect(page.locator('#btn-import-shape')).to_contain_text('Edited')
    expect(card.locator('.candidate-name')).to_contain_text('Original')
    if atlas_page.viewport['name'] == 'minimum':
        for language in ('de', 'pl', 'es', 'fr', 'pt', 'en'):
            page.locator('[data-app-settings-launcher]:visible').click()
            page.locator('#interface-language').select_option(language)
            page.wait_for_function('lang => document.documentElement.lang === lang', arg=language)
            page.locator('[data-app-settings-close]').click()
            assert page.locator('#create-stage-choices .create-stage-foot').evaluate('''el =>
              el.scrollWidth <= el.clientWidth + 1 && [...el.querySelectorAll("button")].every(b =>
                !b.offsetWidth || b.scrollWidth <= b.clientWidth + 1)'''), language
    page.locator('#btn-import-choices-build').click()
    if atlas_page.viewport['name'] != 'desktop':
        return
    with page.expect_response('**/api/generate', timeout=90000) as started:
        page.locator('#btn-generate-full').click()
    response = started.value
    assert response.ok, response.text()[:300]
    body = response.request.post_data_json
    assert body['seed'] == body['candidate']['seed'] == seed
    assert body['own_map'] == 'copy' and body['candidate_shape']['operations'][0]['id'] == move['id']
    page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=300000)
    atlas_page.wait_for_map_ready(timeout=60000)
    # An untitled Build is renamed after the job generates its world name.
    world = page.locator('#generation-modal').get_attribute('data-job-world-id')
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world}"]').click()
    page.wait_for_function("id => state.activeWorldId === id", arg=world)
    atlas_page.wait_for_map_ready(timeout=60000)
    folder = atlas_server.data_root / 'worlds' / world
    original = folder / 'source_map_original.png'
    assert hashlib.sha256(source).digest() == hashlib.sha256(original.read_bytes()).digest()
    saved = json.loads((folder / 'candidate_shape.json').read_text())
    assert saved['shape'] == body['candidate_shape']
    assert saved['result']['protected_cells'] and not saved['result']['lost_cells']
    assert json.loads((folder / 'candidate_promise.json').read_text())['inputs_match']


@pytest.mark.parametrize('kind', ['drawn', 'fixed', 'placed', 'kept'])
def test_own_map_copy_can_always_return_to_the_source(atlas_page, small_grid, tmp_path, kind):
    from e2e.test_import_candidates_flow import (_coastline, _import, _settled, _find, open_create,
                                                 _drawn_cards, _fixed_cards, _no_clipping)
    from e2e.test_import_outcomes_flow import _heightmap

    if kind in ('fixed', 'drawn'):
        if kind == 'drawn':
            page = _drawn_cards(atlas_page)
            _find(page)
            page.locator('#import-choices-grid .candidate-pick').first.click()
        else:
            page = _fixed_cards(atlas_page)
        opener = '#btn-import-shape'
        _no_clipping(page)
    else:
        page = open_create(atlas_page)
        data = _coastline() if kind == 'placed' else _heightmap(tmp_path / 'height.png').read_bytes()
        _import(page, 'ground.png', data)
        page.locator('[data-confirm-import]').click()
        if kind == 'placed':
            atlas_page.open_create_step('placement')
            region = page.locator('[data-import-extent][value="region"]')
            if not region.is_checked():
                with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
                    region.check()
                _settled(page)
        else:
            atlas_page.open_create_step('details')
            page.locator('.import-outcome-choice', has_text='Keep my land and heights').click()
            page.wait_for_function("state.terrainImportUpload.interpretation.outcome === 'as_supplied'")
        atlas_page.open_create_step('own-build')
        opener = '#btn-build-shape'
    before = page.evaluate('state.terrainImportUpload.data_url')
    info = _open_copy(page, opener)
    assert info['plates'] == (kind == 'fixed')
    assert bool(info['kept']) == (kind == 'kept')
    if kind == 'placed':
        assert 0 < info['covered'] < 180 * 90
    assert page.locator('#shape-panel').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.locator('#shape-back').click()
    expect(page.locator('#create-stage-choices')).to_be_visible()
    assert page.evaluate('state.terrainImportUpload.data_url') == before
    assert _draft(page) == []


def _stroke(page, tool, points, **settings):
    page.locator('#shape-tool').select_option(tool)
    for field, value in settings.items():
        page.locator('#shape-'+field).fill(str(value))
    for lon, lat in points:
        page.locator('#shape-x').fill(str(lon))
        page.locator('#shape-y').fill(str(lat))
        page.locator('#shape-point').click()
    page.locator('#shape-finish').click()
    _ready(page)


def test_island_chain_looks_reroll_undo_and_move(atlas_page, atlas_server, candidate_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    real = atlas_page.viewport['name'] == 'desktop'
    if real:
        page.locator('#btn-create-to-choose').click()
        page.locator('.create-make-option:has(#create-make-sketch)').click()
        page.locator('#btn-build-shape').click()
    else:
        page.locator('#btn-candidate-shape').click()
    _ready(page)
    _stroke(page, 'erase', [(-100,0),(-40,0)], radius=4200)
    for look in ('volcanic','skerries','atolls','fragments'):
        page.locator('#shape-tool').select_option('archipelago')
        page.locator('#shape-chain-look').select_option(look)
        _stroke(page, 'archipelago', [(-100,0),(-40,0)], **{'chain-count':4, 'chain-min':520, 'chain-max':720})
        assert _draft(page)[-1]['look'] == look
        group = page.locator('#shape-group')
        original = group.input_value()
        assert original == _draft(page)[-1]['id']
        page.locator('#shape-reroll').click()
        _ready(page)
        assert group.input_value() == original
        assert _draft(page)[-1]['kind'] == 'reroll'
        page.locator('#shape-undo').click()
        _ready(page)
        assert _draft(page)[-1]['id'] == original
        if look != 'fragments':
            page.locator('#shape-undo').click()
            _ready(page)
            expect(group).to_be_hidden()
    page.locator('#shape-whole').click()
    expect(page.locator('#shape-tool')).to_have_value('move')
    page.locator('#shape-lat').fill('10')
    page.locator('#shape-apply').click()
    _ready(page)
    assert len(_draft(page)[-1]['targets']) >= 4
    page.locator('#shape-accept').click()
    expect(page.locator('#shape-build-image')).to_be_visible()
    if real:
        import json
        import numpy as np
        from test_sculpt_protection_flow import raise_sculptor

        with page.expect_response('**/api/generate', timeout=60000) as reply:
            page.locator('#btn-generate-full').click()
        world = reply.value.json()['world_id']
        page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=300000)
        atlas_page.wait_for_map_ready(timeout=60000)
        folder = atlas_server.data_root / 'worlds' / world
        with np.load(folder / 'world_data.npz', allow_pickle=False) as data:
            members = json.loads(data['island_families'].tobytes())
        assert [m['id'] for m in members] == [f'{original}:{i}' for i in range(1, 5)]
        assert all(m['runs'] for m in members)
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world}"]').click()
        page.wait_for_function('id => state.activeWorldId === id', arg=world)
        atlas_page.wait_for_map_ready(timeout=60000)
        raise_sculptor(page)
        page.get_by_label('Sculpt tool', exact=True).select_option('move-island')
        page.wait_for_function('window.mapEditor.live?.ready')
        assert page.evaluate('window.mapEditor.live.families') == members
        page.locator('#editor-chain-scope').select_option('group')
