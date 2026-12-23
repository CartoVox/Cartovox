"""The author can explore the map while the library is still being written."""
import threading

import pytest
from playwright.sync_api import expect
from browser_helpers import wait_for_answer


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", "laptop", "minimum", reason="the publication controls must fit beside the map")
def test_write_library_while_map_is_open(atlas_page, monkeypatch):
    from world import publication_work

    # Keep the tail open across the test, exercising the real head, polling,
    # pause and resume routes without holding a simulation in memory.
    progress = {'state': 'writing', 'pending': ['goods', 'cities', 'vault']}

    def status(_directory, action=None):
        if action:
            progress['state'] = {'pause': 'paused', 'resume': 'writing'}[action]
        return dict(progress)

    ready = threading.Event()
    waiting = threading.Event()

    def wait(_directory, only_listed=False):
        waiting.set()
        return ready.wait(30)

    monkeypatch.setattr(publication_work, 'wait', wait)
    monkeypatch.setattr(publication_work, 'status', status)
    page = atlas_page.page
    german = atlas_page.viewport["name"] == "minimum"
    if german:
        atlas_page.set_theme("light")
        page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    try:
        atlas_page.open_fixture_world()
        strip = page.locator('#publication-strip')
        toggle = strip.get_by_role('button')
        expect(strip).to_contain_text('Kompendium' if german else 'Compendium')
        assert strip.evaluate('el => el.scrollWidth <= el.clientWidth')
        toggle.click()
        expect(strip).to_contain_text('Das Speichern pausiert' if german else 'Writing is paused')
        toggle.click()
        expect(strip).to_contain_text('Noch in Arbeit' if german else 'Still writing')
        progress.update(state='failed', error='space', pending=['goods', 'cities', 'vault', 'checks'])
        expect(strip).to_contain_text("Speicherplatz" if german else "Not enough disk space")
        expect(strip).to_contain_text("Kompendium" if german else "Compendium")
        toggle.click()
        # Opening the map needs no library lease. Reading the Gazetteer
        # does, and resumes when its inputs have been written.
        page.evaluate("""() => {
          window.testGazetteer = fetch('/api/worlds/' + state.activeWorldId + '/gazetteer')
            .then(response => response.status);
        }""")
        assert waiting.wait(5)
    finally:
        ready.set()
    assert page.evaluate('() => window.testGazetteer') == 200
    progress['state'] = 'complete'
    expect(strip).to_contain_text("Alle Dateien bereit" if german else "All files ready", timeout=15000)
    expect(strip).to_be_hidden(timeout=15000)
    atlas_page.wait_for_map_ready()


