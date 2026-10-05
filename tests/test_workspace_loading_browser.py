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
    for name in ('manuscript.js','vendor/atlas-editor.min.js','chronicle.js','render-studio.js'):
        assert '/' + name not in scripts
    assert page.evaluate('typeof AtlasManuscript') == 'undefined'
    assert page.evaluate('typeof AtlasRenderStudio') == 'undefined'
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    # The source budget is measured on the entry point, not a timing assertion
    # sensitive to the test host. It must stay below the eager 6.86 MB baseline.
    assert page.evaluate("() => performance.getEntriesByType('resource').filter(r=>new URL(r.name).pathname.endsWith('.js')).reduce((n,r)=>n+r.decodedBodySize,0)") < 5_600_000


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
    result = page.evaluate("""() => {
      const editor=worldCanvasDomain;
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
