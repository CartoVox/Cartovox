"""Undo survives a reload in the author-facing editors, and never outlives its document."""
from functools import partial
from e2e.browser_helpers import manuscript_command
import json
from pathlib import Path

import pytest
from test_cartography_flow import _open_render

from conftest import open_object_panel, reveal

pytestmark = pytest.mark.e2e


def _saved(page):
    page.wait_for_function(
        "document.querySelector('#map-document-status').textContent.startsWith('Saved with')")


def _kept(page, prefix, steps=None, *, undo=None, redo=None, base=None):
    """Await actual IndexedDB metadata, including the saved revision when needed."""
    return page.evaluate("""async ({prefix, steps, undo, redo, base}) => {
      const deadline = performance.now() + 15000;
      while (true) {
        const rows = (await AtlasPersistentUndo.store().list()).filter(row => row.key.startsWith(prefix));
        const found = rows.find(row => (steps === null || row.undo + row.redo === steps)
          && (undo === null || row.undo === undo) && (redo === null || row.redo === redo)
          && (base === null || row.base === base));
        if (found) return found;
        if (performance.now() >= deadline) throw Error('No matching undo metadata was kept under ' + prefix);
        await new Promise(resolve => requestAnimationFrame(resolve));
      }
    }""", {'prefix': prefix, 'steps': steps, 'undo': undo, 'redo': redo, 'base': base})


def _object_count(page):
    return page.locator('#render-object-list option').count()


@pytest.mark.viewports('desktop', reason='layouts are covered by the Render Studio journeys; this is about what is kept')
def test_render_studio_undo_survives_reload_and_stale_history_is_set_aside(atlas_page):
    page = _open_render(atlas_page)
    open_object_panel(page)
    start = _object_count(page)
    for _ in range(3):
        page.locator('#render-object-kind').select_option('rectangle')
        page.locator('#btn-object-add').click()
    assert _object_count(page) == start + 3
    _saved(page)
    _kept(page, 'render-studio:world:', steps=3)

    atlas_page.reload()
    page = _open_render(atlas_page)
    open_object_panel(page)
    # Undo and Redo stay in sight above Render Studio's tasks: nothing has to
    # be opened to reach them, and the map document disclosure stays closed.
    undo = page.locator('#btn-object-undo')
    undo.wait_for(state='visible')
    assert not page.locator('.render-document-details').evaluate('el => el.open')
    assert page.locator('#btn-map-document-save').is_visible()
    page.wait_for_function("!document.querySelector('#btn-object-undo').disabled", timeout=15_000)
    assert _object_count(page) == start + 3
    for step in range(3):
        undo.click()
        assert _object_count(page) == start + 2 - step
    assert undo.is_disabled()
    redo = page.locator('#btn-object-redo')
    redo.click()
    assert _object_count(page) == start + 1
    _saved(page)
    # Let the kept history catch up with the redo, then change the document
    # behind the page's back: another window, or the server.
    manifest = atlas_page.server.world_dir / 'map_documents/map-composition.json'
    revision = json.loads(manifest.read_text())['revision']
    _kept(page, 'render-studio:world:', steps=3, undo=1, redo=2, base=str(revision))
    result = page.evaluate("""async revision => {
      const world = new URLSearchParams(location.search).get('world') || state?.activeWorldId;
      const id = 'composition';
      const read = await fetch(`/api/worlds/world_professionalization/map-documents?id=${id}`).then(r => r.json());
      const settings = read.document.settings;
      settings.appearance.objects = settings.appearance.objects.slice(0, -1);
      const response = await fetch('/api/worlds/world_professionalization/map-documents', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id, revision, name: read.document.name, settings}),
      });
      return response.status;
    }""", revision)
    assert result == 200
    atlas_page.reload()
    page = _open_render(atlas_page)
    open_object_panel(page)
    page.wait_for_function(
        "document.querySelector('#render-command-history-status').textContent.includes('set aside')",
        timeout=15_000)
    assert page.locator('#btn-object-undo').is_disabled()
    assert page.locator('#btn-object-redo').is_disabled()
    assert _object_count(page) == start
    remaining = page.evaluate("""async () => (await AtlasPersistentUndo.store().list())
      .filter(row => row.key.startsWith('render-studio:world:')).length""")
    assert remaining == 0


