"""Real startup and first-use workspace loading against an isolated library."""
import os
from pathlib import Path
import select
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def server_url(tmp_path_factory):
    data = tmp_path_factory.mktemp('workspace-loading')
    env = dict(os.environ, CARTOVOX_DATA_DIR=str(data), MPLCONFIGDIR=str(data / 'mpl'))
    code = "import studio; server, port=studio.create_server(port=0); print(f'http://127.0.0.1:{port}/',flush=True); server.serve_forever()"
    process = subprocess.Popen([sys.executable, '-u', '-c', code], cwd=ROOT, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        ready, _, _ = select.select([process.stdout], [], [], 20)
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
                 'world-canvas.js','editor.js','voxels.js','vendor/three.min.js',
                 'travel.js','campaign.js','lore-import.js','geologic-history.js',
                 'import-viewer.js','import-mosaic.js'):
        assert '/' + name not in scripts
    assert page.evaluate('typeof AtlasManuscript') == 'undefined'
    assert page.evaluate('typeof AtlasRenderStudio') == 'undefined'
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    # The source budget is measured on the entry point, not a timing assertion
    # sensitive to the test host. Leave room above the measured 2.7 MB startup
    # while preventing a return toward the eager 6.86 MB baseline.
    # Raised from 3.0 MB on 2026-10-11: deliberate Delta V7 features grew it to 3.01 MB (19f97363's search history crossed 3.0); any deferred group turning eager still fails here or in the list above.
    assert page.evaluate("() => performance.getEntriesByType('resource').filter(r=>new URL(r.name).pathname.endsWith('.js')).reduce((n,r)=>n+r.decodedBodySize,0)") < 3_200_000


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
    for name in ('vendor/three.min.js', 'climate-lab.js', 'erosion-lab.js',
                 'world-exploration.js', 'editor.js'):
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


def test_failed_workspace_asset_can_be_retried_from_its_tab(page):
    failures = []
    def fail_once(route):
        if not failures:
            failures.append(True)
            route.abort()
        else:
            route.continue_()
    page.route('**/manuscript-store.js', fail_once)
    page.evaluate("switchTab('manuscript')")
    page.wait_for_function("document.body.innerText.includes('Workspace could not open')")
    assert not page.evaluate("workspaceAssets.isLoaded('manuscript')")
    page.evaluate("switchTab('manuscript')")
    page.wait_for_selector('#tab-manuscript.active')
    assert page.evaluate('typeof AtlasManuscript.create') == 'function'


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
      editor.close();
      return {ready,restored:original===restored,closed:!editor.state.open};
    }""")
    assert result == {"ready": True, "restored": True, "closed": True}


def test_world_then_create_initializes_late_tools_and_shares_three_once(page):
    assert page.evaluate('window.mapEditor == null && window.planetGlobe == null')
    page.evaluate("switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert page.evaluate("window.mapEditor instanceof MapEditor")
    assert page.evaluate("window.planetGlobe instanceof PlanetGlobe && planetGlobe.ready")
    assert page.evaluate("typeof THREE.WebGLRenderer") == 'function'
    assert '/world-canvas.js' not in requested_scripts(page)
    page.evaluate("switchTab('explorer')")
    page.wait_for_selector('#tab-explorer.active')
    assert page.evaluate('typeof AtlasWorldCanvas.create') == 'function'
    page.evaluate("switchTab('archive');switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert requested_scripts(page).count('/vendor/three.min.js') == 1
    assert requested_scripts(page).count('/editor.js') == 1
    assert requested_scripts(page).count('/world-canvas.js') == 1


@pytest.mark.parametrize('workspace', ['explorer','studio','region-project'])
def test_later_navigation_wins_while_heavy_workspace_is_loading(page, workspace):
    group = 'create' if workspace == 'explorer' else 'world'
    page.evaluate("tab=>{switchTab(tab);switchTab('gallery');}", workspace)
    page.wait_for_function("group=>workspaceAssets.isLoaded(group)", arg=group)
    assert page.locator('#tab-gallery').evaluate("el=>el.classList.contains('active')")
    assert not page.locator(f'#tab-{workspace}').evaluate("el=>el.classList.contains('active')")


def test_failed_world_dependency_can_be_retried_without_opening_create(page):
    failures=[]
    def fail_once(route):
        if not failures:
            failures.append(True);route.abort()
        else:
            route.continue_()
    page.route('**/vendor/three.min.js',fail_once)
    page.evaluate("switchTab('studio')")
    page.wait_for_function("document.body.innerText.includes('Workspace could not open')")
    assert not page.evaluate("workspaceAssets.isLoaded('world')")
    assert page.evaluate('window.mapEditor == null && window.planetGlobe == null')
    page.evaluate("switchTab('studio')")
    page.wait_for_selector('#tab-studio.active')
    assert page.evaluate('window.mapEditor instanceof MapEditor')
    assert '/world-canvas.js' not in requested_scripts(page)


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
