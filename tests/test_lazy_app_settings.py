"""Payload and installed-pack contract for the lazy settings surface."""
from pathlib import Path

from desktop.build.web_pack import build_pack
from scripts.runtime_markup import workspace_markup
from world.web_assets import WebAssets

ROOT = Path(__file__).resolve().parents[1]


def test_settings_fragment_is_absent_from_entrypoint_but_reachable_in_inventory():
    index = (ROOT / 'web/index.html').read_text()
    fragment = (ROOT / 'web/app-settings.html').read_text()
    assert 'id="app-settings"' not in index
    assert 'data-settings-fragment="app-settings.html"' in index
    assert 'id="app-settings"' in fragment
    assert len(fragment.encode()) > 38000
    composed = workspace_markup(ROOT)
    for identity in ('app-settings', 'settings-panel-releases', 'custom-theme-picker'):
        assert composed.count(f'id="{identity}"') == 1


def test_settings_fragment_can_be_read_from_sealed_installed_assets(tmp_path):
    source = tmp_path / 'web'
    source.mkdir()
    fragment = (ROOT / 'web/app-settings.html').read_bytes()
    (source / 'app-settings.html').write_bytes(fragment)
    pack = tmp_path / 'web.pack'
    report = build_pack(source, pack)
    assert 'app-settings.html' in report['digests']
    assets = WebAssets(str(tmp_path / 'no-loose-assets'), str(pack))
    body, etag = assets.read('app-settings.html')
    assert b'id="app-settings"' in body
    assert etag
    assert assets.read('../app-settings.html') is None


def test_settings_scripts_load_with_the_dialog_and_the_library_stays_in_budget():
    from scripts.startup_payload_policy import (
        LIBRARY_SCRIPT_BUDGET_BYTES, assert_library_budget, eager_source_bytes,
        source_inventory)
    inventory = source_inventory(ROOT / 'web/index.html')
    deferred = {row.src for row in inventory if row.deferred_workspace}
    for script in ('app-settings-surface.js', 'system-profile.js', 'memory-allowance.js',
                   'build-resources.js', 'release-notes.js', 'embedded-pages.js',
                   'map-dock.js', 'realms-control.js'):
        assert script in deferred, script
    # First paint reads these: the preferences, Tools shown and Customise,
    # the title screen's profile list and the editors' undo depth.
    for script in ('app-settings.js', 'surface-registry.js', 'surface-customise.js',
                   'workspace-profiles.js', 'undo-depth.js'):
        assert script not in deferred, script
    eager = eager_source_bytes(inventory)
    assert_library_budget(eager, 'source')
    # 1.3.1: keep at least 25 KB under the Library cap after moving World-only
    # scripts out of first paint.
    assert LIBRARY_SCRIPT_BUDGET_BYTES - eager >= 25_000
    app_settings = (ROOT / 'web/app-settings.js').read_text()
    assert "ensure('settings')" in app_settings
    assert "settings: ['release-notes'], 'update-card': ['release-notes']" in (
        ROOT / 'web/app-shell.js').read_text()