def _open_draw(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-stage").wait_for(state="visible")
    return page


def _paint(page, x, y):
    point = page.evaluate("""([x, y]) => {
      const s = worldCanvasDomain.state;
      const r = document.getElementById('world-canvas-stage').getBoundingClientRect();
      const p = AtlasWorldCanvas.canvasToScreen(s.view, x, y);
      return {x: r.x + p[0], y: r.y + p[1]};
    }""", [x, y])
    page.mouse.click(point["x"], point["y"])


def _cell(page, x, y):
    return page.evaluate("([x, y]) => worldCanvasDomain.state.field[y * worldCanvasDomain.state.width + x]", [x, y])


@pytest.mark.viewports('desktop', reason='the canvas layout is covered elsewhere; this is about what is kept')
def test_world_canvas_undo_survives_reload_and_a_changed_draft_sets_it_aside(atlas_page):
    page = _open_draw(atlas_page)
    spots = [(200, 150), (500, 250), (800, 350)]
    before = [_cell(page, x, y) for x, y in spots]
    for x, y in spots:
        _paint(page, x, y)
    painted = [_cell(page, x, y) for x, y in spots]
    assert all(after > was for after, was in zip(painted, before))
    assert page.evaluate("async () => await worldCanvasDomain.flushDraft()")
    _kept(page, "world-canvas:", steps=3)

    atlas_page.reload()
    page = _open_draw(atlas_page)
    page.wait_for_function("!document.getElementById('world-canvas-undo').disabled", timeout=15_000)
    recovered = [_cell(page, x, y) for x, y in spots]
    assert recovered == painted
    assert page.evaluate("worldCanvasDomain.state.history.length") == 3
    for index in (2, 1, 0):
        page.locator("#world-canvas-undo").click()
        x, y = spots[index]
        assert _cell(page, x, y) == pytest.approx(before[index], abs=1e-6)
    assert page.locator("#world-canvas-undo").is_disabled()
    page.locator("#world-canvas-redo").click()
    assert _cell(page, *spots[0]) == pytest.approx(painted[0], abs=1e-6)
    assert page.evaluate("async () => await worldCanvasDomain.flushDraft()")
    _kept(page, "world-canvas:", steps=3, undo=1, redo=2)

    # Another window saves a different disk draft after this page's edits settle.
    # The browser cache is only a recovery aid; disk is the current authority.
    result = page.evaluate("""async () => {
      const {id} = JSON.parse(localStorage.getItem('cartovox.worldCanvasDraft.identity'));
      const read = await fetch('/api/drawing-drafts', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'read', id}),
      }).then(response => response.json());
      const row = read.draft, draft = JSON.parse(row.text);
      draft.strokes = (draft.strokes || 0) + 7;
      const response = await fetch('/api/drawing-drafts', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'save', id, revision: row.revision,
          name: row.name, kind: 'draft', text: JSON.stringify(draft)}),
      });
      return {status: response.status, strokes: draft.strokes};
    }""")
    assert result['status'] == 200
    atlas_page.reload()
    page = _open_draw(atlas_page)
    page.wait_for_function(
        "String(worldCanvasDomain.state.notice?.text || '').includes('set aside')", timeout=15_000)
    assert page.locator("#world-canvas-undo").is_disabled()
    assert page.locator("#world-canvas-redo").is_disabled()
    assert page.evaluate("worldCanvasDomain.state.strokes") == result['strokes']
    print('drawing durable recovery:', {'painted': painted, 'recovered': recovered,
          'external_save_status': result['status'], 'external_strokes': result['strokes'],
          'notice': page.evaluate("worldCanvasDomain.state.notice.text")})



def _settlement_names(page, ids):
    return page.evaluate("""ids => {
      const rows = new Map(window.AtlasSettlementImport.source().geojson.features.map(f => [f.id, f]));
      return ids.map(id => rows.get(id)?.properties?.name || '');
    }""", ids)


@pytest.mark.viewports('desktop', reason='layout is covered by the settlement journeys; this is about what is kept')
def test_settlement_editor_undo_survives_reload_and_a_replaced_draft_sets_it_aside(atlas_page):
    from test_settlement_generation_flow import open_generator, generate
    from test_settlement_editor_flow import edited
    from conftest import reveal
    page = open_generator(atlas_page)
    generate(page)
    houses = page.evaluate("""() => window.AtlasSettlementImport.source().geojson.features
      .filter(f => f.properties.kind === 'house').slice(0, 3).map(f => f.id)""")
    assert len(houses) == 3
    before = _settlement_names(page, houses)
    for index, house in enumerate(houses):
        reveal(page, '#edit-search')
        page.locator('#edit-search').fill(house)
        page.locator('#edit-list button').first.click()
        page.locator('#edit-name').fill(f'Kept house {index}')
        reveal(page, '#edit-apply')
        page.get_by_role('button', name='Apply feature details', exact=True).click()
        edited(page)
    after = _settlement_names(page, houses)
    assert after != before and all(name.startswith('Kept house') for name in after), after
    _kept(page, 'settlement-editor:', steps=3)

    page.reload()
    page.locator('#gen-recover').click()
    page.wait_for_function("!document.querySelector('#edit-undo').disabled", timeout=60_000)
    assert _settlement_names(page, houses) == after
    for index in (2, 1, 0):
        reveal(page, '#edit-undo')
        page.get_by_role('button', name='Undo edit', exact=True).click()
        page.wait_for_function("([ids, index, name]) => { const f = window.AtlasSettlementImport.source().geojson.features.find(row => row.id === ids[index]); return (f?.properties?.name || '') === name; }",
                               arg=[houses, index, before[index]], timeout=60_000)
    assert page.locator('#edit-undo').is_disabled()
    reveal(page, '#edit-redo')
    page.get_by_role('button', name='Redo edit', exact=True).click()
    page.wait_for_function("([id, name]) => window.AtlasSettlementImport.source().geojson.features.find(row => row.id === id)?.properties?.name === name",
                           arg=[houses[0], after[0]], timeout=60_000)
    _kept(page, 'settlement-editor:', steps=3)

    # Another tab edits the recovery draft behind this page's back.
    page.evaluate("""id => new Promise((resolve, reject) => {
      const request = indexedDB.open('cartovox-settlement-generator', 1);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const tx = request.result.transaction('drafts', 'readwrite'), table = tx.objectStore('drafts');
        const get = table.get('last');
        get.onsuccess = () => {
          const draft = get.result;
          draft.semantic.features.find(f => f.id === id).properties.name = 'Renamed in another tab';
          table.put(draft, 'last');
        };
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => reject(tx.error);
      };
    })""", houses[1])
    page.reload()
    page.locator('#gen-recover').click()
    page.wait_for_function(
        "document.querySelector('#edit-status').textContent.includes('set aside')", timeout=60_000)
    assert page.locator('#edit-undo').is_disabled()
    assert page.locator('#edit-redo').is_disabled()


def _open_deep_time(page):
    page.evaluate("switchTab('history')")
    page.locator("#tab-history.active").wait_for(state="visible")
    stage_door = page.locator("#btn-open-history-editor-stage")
    (stage_door if stage_door.is_visible()
     else page.locator("#btn-open-history-editor")).click()
    canvas = page.locator("#history-mask-canvas")
    canvas.wait_for(state="visible")
    canvas.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    return canvas


def _land_share(page):
    return page.locator("#history-land-share").inner_text()


def _crust_digest(page):
    return page.evaluate("""() => {
      const c = document.getElementById('history-mask-canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let h = 0; for (let i = 0; i < d.length; i += 4) h = (h * 31 + d[i] + d[i + 1] * 7 + d[i + 2] * 13) >>> 0;
      return h;
    }""")


@pytest.mark.viewports('desktop', reason='layout is covered by the Deep Time journeys; this is about what is kept')
def test_deep_time_drawing_and_its_undo_survive_reload(atlas_page):
    page = atlas_page.page
    canvas = _open_deep_time(page)
    page.locator('#history-generated').click()
    page.wait_for_function(
        "document.getElementById('history-mask-state').textContent === 'Generated outline'")
    page.locator("#history-brush-size").evaluate(
        "el => { el.value = '90'; el.dispatchEvent(new Event('input')); }")

    def stroke(y):
        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.1, box["y"] + box["height"] * y)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * y, steps=6)
        page.mouse.up()

    digests = [_crust_digest(page)]
    for y in (0.2, 0.5, 0.8):
        stroke(y)
        digests.append(_crust_digest(page))
    assert len(set(digests)) == 4
    _kept(page, "deep-time:", steps=4)

    atlas_page.reload()
    canvas = _open_deep_time(page)
    page.wait_for_function("!document.getElementById('history-undo').disabled", timeout=15_000)
    assert _crust_digest(page) == digests[3]
    for index in (2, 1, 0):
        page.locator("#history-undo").click()
        assert _crust_digest(page) == digests[index]
    assert page.locator("#history-mask-state").inner_text() == "Generated outline"
    page.locator("#history-undo").click()
    assert page.locator("#history-mask-state").inner_text() == "Blank canvas"
    assert page.locator("#history-undo").is_disabled()
    page.locator("#history-redo").click()
    assert _crust_digest(page) == digests[0]
    page.locator("#history-redo").click()
    assert _crust_digest(page) == digests[1]


