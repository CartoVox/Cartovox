"""App Settings stays absent at Library paint and mounts exactly once on demand."""
import json
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_lazy_settings_lifecycle_retry_and_preferences(atlas_page, tmp_path):
    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    assert page.locator('#app-settings').count() == 0
    # An unopened lazy mount cannot occupy the app grid's map stage.
    atlas_page.open_fixture_world()
    expect(page.locator('#map-viewport')).to_be_visible()
    assert page.locator('#map-viewport').bounding_box()['height'] > 100
    atlas_page.open_workspace('home', 'archive')
    assert not page.evaluate("performance.getEntriesByType('resource').some(r=>r.name.endsWith('/app-settings.html'))")
    before = page.evaluate("({nodes:document.querySelectorAll('*').length,theme:document.documentElement.dataset.appTheme})")
    requests = []
    def fail_once(route):
        requests.append(route.request.url)
        route.fulfill(status=503, body='unavailable')
    page.route('**/app-settings.html', fail_once)
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings-host')).to_contain_text('Open settings again to retry')
    assert page.locator('#app-settings').count() == 0
    expected_error = 'Failed to load resource: the server responded with a status of 503 (Service Unavailable)'
    assert atlas_page.failures.console_errors.count(expected_error) == 1
    atlas_page.failures.console_errors.remove(expected_error)
    page.unroute('**/app-settings.html', fail_once)
    page.route('**/app-settings.html', lambda route: route.fulfill(status=200, body='<p>Incomplete fragment</p>'))
    page.evaluate("window.atlasAppSettingsSurface.open()")
    expect(page.locator('#app-settings-host')).to_contain_text('Open settings again to retry')
    assert page.locator('#app-settings').count() == 0
    page.unroute('**/app-settings.html')
    first = page.evaluate("performance.now()")
    # Closing while fetch is pending cancels the open intent, not the shared load.
    page.evaluate("window.atlasAppSettingsSurface.open(); window.atlasAppSettingsSurface.close()")
    expect(page.locator('#app-settings')).to_have_count(1)
    expect(page.locator('#app-settings')).to_be_hidden()
    # Concurrent API opens share one fetch; the newest destination wins.
    page.evaluate("window.atlasAppSettingsSurface.open('appearance'); window.atlasAppSettingsSurface.open('accessibility')")
    expect(page.locator('#settings-panel-accessibility')).to_be_visible()
    first_ms = page.evaluate("performance.now()") - first
    expect(page.locator('#app-settings')).to_have_count(1)
    assert page.evaluate("window.AtlasAppSettings.mountSurface(window, window.atlasAppSettings) === window.atlasAppSettingsSurface")
    assert page.evaluate("document.querySelector('#app-settings').contains(document.activeElement)")
    box = page.locator('#app-settings').bounding_box()
    assert box['x'] >= -1 and box['y'] >= -1
    assert box['x'] + box['width'] <= atlas_page.viewport['width'] + 1
    assert box['y'] + box['height'] <= atlas_page.viewport['height'] + 1
    page.keyboard.press('Escape')
    expect(page.locator('#app-settings')).to_be_hidden()
    expect(page.locator('#app-settings-launcher')).to_be_focused()
    count = page.evaluate("performance.getEntriesByType('resource').filter(r=>r.name.endsWith('/app-settings.html')).length")
    second = page.evaluate("performance.now()")
    page.keyboard.press('Control+,')
    expect(page.locator('#app-settings')).to_be_visible()
    second_ms = page.evaluate("performance.now()") - second
    page.locator('[data-settings-section="appearance"]').click()
    page.locator('input[name="ui-density"][value="comfortable"]').check()
    assert page.evaluate("window.atlasAppSettings.get().appearance.density") == 'comfortable'
    page.keyboard.press('Escape')
    page.evaluate("document.querySelector('[data-open-app-settings-section=updates]').click()")
    expect(page.locator('#settings-panel-updates')).to_be_visible()
    page.evaluate("window.atlasAppSettingsSurface.open('releases')")
    expect(page.locator('#settings-panel-releases')).to_be_visible()
    assert page.evaluate("performance.getEntriesByType('resource').filter(r=>r.name.endsWith('/app-settings.html')).length") == count
    assert page.evaluate("document.documentElement.dataset.appTheme") == before['theme']
    report = {'viewport':atlas_page.viewport,'before':before,'after_nodes':page.evaluate("document.querySelectorAll('*').length"), 'cancelled_load_then_first_open_ms':first_ms,'second_open_ms':second_ms,'failed_requests':len(requests),'fragment_resource_entries':count}
    print('SETTINGS_LAZY_MEASUREMENT '+json.dumps(report))


