"""Real startup and first-use workspace loading against an isolated library."""
import os
from pathlib import Path
import re
import select
import subprocess
import sys

import pytest

from scripts.startup_payload_policy import assert_library_budget

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / 'web' / 'index.html').read_text(encoding='utf-8')


@pytest.fixture(scope='module')
def server_data_root(tmp_path_factory):
    return tmp_path_factory.mktemp('workspace-loading')


@pytest.fixture(scope='module')
def server_url(server_data_root):
    data = server_data_root
    # A world's first /maps imports the map stack, and with it Matplotlib.
    # In an empty MPLCONFIGDIR that import builds the font cache, which on
    # macOS runs `system_profiler SPFontsDataType`: 8 s on an idle machine,
    # far longer on a busy one. /edits imports world.override, which needs
    # the same modules, so it waited on that import lock too, and a freshly
    # imported world's map never opened within the journey's waits. The
    # server shares the run's cache when it has one (the gates set it). The
    # app warms the map stack on a background thread when it starts; the
    # journey waits for that warm-up so its timings never include it.
    matplotlib_dir = os.environ.get('MPLCONFIGDIR') or str(data / 'mpl')
    env = dict(os.environ, CARTOVOX_DATA_DIR=str(data), MPLCONFIGDIR=matplotlib_dir)
    code = ("import studio; server, port=studio.create_server(port=0); "
            "studio.warm_map_stack().join(); "
            "print(f'http://127.0.0.1:{port}/',flush=True); server.serve_forever()")
    process = subprocess.Popen([sys.executable, '-u', '-c', code], cwd=ROOT, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        ready, _, _ = select.select([process.stdout], [], [], 120)
        assert ready, 'disposable startup server did not start'
        url = process.stdout.readline().strip()
        assert url.startswith('http://127.0.0.1:'), url
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
        process.stdout.close(); process.stderr.close()


@pytest.fixture
def page(playwright_browser, server_url):
    from desktop.version import APP_VERSION
    context = playwright_browser.new_context(viewport={'width':1440,'height':900})
    context.add_init_script('performance.setResourceTimingBufferSize(3000);')
    context.add_init_script(f"localStorage.setItem('cartovox.desktopWelcomeVersion', '{APP_VERSION}');")
    context.add_init_script(f"localStorage.setItem('cartovox.tourSeenVersion.v1', '{APP_VERSION}');")
    context.add_init_script("sessionStorage.setItem('cartovox.titleScreenSeen', '1');")
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(server_url, wait_until='domcontentloaded')
    page.wait_for_selector('#tab-archive[data-library-state="ready"]')
    yield page
    assert not errors, errors
    context.close()


def requested_scripts(page):
    return page.evaluate("() => performance.getEntriesByType('resource').filter(r=>new URL(r.name).pathname.endsWith('.js')).map(r=>new URL(r.name).pathname)")


def test_library_does_not_fetch_unopened_workspace_groups(page):
    scripts = requested_scripts(page)
    for name in ('manuscript.js','vendor/atlas-editor.min.js','chronicle.js','render-studio.js',
                 'world-canvas.js','editor.js','voxels.js','vendor/three.min.js','map-wrap.js',
                 'travel.js','campaign.js','lore-import.js','geologic-history.js',
                 'import-viewer.js','import-mosaic.js','map-exports.js','map-view-picture.js',
                 'map-dock.js','realms-control.js'):
        assert '/' + name not in scripts
    assert page.evaluate('typeof AtlasManuscript') == 'undefined'
    assert page.evaluate('typeof AtlasRenderStudio') == 'undefined'
    assert page.evaluate('typeof AtlasMapDock') == 'undefined'
    assert page.locator('#map-view-menu').count() == 0
    assert page.locator('#world-task-rail').count() == 0
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    # The budget is what the Library asked for before it painted. The
    # tooltip layer (the `hints` group, hover-only and grown by the control
    # explanations), the top bar's focus switch (the `focus-switch` group,
    # d37498469), Create's sheet (`brief`) and its routes (`create`) are
    # fetched once it has, while the page is idle (app-startup.js whenIdleAfterPaint), and
    # nothing else may be.
    report = page.evaluate("""() => {
      const paint = performance.getEntriesByName('cartovox.library.paint')[0].startTime;
      const rows = performance.getEntriesByType('resource')
        .filter(r=>new URL(r.name).pathname.endsWith('.js'));
      return {before: rows.filter(r=>r.startTime < paint).reduce((n,r)=>n+r.decodedBodySize,0),
        after: rows.filter(r=>r.startTime >= paint).map(r=>new URL(r.name).pathname)};
    }""")
    assert_library_budget(report['before'], "runtime decoded")
    from scripts.startup_payload_policy import LIBRARY_SCRIPT_BUDGET_BYTES
    assert LIBRARY_SCRIPT_BUDGET_BYTES - report['before'] >= 25_000
    # A script may belong to several groups ("brief history").
    wanted = {'hints', 'focus-switch', 'brief', 'create'}
    idle = {src for src, groups in re.findall(
        r'src="/?([^"]+\.js)"[^>]*data-workspace-asset="([^"]+)"', INDEX) if wanted & set(groups.split())}
    assert 'ui-hints.js' in idle and 'focus-switch.js' in idle and len(idle) > 1
    assert [path for path in report['after'] if path.lstrip('/') not in idle] == []


def test_changing_display_units_in_library_keeps_world_tools_unloaded(page):
    passive = page.evaluate("""async () => {
      const frames = climateLabDomain.hasFrames();
      const preview = erosionLabDomain.hasPreview();
      await Promise.all([frames, preview]);
      window.dispatchEvent(new CustomEvent('atlas:preferences-changed', {
        detail: {preferences: {appearance: {units: 'imperial'}}}
      }));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      return {frames: typeof frames === 'boolean' && frames,
              preview: typeof preview === 'boolean' && preview,
              synchronous: typeof frames === 'boolean' && typeof preview === 'boolean'};
    }""")
    assert passive == {'frames': False, 'preview': False, 'synchronous': True}
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    scripts = requested_scripts(page)
    # three.js is shared with the title backdrop and Create's globe preview,
    # which may arrive in the idle moment after the Library paints; only the
    # World workspace's own tools must stay unopened.
    for name in ('climate-lab.js', 'erosion-lab.js',
                 'world-exploration.js', 'editor.js', 'map-dock.js'):
        assert '/' + name not in scripts


def test_first_use_loads_manuscript_and_chronicle_once(page):
    page.evaluate("switchTab('manuscript')")
    page.wait_for_selector('#tab-manuscript.active')
    assert page.evaluate('typeof AtlasManuscript.create') == 'function'
    assert page.evaluate('typeof AtlasEditorKit') != 'undefined'
    page.evaluate("switchTab('chronicle')")
    page.wait_for_selector('#tab-chronicle.active')
    page.evaluate("switchTab('manuscript')")
    page.wait_for_selector('#tab-manuscript.active')
    assert requested_scripts(page).count('/manuscript.js') == 1
    assert requested_scripts(page).count('/chronicle.js') == 1
    assert '/render-studio.js' not in requested_scripts(page)


@pytest.mark.parametrize('destination', ['archive', 'gallery'])
def test_later_navigation_wins_while_scripts_are_loading(page, destination):
    page.evaluate("destination => { switchTab('manuscript'); switchTab(destination); }", destination)
    page.wait_for_function("workspaceAssets.isLoaded('manuscript')")
    page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
    assert page.locator(f'#tab-{destination}').evaluate("el=>el.classList.contains('active')")
    assert not page.locator('#tab-manuscript').evaluate("el=>el.classList.contains('active')")


def test_render_details_load_their_controller_on_first_open(page):
    page.evaluate("document.getElementById('render-studio').open=true")
    page.wait_for_function("typeof AtlasRenderStudio !== 'undefined'")
    page.wait_for_function("workspaceAssets.isLoaded('render')")
    assert page.evaluate('typeof AtlasRenderRecipes.create') == 'function'
    page.evaluate("document.getElementById('render-studio').open=false")
    page.evaluate("document.getElementById('render-studio').open=true")
    assert requested_scripts(page).count('/render-studio.js') == 1


def _failing(times):
    """A route that drops a file's first ``times`` requests: the loader
    asks for a dropped file once more by itself, so a workspace fails only
    when both requests are dropped."""
    failures = []

    def route_once(route):
        if len(failures) < times:
            failures.append(True)
            route.abort()
        else:
            route.continue_()
    return route_once


def test_failed_workspace_asset_can_be_retried_from_its_tab(page):
    page.route('**/manuscript-store.js*', _failing(2))
    page.evaluate("switchTab('manuscript')")
    page.wait_for_function("document.body.innerText.includes('Workspace could not open')")
    assert not page.evaluate("workspaceAssets.isLoaded('manuscript')")
    # The loader's sentence already says to open it again; the message does
    # not say it twice.
    notice = page.locator('.interaction-notice.is-failed')
    assert notice.inner_text().count('Open it again to retry.') == 1
    page.evaluate("switchTab('manuscript')")
    page.wait_for_selector('#tab-manuscript.active')
    assert page.evaluate('typeof AtlasManuscript.create') == 'function'
    # Opened after all, it takes its failure message away.
    assert notice.count() == 0


def test_one_dropped_workspace_file_is_fetched_again_without_a_message(page):
    page.route('**/manuscript-store.js*', _failing(1))
    page.evaluate("switchTab('manuscript')")
    page.wait_for_selector('#tab-manuscript.active')
    assert page.locator('.interaction-notice.is-failed').count() == 0


def test_canvas_modules_draw_and_restore_in_the_actual_browser(page):
    result = page.evaluate("""async () => {
      const editor=await worldCanvasDomain.ensure();
      editor.open();editor.scatterContinents(7);
      const original=AtlasWorldCanvas.serializeDraft(editor.state.field,
        editor.state.width,editor.state.height);
      editor.clear();editor.undo();
      const restored=AtlasWorldCanvas.serializeDraft(editor.state.field,
        editor.state.width,editor.state.height);
      const ready=editor.state.surface?.width===editor.state.width;
      // A drawn canvas saves its draft before it closes (0da76edb0).
      await editor.close();
      return {ready,restored:original===restored,closed:!editor.state.open};
    }""")
    assert result == {"ready": True, "restored": True, "closed": True}


def test_palette_and_back_open_the_world_dock_from_the_library(page):
    page.keyboard.press('Control+k')
    page.wait_for_selector('.cmdk-input')
    page.locator('.cmdk-row[data-cmd-id="go:studio"]').click()
    page.wait_for_selector('#tab-studio.active')
    assert page.evaluate("workspaceAssets.isLoaded('world')")
    assert page.locator('#map-view-menu').count() == 1
    assert page.locator('#map-tools-menu').count() == 1
    assert page.locator('#map-dock-corner').count() == 1
    assert page.locator('#world-task-rail').count() == 1
    page.locator('#app-back').click()
    page.wait_for_selector('#tab-archive.active')
    assert page.locator('#tab-archive').evaluate("el => el.classList.contains('active')")


def test_world_then_create_initializes_late_tools_and_shares_three_once(page):
    assert page.evaluate('window.mapEditor == null && window.planetGlobe == null')
    page.evaluate("switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert page.evaluate("window.mapEditor instanceof MapEditor")
    assert page.evaluate("window.planetGlobe instanceof PlanetGlobe && planetGlobe.ready")
    assert page.evaluate('typeof AtlasMapDock.create') == 'function'
    assert page.locator('#map-view-menu').count() == 1
    assert page.locator('#map-tools-menu').count() == 1
    assert page.locator('#map-dock-corner').count() == 1
    assert page.locator('#world-task-rail').count() == 1
    assert page.evaluate('AtlasWorldWorkspaceController.isInitialized()')
    assert page.evaluate("typeof THREE.WebGLRenderer") == 'function'
    # Create's group follows the Library in the idle moment after it paints
    # (app-startup.js), so its way in is settled before Create opens; never twice.
    assert requested_scripts(page).count('/world-canvas.js') <= 1
    assert page.evaluate('typeof AtlasMapExports.create') == 'function'
    assert page.evaluate('typeof AtlasMapViewPicture.create') == 'function'
    # Export's initializer also owns the map catalog listeners. They must be
    # installed before the first World action, and only once after returning.
    page.locator('#btn-export-dropdown').dispatch_event('click')
    assert page.locator('#btn-export-dropdown').get_attribute('aria-expanded') == 'true'
    page.locator('#btn-export-dropdown').dispatch_event('click')
    assert page.locator('#btn-export-dropdown').get_attribute('aria-expanded') == 'false'
    page.evaluate("switchTab('explorer')")
    page.wait_for_selector('#tab-explorer.active')
    assert page.evaluate('typeof AtlasWorldCanvas.create') == 'function'
    page.evaluate("switchTab('archive');switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert requested_scripts(page).count('/vendor/three.min.js') == 1
    assert requested_scripts(page).count('/editor.js') == 1
    assert requested_scripts(page).count('/world-canvas.js') == 1
    assert requested_scripts(page).count('/map-exports.js') == 1
    assert requested_scripts(page).count('/map-view-picture.js') == 1


@pytest.mark.parametrize('workspace', ['explorer','studio','region-project'])
def test_later_navigation_wins_while_heavy_workspace_is_loading(page, workspace):
    group = 'create' if workspace == 'explorer' else 'world'
    page.evaluate("tab=>{switchTab(tab);switchTab('gallery');}", workspace)
    page.wait_for_function("group=>workspaceAssets.isLoaded(group)", arg=group)
    assert page.locator('#tab-gallery').evaluate("el=>el.classList.contains('active')")
    assert not page.locator(f'#tab-{workspace}').evaluate("el=>el.classList.contains('active')")


def test_failed_world_dependency_can_be_retried_without_opening_create(page):
    page.route('**/vendor/three.min.js*', _failing(2))
    page.evaluate("switchTab('studio')")
    page.wait_for_function("document.body.innerText.includes('Workspace could not open')")
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    assert page.evaluate('window.mapEditor == null && window.planetGlobe == null')
    page.evaluate("switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert page.evaluate('window.mapEditor instanceof MapEditor')
    # Create's group follows the Library in the idle moment after it paints
    # (app-startup.js), so its way in is settled before Create opens; never twice.
    assert requested_scripts(page).count('/world-canvas.js') <= 1


def test_export_assets_stay_deferred_in_create_and_retry_on_first_world_open(page):
    page.evaluate("switchTab('explorer')")
    page.wait_for_selector('#tab-explorer.active')
    assert '/map-exports.js' not in requested_scripts(page)
    assert '/map-view-picture.js' not in requested_scripts(page)
    page.route('**/map-exports.js*', _failing(2))
    page.evaluate("switchTab('studio')")
    page.wait_for_function("document.body.innerText.includes('Workspace could not open')")
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    page.evaluate("switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    page.locator('#btn-export-dropdown').dispatch_event('click')
    assert page.locator('#btn-export-dropdown').get_attribute('aria-expanded') == 'true'
    page.locator('#btn-export-dropdown').dispatch_event('click')
    assert page.locator('#btn-export-dropdown').get_attribute('aria-expanded') == 'false'
    assert requested_scripts(page).count('/map-view-picture.js') == 1


def test_deep_time_restores_its_shelf_on_first_open_once(page):
    reads=[]
    def index(route):
        reads.append(route.request.url);route.fulfill(json={'histories':[]})
    page.route('**/api/geologic-histories',index)
    assert page.evaluate('typeof AtlasGeologicHistory') == 'undefined'
    page.evaluate("switchTab('history')")
    page.wait_for_selector('#tab-history.active')
    assert page.evaluate('geologicHistoryDomain.isInitialized()')
    assert len(reads) == 1
    page.evaluate("switchTab('archive');switchTab('history')")
    page.wait_for_selector('#tab-history.active')
    assert requested_scripts(page).count('/geologic-history.js') == 1
    assert len(reads) == 1
    assert '/vendor/three.min.js' not in requested_scripts(page)


def switch_language(page, code, label):
    """Switch the interface language and wait for the import button to say so.

    set() is fire-and-forget in the app. Handing its pending promise back to
    page.evaluate lets V8's inspector report "Promise was collected" while the
    catalogue loads, which Playwright words as "Execution context was
    destroyed" although the page never navigated; the switch itself lands.
    """
    page.evaluate("code => { void window.__atlasInterfaceLanguage.set(code); }", code)
    page.wait_for_function(
        "([code, label]) => document.documentElement.lang === code"
        " && document.querySelector('#btn-import-project [data-i18n]').textContent === label",
        arg=[code, label])


def test_cold_library_backup_chooser_cancel_asset_retry_and_warm_reimport_preserve_author_data(
        page, tmp_path, server_data_root):
    import json
    from professionalization_world import build_professionalization_world
    from world.manifest import record_revision, read_json
    from world.project_backup import export_project_backup

    source = build_professionalization_world(tmp_path / 'source', name='Authored backup fixture')
    (source / 'author_notes.md').write_text('# Kept notes\nThe crystal road belongs to the author.\n')
    lore = read_json(str(source / 'world_lore.json'), {})
    lore['timeline'][0]['events'][0]['event'] = 'Authored crystal road opened'
    (source / 'world_lore.json').write_text(json.dumps(lore, indent=2) + '\n')
    record_revision(str(source), kind='generate', label='Edited backup fixture',
                    resolved_config=read_json(str(source / 'world_config.json'), {}))
    backup = export_project_backup(str(source), include_cache=True)
    preserved = {name: (source / name).read_bytes() for name in
        ('author_notes.md', 'world_lore.json', 'lore_overrides.json', 'overrides.json',
         'world_data.npz', 'campaigns.json')}

    def kept_values(expected, actual, path=()):
        # Opening this older-format fixture adds derived provinces and field
        # provenance. Every original authored value must still be present.
        if isinstance(expected, dict):
            assert isinstance(actual, dict) and expected.keys() <= actual.keys()
            allowed_additions = {'field_status'} | ({'provinces'} if not path else set())
            assert actual.keys() - expected.keys() <= allowed_additions
            for key, value in expected.items():
                kept_values(value, actual[key], (*path, key))
        elif isinstance(expected, list):
            assert isinstance(actual, list) and len(actual) == len(expected)
            for index, (old, new) in enumerate(zip(expected, actual)):
                kept_values(old, new, (*path, index))
        else:
            assert actual == expected

    def assert_restored(identifier):
        for name, expected in preserved.items():
            actual = (server_data_root / 'worlds' / identifier / name).read_bytes()
            if name == 'world_lore.json':
                kept_values(json.loads(expected), json.loads(actual))
            else:
                assert actual == expected, name
    uploads = []
    page.on('request', lambda request: uploads.append(request.url) if
            request.method == 'POST' and request.url.endswith('/api/project-backup/import') else None)
    page.evaluate("window.importIconProof = document.querySelector('#btn-import-project svg')")

    # Opening/cancelling the native chooser must keep World deferred.
    with page.expect_file_chooser() as chooser:
        page.locator('#btn-import-project').click()
    chooser.value.set_files([])
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    assert '/map-exports.js' not in requested_scripts(page)

    page.route('**/map-exports.js*', _failing(2))
    with page.expect_file_chooser() as chooser:
        page.locator('#btn-import-project').click()
    chooser.value.set_files(backup)
    page.wait_for_function("document.body.innerText.includes('Project backup was not imported')")
    page.wait_for_function("!document.getElementById('btn-import-project').disabled")
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    assert page.locator('#project-backup-file').input_value() == ''
    assert uploads == []
    assert page.evaluate("window.importIconProof === document.querySelector('#btn-import-project svg')")
    switch_language(page, 'de', 'Projektsicherung importieren')
    switch_language(page, 'en', 'Import project backup')

    imported = []
    for _ in range(2):
        previous = page.evaluate('state.activeWorldId')
        with page.expect_response(lambda response: response.request.method == 'POST'
                and response.url.endswith('/api/project-backup/import')) as response:
            with page.expect_file_chooser() as chooser:
                page.locator('#btn-import-project').click()
            chooser.value.set_files(backup)
        assert response.value.status == 201
        page.wait_for_function("previous=>Boolean(state.activeWorldId)&&state.activeWorldId!==previous", arg=previous)
        identifier = page.evaluate('state.activeWorldId')
        imported.append(identifier)
        page.wait_for_function("id=>state.activeWorldId===id", arg=identifier)
        page.wait_for_function("!document.getElementById('btn-import-project').disabled")
        assert_restored(identifier)
        page.evaluate("switchTab('archive')")
        page.wait_for_selector('#tab-archive.active')
    assert len(uploads) == 2 and len(set(imported)) == 2
    assert page.evaluate("window.importIconProof === document.querySelector('#btn-import-project svg')")
    switch_language(page, 'de', 'Projektsicherung importieren')
    assert page.evaluate("workspaceAssets.isLoaded('world')")
    for identifier in imported:
        assert_restored(identifier)
    assert all((source / name).read_bytes() == expected for name, expected in preserved.items())