@pytest.mark.viewports('desktop', reason='layout is covered by the Write journeys; this is about what is kept')
def test_manuscript_chapter_undo_survives_reload_and_a_server_edit_sets_it_aside(atlas_page):
    from e2e.browser_helpers import _remove_manuscript_fixture
    page = atlas_page.page
    book = "Kept undo book"
    _remove_manuscript_fixture(atlas_page, book)
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'

    command = partial(manuscript_command, page)

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'Kept',
                       'markdown': 'Opening line.\n'})

    def open_chapter():
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        editor = page.locator('#manuscript-editor-pane .manuscript-prose')
        editor.wait_for(state='visible')
        page.wait_for_function(
            "document.querySelector('#manuscript-editor-pane .manuscript-prose').textContent.includes('Opening line')")
        return editor

    def prose():
        return page.locator('#manuscript-editor-pane .manuscript-prose').inner_text().strip()

    editor = open_chapter()
    editor.click()
    page.keyboard.press('ControlOrMeta+End')
    texts = [prose()]
    for word in (' one', ' two', ' three'):
        page.keyboard.type(word)
        texts.append(prose())
        # Preserve real ProseMirror grouping: wait for this plugin's configured
        # group deadline, rather than assuming a fixed author pause duration.
        page.wait_for_function("""() => {
          const surface = manuscriptDomain.surface();
          const state = surface?.view?.state;
          const plugin = state?.plugins.find(plugin => plugin.key.startsWith('history$'));
          const history = plugin?.getState(state);
          return history && Date.now() > history.prevTime + plugin.spec.config.newGroupDelay;
        }""")
    assert texts[-1] == 'Opening line. one two three'
    page.wait_for_function("document.getElementById('manuscript-main-status').dataset.state === 'saved'", timeout=15_000)
    _kept(page, 'manuscript:world_professionalization:', steps=3)

    atlas_page.reload()
    editor = open_chapter()
    assert prose() == texts[-1]
    editor.click()
    # The history comes back a moment after the chapter opens; the undo it
    # replays is the author's first keystroke's worth of patience.
    page.wait_for_function("""() => {
      const surface = manuscriptDomain.surface();
      return surface?.kind === 'prosemirror' && AtlasEditorKit.undoDepth(surface.view.state) === 3;
    }""", timeout=15_000)
    for index in (2, 1, 0):
        page.keyboard.press('ControlOrMeta+z')
        page.wait_for_function("text => document.querySelector('#manuscript-editor-pane .manuscript-prose').innerText.trim() === text",
                               arg=texts[index], timeout=5_000)
    page.keyboard.press('ControlOrMeta+z')
    assert prose() == texts[0]
    page.keyboard.press('ControlOrMeta+Shift+z')
    page.wait_for_function("text => document.querySelector('#manuscript-editor-pane .manuscript-prose').innerText.trim() === text",
                           arg=texts[1], timeout=5_000)
    page.wait_for_function("document.getElementById('manuscript-main-status').dataset.state === 'saved'", timeout=15_000)
    _kept(page, 'manuscript:world_professionalization:', steps=3)

    # The chapter is changed on the server (another window, an import).
    listing = page.evaluate("async url => (await fetch(url)).json()", base + '/manuscript')
    target = next(row for row in listing['books'] if row['title'] == book)
    chapter = target['chapters'][0]
    command({'action': 'save_chapter', 'book': target['id'], 'chapter': chapter['file'],
             'markdown': 'Rewritten in another window.\n', 'base_version': chapter['version']})
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.wait_for_function(
        "document.querySelector('#manuscript-editor-pane .manuscript-prose')?.textContent.includes('Rewritten')")
    page.locator('.interaction-notice', has_text='Earlier undo steps set aside').first.wait_for(
        state='visible', timeout=15_000)
    page.locator('#manuscript-editor-pane .manuscript-prose').click()
    page.keyboard.press('ControlOrMeta+z')
    assert prose() == 'Rewritten in another window.'