def test_native_info_before_fragment_rehydrates_support_once(atlas_page):
    page = atlas_page.page
    assert page.locator('#app-settings').count() == 0
    page.evaluate("""() => {
      localStorage.setItem('cartovox.desktopWelcomeVersion', '9.9.9');
      localStorage.setItem('cartovox.tourSeenVersion.v1', '9.9.9');
      window.nativeTestCalls = [];
      window.pywebview = {api:{
        get_app_info: async () => ({ok:true,name:'CartoVox',version:'9.9.9',release:'CartoVox native witness',
          packaged:true,platform:'macOS',architecture:'arm64',world_count:4,
          worlds_path:'/native/worlds'}),
        open_folder: async kind => {nativeTestCalls.push('folder:'+kind);return {ok:true};},
        create_diagnostics_bundle: async () => {nativeTestCalls.push('diagnostics');return {ok:true,message:'Witness diagnostics created'};},
        open_feedback_page: async () => {nativeTestCalls.push('feedback');return {ok:true};},
      }};
      dispatchEvent(new Event('pywebviewready'));
    }""")
    page.wait_for_function("document.querySelector('#app-settings-host').settingsDesktopInfo?.version === '9.9.9'")
    assert page.locator('#app-settings').count() == 0
    page.evaluate("window.atlasAppSettingsSurface.open('updates')")
    expect(page.locator('#desktop-support')).to_be_visible()
    expect(page.locator('#desktop-worlds-path')).to_have_text('/native/worlds')
    expect(page.locator('#desktop-build-summary')).to_contain_text('installed build')
    page.locator('[data-desktop-open=worlds]').click()
    expect(page.locator('#desktop-support-status')).to_have_text('Folder opened.')
    page.locator('#btn-desktop-diagnostics').click()
    expect(page.locator('#desktop-support-status')).to_have_text('Witness diagnostics created')
    page.locator('#btn-desktop-updates-discord').click()
    expect(page.locator('#desktop-update-summary')).to_contain_text('Discord opened')
    page.evaluate("dispatchEvent(new CustomEvent('atlas:settings-mounted')); dispatchEvent(new CustomEvent('atlas:settings-mounted'))")
    page.locator('[data-desktop-open=worlds]').click()
    expect(page.locator('#desktop-support-status')).to_have_text('Folder opened.')
    assert page.evaluate('window.nativeTestCalls') == ['folder:worlds','diagnostics','feedback','folder:worlds']
    page.evaluate("window.atlasAppSettingsSurface.open('updates')")
    expect(page.locator('#settings-about')).to_contain_text('Installed app')
    expect(page.locator('#settings-about')).to_contain_text('CartoVox native witness')


def test_eager_settings_reference_measurement(atlas_page):
    """Reconstruct the previous eager markup for like-for-like open evidence."""
    from pathlib import Path
    page = atlas_page.page
    fragment = (Path(__file__).resolve().parents[2] / 'web/app-settings.html').read_text()
    eager = []
    def eager_route(route):
        response = route.fetch()
        markup = response.text().replace(
            '    <div id="app-settings-host" data-settings-fragment="app-settings.html"></div>', fragment)
        # The dialog's own scripts were eager then too.
        for group in ('settings', 'release-notes'):
            markup = markup.replace(
                f' type="application/x-cartovox-workspace" data-workspace-asset="{group}"', '')
        eager.append(markup)
        route.fulfill(response=response, body=markup)
    atlas_page.failures.ignore_navigation_aborts = True
    page.route('**/index.html', eager_route)
    page.goto(atlas_page.server.url + '/index.html', wait_until='domcontentloaded')
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    assert page.locator('#app-settings').count() == 1
    page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
    initial_nodes = page.evaluate("document.querySelectorAll('*').length")
    first = page.evaluate('performance.now()')
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings')).to_be_visible()
    first_ms = page.evaluate('performance.now()') - first
    page.keyboard.press('Escape')
    second = page.evaluate('performance.now()')
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings')).to_be_visible()
    second_ms = page.evaluate('performance.now()') - second
    reference = {'initial_nodes':initial_nodes,'served_entrypoint_bytes':len(eager[0].encode()),
                 'first_open_ms':first_ms,'second_open_ms':second_ms}
    page.unroute('**/index.html', eager_route)
    page.goto(atlas_page.server.url, wait_until='domcontentloaded')
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
    assert page.locator('#app-settings').count() == 0
    lazy_nodes = page.evaluate("document.querySelectorAll('*').length")
    first = page.evaluate('performance.now()')
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings')).to_be_visible()
    lazy_first = page.evaluate('performance.now()') - first
    page.keyboard.press('Escape')
    second = page.evaluate('performance.now()')
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings')).to_be_visible()
    lazy_second = page.evaluate('performance.now()') - second
    print('SETTINGS_EAGER_LAZY_COMPARISON '+json.dumps({'viewport':atlas_page.viewport,
        'eager_reference':reference,'lazy':{'initial_nodes':lazy_nodes,
          'first_open_ms':lazy_first,'second_open_ms':lazy_second}}))


def test_about_fallback_version_follows_the_interface_language(atlas_page):
    page = atlas_page.page
    page.route("**/api/app-info", lambda route: route.fulfill(body="invalid JSON"))
    page.evaluate("window.atlasAppSettingsSurface.open('updates')")
    version = page.locator("#settings-about dd").first
    expect(version).to_have_text("unknown")
    page.evaluate("atlasAppSettings.set({appearance: {language: 'es'}})")
    expect(version).to_have_text("desconocida")


@pytest.mark.viewports("compact")
def test_compact_creation_settings_fit_the_localized_projection_names(atlas_page):
    from clipped_text import scan
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    panel = page.locator("#app-settings")
    panel.locator('[data-settings-section="appearance"]').click()
    language = panel.locator("#interface-language")
    language.select_option("de")
    panel.locator('[data-settings-section="creation"]').click()
    projection = panel.locator('select[name="gen-map-projection"]')
    for value in ("equal-earth", "equirectangular", "robinson", "mollweide"):
        projection.select_option(value)
        assert not [row for row in scan(page) if "settings-panel-creation" in row["selector"]]