@pytest.mark.viewports("desktop", "minimum", reason="single sheet controls in the wide and stacked readers")
def test_only_the_requested_plate_is_drawn(atlas_page):
    import json
    import re

    page, world = atlas_page.page, atlas_page.server.world_dir
    fields = (world/'world_data.npz').read_bytes()
    config_path = world/'world_config.json'
    config = json.loads(config_path.read_text())
    config.update(plate_width_world=480, atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(config))
    summary_path = world/'world_summary.json'
    summary = json.loads(summary_path.read_text())
    summary['atlas_render'] = dict(on_demand=True, available_later=True,
                                   selection={'label_output': 'named'}, deferred=[
        dict(file=key, title=title, kind='world', mode='world', region=None, width_px=480)
        for key, title in [('one', 'First view'), ('two', 'Second view')]])
    summary_path.write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    page.locator('#deferred-atlas-plate').select_option('two')
    assert not list((world/'plates').glob('two.*'))
    with page.expect_response('**/atlas/render-deferred') as response:
        page.locator('#btn-open-deferred-plate').click()
    assert response.value.request.post_data_json["only_plate"] == 'two'
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
      && !state.isGenerating
    """, timeout=60_000)
    page.locator('#btn-close-modal').click()
    expect(page.locator('#atlas-plate-img')).to_have_attribute('src', re.compile(r'/two\.'))
    later = json.loads(summary_path.read_text())['atlas_render']['deferred']
    assert [plate['file'] for plate in later] == ['one']
    assert not list((world/'plates').glob('one.*'))
    assert (world/'world_data.npz').read_bytes() == fields


@pytest.mark.viewports("minimum", reason="the real Quick build runs once in the smallest desktop window")
def test_quick_opens_sketch_then_updates_the_same_map(atlas_page):
    """The map, a saved note and an open tab outlive both worker processes."""
    from e2e.test_brief_describe_choices_flow import _describe

    page = _describe(atlas_page)
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('7')
    page.locator('.create-make-option:has(#create-make-quick)').click()
    with page.expect_response('**/api/generate') as submitted:
        page.locator('#btn-generate-full').click()
    assert submitted.value.ok and submitted.value.request.post_data_json['tier'] == 'quick'
    strip = page.locator('#publication-strip')
    expect(strip).to_contain_text('Refining to Quick', timeout=300_000)
    expect(page.locator('#generation-modal')).to_be_hidden(timeout=60_000)
    page.wait_for_function("""() => state.activeWorldData?.manifest?.resolved_config?.width === 360
        && state.mapCatalog?.some(view => view.id === state.activeLayer)""", timeout=60_000)
    first = page.evaluate("""() => {
        window.firstMap = document.querySelector('#map-viewport');
        const view = state.mapCatalog.find(v => v.id === state.activeLayer);
        return [state.activeWorldId, view.id, view.resolution?.tiles?.revision, view.url];
    }""")
    expect(strip.get_by_role('button')).to_have_text('Keep Sketch')
    for theme in ('light', 'dark'):
        atlas_page.set_theme(theme)
        assert strip.evaluate("""el => [el, ...el.children].every(n =>
            n.scrollWidth <= n.clientWidth + 1 && n.scrollHeight <= n.clientHeight + 1
            && n.getBoundingClientRect().bottom <= innerHeight)""")
    strip.get_by_role('button').click(trial=True)
    assert page.evaluate("""async id => (await fetch('/api/worlds/' + id, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({notes: 'Written while refining'})
    })).ok""", first[0])
    expect(strip).to_be_hidden(timeout=600_000)
    assert page.evaluate("state.activeWorldData.manifest.resolved_config.width") == 720
    assert page.evaluate("""([id, layer, revision, url]) => {
        const view = state.mapCatalog.find(v => v.id === state.activeLayer);
        return window.firstMap === document.querySelector('#map-viewport')
          && state.activeWorldId === id && view.id === layer
          && (view.url !== url || view.resolution?.tiles?.revision !== revision)
          && state.activeWorldData.notes === 'Written while refining';
    }""", first)
    # The names are the refined world's, not the Sketch's on finer ground.
    wait_for_answer(page, """async () => {
        const layer = document.getElementById('map-name-layer');
        const read = await (await fetch(`/api/worlds/${state.activeWorldId}/map-names?z=${layer.dataset.zoom}`)).json();
        const known = new Set(read.labels.map(label => label.text.toUpperCase()));
        const drawn = [...layer.querySelectorAll('g.map-name')].map(name => name.textContent.toUpperCase());
        return drawn.length > 0 && drawn.every(name => known.has(name));
    }""", timeout=30)


@pytest.mark.viewports("desktop", "minimum", reason="Keep Sketch must stay reachable in the smallest window")
def test_stop_refinement_keeps_the_map(atlas_page, monkeypatch):
    from world import publication_work

    actions = []

    def status(_directory, action=None):
        if action:
            actions.append(action)
        if actions:
            return {'state': 'complete'}
        return {'state': 'complete', 'refining': 'full', 'percent': 43}

    monkeypatch.setattr(publication_work, 'status', status)
    page = atlas_page.page
    german = atlas_page.viewport['name'] == 'minimum'
    if german:
        atlas_page.set_theme('light')
        page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    atlas_page.open_fixture_world()
    strip = page.locator('#publication-strip')
    expect(strip).to_contain_text('Voll' if german else 'Full')
    expect(strip).to_contain_text('43')
    # Said while the Sketch, and the names on it, can still be kept.
    expect(strip).to_contain_text('Ortsnamen können sich noch ändern' if german else 'Place names may still change')
    assert strip.evaluate('el => el.scrollWidth <= el.clientWidth')
    # The strip lies beside the rail, as a build's dock does: it covered Help.
    assert page.evaluate("""() => {
      const strip = document.getElementById('publication-strip').getBoundingClientRect();
      return [...document.querySelectorAll('.app-header .header-actions button')].filter(button => {
        const box = button.getBoundingClientRect();
        return box.width && box.bottom > strip.top && box.right > strip.left; }).map(button => button.innerText);
    }""") == []
    world = page.evaluate('state.activeWorldId')
    strip.get_by_role('button', name='Skizze behalten' if german else 'Keep Sketch').click()
    expect(strip).to_be_hidden()
    assert actions == ['stop-refining']
    assert page.evaluate('state.activeWorldId') == world


@pytest.mark.viewports("desktop", reason="which record the app holds does not depend on the window")
def test_an_edit_saved_as_refinement_ends_is_not_put_back(atlas_page, monkeypatch):
    """The finished refinement refreshes the map, then the Library. A name saved
    meanwhile used to be replaced by the record read before it."""
    from world import publication_work

    monkeypatch.setattr(publication_work, 'status', lambda _directory, action=None: {'state': 'complete'})
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world = page.evaluate("state.activeWorldId")
    page.route(f"**/api/worlds/{world}", lambda route: route.fulfill(json={
        "id": world, "names_revision": "read before", "manifest": {"resolved_config": {"width": 2}}}))
    held = page.evaluate("""async () => {
      const own = {activeWorldId: state.activeWorldId, worldMapShown: Promise.resolve()};
      const head = {id: state.activeWorldId, record_part: 'head', publication: {refining: 'quick', percent: 99},
        manifest: {resolved_config: {width: 1}}};
      own.activeWorldData = head;
      const shown = [];
      const none = async () => {};
      const actions = {loadMapCatalog: none, renderStatsStrip: none, loadSimulationHealth: none,
        loadWorldExploration: none, renderWorldDashboard: world => shown.push(world.names_revision),
        // The author's rename is answered while the Library is read again.
        loadArchive: async () => { own.activeWorldData = {...own.activeWorldData, names_revision: 'renamed'}; }};
      const visit = new AbortController();
      AtlasWorldOpening.create({t: key => key, actions, state: own}).watchPublication(head, visit.signal);
      while (!shown.length) await new Promise(done => setTimeout(done, 50));
      visit.abort();
      return [own.activeWorldData.names_revision, ...shown];
    }""")
    assert held == ['renamed', 'renamed']