@pytest.mark.viewports('desktop', reason='layout is covered by the Sculpt journeys; this is about what is kept')
def test_sculptor_undo_survives_reload_and_steps_over_a_changed_world_are_set_aside(atlas_page):
    from test_sculpt_protection_flow import raise_sculptor
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountains')
    page.wait_for_function("() => window.mapEditor.live?.ready === true")
    page.locator('#btn-minimize-sculptor').click()
    # Folding the Sculpt column gives its room back to the map, which refits
    # (726410e5), so the drawn frame is read after the fold, once all three
    # points land on the map rather than on the planet card or the rail.
    shares = (0.3, 0.45, 0.6)
    points = page.wait_for_function("""shares => {
      const frame = window.AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), window.AtlasEditorBridge.currentGeoFrame());
      const points = shares.map(share => [frame.left + frame.width * share, frame.top + frame.height * 0.5]);
      return points.every(([x, y]) => document.elementFromPoint(x, y)?.id === 'active-map-img') && points;
    }""", arg=list(shares)).json_value()
    for x, y in points:
        page.mouse.click(x, y)
    # Show the controls again: the fold is remembered across a reload, and
    # the folded rail holds the tool palette alone, not Undo and Redo.
    page.locator('#btn-minimize-sculptor').click()
    count = 'window.mapEditor.pendingEdits.elevation_nudges.length'
    assert page.evaluate(count) == 3
    key = 'fantasymap.pendingEdits.world_professionalization'
    assert len(page.evaluate(f"JSON.parse(localStorage.getItem('{key}')).history")) == 3

    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function(f"{count} === 3 && window.mapEditor.history.length === 3")
    for left in (2, 1, 0):
        page.locator('#btn-undo-edit').click()
        assert page.evaluate(count) == left
    assert page.locator('#btn-undo-edit').is_disabled()
    page.locator('#btn-redo-edit').click()
    assert page.evaluate(count) == 1

    # A step over the applied edits, kept against a revision the world has
    # since moved past (a rebuild, another window).
    page.evaluate(f"""() => {{
      const saved = JSON.parse(localStorage.getItem('{key}'));
      saved.history.push({{type: 'applied-change', before: [], after: []}});
      saved.historyRevision = 'r9999';
      localStorage.setItem('{key}', JSON.stringify(saved));
    }}""")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function(
        "document.getElementById('map-editor-feedback')?.textContent.includes('set aside')")
    assert page.evaluate("window.mapEditor.history.every(step => step.type !== 'applied-change')")
    assert page.evaluate(f"{count} === 1 && window.mapEditor.history.length === 1")


@pytest.mark.skipif(not __import__('os').environ.get('CARTOVOX_UNDO_MEASURE'),
                    reason='measurement run: set CARTOVOX_UNDO_MEASURE=1')
@pytest.mark.viewports('desktop', reason='one measurement')
def test_measure_a_crowded_scene_history(atlas_page, tmp_path):
    """Storage and restore time for forty steps of a 5,000-object scene."""
    import os
    from test_art_capacity_flow import open_scene
    from test_scene_capacity import capacity_appearance
    from test_scene_capacity_flow import load_recipe
    from conftest import reveal
    page = open_scene(atlas_page)
    load_recipe(page, tmp_path, capacity_appearance(5000))
    page.wait_for_function("document.querySelector('#render-object-count').textContent.startsWith('5000 / 5000')")
    _saved(page)
    before = page.evaluate("async () => (await navigator.storage.estimate()).usage")
    reveal(page, '#render-object-x')
    for index in range(40):
        page.evaluate("""index => {
          const x = document.querySelector('#render-object-x');
          x.value = String(20 + index); document.querySelector('#btn-object-apply').click();
        }""", index)
    _saved(page)
    _kept(page, 'render-studio:scene:', steps=40)
    row = page.evaluate("""async () => (await AtlasPersistentUndo.store().list())
      .find(row => row.key.startsWith('render-studio:scene:'))""")
    after = page.evaluate("async () => (await navigator.storage.estimate()).usage")
    timing = page.evaluate("""async key => {
      const store = AtlasPersistentUndo.create();
      const t0 = performance.now();
      const rows = await store.list();
      const meta = rows.find(r => r.key === key);
      const kept = await store.take(key, meta.base);
      const read = performance.now() - t0;
      const t1 = performance.now();
      await store.keep(key + ':copy', meta, {undo: kept.undo, redo: kept.redo});
      const write = performance.now() - t1;
      await store.remove(key + ':copy');
      return {read_ms: read, write_ms: write, steps: kept.undo.length};
    }""", row['key'])
    from test_standalone_scene_flow import navigating
    with navigating(atlas_page):
        page.reload()
    page.locator('#scene-list button').first.wait_for()
    page.evaluate('''() => {
      window.__undoTimes = {};
      const mark = () => {
        const status = document.querySelector('#map-document-status')?.textContent || '';
        const undo = document.querySelector('#btn-object-undo');
        if (!window.__undoTimes.opened && status.startsWith('Saved with')) window.__undoTimes.opened = performance.now();
        if (!window.__undoTimes.restored && undo && !undo.disabled) window.__undoTimes.restored = performance.now();
        if (!window.__undoTimes.restored) requestAnimationFrame(mark);
      };
      window.__undoTimes.clicked = performance.now();
      requestAnimationFrame(mark);
    }''')
    page.locator('#scene-list button').first.click()
    page.wait_for_function("window.__undoTimes.restored", timeout=120_000)
    times = page.evaluate('window.__undoTimes')
    report = {'kept_bytes_estimate': row['bytes'], 'steps': row['undo'],
              'storage_usage_delta': after - before, **timing,
              'open_to_saved_ms': round(times['opened'] - times['clicked']),
              'saved_to_undo_ms': round(times['restored'] - times['opened'])}
    print('crowded scene history:', report)
    out = os.environ.get('CARTOVOX_UNDO_MEASURE_OUT')
    if out:
        Path(out).write_text(json.dumps(report, indent=2))
    assert row['bytes'] < 48 * 1024 * 1024


@pytest.mark.skipif(not __import__('os').environ.get('CARTOVOX_UNDO_MEASURE'),
                    reason='measurement run: set CARTOVOX_UNDO_MEASURE=1')
@pytest.mark.viewports('desktop', reason='one measurement')
def test_measure_a_big_chapter_history(atlas_page):
    """Storage and restore time for a 20,000-word chapter with a full undo history."""
    page = atlas_page.page
    report = page.evaluate("""async () => {
      const kit = AtlasEditorKit, tools = AtlasManuscriptUndo;
      const plugins = [kit.history()];
      const words = Array.from({length: 20000}, (_, i) => 'word' + i).join(' ');
      const paragraphs = words.match(/(?:\\S+ ?){1,200}/g).join('\\n\\n');
      let state = kit.EditorState.create({doc: kit.parseMarkdown(paragraphs + '\\n'), plugins});
      const log = tools.createLog(kit); log.reset(state);
      let clock = 1000;
      for (let i = 0; i < 100; i++) {
        clock += 1000;
        const at = 1 + Math.floor(Math.random() * (state.doc.content.size - 2));
        const tr = state.tr.insertText(' edit' + i, state.doc.resolve(at).parent.isTextblock ? at : state.doc.content.size - 1);
        tr.setTime(clock);
        const before = state; state = state.apply(tr); log.track(tr, before, state);
      }
      const markdown = kit.serializeMarkdown(state.doc);
      const store = AtlasPersistentUndo.create();
      const record = log.snapshot();
      const t0 = performance.now();
      const meta = await store.keep('manuscript:measure', {scope: 'app', base: AtlasPersistentUndo.hashText(markdown)},
        {undo: record.done, redo: record.undone, extra: {base: record.base}}, {steps: 1000, bytes: 64 * 1024 * 1024});
      const write = performance.now() - t0;
      const t1 = performance.now();
      const kept = await store.take('manuscript:measure', AtlasPersistentUndo.hashText(markdown));
      const replayed = tools.replay(kit, {base: kept.extra.base, done: kept.undo, undone: kept.redo}, plugins, kit.schema);
      const same = kit.serializeMarkdown(replayed.doc) === markdown;
      const restore = performance.now() - t1;
      await store.remove('manuscript:measure');
      return {chars: markdown.length, groups: kit.undoDepth(replayed), bytes: meta.bytes,
              write_ms: Math.round(write), restore_ms: Math.round(restore), same};
    }""")
    print('big chapter history:', report)
    assert report['same'] and report['groups'] == 100


@pytest.mark.viewports('desktop', reason='the settings layout is covered elsewhere')
def test_clear_undo_history_forgets_kept_and_open_histories(atlas_page):
    page = _open_draw(atlas_page)
    _paint(page, 400, 200)
    _paint(page, 600, 300)
    _kept(page, "world-canvas:", steps=2)
    assert page.evaluate("worldCanvasDomain.state.history.length") == 2
    page.keyboard.press('Escape')
    page.evaluate("document.querySelector('[data-app-settings-launcher]').click()")
    page.locator('#app-settings').wait_for(state='visible')
    page.wait_for_function("document.getElementById('app-settings-host').getAttribute('aria-busy') !== 'true'")
    page.locator('.app-settings-tab[data-settings-section="data"]').click()
    usage = page.locator('#undo-history-usage')
    page.wait_for_function("document.getElementById('undo-history-usage').textContent.includes('1 undo history kept')")
    page.locator('#btn-clear-undo-history').click()
    modal = page.locator('#text-input-modal')
    modal.wait_for(state='visible')
    modal.get_by_role('button', name='Clear undo history', exact=True).click()
    page.wait_for_function("document.getElementById('undo-history-usage').textContent.startsWith('Cleared 1 undo history')")
    assert 'Cleared 1 undo history' in usage.inner_text()
    assert page.locator('#btn-clear-undo-history').is_disabled()
    assert page.evaluate("worldCanvasDomain.state.history.length") == 0
    assert page.evaluate("async () => (await AtlasPersistentUndo.store().list()).length") == 0
